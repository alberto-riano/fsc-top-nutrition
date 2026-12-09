"""
Comprobación de arranque de la clave de cifrado de los tokens de Google.

Solo es obligatoria cuando la integración está activada (hay GOOGLE_CLIENT_ID) y
fuera de desarrollo. `deploy.sh` ejecuta `check --deploy` antes de migrar, así que
un error aquí aborta el despliegue con la versión anterior todavía sirviendo.
"""
from django.conf import settings
from django.core.checks import Error, register

GENERATE = 'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'


@register()
def google_token_key_is_usable(app_configs, **kwargs):
    key = (getattr(settings, 'GOOGLE_TOKEN_ENCRYPTION_KEY', '') or '').strip()
    if not key:
        if settings.GOOGLE_CLIENT_ID and settings.GOOGLE_TOKEN_ENCRYPTION_REQUIRED:
            return [Error('Falta GOOGLE_TOKEN_ENCRYPTION_KEY.',
                          hint=f'Genera una con: {GENERATE} y añádela al .env del servidor.',
                          id='agenda.E001')]
        return []
    from cryptography.fernet import Fernet
    try:
        Fernet(key.encode())
    except Exception:
        return [Error('GOOGLE_TOKEN_ENCRYPTION_KEY no es una clave Fernet válida.',
                      hint=f'Genera una con: {GENERATE}', id='agenda.E002')]
    return []
