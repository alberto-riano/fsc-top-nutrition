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

    # Consentimiento para tratar sus datos de salud (accounts/consent.py).
    health_consent_at = models.DateTimeField('Consentimiento de salud', null=True, blank=True)
    health_consent_version = models.CharField('Versión del consentimiento', max_length=20, blank=True)
    health_consent_guardian = models.BooleanField('Lo dio su tutor', default=False)

    # Su contraseña no pasaría las reglas normales (accounts/passwords.py). Se
    # calcula al ponerla y al entrar, que es cuando se conoce.
    password_weak = models.BooleanField('Contraseña sencilla', default=False)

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

    @property
    def is_trainer(self):
        """Entrenador de su centro. La plataforma (sin centro) no es entrenador."""
        return self.center_id is not None and (self.role == 'admin' or self.is_superuser)

    @property
    def is_manager(self):
        """Administra su centro. Un superusuario de un centro también."""
        return self.is_trainer and (self.is_center_admin or self.is_superuser)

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
