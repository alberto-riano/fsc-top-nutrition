import logging
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.decorators import trainer_required
from bonos.services import NoSessionsLeft

from . import google, services
from .forms import PlannedSessionForm
from .models import GoogleCalendarConnection, PlannedSession

logger = logging.getLogger(__name__)

# El `state` de OAuth va a Google y vuelve firmado: lleva quién conecta y el
# code_verifier (PKCE) sin depender de la cookie de sesión, que la app no tiene.
OAUTH_SALT = 'agenda-google-oauth'
OAUTH_MAX_AGE = 900
APP_LINK_SALT = 'agenda-google-app-link'
APP_LINK_MAX_AGE = 600


def _calendar_url(planned=None, back=''):
    if back and url_has_allowed_host_and_scheme(back, allowed_hosts=None):
        return back
    url = reverse('dashboard:calendar')
    if planned is not None:
        url += f'?mes={timezone.localtime(planned.starts_at):%Y-%m}'
    return url


# --- Agenda ------------------------------------------------------------------

@trainer_required
def planned_create(request):
    initial = {'duration_minutes': 60}
    if request.GET.get('dia'):
        initial['date'] = request.GET['dia']
    if request.GET.get('cliente'):
        initial['clients'] = [request.GET['cliente']]
    form = PlannedSessionForm(request.POST or None, user=request.user, initial=initial)
    if request.method == 'POST' and form.is_valid():
        planned = services.plan_session(request.user, **form.values())
        messages.success(request, 'Sesión programada.')
        return redirect(_calendar_url(planned, request.POST.get('volver', '')))
    return _render_form(request, form)


@trainer_required
def planned_edit(request, pk):
    planned = get_object_or_404(PlannedSession.objects.for_user(request.user), pk=pk, status='planned')
    form = PlannedSessionForm(request.POST or None, user=request.user, instance=planned)
    if request.method == 'POST' and form.is_valid():
        values = form.values()
        values['session_type'] = values['session_type'] or services.default_type(values['clients'])
        services.update_planned(planned, **values)
        messages.success(request, 'Sesión actualizada.')
        return redirect(_calendar_url(planned, request.POST.get('volver', '')))
    return _render_form(request, form, planned)


def _render_form(request, form, planned=None):
    chosen = form['clients'].value() or []
    return render(request, 'agenda/planned_form.html', {
        'form': form, 'planned': planned,
        'selected_ids': {str(getattr(c, 'pk', c)) for c in chosen},
        'back': request.POST.get('volver') or request.GET.get('volver', ''),
        'cancel_url': _calendar_url(planned, request.GET.get('volver', '')),
        'google': services.connection_status(request.user),
    })


@trainer_required
@require_POST
def planned_cancel(request, pk):
    planned = get_object_or_404(PlannedSession.objects.for_user(request.user), pk=pk, status='planned')
    services.cancel_planned(planned)
    messages.success(request, 'Sesión cancelada.')
    return redirect(_calendar_url(planned, request.POST.get('volver', '')))


@trainer_required
@require_POST
def planned_done(request, pk):
    planned = get_object_or_404(PlannedSession.objects.for_user(request.user), pk=pk, status='planned')
    try:
        services.complete_planned(planned, request.user)
    except NoSessionsLeft as exc:
        names = ', '.join(exc.names)
        verb = 'no tiene' if len(exc.names) == 1 else 'no tienen'
        messages.error(request, f'{names} {verb} sesiones disponibles. Añade un bono antes de marcarla.')
    else:
        messages.success(request, 'Sesión marcada como hecha y descontada del bono.')
    return redirect(_calendar_url(planned, request.POST.get('volver', '')))


# --- Google Calendar ---------------------------------------------------------

def app_connect_url(request, user):
    """Enlace para conectar Google desde la app (que no tiene sesión en la web)."""
    token = signing.dumps({'u': str(user.pk)}, salt=APP_LINK_SALT)
    return request.build_absolute_uri(reverse('agenda:google_connect') + f'?t={token}')


def _redirect_uri(request):
    return settings.GOOGLE_REDIRECT_URI or request.build_absolute_uri(reverse('agenda:google_callback'))


def google_connect(request):
    """Manda al entrenador a Google a dar permiso. Desde la web o con el enlace de la app."""
    from_app = False
    if request.GET.get('t'):
        try:
            data = signing.loads(request.GET['t'], salt=APP_LINK_SALT, max_age=APP_LINK_MAX_AGE)
        except signing.BadSignature:
            return render(request, 'agenda/google_result.html', {'ok': False, 'from_app': True,
                                                                 'reason': 'El enlace ha caducado. Vuelve a pulsar «Conectar» en la app.'})
        user = get_user_model().objects.filter(pk=data.get('u'), is_active=True).first()
        from_app = True
    else:
        user = request.user if request.user.is_authenticated else None
    if user is None or not user.is_trainer:
        raise PermissionDenied
    if not google.enabled():
        messages.error(request, 'La conexión con Google Calendar aún no está disponible.')
        return redirect('dashboard:calendar')

    verifier = secrets.token_urlsafe(64)
    state = signing.dumps({'u': str(user.pk), 'cv': verifier, 'app': from_app}, salt=OAUTH_SALT)
    return redirect(google.authorization_url(_redirect_uri(request), state, verifier))


def google_callback(request):
    """Vuelta desde Google. El `state` firmado dice quién era; no hace falta sesión."""
    try:
        data = signing.loads(request.GET.get('state', ''), salt=OAUTH_SALT, max_age=OAUTH_MAX_AGE)
    except signing.BadSignature:
        return _result(request, False, False, 'La conexión ha caducado. Vuelve a intentarlo.')
    from_app = bool(data.get('app'))
    user = get_user_model().objects.filter(pk=data.get('u'), is_active=True).first()
    if user is None or not user.is_trainer:
        return _result(request, False, from_app, 'No se ha podido conectar Google Calendar.')
    if request.GET.get('error') or not request.GET.get('code'):
        logger.warning('event=google_calendar_authorization_denied reason=%s', str(request.GET.get('error'))[:60])
        return _result(request, False, from_app, 'No se dio permiso en Google. Puedes volver a intentarlo cuando quieras.')
    try:
        tokens = google.exchange_code(request.GET['code'], _redirect_uri(request), data['cv'])
    except google.AuthorizationIncomplete as exc:
        logger.warning('event=google_calendar_connect_failed reason=%s', exc)
        return _result(request, False, from_app,
                       'Hace falta marcar el permiso de «ver y editar eventos» al conectar. Vuelve a intentarlo.')
    except Exception as exc:  # red caída, Google lento…
        logger.warning('event=google_calendar_connect_failed reason=%s', type(exc).__name__)
        return _result(request, False, from_app, 'No se ha podido conectar Google Calendar. Inténtalo de nuevo.')

    import uuid
    connection, _ = GoogleCalendarConnection.objects.get_or_create(user=user)
    connection.is_connected = True
    connection.connection_id = uuid.uuid4()
    connection.access_token = tokens['access_token']
    connection.refresh_token = tokens['refresh_token']
    connection.token_expiry = tokens['token_expiry']
    connection.account_email = tokens['account_email']
    connection.authorization_error = ''
    connection.last_verified_at = timezone.now()
    connection.save()
    services.after_connect(connection)
    return _result(request, True, from_app, '')


def _result(request, ok, from_app, reason):
    if from_app:
        return render(request, 'agenda/google_result.html', {'ok': ok, 'from_app': True, 'reason': reason})
    if ok:
        messages.success(request, 'Google Calendar conectado. Tus sesiones programadas aparecerán allí.')
    else:
        messages.error(request, reason)
    return redirect('dashboard:calendar')


@trainer_required
@require_POST
def google_disconnect(request):
    connection = GoogleCalendarConnection.objects.filter(user=request.user).first()
    if connection is not None:
        services.disconnect(connection)
        messages.success(request, 'Google Calendar desconectado. Los eventos que ya estaban se quedan en tu calendario.')
    return redirect('dashboard:calendar')
