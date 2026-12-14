from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from accounts import consent
from accounts.deletion import delete_account, is_last_manager
from bonos.models import Bono
from bonos.services import NoSessionsLeft, center_calendar, register_sessions
from clients import questionnaire as questionnaire_service
from clients.forms import PlayerQuestionnaireForm
from clients.models import ClientProfile, PlayerQuestionnaire
from clients.services import build_invite, suggest_username
from metrics.models import (
    BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, Exercise, StrengthPR,
)
from metrics import scale_report
from metrics.forms import TestTypeForm
from plans.models import Plan, Product
from plans.services import remove_product

from .permissions import Can, ClientProfileMixin, IsTrainer, TrainerClientMixin
from .serializers import (
    BodyMeasurementSerializer,
    BonoSerializer,
    CircumferenceMeasurementSerializer,
    ClientListItemSerializer,
    ClientProfileSerializer,
    ClientEditSerializer,
    DeviceTokenSerializer,
    EnduranceTestSerializer,
    EnduranceTestTypeSerializer,
    ExerciseSerializer,
    TrainerBonoReadSerializer,
    TrainerBonoSerializer,
    TrainerClientCreateSerializer,
    TrainerEnduranceTestCreateSerializer,
    TrainerStrengthPRCreateSerializer,
    one_rep_max,
    MarkSessionSerializer,
    PlanSerializer,
    ProductSerializer,
    StrengthPRSerializer,
    TrainerPlanSerializer,
    UserSerializer,
)


class LoginView(APIView):
    """Login por email+contraseña -> par de tokens JWT (access/refresh)."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        email = (request.data.get('email') or '').strip()
        password = request.data.get('password') or ''
        if not email or not password:
            return Response(
                {'detail': 'Email y contraseña son obligatorios.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = authenticate(request, username=email, password=password)
        if user is None or not user.is_active:
            return Response(
                {'detail': 'Credenciales inválidas.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        if user.is_platform:
            return Response(
                {'detail': 'Esta cuenta es de administración: entra desde la web.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        refresh = RefreshToken.for_user(user)
        return Response({
            'access': str(refresh.access_token),
            'refresh': str(refresh),
            'user': UserSerializer(user, context={'request': request}).data,
        })


class MeView(generics.RetrieveAPIView):
    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user


class ConsentView(APIView):
    """POST lo da y DELETE lo retira: el consentimiento de salud de un cliente."""

    def post(self, request):
        if not request.user.is_client:
            return Response({'detail': 'Solo lo dan los clientes.'}, status=status.HTTP_400_BAD_REQUEST)
        consent.give(request.user, guardian=consent.is_minor_profile(request.user))
        return Response(UserSerializer(request.user, context={'request': request}).data)

    def delete(self, request):
        consent.withdraw(request.user)
        return Response(UserSerializer(request.user, context={'request': request}).data)


class PasswordView(APIView):
    """Cambiar la propia contraseña: la actual y la nueva, con las reglas de su centro."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        user = request.user
        if not user.check_password(request.data.get('current_password') or ''):
            return Response({'current_password': ['La contraseña actual no es correcta.']},
                            status=status.HTTP_400_BAD_REQUEST)
        new = request.data.get('new_password') or ''
        if not new:
            return Response({'new_password': ['Escribe la nueva contraseña.']}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(new, user)
        except DjangoValidationError as exc:
            return Response({'new_password': list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(new)
        user.save(update_fields=['password', 'password_weak', 'password_weak_warned'])
        return Response(UserSerializer(user, context={'request': request}).data)


class WeakPasswordWarnedView(APIView):
    """La app ya le ha recomendado cambiar su contraseña sencilla: no se le vuelve a avisar."""

    def post(self, request):
        request.user.mark_weak_password_warned()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyQuestionnaireView(APIView):
    """
    Cuestionario inicial del futbolista, que rellena él (o sus padres) la
    primera vez que entra en la app. GET da las secciones con sus campos y
    valores; PUT con `answers` lo guarda y lo da por rellenado.
    """

    def _questionnaire(self, request):
        profile = getattr(request.user, 'client_profile', None) if request.user.is_client else None
        if profile is None or not profile.is_football:
            raise NotFound('Solo los futbolistas tienen cuestionario.')
        return PlayerQuestionnaire.objects.get_or_create(client=profile)[0]

    def get(self, request):
        questionnaire = self._questionnaire(request)
        form = PlayerQuestionnaireForm(instance=questionnaire)
        return Response({'first_time': questionnaire.completed_at is None,
                         'sections': questionnaire_service.schema(form)})

    def put(self, request):
        questionnaire = self._questionnaire(request)
        answers = request.data.get('answers') or {}
        data = {k: ('' if v is None else v) for k, v in answers.items()}
        form = PlayerQuestionnaireForm(data, instance=questionnaire)
        if not form.is_valid():
            raise ValidationError({k: [str(e) for e in v] for k, v in form.errors.items()})
        questionnaire_service.save(form)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccountDeleteView(APIView):
    """
    Eliminar la propia cuenta desde la app (requisito de Apple).

    GET dice qué se pierde (o por qué no se puede) antes de pedir nada; POST
    con la contraseña la borra para siempre junto con todos sus datos.
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
    LAST_MANAGER = ('Eres la única persona que administra el centro: si eliminas tu cuenta, nadie podrá '
                    'gestionarlo. Nombra antes a otra desde la pestaña Centro.')

    def get(self, request):
        user = request.user
        profile = getattr(user, 'client_profile', None)
        blocked = is_last_manager(user)
        return Response({
            'can_delete': not blocked,
            'reason': self.LAST_MANAGER if blocked else '',
            'sessions_left': profile.sessions_left if profile else 0,
        })

    def post(self, request):
        user = request.user
        if not user.check_password(request.data.get('password') or ''):
            return Response({'password': ['La contraseña no es correcta.']}, status=status.HTTP_400_BAD_REQUEST)
        if is_last_manager(user):
            return Response({'detail': self.LAST_MANAGER}, status=status.HTTP_400_BAD_REQUEST)
        delete_account(user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyClientProfileView(ClientProfileMixin, generics.RetrieveAPIView):
    serializer_class = ClientProfileSerializer

    def get_object(self):
        return self.get_client_profile()


class BonoListView(ClientProfileMixin, generics.ListAPIView):
    serializer_class = BonoSerializer

    def get_queryset(self):
        return (
            Bono.objects.filter(client=self.get_client_profile())
            .prefetch_related('sessions__trainer')
        )


class BodyMeasurementListView(ClientProfileMixin, generics.ListCreateAPIView):
    """
    Sus mediciones. El cliente también puede añadir una, pero solo subiendo el
    informe de la báscula: los datos salen de ahí y su entrenador lo ve.
    """

    serializer_class = BodyMeasurementSerializer

    def get_queryset(self):
        return BodyMeasurement.objects.filter(client=self.get_client_profile())

    def perform_create(self, serializer):
        profile = self.get_client_profile()
        if not profile.shows_body_composition:
            raise PermissionDenied('Tu entrenador no lleva tu composición corporal.')
        if not self.request.FILES.get('report'):
            raise ValidationError({'report': 'Sube el informe de la báscula.'})
        scale_report.notify_trainer(profile, serializer.save(client=profile))


class MyBodyReportUploadLinkView(ClientProfileMixin, APIView):
    """
    Enlace a la página web de subida: las apps sin el módulo de galería (1.0.1)
    la abren en el navegador, que sí deja elegir de Fotos.
    """

    def post(self, request):
        profile = self.get_client_profile()
        if not profile.shows_body_composition:
            raise PermissionDenied('Tu entrenador no lleva tu composición corporal.')
        return Response({'url': scale_report.upload_url(profile, request)})


class MyBodyReportReadView(ClientProfileMixin, APIView):
    """Lee el informe que sube el cliente y devuelve los datos para que los confirme."""

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if not self.get_client_profile().shows_body_composition:
            raise PermissionDenied('Tu entrenador no lleva tu composición corporal.')
        return _read_report(request)


def _read_report(request):
    uploaded = request.FILES.get('report')
    if not uploaded:
        raise ValidationError({'report': 'Elige el informe.'})
    try:
        values = scale_report.read(uploaded.read())
    except scale_report.ReportError as exc:
        raise ValidationError({'report': str(exc)}) from exc
    return Response(scale_report.as_json(values))


class CircumferenceListView(ClientProfileMixin, generics.ListAPIView):
    serializer_class = CircumferenceMeasurementSerializer

    def get_queryset(self):
        return CircumferenceMeasurement.objects.filter(client=self.get_client_profile())


class StrengthPRListView(ClientProfileMixin, generics.ListAPIView):
    serializer_class = StrengthPRSerializer

    def get_queryset(self):
        return (
            StrengthPR.objects.filter(client=self.get_client_profile())
            .select_related('exercise')
        )


class EnduranceTestListView(ClientProfileMixin, generics.ListAPIView):
    serializer_class = EnduranceTestSerializer

    def get_queryset(self):
        return (
            EnduranceTest.objects.filter(client=self.get_client_profile())
            .select_related('test_type')
        )


class PlanListView(ClientProfileMixin, generics.ListAPIView):
    serializer_class = PlanSerializer

    def get_queryset(self):
        return (
            Plan.objects.filter(client=self.get_client_profile(), archived=False)
            .prefetch_related('plan_products__product')
        )


class DeviceTokenRegisterView(generics.CreateAPIView):
    serializer_class = DeviceTokenSerializer


# -- Entrenador ---------------------------------------------------------------

class TrainerClientListView(generics.ListCreateAPIView):
    """Clientes del centro. POST (con permiso) da de alta uno y devuelve su invitación."""

    permission_classes = [Can('add_clients', reads=True)]
    serializer_class = ClientListItemSerializer

    def get_queryset(self):
        return (ClientProfile.objects.for_user(self.request.user)
                .select_related('user').prefetch_related('bonos__sessions'))

    def get_serializer_class(self):
        return TrainerClientCreateSerializer if self.request.method == 'POST' else ClientListItemSerializer

    def create(self, request, *args, **kwargs):
        serializer = TrainerClientCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        profile = serializer.save()
        data = ClientProfileSerializer(profile, context={'request': request}).data
        data['invite'] = None if profile.user.has_usable_password() else build_invite(request, profile.user)
        return Response(data, status=status.HTTP_201_CREATED)


class TrainerClientDetailView(TrainerClientMixin, generics.RetrieveUpdateAPIView):
    """Ficha del cliente; lo que puede cambiar cada uno, en ClientEditSerializer."""

    permission_classes = [IsTrainer]
    serializer_class = ClientProfileSerializer
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_serializer_class(self):
        return ClientEditSerializer if self.request.method == 'PATCH' else ClientProfileSerializer

    def patch(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(ClientProfileSerializer(serializer.instance, context=self.get_serializer_context()).data)

    def get_object(self):
        return self.get_client()


class TrainerBonoListView(TrainerClientMixin, generics.ListCreateAPIView):
    permission_classes = [Can('bonos', reads=True)]
    serializer_class = TrainerBonoReadSerializer

    def get_queryset(self):
        return Bono.objects.filter(client=self.get_client()).prefetch_related('sessions__trainer')

    def create(self, request, *args, **kwargs):
        client = self.get_client()
        serializer = TrainerBonoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        bono = serializer.save(client=client)
        return Response({
            'bono': TrainerBonoReadSerializer(bono, context=self.get_serializer_context()).data,
            'sessions_left': client.sessions_left,
            'queued_sessions': client.queued_sessions,
        }, status=status.HTTP_201_CREATED)


class TrainerBodyMeasurementListView(TrainerClientMixin, generics.ListCreateAPIView):
    permission_classes = [IsTrainer]
    serializer_class = BodyMeasurementSerializer

    def get_queryset(self):
        return BodyMeasurement.objects.filter(client=self.get_client())

    def perform_create(self, serializer):
        serializer.save(client=self.get_client())


class TrainerBodyReportReadView(TrainerClientMixin, APIView):
    """Lee el informe de la báscula y devuelve lo que se ha encontrado, para revisarlo."""

    permission_classes = [IsTrainer]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, client_pk):
        self.get_client()
        return _read_report(request)


class TrainerBodyReportUploadLinkView(TrainerClientMixin, APIView):
    """Enlace a la página web donde el entrenador pega o elige el informe del cliente."""

    permission_classes = [IsTrainer]

    def post(self, request, client_pk):
        return Response({'url': scale_report.upload_url(self.get_client(), request, trainer=request.user)})


class TrainerCircumferenceListCreateView(TrainerClientMixin, generics.ListCreateAPIView):
    permission_classes = [IsTrainer]
    serializer_class = CircumferenceMeasurementSerializer

    def get_queryset(self):
        return CircumferenceMeasurement.objects.filter(client=self.get_client())

    def perform_create(self, serializer):
        serializer.save(client=self.get_client())


class TrainerStrengthPRListView(TrainerClientMixin, generics.ListCreateAPIView):
    permission_classes = [IsTrainer]
    serializer_class = StrengthPRSerializer

    def get_queryset(self):
        return StrengthPR.objects.filter(client=self.get_client()).select_related('exercise')

    def create(self, request, *args, **kwargs):
        client = self.get_client()
        serializer = TrainerStrengthPRCreateSerializer(data=request.data, context={'client': client})
        serializer.is_valid(raise_exception=True)
        pr = serializer.save(client=client)
        previous = StrengthPR.objects.filter(client=client, exercise=pr.exercise).exclude(pk=pr.pk)
        best = max((one_rep_max(p.weight_kg, p.reps) for p in previous), default=None)
        data = StrengthPRSerializer(pr).data
        data['is_first'] = best is None
        data['is_record'] = best is not None and one_rep_max(pr.weight_kg, pr.reps) > best + 0.01
        return Response(data, status=status.HTTP_201_CREATED)


class TrainerEnduranceTestListView(TrainerClientMixin, generics.ListCreateAPIView):
    permission_classes = [IsTrainer]
    serializer_class = EnduranceTestSerializer

    def get_queryset(self):
        return EnduranceTest.objects.filter(client=self.get_client()).select_related('test_type')

    def create(self, request, *args, **kwargs):
        client = self.get_client()
        serializer = TrainerEnduranceTestCreateSerializer(data=request.data, context={'client': client})
        serializer.is_valid(raise_exception=True)
        test = serializer.save(client=client)
        values = list(EnduranceTest.objects.filter(client=client, test_type=test.test_type)
                      .exclude(pk=test.pk).values_list('value', flat=True))
        lower = test.test_type.lower_is_better
        best = (min(values) if lower else max(values)) if values else None
        data = EnduranceTestSerializer(test).data
        data['is_first'] = best is None
        data['is_record'] = best is not None and (test.value < best if lower else test.value > best)
        return Response(data, status=status.HTTP_201_CREATED)


class TrainerMarkSessionView(TrainerClientMixin, APIView):
    """Registra una sesión de hoy en el bono activo del cliente (2 taps desde la app)."""

    permission_classes = [IsTrainer]

    def post(self, request, client_pk):
        client = self.get_client()
        serializer = MarkSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            session, = register_sessions(request.user, [client], **serializer.validated_data)
        except NoSessionsLeft:
            raise ValidationError('No hay ningún bono activo con sesiones disponibles.') from None
        return Response({
            'session': str(session.pk),
            'sessions_left': client.sessions_left,
            'bono_status': session.bono.status,
        }, status=status.HTTP_201_CREATED)


class TrainerPlanListCreateView(TrainerClientMixin, generics.ListCreateAPIView):
    permission_classes = [IsTrainer]
    serializer_class = TrainerPlanSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_queryset(self):
        return Plan.objects.filter(client=self.get_client()).prefetch_related('plan_products__product')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['client'] = self.get_client()
        return context


class TrainerProductListCreateView(generics.ListCreateAPIView):
    """Catálogo de productos. `?all=1` incluye los archivados."""

    permission_classes = [Can('products', reads=True)]
    serializer_class = ProductSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Product.objects.for_user(self.request.user).annotate(plans_count=Count('plan_products'))
        if self.request.query_params.get('all') != '1':
            qs = qs.filter(active=True)
        return qs

    def perform_create(self, serializer):
        serializer.save(center=self.request.user.center)


class TrainerProductDetailView(generics.RetrieveUpdateDestroyAPIView):
    """
    Editar o quitar un producto. Si ya está en algún plan no se borra: se
    archiva, para que los clientes que lo tienen lo sigan viendo.
    """

    permission_classes = [Can('products', reads=True)]
    serializer_class = ProductSerializer

    def get_queryset(self):
        return Product.objects.for_user(self.request.user).annotate(plans_count=Count('plan_products'))

    def destroy(self, request, *args, **kwargs):
        if remove_product(self.get_object()):
            return Response({'archived': True}, status=status.HTTP_200_OK)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TrainerClientInviteView(TrainerClientMixin, APIView):
    """
    Enlace para que el cliente ponga su contraseña, con el mensaje listo para
    WhatsApp. Sirve para la primera vez y para quien la ha olvidado.
    """

    permission_classes = [IsTrainer]

    def post(self, request, client_pk):
        client = self.get_client()
        data = build_invite(request, client.user)
        data['first_name'] = client.user.first_name
        data['full_name'] = client.full_name
        data['access_pending'] = not client.user.is_active or not client.user.has_usable_password()
        return Response(data)


class TrainerUsernameCheckView(APIView):
    """¿Está libre este usuario? Si no, propone el siguiente libre."""

    permission_classes = [IsTrainer]

    def get(self, request):
        username = (request.query_params.get('username') or '').strip().lower()
        if not username:
            return Response({'available': False, 'suggestion': ''})
        suggestion = suggest_username(username)
        return Response({'available': suggestion == username, 'suggestion': suggestion})


class TrainerTestTypesView(APIView):
    """
    Catálogo de pruebas físicas del centro: las comunes de la plataforma más
    las que crea el centro (saltos, isométricos...). Cualquier entrenador
    puede añadirlas.
    """

    permission_classes = [IsTrainer]

    def _data(self, test):
        data = EnduranceTestTypeSerializer(test).data
        data['uses'] = test.results.count()
        return data

    def get(self, request):
        tests = EnduranceTestType.objects.for_user(request.user).annotate(uses=Count('results'))
        return Response({
            'tests': [{**EnduranceTestTypeSerializer(t).data, 'uses': t.uses} for t in tests],
            'units': [{'value': v, 'label': l, 'short': EnduranceTestType.UNIT_SHORT[v]}
                      for v, l in EnduranceTestType.UNIT_CHOICES],
        })

    def post(self, request):
        form = TestTypeForm(request.data, center=request.user.center)
        if not form.is_valid():
            raise ValidationError({k: [str(e) for e in v] for k, v in form.errors.items()})
        return Response(self._data(form.save()), status=status.HTTP_201_CREATED)


class TrainerTestTypeView(APIView):
    """Editar o borrar una prueba del propio centro (las comunes no)."""

    permission_classes = [IsTrainer]

    def _test(self, request, pk):
        test = EnduranceTestType.objects.filter(center=request.user.center, pk=pk).first()
        if test is None:
            raise NotFound('Esa prueba no es de tu centro.')
        return test

    def patch(self, request, pk):
        test = self._test(request, pk)
        data = {f: request.data.get(f, getattr(test, f)) for f in ('name', 'unit', 'lower_is_better', 'description')}
        form = TestTypeForm(data, instance=test)
        if not form.is_valid():
            raise ValidationError({k: [str(e) for e in v] for k, v in form.errors.items()})
        return Response(TrainerTestTypesView()._data(form.save()))

    def delete(self, request, pk):
        test = self._test(request, pk)
        if test.results.exists():
            raise ValidationError({'detail': 'Tiene resultados apuntados: bórralos antes desde las fichas.'})
        test.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class TrainerCalendarView(APIView):
    """Sesiones de un mes (`?month=AAAA-MM`, opcional `trainer`), agrupadas."""

    permission_classes = [IsTrainer]

    def get(self, request):
        from dashboard.views import _month_param
        year, month = _month_param(request.query_params.get('month'))
        trainer = request.query_params.get('trainer') or None
        if trainer and not request.user.center.users.filter(pk=trainer).exists():
            trainer = None
        return Response({'month': f'{year}-{month:02d}',
                         'sessions': center_calendar(request.user, year, month, trainer)})


class TrainerCatalogView(APIView):
    """Ejercicios de fuerza y tipos de test, para registrar marcas."""

    permission_classes = [IsTrainer]

    def get(self, request):
        return Response({
            'exercises': ExerciseSerializer(Exercise.objects.for_user(request.user), many=True).data,
            'test_types': EnduranceTestTypeSerializer(EnduranceTestType.objects.for_user(request.user), many=True).data,
        })


# --- Agenda (sesiones programadas) y Google Calendar ---

def _planned_form_errors(form):
    return ValidationError({k: v[0] for k, v in form.errors.items()})


class TrainerPlannedSessionsView(APIView):
    """Programar una sesión: `{clients, date, time, duration_minutes, notes, trainer?, session_type?}`."""

    permission_classes = [IsTrainer]

    def post(self, request):
        from agenda import services as agenda
        from agenda.forms import PlannedSessionForm
        form = PlannedSessionForm(_form_data(request.data), user=request.user)
        if not form.is_valid():
            raise _planned_form_errors(form)
        planned = agenda.plan_session(request.user, **form.values())
        return Response(agenda.entry(planned), status=status.HTTP_201_CREATED)


class TrainerPlannedSessionView(APIView):
    """Ver, cambiar (PATCH con el formulario completo) o cancelar (DELETE) una sesión programada."""

    permission_classes = [IsTrainer]

    def get_object(self, request, pk):
        from agenda.models import PlannedSession
        planned = PlannedSession.objects.for_user(request.user).filter(pk=pk, status='planned').first()
        if planned is None:
            raise NotFound('Esta sesión ya no está en la agenda.')
        return planned

    def get(self, request, pk):
        from agenda import services as agenda
        return Response(agenda.entry(self.get_object(request, pk)))

    def patch(self, request, pk):
        from agenda import services as agenda
        from agenda.forms import PlannedSessionForm
        planned = self.get_object(request, pk)
        form = PlannedSessionForm(_form_data(request.data), user=request.user, instance=planned)
        if not form.is_valid():
            raise _planned_form_errors(form)
        values = form.values()
        values['session_type'] = values['session_type'] or agenda.default_type(values['clients'])
        agenda.update_planned(planned, **values)
        return Response(agenda.entry(planned))

    def delete(self, request, pk):
        from agenda import services as agenda
        agenda.cancel_planned(self.get_object(request, pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


class TrainerPlannedDoneView(TrainerPlannedSessionView):
    """La persona ha venido: se marca hecha y se descuenta del bono."""

    http_method_names = ['post']

    def post(self, request, pk):
        from agenda import services as agenda
        try:
            sessions = agenda.complete_planned(self.get_object(request, pk), request.user)
        except NoSessionsLeft as exc:
            names = ', '.join(exc.names)
            verb = 'no tiene' if len(exc.names) == 1 else 'no tienen'
            raise ValidationError(f'{names} {verb} sesiones disponibles.') from None
        return Response({'sessions': [str(s.pk) for s in sessions]}, status=status.HTTP_201_CREATED)


class TrainerGoogleCalendarView(APIView):
    """Estado de la conexión con Google Calendar, enlace para conectar (GET) y desconectar (DELETE)."""

    permission_classes = [IsTrainer]

    def get(self, request):
        from agenda import services as agenda
        from agenda.views import app_connect_url
        data = agenda.connection_status(request.user)
        data['connect_url'] = app_connect_url(request, request.user) if data['enabled'] else None
        return Response(data)

    def delete(self, request):
        from agenda import services as agenda
        from agenda.models import GoogleCalendarConnection
        connection = GoogleCalendarConnection.objects.filter(user=request.user).first()
        if connection is not None:
            agenda.disconnect(connection)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _form_data(data):
    """El JSON de la app, con forma de formulario (las listas como QueryDict)."""
    from django.http import QueryDict
    qd = QueryDict(mutable=True)
    for key, value in data.items():
        if isinstance(value, list):
            qd.setlist(key, [str(v) for v in value])
        elif value is not None:
            qd[key] = str(value)
    return qd
