import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('metrics', '0003_circumferencemeasurement'),
        ('centers', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='exercise',
            name='center',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                help_text='Vacío = común a todos los centros.',
                related_name='exercises', to='centers.center', verbose_name='Centro'),
        ),
        migrations.AddField(
            model_name='endurancetesttype',
            name='center',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                help_text='Vacío = común a todos los centros.',
                related_name='test_types', to='centers.center', verbose_name='Centro'),
        ),
        migrations.AlterField(
            model_name='exercise',
            name='name',
            field=models.CharField(max_length=80, verbose_name='Ejercicio'),
        ),
        migrations.AddConstraint(
            model_name='exercise',
            constraint=models.UniqueConstraint(fields=('center', 'name'), name='unique_exercise_per_center'),
        ),
        migrations.AddConstraint(
            model_name='exercise',
            constraint=models.UniqueConstraint(
                condition=models.Q(('center__isnull', True)), fields=('name',), name='unique_common_exercise'),
        ),
        migrations.AlterField(
            model_name='endurancetesttype',
            name='name',
            field=models.CharField(max_length=80, verbose_name='Test'),
        ),
        migrations.AddConstraint(
            model_name='endurancetesttype',
            constraint=models.UniqueConstraint(fields=('center', 'name'), name='unique_test_type_per_center'),
        ),
        migrations.AddConstraint(
            model_name='endurancetesttype',
            constraint=models.UniqueConstraint(
                condition=models.Q(('center__isnull', True)), fields=('name',), name='unique_common_test_type'),
        ),
    ]
