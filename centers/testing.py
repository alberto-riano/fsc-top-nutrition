from .models import Center


def make_center(slug='fsc', name='FSC Top Nutrition'):
    return Center.objects.get_or_create(slug=slug, defaults={'name': name})[0]
