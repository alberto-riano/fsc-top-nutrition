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
        'APP_VERSION': VERSION,
        'APP_BUILD': getattr(settings, 'APP_BUILD', ''),
        'SITE_PROVIDER': getattr(settings, 'SITE_PROVIDER', ''),
        'SITE_PRODUCT_URL': settings.SITE_PRODUCT_URL,
    }
