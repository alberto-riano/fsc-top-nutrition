import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.CreateModel(
            name='Center',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=120, verbose_name='Nombre')),
                ('slug', models.SlugField(max_length=60, unique=True, verbose_name='Identificador')),
                ('address', models.CharField(blank=True, max_length=255, verbose_name='Dirección')),
                ('support_email', models.EmailField(blank=True, max_length=254, verbose_name='Email de contacto')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Creado')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Actualizado')),
            ],
            options={'verbose_name': 'Centro', 'verbose_name_plural': 'Centros', 'ordering': ['name']},
        ),
    ]
