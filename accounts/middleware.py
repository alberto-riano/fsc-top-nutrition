from django.shortcuts import redirect
from django.urls import reverse

from . import consent

# Lo que se puede abrir sin haber dado el consentimiento: leerlo, aceptarlo, salir
# o borrar la cuenta.
OPEN = ('/accounts/consentimiento/', '/accounts/logout/', '/legal/', '/static/', '/app/', '/api/', '/admin/')


class HealthConsentMiddleware:
    """En la web, un cliente sin consentimiento solo ve la página que lo pide."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if consent.required(request.user) and not request.path.startswith(OPEN):
            return redirect(f"{reverse('accounts:consent')}?next={request.get_full_path()}")
        return self.get_response(request)
