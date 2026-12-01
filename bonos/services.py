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
