"""Utilidades compartidas para las vistas de bonos/sesiones."""
import uuid

from django.db import transaction
from django.utils import timezone

from .models import Bono, Session


def sessions_calendar_data(sessions):
    """
    Serializa una lista de `Session` a dicts JSON-serializables para pintar el
    calendario de asistencia (ver components/session_calendar.html).
    """
    rows = []
    for s in sessions:
        local = timezone.localtime(s.date)
        rows.append({
            'date': local.date().isoformat(),
            'time': local.strftime('%H:%M'),
            'type': s.get_session_type_display(),
            'notes': s.notes,
        })
    return rows


class NoSessionsLeft(Exception):
    """Alguno de los clientes no tiene bono del que descontar."""

    def __init__(self, names):
        self.names = names
        super().__init__(', '.join(names))


@transaction.atomic
def register_sessions(trainer, clients, *, notes='', date=None):
    """
    Una sesión dada por `trainer` a uno o varios clientes a la vez: descuenta
    una del bono activo de cada uno. O se apunta a todos o a ninguno.
    """
    clients = list(clients)
    # Bloquea los bonos para que dos entrenadores no gasten a la vez la última.
    list(Bono.objects.select_for_update().filter(client__in=clients).order_by('pk').values_list('pk', flat=True))
    bonos = [(client, client.active_bono) for client in clients]
    missing = [client.full_name for client, bono in bonos if bono is None]
    if missing:
        raise NoSessionsLeft(missing)
    group = uuid.uuid4() if len(clients) > 1 else None
    date = date or timezone.now()
    return [
        Session.objects.create(
            bono=bono, date=date, session_type=bono.bono_type, notes=notes, trainer=trainer, group=group)
        for _, bono in bonos
    ]


def month_bounds(year, month):
    """Primer instante del mes y del siguiente, en la zona horaria local."""
    from datetime import datetime
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime(year, month, 1), tz)
    end = timezone.make_aware(datetime(year + (month == 12), month % 12 + 1, 1), tz)
    return start, end


def center_calendar(user, year, month, trainer_id=None):
    """
    Sesiones del mes (hechas y programadas) que `user` puede ver (todas las del centro, o solo las de
    sus clientes si no tiene ese permiso). Las de un mismo grupo salen juntas.
    Devuelve una lista ordenada de dicts listos para JSON.
    """
    start, end = month_bounds(year, month)
    sessions = (Session.objects.for_user(user).filter(date__gte=start, date__lt=end)
                .select_related('bono__client__user', 'trainer').order_by('date'))
    if trainer_id:
        sessions = sessions.filter(trainer_id=trainer_id)
    entries = {}
    for s in sessions:
        key = s.group or s.pk
        local = timezone.localtime(s.date)
        client = s.bono.client
        entry = entries.get(key)
        if entry is None:
            entry = entries[key] = {
                'id': str(s.pk),
                'planned': False,
                'date': local.date().isoformat(),
                'time': local.strftime('%H:%M'),
                'type': s.session_type,
                'type_label': s.get_session_type_display(),
                'trainer': (s.trainer.first_name or s.trainer.get_full_name()) if s.trainer else '',
                'trainer_id': str(s.trainer_id) if s.trainer_id else None,
                'notes': s.notes,
                'clients': [],
            }
        entry['clients'].append({'id': str(client.pk), 'name': client.full_name})
    # Y las que están en la agenda para más adelante (o de hoy, aún sin marcar).
    from agenda.services import planned_entries
    result = list(entries.values()) + planned_entries(user, start, end, trainer_id)
    result.sort(key=lambda e: (e['date'], e['time']))
    return result
