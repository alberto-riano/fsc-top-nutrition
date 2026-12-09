from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from accounts import consent
from accounts.deletion import delete_account, is_last_manager
from bonos.models import Bono
from bonos.services import NoSessionsLeft, register_sessions
from clients.models import ClientProfile
from clients.services import build_invite, suggest_username
from metrics.models import (
    BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, Exercise, StrengthPR,
)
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


class BodyMeasurementListView(ClientProfileMixin, generics.ListAPIView):
    serializer_class = BodyMeasurementSerializer

    def get_queryset(self):
        return BodyMeasurement.objects.filter(client=self.get_client_profile())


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


class TrainerCatalogView(APIView):
    """Ejercicios de fuerza y tipos de test, para registrar marcas."""

    permission_classes = [IsTrainer]

    def get(self, request):
        return Response({
            'exercises': ExerciseSerializer(Exercise.objects.for_user(request.user), many=True).data,
            'test_types': EnduranceTestTypeSerializer(EnduranceTestType.objects.for_user(request.user), many=True).data,
        })
