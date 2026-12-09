from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def trainer_required(view_func):
    """Solo el entrenador (admin) o un superusuario pueden acceder."""
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            raise PermissionDenied
        if user.is_trainer:
            return view_func(request, *args, **kwargs)
        raise PermissionDenied

    return wrapped


def manager_required(view_func):
    """Solo quien administra su centro (equipo, altas, bonos, personalización)."""
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_manager:
            return view_func(request, *args, **kwargs)
        raise PermissionDenied

    return wrapped


def can_required(permission):
    """Solo quien tiene ese permiso (User.can): quien administra, o un entrenador al que se lo han dado."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if request.user.is_authenticated and request.user.can(permission):
                return view_func(request, *args, **kwargs)
            raise PermissionDenied

        return wrapped

    return decorator


def platform_required(view_func):
    """Solo la plataforma (Trackaria): ve y gestiona todos los centros."""
    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_platform:
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return wrapped


def client_required(view_func):
    """Solo un cliente con perfil asociado puede acceder a las vistas de portal."""
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            raise PermissionDenied
        if user.is_client and hasattr(user, 'client_profile'):
            return view_func(request, *args, **kwargs)
        raise PermissionDenied

    return wrapped
