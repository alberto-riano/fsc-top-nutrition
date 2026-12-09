from django.conf import settings
from django.db import models
from django.contrib.auth.models import AbstractUser
import uuid


class User(AbstractUser):
    """
    Usuario personalizado con login por email y dos roles: el entrenador
    (admin) y el cliente. Cada uno pertenece a un centro y solo ve lo de ese
    centro; únicamente un superusuario (la plataforma) puede no tener ninguno.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Se entra con el email: único en todo TraCoach, sea del centro que sea. Las
    # cuentas antiguas guardan aquí un usuario («luis») y siguen entrando con él
    # hasta que se les ponga su email. El username no se usa (va autogenerado).
    email = models.EmailField('Email', unique=True)
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    ROLE_CHOICES = [
        ('admin', 'Entrenador'),
        ('cliente', 'Cliente'),
    ]
    role = models.CharField(
        'Rol',
        max_length=20,
        choices=ROLE_CHOICES,
        default='cliente',
    )

    center = models.ForeignKey(
        'centers.Center',
        on_delete=models.PROTECT,
        related_name='users',
        null=True,
        blank=True,
        verbose_name='Centro',
    )

    # Lleva el centro además de entrenar: equipo, altas, bonos y personalización.
    is_center_admin = models.BooleanField('Administra el centro', default=False)

    # Lo que puede hacer un entrenador que no administra (quien administra lo puede
    # todo). Ver PERMISSIONS y can().
    perm_add_clients = models.BooleanField('Dar de alta clientes', default=False)
    perm_client_access = models.BooleanField('Dar de baja clientes y cambiar su acceso', default=False)
    perm_bonos = models.BooleanField('Vender y cambiar bonos', default=False)
    perm_products = models.BooleanField('Gestionar productos', default=True)
    perm_all_clients = models.BooleanField('Ver a todos los clientes', default=True)

    # Consentimiento para tratar sus datos de salud (accounts/consent.py).
    health_consent_at = models.DateTimeField('Consentimiento de salud', null=True, blank=True)
    health_consent_version = models.CharField('Versión del consentimiento', max_length=20, blank=True)
    health_consent_guardian = models.BooleanField('Lo dio su tutor', default=False)

    # Su contraseña no pasaría las reglas normales (accounts/passwords.py). Se
    # calcula al ponerla y al entrar, que es cuando se conoce.
    password_weak = models.BooleanField('Contraseña sencilla', default=False)
    # Ya se le recomendó cambiarla: el aviso sale una vez por contraseña.
    password_weak_warned = models.BooleanField('Avisado de la contraseña sencilla', default=False)

    phone = models.CharField('Teléfono', max_length=20, blank=True)
    avatar = models.ImageField('Foto', upload_to='avatars/', blank=True)

    class Meta:
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(center__isnull=False) | models.Q(is_superuser=True),
                name='user_has_center_unless_superuser',
                violation_error_message='Elige el centro del usuario.',
            ),
        ]

    def save(self, *args, **kwargs):
        # Normalizar email a minúsculas para que el login case-insensitive no
        # choque con duplicados que difieran solo en mayúsculas.
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_full_name() or self.email} ({self.get_role_display()})"

    def set_password(self, raw_password):
        super().set_password(raw_password)
        if raw_password is not None:
            from .passwords import is_weak
            self.password_weak = is_weak(raw_password, self)
            self.password_weak_warned = False

    @property
    def warn_weak_password(self):
        """Toca recomendarle cambiar la contraseña (una sola vez)."""
        return self.password_weak and not self.password_weak_warned

    def mark_weak_password_warned(self):
        if not self.password_weak_warned:
            self.password_weak_warned = True
            self.save(update_fields=['password_weak_warned'])

    @property
    def is_trainer(self):
        """Entrenador de su centro. La plataforma (sin centro) no es entrenador."""
        return self.center_id is not None and (self.role == 'admin' or self.is_superuser)

    @property
    def is_manager(self):
        """Administra su centro. Un superusuario de un centro también."""
        return self.is_trainer and (self.is_center_admin or self.is_superuser)

    # Los permisos de un entrenador, en el orden en que se enseñan.
    PERMISSIONS = [
        ('all_clients', 'Ver a todos los clientes', 'Si no, solo los que lleva él.'),
        ('add_clients', 'Dar de alta clientes', 'Con su invitación o su contraseña.'),
        ('client_access', 'Dar de baja clientes y cambiar su acceso',
         'La baja, el email, la contraseña y su entrenador.'),
        ('bonos', 'Vender y cambiar bonos', 'Verá los precios.'),
        ('products', 'Gestionar productos', 'Crear, editar y quitar productos del catálogo.'),
    ]
    PERMISSION_NAMES = [name for name, *_ in PERMISSIONS]

    def can(self, permission):
        """Si puede hacer algo: quien administra, todo; un entrenador, lo que tenga marcado."""
        if not self.is_trainer:
            return False
        if self.is_manager:
            return True
        return getattr(self, f'perm_{permission}')

    @property
    def trainer_permissions(self):
        """Lo que tiene marcado, aunque administre (al quitarle la administración vuelve a esto)."""
        return {name: getattr(self, f'perm_{name}') for name in self.PERMISSION_NAMES}

    def set_permissions(self, values):
        """Marca los permisos que vengan en `values` ({nombre: bool}); devuelve los campos cambiados."""
        fields = []
        for name in self.PERMISSION_NAMES:
            if name in values:
                setattr(self, f'perm_{name}', bool(values[name]))
                fields.append(f'perm_{name}')
        return fields

    @property
    def permissions(self):
        return {name: self.can(name) for name in self.PERMISSION_NAMES}

    @property
    def can_add_clients(self):
        return self.can('add_clients')

    @property
    def can_client_access(self):
        return self.can('client_access')

    @property
    def can_bonos(self):
        return self.can('bonos')

    @property
    def can_products(self):
        return self.can('products')

    @property
    def sees_all_clients(self):
        return self.can('all_clients')

    @property
    def is_platform(self):
        """Quien lleva TraCoach: gestiona los centros y no es de ninguno."""
        return self.is_superuser and self.center_id is None

    @property
    def is_client(self):
        return self.role == 'cliente' and not self.is_superuser

    @property
    def has_email(self):
        """Falso en las cuentas antiguas, que entran con un usuario."""
        return '@' in self.email

    @property
    def display_name(self):
        return self.get_full_name() or self.email


class DeviceToken(models.Model):
    """
    Push token (Expo) de un dispositivo donde el usuario tiene instalada la
    app móvil nativa. Un usuario puede tener varios dispositivos; un mismo
    token se reasigna si cambia de usuario (reinstalación, otra cuenta).
    """

    PLATFORM_IOS = 'ios'
    PLATFORM_ANDROID = 'android'
    PLATFORM_CHOICES = [
        (PLATFORM_IOS, 'iOS'),
        (PLATFORM_ANDROID, 'Android'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='device_tokens',
        verbose_name='Usuario',
    )
    token = models.CharField('Push token', max_length=255, unique=True)
    platform = models.CharField('Plataforma', max_length=20, choices=PLATFORM_CHOICES)

    created_at = models.DateTimeField('Creado', auto_now_add=True)
    updated_at = models.DateTimeField('Actualizado', auto_now=True)

    class Meta:
        verbose_name = 'Dispositivo (push)'
        verbose_name_plural = 'Dispositivos (push)'

    def __str__(self):
        return f"{self.user} · {self.platform}"
