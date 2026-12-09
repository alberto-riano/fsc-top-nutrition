"""
Cifrado de los tokens de Google en reposo (igual que en Trackaria).

Un `refresh_token` de Google no caduca solo: quien lo tenga puede leer y escribir
el calendario de ese entrenador hasta que alguien retire el permiso a mano. Por eso
se guarda cifrado con Fernet y la clave vive en `GOOGLE_TOKEN_ENCRYPTION_KEY`,
fuera del código y de la base.

Los valores cifrados llevan el prefijo `enc:v1:` para reconocerlos sin adivinar.
"""
import logging

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models

logger = logging.getLogger(__name__)

PREFIX = 'enc:v1:'


def _fernet():
    key = (getattr(settings, 'GOOGLE_TOKEN_ENCRYPTION_KEY', '') or '').strip()
    if not key:
        return None
    from cryptography.fernet import Fernet
    try:
        return Fernet(key.encode())
    except Exception as exc:
        raise ImproperlyConfigured('GOOGLE_TOKEN_ENCRYPTION_KEY no es una clave Fernet válida.') from exc


def encrypt(value):
    """Fuera de desarrollo, sin clave no se guarda: antes eso que guardarlo en claro."""
    if not value or value.startswith(PREFIX):
        return value
    fernet = _fernet()
    if fernet is None:
        if getattr(settings, 'GOOGLE_TOKEN_ENCRYPTION_REQUIRED', False):
            raise ImproperlyConfigured('Falta GOOGLE_TOKEN_ENCRYPTION_KEY: no se guarda el token de Google en claro.')
        logger.warning('event=google_token_stored_in_clear')
        return value
    return PREFIX + fernet.encrypt(value.encode()).decode()


def decrypt(value):
    """Lo ilegible (clave perdida o distinta) se devuelve vacío: así se pide reconectar."""
    if not value or not value.startswith(PREFIX):
        return value
    fernet = _fernet()
    if fernet is None:
        logger.error('event=google_token_unreadable reason=missing_key')
        return ''
    from cryptography.fernet import InvalidToken
    try:
        return fernet.decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        logger.error('event=google_token_unreadable reason=wrong_key')
        return ''


class EncryptedTextField(models.TextField):
    """Se cifra al guardar y se descifra al leer; el resto del código lo ve en claro."""

    def get_prep_value(self, value):
        return encrypt(super().get_prep_value(value))

    def from_db_value(self, value, expression, connection):
        return decrypt(value)

    def to_python(self, value):
        return decrypt(super().to_python(value))
