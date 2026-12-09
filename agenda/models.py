import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from bonos.models import SESSION_TYPE_CHOICES
from centers.scoping import center_scoped

from .token_storage import EncryptedTextField


class PlannedSession(models.Model):
    """
    Una sesión apuntada en la agenda para más adelante: «el jueves a las 18:00,
    Laura». No descuenta nada del bono; cuando la persona viene se marca como
    hecha y entonces sí se registra la `Session` de siempre.
    """

    STATUS_CHOICES = [('planned', 'Programada'), ('done', 'Hecha'), ('cancelled', 'Cancelada')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    center = models.ForeignKey('centers.Center', on_delete=models.CASCADE, related_name='planned_sessions')
    trainer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='planned_sessions', verbose_name='Entrenador')
    clients = models.ManyToManyField('clients.ClientProfile', related_name='planned_sessions', verbose_name='Clientes')
    starts_at = models.DateTimeField('Empieza')
    duration_minutes = models.PositiveSmallIntegerField('Duración (min)', default=60)
    session_type = models.CharField('Tipo', max_length=20, choices=SESSION_TYPE_CHOICES, default='individual')
    notes = models.TextField('Notas', blank=True)
    status = models.CharField('Estado', max_length=20, choices=STATUS_CHOICES, default='planned')
    done_at = models.DateTimeField('Marcada como hecha', null=True, blank=True)

    # Vínculo con el evento de Google. `google_connection_id` dice con qué
    # conexión se creó: si el entrenador reconecta otra cuenta (o la sesión pasa a
    # otro entrenador) el evento viejo se reconoce como ajeno.
    google_event_id = models.CharField(max_length=200, blank=True)
    google_connection_id = models.UUIDField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = center_scoped('center', own='trainer')

    class Meta:
        verbose_name = 'Sesión programada'
        verbose_name_plural = 'Sesiones programadas'
        ordering = ['starts_at']
        indexes = [models.Index(fields=['center', 'starts_at'])]

    def __str__(self):
        return f'Programada · {timezone.localtime(self.starts_at):%d/%m/%Y %H:%M}'

    @property
    def ends_at(self):
        return self.starts_at + timedelta(minutes=self.duration_minutes)


class GoogleCalendarConnection(models.Model):
    """La cuenta de Google Calendar que ha conectado un entrenador."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='google_calendar')
    is_connected = models.BooleanField(default=False)
    # Se renueva en cada conexión: los eventos de una conexión anterior se
    # reconocen sin tener que saber a qué cuenta pertenecían.
    connection_id = models.UUIDField(default=uuid.uuid4)
    account_email = models.EmailField(blank=True)
    access_token = EncryptedTextField(blank=True)
    refresh_token = EncryptedTextField(blank=True)
    token_expiry = models.DateTimeField(null=True, blank=True)
    # '' si todo va bien; «reconnect_required» si Google retiró el permiso.
    authorization_error = models.CharField(max_length=40, blank=True)
    last_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Conexión con Google Calendar'
        verbose_name_plural = 'Conexiones con Google Calendar'

    def __str__(self):
        return f'Google Calendar · {self.user}'


class CalendarSyncJob(models.Model):
    """
    Trabajo pendiente de reflejar una sesión programada en Google. Uno por
    sesión: los cambios seguidos se juntan y siempre se manda el estado actual.
    """

    STATUS_CHOICES = [('pending', 'Pendiente'), ('processing', 'Procesando'), ('completed', 'Hecho'),
                      ('failed', 'Fallido'), ('blocked', 'Bloqueado')]

    planned_session_id = models.UUIDField(unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    attempts = models.PositiveSmallIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['status', 'available_at'])]
