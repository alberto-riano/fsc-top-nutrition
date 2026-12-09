"""
La agenda: programar sesiones, marcarlas como hechas y reflejarlas en el Google
Calendar de cada entrenador.

Lo que va a Google pasa por una cola (`CalendarSyncJob`): si Google falla o va
lento, la sesión se guarda igual y el envío se reintenta solo.
"""
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

from bonos.services import register_sessions

from . import google
from .models import CalendarSyncJob, GoogleCalendarConnection, PlannedSession

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 6
STALE_PROCESSING_AFTER = timedelta(minutes=3)


# --- Programar ---------------------------------------------------------------

def default_type(clients):
    if len(clients) > 1:
        return 'grupo'
    bono = clients[0].active_bono if clients else None
    return bono.bono_type if bono else 'individual'


@transaction.atomic
def plan_session(user, clients, *, starts_at, duration_minutes=60, notes='', trainer=None, session_type=''):
    planned = PlannedSession.objects.create(
        center=user.center, trainer=trainer or user, starts_at=starts_at, duration_minutes=duration_minutes,
        notes=notes, session_type=session_type or default_type(clients), created_by=user)
    planned.clients.set(clients)
    enqueue_sync(planned)
    return planned


@transaction.atomic
def update_planned(planned, *, clients=None, **fields):
    for name, value in fields.items():
        setattr(planned, name, value)
    # Solo lo que cambia: el vínculo con Google lo escribe la cola, y esta copia
    # de la sesión puede no tenerlo al día.
    planned.save(update_fields=[*fields, 'updated_at'])
    if clients is not None:
        planned.clients.set(clients)
    enqueue_sync(planned)
    return planned


@transaction.atomic
def cancel_planned(planned):
    planned.status = 'cancelled'
    planned.save(update_fields=['status', 'updated_at'])
    enqueue_sync(planned)


@transaction.atomic
def complete_planned(planned, user):
    """
    La persona ha venido: se registra la sesión de siempre (descuenta del bono)
    con la hora a la que estaba programada, o ahora si aún no ha llegado esa hora.
    """
    clients = list(planned.clients.filter(active=True))
    sessions = register_sessions(planned.trainer or user, clients, notes=planned.notes,
                                 date=min(planned.starts_at, timezone.now()))
    planned.status = 'done'
    planned.done_at = timezone.now()
    planned.save(update_fields=['status', 'done_at', 'updated_at'])
    enqueue_sync(planned)
    return sessions


def planned_entries(user, start, end, trainer_id=None):
    """Sesiones programadas (aún sin hacer) entre dos instantes, listas para JSON."""
    qs = (PlannedSession.objects.for_user(user)
          .filter(status='planned', starts_at__gte=start, starts_at__lt=end)
          .select_related('trainer').prefetch_related('clients__user').order_by('starts_at'))
    if trainer_id:
        qs = qs.filter(trainer_id=trainer_id)
    return [entry(p) for p in qs]


def entry(p):
    local = timezone.localtime(p.starts_at)
    return {
        'id': str(p.pk),
        'planned': True,
        'date': local.date().isoformat(),
        'time': local.strftime('%H:%M'),
        'starts_at': local.isoformat(),
        'duration_minutes': p.duration_minutes,
        'type': p.session_type,
        'type_label': p.get_session_type_display(),
        'trainer': (p.trainer.first_name or p.trainer.get_full_name()) if p.trainer else '',
        'trainer_id': str(p.trainer_id) if p.trainer_id else None,
        'notes': p.notes,
        'in_google': bool(p.google_event_id),
        'clients': sorted(({'id': str(c.pk), 'name': c.full_name} for c in p.clients.all()),
                          key=lambda c: c['name']),
    }


# --- Google Calendar ---------------------------------------------------------

def event_body(planned, *, reminders=True):
    """
    Lo justo para reconocer la sesión desde el móvil: quién viene y de qué tipo.
    Las notas se quedan fuera: pueden hablar de lesiones y no tienen por qué salir
    de TraCoach.
    """
    names = sorted(c.full_name for c in planned.clients.all())
    who = names[0] if len(names) == 1 else f'Grupo ({len(names)})'
    title = f'{who} · {planned.get_session_type_display()}'
    if planned.status == 'done':
        title = f'✓ {title}'
    lines = names + ['', f'Sesión gestionada desde {settings.SITE_NAME}']
    body = {
        'summary': title,
        'description': '\n'.join(lines),
        'start': {'dateTime': timezone.localtime(planned.starts_at).isoformat(), 'timeZone': settings.TIME_ZONE},
        'end': {'dateTime': timezone.localtime(planned.ends_at).isoformat(), 'timeZone': settings.TIME_ZONE},
    }
    if reminders:
        body['reminders'] = {'useDefault': False, 'overrides': [{'method': 'popup', 'minutes': 30}]}
    return body


def active_connection(user):
    if user is None:
        return None
    return GoogleCalendarConnection.objects.filter(user=user, is_connected=True).first()


def enqueue_sync(planned):
    """Apunta que hay que reflejar esta sesión en Google y lo intenta en cuanto se guarde."""
    if not google.enabled():
        return
    connected = (GoogleCalendarConnection.objects.filter(user_id=planned.trainer_id, is_connected=True).exists()
                 or PlannedSession.objects.filter(pk=planned.pk).exclude(google_event_id='').exists())
    if not connected:
        return
    now = timezone.now()
    job, _ = CalendarSyncJob.objects.update_or_create(
        planned_session_id=planned.pk,
        defaults={'status': 'pending', 'available_at': now, 'attempts': 0, 'last_error': '',
                  'started_at': None, 'completed_at': None})
    transaction.on_commit(lambda: _kick(job.pk))


def _kick(job_id):
    if not getattr(settings, 'GOOGLE_SYNC_ASYNC', True):
        run_job(job_id)
        return

    def work():
        try:
            run_job(job_id)
        finally:
            close_old_connections()

    threading.Thread(target=work, daemon=True).start()


def run_job(job_id):
    with transaction.atomic():
        job = CalendarSyncJob.objects.select_for_update().filter(pk=job_id).first()
        if job is None or job.status in ('processing', 'blocked', 'completed'):
            return False
        job.status = 'processing'
        job.attempts += 1
        job.started_at = timezone.now()
        job.save(update_fields=['status', 'attempts', 'started_at', 'updated_at'])
    try:
        sync_planned(job.planned_session_id)
    except Exception as exc:
        reconnect = isinstance(exc, google.ReconnectRequired)
        CalendarSyncJob.objects.filter(pk=job.pk).update(
            status='blocked' if reconnect else ('failed' if job.attempts >= MAX_ATTEMPTS else 'pending'),
            available_at=timezone.now() + timedelta(minutes=min(15, 2 ** max(0, job.attempts - 1))),
            last_error='reconnect_required' if reconnect else type(exc).__name__[:100])
        logger.warning('event=google_calendar_sync_failed planned=%s error=%s',
                       job.planned_session_id, type(exc).__name__)
        return False
    CalendarSyncJob.objects.filter(pk=job.pk).update(status='completed', completed_at=timezone.now(), last_error='')
    return True


def sync_planned(planned_id):
    """Deja el Google del entrenador como está la sesión ahora mismo."""
    planned = PlannedSession.objects.filter(pk=planned_id).select_related('trainer').first()
    if planned is None:
        return
    target = active_connection(planned.trainer) if planned.status != 'cancelled' else None

    # El evento que había se borra si ya no toca tenerlo o si es de otra conexión
    # (otra cuenta, u otro entrenador): no se toca un calendario que ya no es el suyo.
    if planned.google_event_id and (target is None or planned.google_connection_id != target.connection_id):
        old = GoogleCalendarConnection.objects.filter(connection_id=planned.google_connection_id,
                                                      is_connected=True).first()
        if old is not None:
            google.delete_event(old, planned.google_event_id)
        _link(planned, '', None)

    if target is None:
        return
    if planned.google_event_id and google.update_event(target, planned.google_event_id,
                                                       event_body(planned, reminders=False)):
        return
    event_id = google.insert_event(target, event_body(planned))
    _link(planned, event_id, target.connection_id)


def _link(planned, event_id, connection_id):
    PlannedSession.objects.filter(pk=planned.pk).update(google_event_id=event_id, google_connection_id=connection_id)
    planned.google_event_id = event_id
    planned.google_connection_id = connection_id


def process_pending(limit=50):
    now = timezone.now()
    CalendarSyncJob.objects.filter(status='processing', started_at__lt=now - STALE_PROCESSING_AFTER) \
        .update(status='pending', available_at=now, last_error='worker_interrupted')
    ids = list(CalendarSyncJob.objects.filter(status='pending', available_at__lte=now)
               .order_by('available_at').values_list('pk', flat=True)[:limit])
    for job_id in ids:
        run_job(job_id)
    return len(ids)


def after_connect(connection):
    """Al conectar, se mandan sus sesiones programadas de hoy en adelante."""
    CalendarSyncJob.objects.filter(status='blocked').filter(
        planned_session_id__in=PlannedSession.objects.filter(trainer=connection.user).values('pk')
    ).update(status='pending', available_at=timezone.now(), attempts=0, last_error='')
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    for planned in PlannedSession.objects.filter(trainer=connection.user, status='planned', starts_at__gte=start):
        enqueue_sync(planned)


def disconnect(connection):
    """
    Retira el permiso en Google y olvida los tokens. Los eventos ya creados se
    quedan en su calendario (son suyos); las sesiones sueltan el vínculo.
    """
    revoked = google.revoke(connection)
    PlannedSession.objects.filter(google_connection_id=connection.connection_id) \
        .update(google_event_id='', google_connection_id=None)
    connection.is_connected = False
    connection.access_token = ''
    connection.refresh_token = ''
    connection.token_expiry = None
    connection.account_email = ''
    connection.authorization_error = ''
    connection.last_verified_at = None
    connection.save()
    return revoked


def connection_status(user):
    conn = GoogleCalendarConnection.objects.filter(user=user).first()
    pending = CalendarSyncJob.objects.filter(
        status__in=['pending', 'failed', 'blocked'],
        available_at__lte=timezone.now() - timedelta(minutes=15),
        planned_session_id__in=PlannedSession.objects.filter(trainer=user).values('pk'),
    ).count() if conn else 0
    return {
        'enabled': google.enabled(),
        'connected': bool(conn and conn.is_connected),
        'email': conn.account_email if conn and conn.is_connected else '',
        'needs_reconnect': bool(conn and conn.authorization_error == 'reconnect_required'),
        'stuck': pending,
    }
