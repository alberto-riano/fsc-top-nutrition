from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from centers.services import team

from .models import ClientProfile, PlayerQuestionnaire

User = get_user_model()

INPUT = (
    'block w-full rounded-xl border-gray-300 bg-white px-3 py-2.5 '
    'text-gray-900 placeholder:text-gray-400 shadow-sm focus:border-brand-500 '
    'focus:ring-brand-500 sm:text-sm'
)
CHECKBOX = 'h-5 w-5 rounded border-gray-300 bg-white text-brand-500 focus:ring-brand-500'


class ClientForm(forms.ModelForm):
    """
    Alta y edición de un cliente. Incluye los datos de identidad del usuario
    (nombre, email, teléfono) además del perfil. La contraseña inicial es
    opcional: si se deja vacía en el alta, se genera un enlace de invitación.
    """

    first_name = forms.CharField(label='Nombre', max_length=150)
    last_name = forms.CharField(label='Apellidos', max_length=150, required=False)
    email = forms.EmailField(
        label='Email', help_text='Con él entra en la web y en la app, y recupera su contraseña.')
    phone = forms.CharField(label='Teléfono', max_length=20, required=False)
    initial_password = forms.CharField(
        label='Contraseña inicial', required=False, widget=forms.PasswordInput,
        help_text='Opcional. Si la dejas vacía podrás generar un enlace de invitación.')

    class Meta:
        model = ClientProfile
        fields = [
            'profile_type', 'sex', 'start_date', 'goal', 'active', 'trainer',
            'birth_date', 'position', 'guardian_name', 'guardian_phone',
            'internal_notes',
        ]
        widgets = {
            'start_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'birth_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'goal': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Ej. Perder grasa y ganar fuerza'}),
            'internal_notes': forms.Textarea(attrs={'rows': 3}),
        }

    # El acceso, la baja y el entrenador: solo con permiso (User.can).
    MANAGER_FIELDS = ('email', 'active', 'trainer', 'initial_password')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['trainer'].queryset = team(user.center_id).filter(is_active=True)
        self.fields['trainer'].label_from_instance = lambda u: u.display_name
        self.fields['trainer'].empty_label = 'Sin asignar'
        if self.instance._state.adding and not self.is_bound:
            # Lo normal: quien da de alta lo lleva.
            self.fields['trainer'].initial = user.pk if user.is_trainer else None
        # Prefill de los datos del usuario en edición. Ojo: el pk (UUID) se genera
        # con default, así que un objeto sin guardar ya tiene pk; el criterio de
        # "estamos editando" es que la instancia no esté en estado de alta.
        self._editing = not self.instance._state.adding
        if not self._editing:
            self.fields.pop('active', None)  # un alta siempre empieza activa
        if self._editing:
            u = self.instance.user
            self.fields['first_name'].initial = u.first_name
            self.fields['last_name'].initial = u.last_name
            if u.has_email:
                self.fields['email'].initial = u.email
            else:
                # Cuenta antigua: sigue con su usuario hasta que se le ponga un email.
                self.fields['email'].required = False
                self.fields['email'].help_text = (
                    f'Ahora entra con el usuario «{u.email}». Con su email podrá recuperar la contraseña.')
            self.fields['phone'].initial = u.phone
            # En edición no forzamos cambiar la contraseña.
            self.fields['initial_password'].label = 'Restablecer contraseña'
        # En un alta los necesita quien da de alta; en la ficha, quien gestiona su acceso.
        if not user.can('client_access' if self._editing else 'add_clients'):
            for name in self.MANAGER_FIELDS:
                self.fields.pop(name, None)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = CHECKBOX
            else:
                css = field.widget.attrs.get('class', '')
                field.widget.attrs['class'] = (css + ' ' + INPUT).strip()

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if not email:
            return self.instance.user.email
        qs = User.objects.filter(email__iexact=email)
        if getattr(self, '_editing', False):
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise forms.ValidationError('Ya hay una cuenta con este email.')
        return email

    def clean_initial_password(self):
        pwd = self.cleaned_data.get('initial_password', '')
        if pwd:
            validate_password(pwd, self._password_user())
        return pwd

    def _password_user(self):
        """Para las reglas de la contraseña: el cliente que se edita o, en un alta, uno a medias del centro."""
        if getattr(self, '_editing', False):
            return self.instance.user
        data = self.cleaned_data
        return User(center=self.user.center, email=data.get('email', ''),
                    first_name=data.get('first_name', ''), last_name=data.get('last_name', ''))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('profile_type') == ClientProfile.PROFILE_FUTBOLISTA:
            if not cleaned.get('birth_date'):
                self.add_error('birth_date', 'Obligatoria para un perfil de futbolista.')
            if not cleaned.get('guardian_name'):
                self.add_error('guardian_name', 'Indica el nombre del tutor (es menor).')
        return cleaned


class PlayerQuestionnaireForm(forms.ModelForm):
    """Cuestionario inicial de futbolistas (niños y adolescentes)."""

    class Meta:
        model = PlayerQuestionnaire
        exclude = ['id', 'client', 'created_at', 'updated_at', 'completed_at']
        widgets = {
            'wake_time': forms.TimeInput(attrs={'type': 'time'}),
            'sleep_time': forms.TimeInput(attrs={'type': 'time'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = CHECKBOX
            else:
                if isinstance(field.widget, forms.Textarea):
                    field.widget.attrs.setdefault('rows', 2)
                css = field.widget.attrs.get('class', '')
                field.widget.attrs['class'] = (css + ' ' + INPUT).strip()
