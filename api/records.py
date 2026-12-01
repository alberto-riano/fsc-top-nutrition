"""Corregir lo ya apuntado: sesiones, medidas, marcas, bonos y planes."""
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from bonos.models import Bono, Session
from bonos.services import NoSessionsLeft, register_sessions
from metrics.models import BodyMeasurement, CircumferenceMeasurement, EnduranceTest, StrengthPR
from plans.models import Plan

from .permissions import IsManager, IsTrainer
from .serializers import (
    BodyMeasurementSerializer,
    CircumferenceMeasurementSerializer,
    EnduranceTestEditSerializer,
    GroupSessionSerializer,
    PlanEditSerializer,
    SessionSerializer,
    StrengthPREditSerializer,
    TrainerBonoReadSerializer,
    TrainerBonoSerializer,
)


class RecordView(generics.GenericAPIView):
    """PATCH corrige y DELETE borra un registro de un cliente del centro."""

    permission_classes = [IsTrainer]
    model = None
    http_method_names = ['patch', 'delete', 'options']

    def get_queryset(self):
        return self.model.objects.for_user(self.request.user)

    def patch(self, request, pk):
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(self.represent(serializer))

    def represent(self, serializer):
        return serializer.data

    def delete(self, request, pk):
        self.perform_destroy(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_destroy(self, instance):
        instance.delete()


class SessionView(RecordView):
    """Borrar una sesión la devuelve al bono del que salió."""

    model = Session
    serializer_class = SessionSerializer


class BodyView(RecordView):
    model = BodyMeasurement
    serializer_class = BodyMeasurementSerializer


class CircumferenceView(RecordView):
    model = CircumferenceMeasurement
    serializer_class = CircumferenceMeasurementSerializer


class StrengthView(RecordView):
    model = StrengthPR
    serializer_class = StrengthPREditSerializer


class EnduranceView(RecordView):
    model = EnduranceTest
    serializer_class = EnduranceTestEditSerializer


class BonoView(RecordView):
    """Con sesiones gastadas no se borra: se perderían. Se archiva."""

    model = Bono
    serializer_class = TrainerBonoSerializer
    permission_classes = [IsManager]

    def represent(self, serializer):
        return TrainerBonoReadSerializer(serializer.instance, context=self.get_serializer_context()).data

    def perform_destroy(self, instance):
        if instance.sessions.exists():
            raise ValidationError('Este bono ya tiene sesiones. Archívalo para no perder el historial.')
        instance.delete()


class PlanView(RecordView):
    model = Plan
    serializer_class = PlanEditSerializer

    def perform_destroy(self, instance):
        pdf = instance.pdf
        storage, name = (pdf.storage, pdf.name) if pdf else (None, '')
        instance.delete()
        if name:
            storage.delete(name)


class GroupSessionView(APIView):
    """Marca la sesión de varios clientes a la vez: o todos, o ninguno."""

    permission_classes = [IsTrainer]

    def post(self, request):
        serializer = GroupSessionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        clients = serializer.validated_data['clients']
        try:
            sessions = register_sessions(request.user, clients, notes=serializer.validated_data['notes'])
        except NoSessionsLeft as exc:
            names = ', '.join(exc.names)
            verb = 'no tiene' if len(exc.names) == 1 else 'no tienen'
            raise ValidationError(f'{names} {verb} sesiones disponibles.') from None
        return Response({'sessions': [str(s.pk) for s in sessions]}, status=status.HTTP_201_CREATED)


class UndoSessionsView(APIView):
    """Deshace de una vez las sesiones de un grupo recién marcado."""

    permission_classes = [IsTrainer]

    def post(self, request):
        ids = request.data.get('sessions')
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ValidationError('Indica las sesiones.')
        try:
            found = Session.objects.for_user(request.user).filter(pk__in=ids)
            found.delete()
        except (ValueError, TypeError, DjangoValidationError):
            raise ValidationError('Indica las sesiones.') from None
        return Response(status=status.HTTP_204_NO_CONTENT)
