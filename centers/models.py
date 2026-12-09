import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from . import hours as opening
from .theme import HEX, app_theme, web_css_vars


class Center(models.Model):
    """
    Un centro (gimnasio) que usa TraCoach. Todo lo que hay en la app pertenece a
    un centro a través de sus usuarios, y ningún centro ve nada de otro.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField('Nombre', max_length=120)
    slug = models.SlugField('Identificador', max_length=60, unique=True)
    tagline = models.CharField('Frase', max_length=120, blank=True, help_text='Debajo del nombre, en la app.')
    logo = models.ImageField('Logo', upload_to='logos/', blank=True)
    brand_color = models.CharField(
        'Color', max_length=7, blank=True, validators=[RegexValidator(HEX, 'Elige un color.')],
        help_text='Vacío = los colores de TraCoach.')

    phone = models.CharField('Teléfono', max_length=20, blank=True)
    website = models.URLField('Web', blank=True)
    maps_url = models.URLField('Enlace de Google Maps', max_length=500, blank=True)
    rating = models.DecimalField(
        'Nota en Google', max_digits=2, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)])
    hours = models.JSONField('Horario', default=list, blank=True)
    address = models.CharField('Dirección', max_length=255, blank=True)
    support_email = models.EmailField('Email de contacto', blank=True)
    # Deja poner cualquier contraseña («fer»): cómodo para dar de alta a la gente
    # con una contraseña que luego cambie. Al entrar con una así, se le avisa.
    simple_passwords = models.BooleanField(
        'Contraseñas sencillas', default=False,
        help_text='Vale cualquier contraseña, aunque sea corta. A quien entre con una así se le '
                  'recomienda cambiarla.')

    created_at = models.DateTimeField('Creado', auto_now_add=True)
    updated_at = models.DateTimeField('Actualizado', auto_now=True)

    class Meta:
        verbose_name = 'Centro'
        verbose_name_plural = 'Centros'
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def logo_url(self):
        # La versión en la URL hace que un logo nuevo se vea al momento.
        if not self.logo:
            return ''
        return f"{reverse('center_logo', args=[self.slug])}?v={int(self.updated_at.timestamp())}"

    @property
    def css_vars(self):
        return web_css_vars(self.brand_color) if self.brand_color else {}

    @property
    def app_theme(self):
        return app_theme(self.brand_color)

    @property
    def opening_hours(self):
        return opening.as_list(self.hours)

    @property
    def open_status(self):
        return opening.status(self.hours, timezone.localtime())


def first_center():
    """
    El centro con el que arranca una instalación nueva (bootstrap_admin,
    seed_demo): el más antiguo o, si no hay ninguno, uno con los datos del .env.
    """
    center = Center.objects.order_by('created_at').first()
    if center is None:
        center = Center.objects.create(
            name=settings.SITE_TAGLINE,
            slug=slugify(settings.SITE_TAGLINE)[:60] or 'centro',
            address=settings.SITE_ADDRESS,
            support_email=settings.SUPPORT_EMAIL,
        )
    return center
