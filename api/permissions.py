from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission

from clients.models import ClientProfile


class ClientProfileMixin:
    """
    Resuelve el `ClientProfile` del usuario autenticado. La app móvil (fase 1)
    es la vista del cliente: el entrenador sigue gestionando desde la web.
    """

    def get_client_profile(self):
        user = self.request.user
        profile = getattr(user, 'client_profile', None)
        if profile is None:
            raise PermissionDenied('Esta cuenta no tiene perfil de cliente.')
        return profile


class IsTrainer(BasePermission):
    """Solo el entrenador (o superusuario) puede usar los endpoints de gestión."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_trainer)


class IsManager(BasePermission):
    """Solo quien administra el centro: equipo, altas y bonos."""

    message = 'Solo puede hacerlo quien administra el centro.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_manager)


class ManagerWrites(IsManager):
    """Los entrenadores miran; quien administra, además cambia."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated and request.user.is_trainer)
        return super().has_permission(request, view)


def Can(permission, *, reads=False):
    """
    Permiso de User.can. Con `reads=True` cualquiera del equipo mira y solo
    quien tiene el permiso cambia (como ManagerWrites).
    """

    class CanPermission(BasePermission):
        message = 'No tienes permiso para hacer esto. Pídeselo a quien administra el centro.'

        def has_permission(self, request, view):
            user = request.user
            if not (user and user.is_authenticated):
                return False
            if reads and request.method in SAFE_METHODS:
                return user.is_trainer
            return user.can(permission)

    CanPermission.__name__ = f'Can_{permission}'
    return CanPermission


class TrainerClientMixin:
    """Resuelve el `ClientProfile` indicado en la URL para los endpoints de entrenador."""

    def initial(self, request, *args, **kwargs):
        # Antes de mirar los datos: el cliente de otro centro no existe para nadie más.
        super().initial(request, *args, **kwargs)
        self.get_client()

    def get_client(self):
        return get_object_or_404(ClientProfile.objects.for_user(self.request.user), pk=self.kwargs['client_pk'])
