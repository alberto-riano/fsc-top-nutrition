from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'
    verbose_name = 'Cuentas'

    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        user_logged_in.connect(warn_weak_password, dispatch_uid='accounts.warn_weak_password')


def warn_weak_password(sender, request, user, **kwargs):
    """En la web, a quien entra con una contraseña sencilla se le recomienda cambiarla."""
    if request is None or not getattr(user, 'password_weak', False) or user.is_platform:
        return
    from django.contrib import messages
    messages.warning(request, 'Tu contraseña es muy sencilla. Te recomendamos cambiarla en tu perfil: «Cambiar contraseña».',
                     fail_silently=True)
