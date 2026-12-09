"""
Reglas de las contraseñas. Por defecto, las de Django: 8 caracteres como
mínimo, que no sea de las típicas, ni solo números, ni se parezca al nombre o
al email. Un centro con «contraseñas sencillas» acepta cualquiera, y a quien
entra con una que no las cumple se le recomienda cambiarla (User.password_weak).
"""
from django.contrib.auth.password_validation import get_password_validators
from django.core.exceptions import ValidationError

STRICT = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


def _strict():
    return get_password_validators(STRICT)


def is_weak(password, user=None):
    """Si no pasaría las reglas normales, sea cual sea el ajuste del centro."""
    for validator in _strict():
        try:
            validator.validate(password, user)
        except ValidationError:
            return True
    return False


def simple_allowed(user):
    center = getattr(user, 'center', None)
    return bool(center and center.simple_passwords)


class CenterPasswordValidator:
    """El validador de AUTH_PASSWORD_VALIDATORS: las reglas normales, salvo si el centro las relaja."""

    def validate(self, password, user=None):
        if simple_allowed(user):
            return
        errors = []
        for validator in _strict():
            try:
                validator.validate(password, user)
            except ValidationError as error:
                errors.extend(error.error_list)
        if errors:
            raise ValidationError(errors)

    def password_changed(self, password, user=None):
        pass

    def get_help_text(self):
        return 'Al menos 8 caracteres, que no sea muy común, ni solo números, ni parecida a tu nombre o email.'


def check_new(password, *, center, email='', first_name='', last_name=''):
    """Valida la contraseña de una cuenta que aún no existe (un alta), con las reglas de su centro."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.password_validation import validate_password
    validate_password(password, get_user_model()(
        center=center, email=email, first_name=first_name, last_name=last_name))
