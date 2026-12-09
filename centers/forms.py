from io import BytesIO

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from accounts.passwords import check_new

from .hours import DAYS, clean_day
from .models import Center

User = get_user_model()

LOGO_MAX_BYTES = 4 * 1024 * 1024
LOGO_MAX_SIDE = 512
LOGO_FORMATS = {'PNG', 'JPEG', 'WEBP'}


class StyledMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.HiddenInput, forms.CheckboxInput)):
                field.widget.attrs['class'] = (field.widget.attrs.get('class', '') + ' input').strip()


class TrainerForm(StyledMixin, forms.Form):
    first_name = forms.CharField(label='Nombre', max_length=150)
    last_name = forms.CharField(label='Apellidos', max_length=150, required=False)
    email = forms.EmailField(label='Email', help_text='Con él entra en la web y en la app.')
    phone = forms.CharField(label='Teléfono', max_length=20, required=False,
                            help_text='Para mandarle la invitación por WhatsApp.')
    password = forms.CharField(
        label='Contraseña', required=False, widget=forms.PasswordInput(render_value=True),
        help_text='Opcional. Vacía, le mandas una invitación y la elige él.')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Ya hay una cuenta con este email.')
        return email

    def password_center(self):
        """El centro cuyas reglas de contraseña se aplican."""
        raise NotImplementedError

    def clean(self):
        data = super().clean()
        if data.get('password'):
            try:
                check_new(data['password'], center=self.password_center(), email=data.get('email', ''),
                          first_name=data.get('first_name', ''), last_name=data.get('last_name', ''))
            except forms.ValidationError as exc:
                self.add_error('password', exc)
        return data


ROLES = [
    ('trainer', 'Entrenador', 'Entrena a sus clientes. Tú decides qué más puede hacer.'),
    ('admin', 'Entrena y administra', 'Puede todo: equipo, altas y bajas, bonos, productos y personalización.'),
]


class RoleMixin:
    """El papel (entrenador o entrena y administra) y, si es entrenador, sus permisos."""

    def add_role_fields(self, member=None):
        self.fields['role'] = forms.ChoiceField(
            label='Papel', choices=[(value, label) for value, label, _ in ROLES], widget=forms.RadioSelect,
            required=False,  # sin elegir, entrenador
            initial='admin' if member and member.is_center_admin else 'trainer')
        for name, label, help_text in User.PERMISSIONS:
            field = User._meta.get_field(f'perm_{name}')
            self.fields[f'perm_{name}'] = forms.BooleanField(
                label=label, help_text=help_text, required=False, widget=forms.CheckboxInput,
                initial=getattr(member, f'perm_{name}') if member else field.default)

    def roles(self):
        return ROLES

    def permission_fields(self):
        return [self[f'perm_{name}'] for name in User.PERMISSION_NAMES]

    def role_data(self):
        data = self.cleaned_data
        return {
            'is_center_admin': data['role'] == 'admin',
            'permissions': {name: data[f'perm_{name}'] for name in User.PERMISSION_NAMES},
        }


class TeamMemberForm(RoleMixin, TrainerForm):
    def __init__(self, *args, center, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_role_fields()
        self.center = center
        if center.simple_passwords:
            self.fields['password'].help_text = (
                'Opcional, y vale cualquiera: al entrar le recomendaremos cambiarla. '
                'Vacía, le mandas una invitación y la elige él.')

    def password_center(self):
        return self.center

    def trainer_data(self):
        """Lo que necesita services.create_trainer."""
        data = self.cleaned_data
        return {
            'first_name': data['first_name'], 'last_name': data['last_name'], 'email': data['email'],
            'phone': data['phone'], 'password': data['password'], **self.role_data(),
        }


class MemberRoleForm(RoleMixin, forms.Form):
    """Cambiar el papel y los permisos de alguien del equipo."""

    def __init__(self, *args, member, **kwargs):
        super().__init__(*args, **kwargs)
        self.member = member
        self.add_role_fields(member)

    def save(self):
        data = self.role_data()
        self.member.is_center_admin = data['is_center_admin']
        fields = ['is_center_admin', *self.member.set_permissions(data['permissions'])]
        self.member.save(update_fields=fields)
        return self.member


class MemberPasswordForm(StyledMixin, forms.Form):
    """Ponerle tú la contraseña a alguien del equipo, en vez de mandarle la invitación."""

    password = forms.CharField(label='Contraseña', widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def __init__(self, *args, member, **kwargs):
        super().__init__(*args, **kwargs)
        self.member = member
        self.fields['password'].help_text = (
            'Vale cualquiera: al entrar le recomendaremos cambiarla si es muy sencilla.'
            if member.center and member.center.simple_passwords else
            'Al menos 8 caracteres, que no sea muy común ni parecida a su nombre o email.')

    def clean_password(self):
        password = self.cleaned_data['password']
        validate_password(password, self.member)
        return password


class CenterCreateForm(TrainerForm):
    name = forms.CharField(label='Nombre del centro', max_length=120)
    simple_passwords = forms.BooleanField(
        label=Center._meta.get_field('simple_passwords').verbose_name, required=False,
        help_text=Center._meta.get_field('simple_passwords').help_text, widget=forms.CheckboxInput)

    field_order = ['name', 'first_name', 'last_name', 'email', 'phone', 'simple_passwords', 'password']

    def password_center(self):
        return Center(simple_passwords=self.cleaned_data.get('simple_passwords', False))


class CenterForm(StyledMixin, forms.ModelForm):
    """Marca y ficha del centro. El horario son siete campos, uno por día."""

    remove_logo = forms.BooleanField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Center
        fields = ['name', 'tagline', 'logo', 'brand_color', 'phone', 'support_email', 'website',
                  'address', 'maps_url', 'rating', 'simple_passwords']
        widgets = {'brand_color': forms.HiddenInput, 'logo': forms.FileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hours = self.instance.hours or [''] * 7
        for i, day in enumerate(DAYS):
            self.fields[f'hours_{i}'] = forms.CharField(
                label=day, required=False, max_length=80, initial=hours[i],
                widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'Cerrado'}))

    @property
    def hour_fields(self):
        return [self[f'hours_{i}'] for i in range(7)]

    def clean_brand_color(self):
        return (self.cleaned_data.get('brand_color') or '').strip().lower()

    def clean_logo(self):
        """Se vuelve a guardar como PNG pequeño: ni tipos raros ni metadatos."""
        upload = self.cleaned_data.get('logo')
        if not upload or 'logo' not in self.files:
            return upload
        if upload.size > LOGO_MAX_BYTES:
            raise forms.ValidationError('El logo no puede pasar de 4 MB.')
        try:
            upload.seek(0)
            with Image.open(upload) as image:
                if image.format not in LOGO_FORMATS:
                    raise forms.ValidationError('Sube el logo en PNG, JPG o WebP.')
                image = ImageOps.exif_transpose(image).convert('RGBA')
        except (OSError, Image.DecompressionBombError) as exc:
            raise forms.ValidationError('No se puede leer esa imagen.') from exc
        image.thumbnail((LOGO_MAX_SIDE, LOGO_MAX_SIDE))
        buffer = BytesIO()
        image.save(buffer, format='PNG', optimize=True)
        return ContentFile(buffer.getvalue(), name=f'{self.instance.slug}.png')

    def clean(self):
        cleaned = super().clean()
        hours = []
        for i in range(7):
            try:
                hours.append(clean_day(cleaned.get(f'hours_{i}')))
            except ValueError as exc:
                self.add_error(f'hours_{i}', str(exc))
                hours.append('')
        cleaned['hours'] = hours if any(hours) else []
        return cleaned

    def save(self, commit=True):
        self.instance.hours = self.cleaned_data['hours']
        if self.cleaned_data.get('remove_logo') and 'logo' not in self.files:
            self.instance.logo = ''
        return super().save(commit)
