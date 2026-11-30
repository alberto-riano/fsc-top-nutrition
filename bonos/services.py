"""Utilidades compartidas para las vistas de bonos/sesiones."""
from django.utils import timezone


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
