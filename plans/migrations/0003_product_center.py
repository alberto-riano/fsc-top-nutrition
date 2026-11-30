import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('plans', '0002_products'),
        ('centers', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='center',
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name='products', to='centers.center', verbose_name='Centro'),
        ),
    ]
