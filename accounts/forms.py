from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm, PasswordChangeForm

from . import consent

INPUT_CLASS = (
    'block w-full rounded-xl border-gray-300 bg-white px-3 py-2.5 '
    'text-gray-900 placeholder:text-gray-400 shadow-sm focus:border-brand-500 '
    'focus:ring-brand-500 sm:text-sm'
)


def _style(fields):
    for field in fields.values():
        if isinstance(field.widget, forms.CheckboxInput):
            continue
        css = field.widget.attrs.get('class', '')
        field.widget.attrs['class'] = (css + ' ' + INPUT_CLASS).strip()


class ProfileForm(forms.ModelForm):
    """Datos que el propio usuario (entrenador o cliente) puede editar."""

    class Meta:
        model = get_user_model()
        fields = ['first_name', 'last_name', 'phone', 'avatar']
        labels = {
            'first_name': 'Nombre',
            'last_name': 'Apellidos',
            'phone': 'Teléfono',
            'avatar': 'Foto',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)


class StyledSetPasswordForm(SetPasswordForm):
    """SetPasswordForm con estilos de la app (usado en el alta por invitación)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)


class InviteForm(StyledSetPasswordForm):
    """La invitación de un cliente: su contraseña y, a la vez, el consentimiento de salud."""

    health_consent = forms.BooleanField(required=True, error_messages={
        'required': 'Sin tu consentimiento no podemos guardar tus datos de salud.'})

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        if not consent.required(user):
            del self.fields['health_consent']
        else:
            self.fields['health_consent'].label = consent.text(user)['accept']


class StyledPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)
