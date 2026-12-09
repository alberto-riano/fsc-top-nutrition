"""El centro: el día de hoy, el equipo y sus números."""
from datetime import timedelta

from django.db.models import Count, Max, Sum
from django.http import Http404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from agenda.services import planned_entries
from bonos.models import Bono, Session
from centers.services import create_trainer, members, revoke_access, trainer_invite
from clients.models import ClientProfile

from .permissions import IsManager, IsTrainer, ManagerWrites
from .serializers import PermissionsField, TeamMemberCreateSerializer, TeamMemberSerializer

# Días sin entrenar a partir de los que un cliente activo se da por parado.
IDLE_DAYS = 21
EXPIRY_DAYS = 14


def month_start():
    return timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class TodayView(APIView):
    """A quién se ha entrenado hoy y a quién conviene atender."""

    permission_classes = [IsTrainer]

    def get(self, request):
        start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        sessions = (Session.objects.for_user(request.user)
                    .filter(date__gte=start, date__lt=start + timedelta(days=1))
                    .select_related('trainer', 'bono__client__user').order_by('-date'))
        clients = list(ClientProfile.objects.for_user(request.user).filter(active=True).select_related('user')
                       .annotate(last_session=Max('bonos__sessions__date')))
        now, today = timezone.now(), timezone.localdate()
        renew, expiring, idle = [], [], []
        for client in clients:
            bono = client.active_bono
            row = {'id': str(client.pk), 'full_name': client.full_name, 'trainer': client.trainer_id and str(client.trainer_id)}
            if bono and client.low_sessions_alert:
                renew.append({**row, 'sessions_left': client.sessions_left})
            elif bono and bono.expiry_date and bono.expiry_date <= today + timedelta(days=EXPIRY_DAYS):
                expiring.append({**row, 'expiry_date': bono.expiry_date, 'sessions_left': client.sessions_left})
            elif bono is None and client.last_session and now - client.last_session < timedelta(days=IDLE_DAYS):
                renew.append({**row, 'sessions_left': 0})
            if client.last_session and now - client.last_session >= timedelta(days=IDLE_DAYS):
                idle.append({**row, 'days': (today - timezone.localtime(client.last_session).date()).days})
        renew.sort(key=lambda r: r['sessions_left'])
        expiring.sort(key=lambda r: r['expiry_date'])
        idle.sort(key=lambda r: r['days'])
        return Response({
            'sessions': [{
                'id': str(s.pk), 'date': s.date, 'notes': s.notes, 'group': s.group and str(s.group),
                'client': str(s.bono.client_id), 'client_name': s.bono.client.full_name,
                'trainer': s.trainer_id and str(s.trainer_id),
                'trainer_name': s.trainer.display_name if s.trainer else None,
            } for s in sessions],
            'renew': renew, 'expiring': expiring, 'idle': idle,
            # Lo que queda en la agenda para hoy, por marcar.
            'planned': planned_entries(request.user, start, start + timedelta(days=1)),
        })


class CenterSummaryView(APIView):
    """Los números del mes, para quien administra."""

    permission_classes = [IsManager]

    def get(self, request):
        start = month_start()
        clients = ClientProfile.objects.for_user(request.user)
        bonos = Bono.objects.for_user(request.user).filter(purchase_date__gte=start.date())
        sold = bonos.aggregate(n=Count('pk'), total=Sum('price'))
        return Response({
            'active_clients': clients.filter(active=True).count(),
            'pending_access': clients.filter(active=True, user__is_active=False).count(),
            'unassigned': clients.filter(active=True, trainer__isnull=True).count(),
            'sessions_month': Session.objects.for_user(request.user).filter(
                date__gte=start, date__lte=timezone.now()).count(),
            'bonos_month': sold['n'],
            'income_month': sold['total'] or 0,
        })


def get_member(request, pk):
    """Alguien del equipo a quien se puede gestionar: ni uno mismo ni Trackaria."""
    member = members(request.user.center_id).filter(pk=pk).first()
    if member is None:
        raise Http404
    if member.is_superuser or member.pk == request.user.pk:
        raise ValidationError('Esta cuenta no se puede cambiar desde aquí.')
    return member


class TeamView(APIView):
    """El equipo. Verlo, cualquiera (para asignar clientes); añadir, quien administra."""

    permission_classes = [ManagerWrites]

    def get(self, request):
        return Response(TeamMemberSerializer(members(request.user.center_id), many=True, context={'request': request}).data)

    def post(self, request):
        serializer = TeamMemberCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        member = create_trainer(request.user.center, **serializer.validated_data)
        return Response({
            'member': TeamMemberSerializer(member, context={'request': request}).data,
            # Con contraseña ya puede entrar: no hace falta invitación.
            'invite': None if member.has_usable_password() else trainer_invite(request, member),
        }, status=status.HTTP_201_CREATED)


class TeamMemberView(APIView):
    permission_classes = [IsManager]

    def patch(self, request, pk):
        """Si administra (is_center_admin) y lo que puede hacer como entrenador (permissions)."""
        member = get_member(request, pk)
        fields = []
        if 'is_center_admin' in request.data:
            value = request.data['is_center_admin']
            if not isinstance(value, bool):
                raise ValidationError({'is_center_admin': 'Indica si administra el centro.'})
            member.is_center_admin = value
            fields.append('is_center_admin')
        if 'permissions' in request.data:
            field = PermissionsField()
            try:
                fields += member.set_permissions(field.run_validation(request.data['permissions']))
            except ValidationError as exc:
                raise ValidationError({'permissions': exc.detail})
        if not fields:
            raise ValidationError({'detail': 'No hay nada que cambiar.'})
        member.save(update_fields=fields)
        return Response(TeamMemberSerializer(member, context={'request': request}).data)

    def delete(self, request, pk):
        """Le quita el acceso. Lo que ha apuntado se conserva con su nombre."""
        revoke_access(get_member(request, pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


class TeamInviteView(APIView):
    permission_classes = [IsManager]

    def post(self, request, pk):
        return Response(trainer_invite(request, get_member(request, pk)))
