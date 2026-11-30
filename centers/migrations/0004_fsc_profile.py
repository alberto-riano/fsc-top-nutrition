from django.db import migrations

# Lo que la app llevaba escrito en el código (src/constants/business.ts).
WEEK = '10:30–21:00'
FSC = {
    'tagline': 'Tienda de nutrición y suplementos · Entrenador personal',
    'phone': '911 30 62 91',
    'website': 'https://fscnutrition.es/',
    'maps_url': 'https://www.google.com/maps/place//data=!4m2!3m1!1s0xd422cf66ce1c6ff:0x32bfb90c5b8ac906',
    'rating': '4.9',
    'hours': [WEEK, WEEK, WEEK, WEEK, '10:30–14:30, 17:00–21:00', '10:30–14:30', ''],
}


def fill(apps, schema_editor):
    apps.get_model('centers', 'Center').objects.filter(slug='fsc-top-nutrition', phone='').update(**FSC)


class Migration(migrations.Migration):
    dependencies = [('centers', '0003_center_profile')]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
