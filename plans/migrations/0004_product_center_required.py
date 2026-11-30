import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('plans', '0003_product_center'),
        ('centers', '0002_first_center'),
    ]

    operations = [
        migrations.AlterField(
            model_name='product',
            name='center',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='products', to='centers.center', verbose_name='Centro'),
        ),
    ]
