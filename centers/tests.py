"""
Un centro no puede ver ni tocar nada de otro.

`test_no_route_reaches_another_center` recorre TODAS las rutas con un id en la
URL, así que una vista nueva que se olvide de filtrar por centro la hace fallar.
"""
import json
import tempfile
from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import URLPattern, get_resolver, reverse
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from bonos.models import Bono, Session
from clients.models import ClientProfile, PlayerQuestionnaire
from metrics.models import (
    BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, Exercise, StrengthPR,
)
from plans.models import Plan, Product
from plans.services import PDF_MAX_AGE, pdf_url

from .models import Center, first_center
from .testing import make_center

User = get_user_model()
MODELS = [User, ClientProfile, PlayerQuestionnaire, Bono, Session, BodyMeasurement, CircumferenceMeasurement,
          StrengthPR, EnduranceTest, Exercise, EnduranceTestType, Plan, Product]


def png():
    buffer = BytesIO()
    Image.new('RGB', (4, 4), 'red').save(buffer, format='PNG')
    return SimpleUploadedFile('foto.png', buffer.getvalue(), content_type='image/png')


class World:
    """Un centro con un entrenador, un cliente y algo de cada cosa."""

    def __init__(self, slug):
        self.center = make_center(slug, f'Centro {slug}')
        self.trainer = self.user(f'trainer-{slug}', 'admin')
        self.client_user = self.user(f'client-{slug}', 'cliente', first_name=f'Cliente{slug}', avatar=png())
        self.profile = ClientProfile.objects.create(user=self.client_user, profile_type='completo')
        self.exercise = Exercise.objects.create(name='Propio', center=self.center)
        self.test_type = EnduranceTestType.objects.create(name='Test propio', center=self.center)
        self.product = Product.objects.create(name=f'Producto {slug}', url='https://x.com', center=self.center)
        self.bono = Bono.objects.create(client=self.profile, sessions_total=10)
        self.session = Session.objects.create(bono=self.bono, date=timezone.now())
        self.body = BodyMeasurement.objects.create(client=self.profile, weight_kg=70)
        self.circumference = CircumferenceMeasurement.objects.create(client=self.profile, waist_cm=80)
        self.pr = StrengthPR.objects.create(client=self.profile, exercise=self.exercise, weight_kg=50)
        self.test = EnduranceTest.objects.create(client=self.profile, test_type=self.test_type, value=10)
        self.plan = Plan.objects.create(
            client=self.profile, plan_type='rutina', title='R',
            pdf=SimpleUploadedFile('plan.pdf', b'%PDF-1.4 secreto'))

    def user(self, name, role, **extra):
        return User.objects.create_user(
            username=name, email=name, password='x', role=role, center=self.center, **extra)

    @property
    def ids(self):
        return {o.pk for o in (self.client_user, self.profile, self.product, self.bono, self.session, self.body,
                               self.circumference, self.pr, self.test, self.plan)}

    def api(self, user=None):
        api = APIClient()
        api.force_authenticate(user or self.trainer)
        return api


def id_routes(patterns=None, prefix='', namespaces=()):
    """(nombre, parámetros) de cada ruta propia con un <uuid:…>."""
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLPattern):
            params = list(p.pattern.converters)
            if params and all(type(c).__name__ == 'UUIDConverter' for c in p.pattern.converters.values()):
                yield ':'.join([*namespaces, p.name]), params
        elif p.namespace != 'admin':
            yield from id_routes(p.url_patterns, namespaces=(*namespaces, *([p.namespace] if p.namespace else [])))


class CenterTestCase(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.a, self.b = World('a'), World('b')


class IsolationTests(CenterTestCase):
    def snapshot(self):
        User.objects.update(last_login=None)  # iniciar sesión sí lo cambia
        return {m: sorted(map(str, m.objects.values_list())) for m in MODELS}

    def test_no_route_reaches_another_center(self):
        routes = list(id_routes())
        self.assertGreater(len(routes), 25)
        before = self.snapshot()
        for who in (self.a.trainer, self.a.client_user):
            self.client.force_login(who)
            api = self.a.api(who)
            for name, params in routes:
                for pk in self.b.ids:
                    url = reverse(name, kwargs={p: pk for p in params})
                    caller = api if name.startswith('api:') else self.client
                    for method in ('get', 'post', 'put', 'patch', 'delete'):
                        response = getattr(caller, method)(url)
                        self.assertIn(response.status_code, (403, 404, 405), f'{method} {url} ({name})')
        self.assertEqual(before, self.snapshot())

    def test_same_routes_do_work_inside_the_center(self):
        """La prueba anterior no vale si las rutas fallan siempre."""
        self.client.force_login(self.a.trainer)
        for name, obj in (('clients:detail', self.a.profile), ('clients:edit', self.a.profile),
                          ('bonos:edit', self.a.bono), ('plans:edit', self.a.plan),
                          ('plans:download', self.a.plan), ('accounts:avatar', self.a.client_user)):
            self.assertEqual(self.client.get(reverse(name, args=[obj.pk])).status_code, 200, name)
        api = self.a.api()
        for path in ('', 'bonos/', 'metrics/body/', 'metrics/strength/', 'plans/'):
            res = api.get(f'/api/v1/trainer/clients/{self.a.profile.pk}/{path}')
            self.assertEqual(res.status_code, 200, path)

    def test_lists_only_show_the_own_center(self):
        self.client.force_login(self.a.trainer)
        for name in ('dashboard:home', 'clients:list'):
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('Clientea', html)
            self.assertNotIn('Clienteb', html)
        html = self.client.get(reverse('clients:detail', args=[self.a.profile.pk])).content.decode()
        self.assertNotIn(str(self.b.exercise.pk), html)
        api = self.a.api()
        self.assertEqual([c['id'] for c in api.get('/api/v1/trainer/clients/').json()], [str(self.a.profile.pk)])
        self.assertEqual([p['id'] for p in api.get('/api/v1/trainer/products/?all=1').json()],
                         [str(self.a.product.pk)])

    def test_catalog_is_common_plus_own(self):
        data = self.a.api().get('/api/v1/trainer/catalog/').json()
        for key, mine, theirs in (('exercises', self.a.exercise, self.b.exercise),
                                  ('test_types', self.a.test_type, self.b.test_type)):
            ids = {x['id'] for x in data[key]}
            self.assertIn(str(mine.pk), ids)
            self.assertNotIn(str(theirs.pk), ids)
        self.assertIn('Sentadilla', {e['name'] for e in data['exercises']})

    def test_cannot_use_another_centers_catalog(self):
        api, base = self.a.api(), f'/api/v1/trainer/clients/{self.a.profile.pk}'
        res = api.post(f'{base}/metrics/strength/',
                       {'exercise': str(self.b.exercise.pk), 'weight_kg': '50', 'reps': 1}, format='json')
        self.assertEqual(res.status_code, 400)
        res = api.post(f'{base}/metrics/endurance/', {'test_type': str(self.b.test_type.pk), 'value': '5'},
                       format='json')
        self.assertEqual(res.status_code, 400)
        res = api.post(f'{base}/plans/', {
            'plan_type': 'alimentacion', 'title': 'P',
            'products': json.dumps([{'product': str(self.b.product.pk)}])}, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.client.force_login(self.a.trainer)
        for name, field, obj in (('metrics:pr_create', 'exercise', self.b.exercise),
                                 ('metrics:test_create', 'test_type', self.b.test_type)):
            res = self.client.post(reverse(name, args=[self.a.profile.pk]), {
                field: obj.pk, 'date': '2026-01-01', 'weight_kg': 5, 'reps': 1, 'value': 5})
            self.assertEqual(res.status_code, 200)
            self.assertIn(field, res.context['form'].errors)

    def test_new_exercise_belongs_to_its_center(self):
        url = f'/api/v1/trainer/clients/{self.a.profile.pk}/metrics/strength/'
        Exercise.objects.create(name='Zancada', center=self.b.center)
        res = self.a.api().post(url, {'exercise_name': 'zancada', 'weight_kg': '50', 'reps': 1}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(Exercise.objects.filter(name='Zancada').count(), 2)
        # El de serie se reutiliza, no se duplica.
        self.a.api().post(url, {'exercise_name': 'sentadilla', 'weight_kg': '50', 'reps': 1}, format='json')
        self.assertEqual(Exercise.objects.filter(name__iexact='sentadilla').count(), 1)

    def test_what_a_trainer_creates_belongs_to_their_center(self):
        api = self.a.api()
        self.assertEqual(api.post('/api/v1/trainer/products/', {
            'name': 'N', 'url': 'https://x.com', 'center': str(self.b.center.pk)}, format='json').status_code, 201)
        self.assertEqual(Product.objects.get(name='N').center, self.a.center)
        res = api.post('/api/v1/trainer/clients/', {'first_name': 'Eva', 'username': 'eva'}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(User.objects.get(email='eva').center, self.a.center)
        self.assertIn('Centro a', res.json()['invite']['message'])
        self.client.force_login(self.b.trainer)
        self.client.post(reverse('clients:create'), {
            'first_name': 'Leo', 'username': 'leo', 'profile_type': 'completo',
            'start_date': '2026-01-01', 'active': 'on'})
        self.assertEqual(User.objects.get(email='leo').center, self.b.center)

    def test_last_trainer_is_per_center(self):
        self.assertFalse(self.a.api().get('/api/v1/me/delete/').json()['can_delete'])

    def test_deletion_notice_stays_in_the_center(self):
        with patch('accounts.deletion.send_push_to_user') as push, self.captureOnCommitCallbacks(execute=True):
            self.a.api(self.a.client_user).post('/api/v1/me/delete/', {'password': 'x'}, format='json')
        self.assertEqual([c.args[0] for c in push.call_args_list], [self.a.trainer])

    def test_each_user_sees_their_center_name(self):
        for world in (self.a, self.b):
            me = world.api(world.client_user).get('/api/v1/me/').json()
            self.assertEqual(me['center']['name'], world.center.name)
            self.client.force_login(world.client_user)
            self.assertContains(self.client.get(reverse('dashboard:home')), world.center.name)


class PlatformTests(CenterTestCase):
    def test_everyone_but_the_platform_needs_a_center(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(username='x', email='x', password='x', role='admin')

    def test_superuser_without_center_sees_no_clients(self):
        root = User.objects.create_superuser(username='root', email='root', password='x')
        self.assertFalse(root.is_trainer)
        for model in (ClientProfile, Bono, Plan, Product, Exercise):
            self.assertFalse(model.objects.for_user(root).exists())
        self.assertEqual(self.a.api(root).get('/api/v1/trainer/clients/').status_code, 403)
        self.client.force_login(root)
        self.assertRedirects(self.client.get(reverse('dashboard:home')), reverse('admin:index'))

    def test_superuser_with_center_only_sees_it(self):
        User.objects.filter(pk=self.a.trainer.pk).update(is_superuser=True, is_staff=True)
        res = self.a.api(User.objects.get(pk=self.a.trainer.pk)).get('/api/v1/trainer/clients/')
        self.assertEqual([c['id'] for c in res.json()], [str(self.a.profile.pk)])

    def test_admin_is_only_for_the_platform(self):
        User.objects.filter(pk=self.a.trainer.pk).update(is_staff=True)
        self.client.force_login(User.objects.get(pk=self.a.trainer.pk))
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 302)

    def test_platform_creates_a_center_and_its_trainer(self):
        root = User.objects.create_superuser(username='root', email='root', password='x')
        self.client.force_login(root)
        self.client.post(reverse('admin:centers_center_add'), {'name': 'Nuevo', 'slug': 'nuevo'})
        data = {'username': 'nt', 'email': 'nt@x.com', 'role': 'admin', 'usable_password': 'true',
                'password1': 'Secreta-123-x', 'password2': 'Secreta-123-x'}
        res = self.client.post(reverse('admin:accounts_user_add'), data)
        self.assertIn('center', res.context['adminform'].form.errors)
        res = self.client.post(reverse('admin:accounts_user_add'),
                               {**data, 'center': Center.objects.get(slug='nuevo').pk})
        self.assertEqual(res.status_code, 302)
        self.assertTrue(User.objects.get(email='nt@x.com').is_trainer)

    def test_bootstrap_admin_has_a_center(self):
        call_command('bootstrap_admin', email='boot@x.com', stdout=StringIO())
        self.assertEqual(User.objects.get(email='boot@x.com').center, first_center())


class FileTests(CenterTestCase):
    def test_uploads_are_not_public(self):
        for file in (self.a.plan.pdf, self.a.client_user.avatar):
            self.client.logout()
            self.assertEqual(self.client.get(file.url).status_code, 404)
            self.client.force_login(self.a.trainer)
            self.assertEqual(self.client.get(file.url).status_code, 404)

    def test_signed_link_opens_the_pdf_without_session(self):
        url = self.a.api(self.a.client_user).get('/api/v1/plans/').json()[0]['pdf_url']
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
        self.assertEqual(b''.join(res.streaming_content), b'%PDF-1.4 secreto')

    def test_signed_link_expires_and_cannot_be_forged(self):
        url = pdf_url(self.a.plan)
        self.assertEqual(self.client.get(url[:-3] + 'x/').status_code, 404)
        self.assertEqual(self.client.get(f'/planes/archivo/{self.a.plan.pk}/').status_code, 404)
        later = timezone.now() + timedelta(seconds=PDF_MAX_AGE + 5)
        with patch('django.core.signing.time.time', return_value=later.timestamp()):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_avatar_visibility(self):
        url = reverse('accounts:avatar', args=[self.a.client_user.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        other_client = self.a.user('otro', 'cliente')
        for user, status in ((self.a.client_user, 200), (self.a.trainer, 200), (other_client, 404),
                             (self.b.trainer, 404)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, status, user)
