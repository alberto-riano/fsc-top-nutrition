from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.hashers import make_password


class EmailBackend(ModelBackend):
    """
    Autentica por email (case-insensitive) en vez de por username.

    Django llama a authenticate() pasando el valor del formulario en `username`;
    aquí lo tratamos como email. Es la única forma de entrar, también en /admin/.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        email = kwargs.get('email', username)
        if email is None or password is None:
            return None
        try:
            user = UserModel.objects.get(email__iexact=email)
        except UserModel.DoesNotExist:
            # Ejecuta el hasher para no revelar por tiempo si el email existe.
            make_password(password)
            return None
        except UserModel.MultipleObjectsReturned:
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            self._remember_strength(user, password)
            return user
        return None

    @staticmethod
    def _remember_strength(user, password):
        """Al entrar se sabe la contraseña: se anota si es sencilla, para recomendar cambiarla."""
        from .passwords import is_weak
        weak = is_weak(password, user)
        if weak != user.password_weak:
            user.password_weak = weak
            user.save(update_fields=['password_weak'])
