import uuid

from django.conf import settings
from django.db import models
from django.utils.text import slugify


class Center(models.Model):
    """
    Un centro (gimnasio) que usa TraCoach. Todo lo que hay en la app pertenece a
    un centro a través de sus usuarios, y ningún centro ve nada de otro.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField('Nombre', max_length=120)
    slug = models.SlugField('Identificador', max_length=60, unique=True)
    address = models.CharField('Dirección', max_length=255, blank=True)
    support_email = models.EmailField('Email de contacto', blank=True)

    created_at = models.DateTimeField('Creado', auto_now_add=True)
    updated_at = models.DateTimeField('Actualizado', auto_now=True)

    class Meta:
        verbose_name = 'Centro'
        verbose_name_plural = 'Centros'
        ordering = ['name']

    def __str__(self):
        return self.name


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
