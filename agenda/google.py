"""
Cliente mínimo de Google Calendar (OAuth con PKCE + API de eventos).

Es la misma integración que en Trackaria, pero hablando con Google por HTTP con
`requests` en vez de con las librerías de Google: aquí solo se crean, cambian y
borran eventos del calendario principal, y para eso sobran.
"""
import base64
import hashlib
import logging
from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

# Solo eventos del calendario que autoriza el entrenador; `openid` y `email` son
# para enseñarle qué cuenta conectó. Ninguno da acceso a crear o borrar calendarios.
CALENDAR_EVENTS_SCOPE = 'https://www.googleapis.com/auth/calendar.events'
SCOPES = [CALENDAR_EVENTS_SCOPE, 'openid', 'email']

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
USERINFO_URL = 'https://openidconnect.googleapis.com/v1/userinfo'
EVENTS_URL = 'https://www.googleapis.com/calendar/v3/calendars/primary/events'
TIMEOUT = 10


class ReconnectRequired(Exception):
    """Google ya no acepta las credenciales: el entrenador tiene que volver a conectar."""


class GoogleError(Exception):
    """Google respondió con un error que no es de permisos (se reintenta más tarde)."""

    def __init__(self, status):
        self.status = status
        super().__init__(f'google_http_{status}')


class AuthorizationIncomplete(Exception):
    """El entrenador no concedió el permiso de eventos al conectar."""


def enabled():
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _challenge(verifier):
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b'=').decode()


def authorization_url(redirect_uri, state, code_verifier):
    params = {
        'client_id': settings.GOOGLE_CLIENT_ID,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': ' '.join(SCOPES),
        'access_type': 'offline',
        # `consent` para que Google devuelva siempre un refresh token nuevo.
        'prompt': 'select_account consent',
        'state': state,
        'code_challenge': _challenge(code_verifier),
        'code_challenge_method': 'S256',
    }
    return f'{AUTH_URL}?{urlencode(params)}'


def exchange_code(code, redirect_uri, code_verifier):
    """Canjea el código por tokens y comprueba que se concedió el permiso de eventos."""
    response = requests.post(TOKEN_URL, data={
        'code': code,
        'client_id': settings.GOOGLE_CLIENT_ID,
        'client_secret': settings.GOOGLE_CLIENT_SECRET,
        'redirect_uri': redirect_uri,
        'grant_type': 'authorization_code',
        'code_verifier': code_verifier,
    }, timeout=TIMEOUT)
    if response.status_code != 200:
        raise AuthorizationIncomplete(f'token_exchange_{response.status_code}')
    data = response.json()
    if CALENDAR_EVENTS_SCOPE not in data.get('scope', '').split():
        raise AuthorizationIncomplete('calendar_scope_missing')
    email = ''
    try:
        info = requests.get(USERINFO_URL, headers={'Authorization': f"Bearer {data['access_token']}"},
                            timeout=TIMEOUT)
        if info.status_code == 200 and info.json().get('email_verified'):
            email = info.json().get('email', '')
    except requests.RequestException:
        pass  # El correo es una comodidad para la pantalla; no impide conectar.
    return {
        'access_token': data['access_token'],
        'refresh_token': data.get('refresh_token', ''),
        'token_expiry': timezone.now() + timedelta(seconds=int(data.get('expires_in', 3600))),
        'account_email': email,
    }


def mark_needs_reconnect(connection):
    connection.is_connected = False
    connection.access_token = ''
    connection.refresh_token = ''
    connection.token_expiry = None
    connection.authorization_error = 'reconnect_required'
    connection.save(update_fields=['is_connected', 'access_token', 'refresh_token', 'token_expiry',
                                   'authorization_error', 'updated_at'])


def _refresh(connection):
    if not connection.refresh_token:
        mark_needs_reconnect(connection)
        raise ReconnectRequired()
    response = requests.post(TOKEN_URL, data={
        'client_id': settings.GOOGLE_CLIENT_ID,
        'client_secret': settings.GOOGLE_CLIENT_SECRET,
        'refresh_token': connection.refresh_token,
        'grant_type': 'refresh_token',
    }, timeout=TIMEOUT)
    if response.status_code in (400, 401):
        # invalid_grant: el permiso se retiró desde la cuenta de Google o caducó.
        mark_needs_reconnect(connection)
        logger.warning('event=google_calendar_reconnect_required user_id=%s', connection.user_id)
        raise ReconnectRequired()
    if response.status_code != 200:
        raise GoogleError(response.status_code)
    data = response.json()
    connection.access_token = data['access_token']
    if data.get('refresh_token'):
        connection.refresh_token = data['refresh_token']
    connection.token_expiry = timezone.now() + timedelta(seconds=int(data.get('expires_in', 3600)))
    connection.save(update_fields=['access_token', 'refresh_token', 'token_expiry', 'updated_at'])


def _call(connection, method, url, **kwargs):
    """Una llamada a la API con el token del entrenador, renovándolo si hace falta."""
    if not connection.is_connected:
        raise ReconnectRequired()
    soon = timezone.now() + timedelta(seconds=60)
    if not connection.access_token or not connection.token_expiry or connection.token_expiry <= soon:
        _refresh(connection)
    for attempt in range(2):
        response = requests.request(method, url, timeout=TIMEOUT,
                                    headers={'Authorization': f'Bearer {connection.access_token}'}, **kwargs)
        if response.status_code == 401 and attempt == 0:
            _refresh(connection)
            continue
        break
    if response.status_code in (401, 403) and _permission_problem(response):
        mark_needs_reconnect(connection)
        raise ReconnectRequired()
    return response


def _permission_problem(response):
    if response.status_code == 401:
        return True
    try:
        reasons = {e.get('reason', '').lower() for e in response.json().get('error', {}).get('errors', [])}
    except ValueError:
        return False
    return bool(reasons & {'insufficientpermissions', 'forbidden'})


def _verified(connection):
    connection.last_verified_at = timezone.now()
    connection.save(update_fields=['last_verified_at', 'updated_at'])


def insert_event(connection, body):
    response = _call(connection, 'POST', EVENTS_URL, json=body)
    if response.status_code not in (200, 201):
        raise GoogleError(response.status_code)
    _verified(connection)
    return response.json()['id']


def update_event(connection, event_id, body):
    """Devuelve False si el evento ya no existe en Google (lo borró a mano)."""
    response = _call(connection, 'PUT', f'{EVENTS_URL}/{event_id}', json=body)
    if response.status_code in (404, 410):
        return False
    if response.status_code != 200:
        raise GoogleError(response.status_code)
    _verified(connection)
    return True


def delete_event(connection, event_id):
    response = _call(connection, 'DELETE', f'{EVENTS_URL}/{event_id}')
    # 404/410: ya no estaba; para nosotros es lo mismo que borrarlo.
    if response.status_code not in (200, 204, 404, 410):
        raise GoogleError(response.status_code)
    _verified(connection)


def revoke(connection):
    """Pide a Google que retire el permiso. Que falle no impide desconectar aquí."""
    token = connection.refresh_token or connection.access_token
    if not token:
        return False
    try:
        response = requests.post(REVOKE_URL, data={'token': token}, timeout=TIMEOUT)
    except requests.RequestException:
        return False
    return response.status_code in (200, 400)
