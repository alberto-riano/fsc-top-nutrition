from django.db import migrations


def forwards(apps, schema_editor):
    """Hasta ahora todos los entrenadores podían gestionarlo todo: lo siguen pudiendo."""
    apps.get_model('accounts', 'User').objects.filter(
        role='admin', center__isnull=False).update(is_center_admin=True)


class Migration(migrations.Migration):
    dependencies = [('accounts', '0005_roles')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
