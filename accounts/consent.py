"""
El consentimiento para tratar datos de salud (RGPD, art. 9).

Los datos de un cliente —peso, composición, perímetros, marcas, tests y, en
los futbolistas, lesiones— son datos de salud y piden un consentimiento
explícito, que hay que poder demostrar y retirar con la misma facilidad con
que se dio. Se guarda cuándo, qué versión del texto y si lo dio un tutor.

Lo pide la propia persona al entrar, en la web o en la app; el entrenador no
puede darlo por ella.
"""
from django.utils import timezone

# Se sube cuando cambia lo que se pide: a quien aceptó una versión anterior se
# le vuelve a preguntar.
VERSION = '2026-12'


def is_minor_profile(user):
    profile = getattr(user, 'client_profile', None)
    return bool(profile and profile.is_football)


def required(user):
    """Si a esta persona hay que pedírselo: solo a clientes, y si no lo ha dado ya."""
    return bool(user.is_authenticated and user.is_client and user.health_consent_version != VERSION)


def give(user, *, guardian=False):
    user.health_consent_at = timezone.now()
    user.health_consent_version = VERSION
    user.health_consent_guardian = guardian
    user.save(update_fields=['health_consent_at', 'health_consent_version', 'health_consent_guardian'])


def withdraw(user):
    user.health_consent_at = None
    user.health_consent_version = ''
    user.health_consent_guardian = False
    user.save(update_fields=['health_consent_at', 'health_consent_version', 'health_consent_guardian'])


def text(user):
    """Lo que se acepta, igual en la web que en la app."""
    center = user.center.name if user.center else 'tu centro'
    minor = is_minor_profile(user)
    return {
        'title': 'Tus datos de salud',
        'intro': (f'Para llevar el seguimiento, {center} guarda datos de salud '
                  f'{"del deportista" if minor else "tuyos"}: peso y composición corporal, perímetros, '
                  'marcas de fuerza, tests físicos y, si se indican, lesiones.'),
        'points': [
            f'Solo los ven {"él" if minor else "tú"} y el equipo de {center}.',
            'No se usan para publicidad ni se ceden a nadie.',
            'Puedes retirar este consentimiento cuando quieras desde el perfil, y borrar la cuenta y todos sus datos.',
        ],
        'accept': ('Soy su madre, padre o tutor legal y doy mi consentimiento' if minor
                   else 'Doy mi consentimiento para que traten mis datos de salud'),
        'guardian': minor,
    }
