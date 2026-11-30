"""
Context processors propios.

`branding` expone la identidad del producto a todas las plantillas para no
tenerla escrita a mano por el código. Reutilizar este repositorio para otro
negocio es cambiar variables de entorno (SITE_NAME, ...) en vez de tocar HTML.
"""
from django.conf import settings
from .version import VERSION


def branding(request):
    user = getattr(request, 'user', None)
    center = user.center if user is not None and user.is_authenticated else None
    return {
        'CENTER': center,
        'SITE_NAME': getattr(settings, 'SITE_NAME', 'TraCoach'),
        # Con sesión iniciada, los datos del centro del usuario; sin ella, los del .env.
        'SITE_TAGLINE': center.name if center else getattr(settings, 'SITE_TAGLINE', ''),
        'APP_VERSION': VERSION,
        'APP_BUILD': getattr(settings, 'APP_BUILD', ''),
        'SUPPORT_EMAIL': (center and center.support_email) or getattr(settings, 'SUPPORT_EMAIL', ''),
        'SITE_ADDRESS': center.address if center else getattr(settings, 'SITE_ADDRESS', ''),
        'SITE_PROVIDER': getattr(settings, 'SITE_PROVIDER', ''),
        'SITE_PROVIDER_URL': getattr(settings, 'SITE_PROVIDER_URL', ''),
    }
