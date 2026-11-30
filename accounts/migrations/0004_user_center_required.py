from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0003_user_center'),
        ('centers', '0002_first_center'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='user',
            constraint=models.CheckConstraint(
                condition=models.Q(('center__isnull', False), ('is_superuser', True), _connector='OR'),
                name='user_has_center_unless_superuser',
                violation_error_message='Elige el centro del usuario.'),
        ),
    ]
