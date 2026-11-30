from importlib import import_module

from django.conf import settings
from django.db import migrations
from django.utils.text import slugify

catalog = import_module('metrics.migrations.0002_seed_catalog')


def assign_first_center(apps, schema_editor):
    """
    Lo que ya había es del único centro que existía: sus usuarios, sus productos
    y los ejercicios y tests que añadió. El catálogo de serie queda común.
    """
    User = apps.get_model('accounts', 'User')
    Product = apps.get_model('plans', 'Product')
    Exercise = apps.get_model('metrics', 'Exercise')
    EnduranceTestType = apps.get_model('metrics', 'EnduranceTestType')

    own = [
        User.objects.all(),
        Product.objects.all(),
        Exercise.objects.exclude(name__in=catalog.EXERCISES),
        EnduranceTestType.objects.exclude(name__in=[name for name, *_ in catalog.TESTS]),
    ]
    if not any(qs.exists() for qs in own):
        return  # Instalación nueva: el centro lo crea bootstrap_admin.

    center = apps.get_model('centers', 'Center').objects.create(
        name=settings.SITE_TAGLINE,
        slug=slugify(settings.SITE_TAGLINE)[:60] or 'centro',
        address=settings.SITE_ADDRESS,
        support_email=settings.SUPPORT_EMAIL,
    )
    for qs in own:
        qs.update(center=center)


class Migration(migrations.Migration):
    dependencies = [
        ('centers', '0001_initial'),
        ('accounts', '0003_user_center'),
        ('plans', '0003_product_center'),
        ('metrics', '0004_catalog_center'),
    ]

    operations = [migrations.RunPython(assign_first_center, migrations.RunPython.noop)]
