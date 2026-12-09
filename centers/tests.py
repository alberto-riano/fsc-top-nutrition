"""
Un centro no puede ver ni tocar nada de otro.

`test_no_route_reaches_another_center` recorre TODAS las rutas con un id en la
URL, así que una vista nueva que se olvide de filtrar por centro la hace fallar.
"""
import json
import tempfile
from datetime import datetime, timedelta
from io import BytesIO, StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import URLPattern, get_resolver, reverse
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from bonos.models import Bono, Session
from clients.models import ClientProfile, PlayerQuestionnaire
from metrics.models import (
    BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, Exercise, StrengthPR,
)
from plans.models import Plan, PlanProduct, Product
from plans.services import PDF_MAX_AGE, pdf_url

from .hours import status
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
        self.trainer = self.user(f'trainer-{slug}', 'admin', is_center_admin=True)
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
        if role == 'cliente':
            extra.setdefault('health_consent_version', '2026-12')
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
                          ('plans:download', self.a.plan), ('plans:product_edit', self.a.product), ('accounts:avatar', self.a.client_user)):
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

        html = self.client.get(reverse('plans:products')).content.decode()
        self.assertIn('Producto a', html)
        self.assertNotIn('Producto b', html)

    def test_product_catalog_on_the_web(self):
        self.client.force_login(self.a.trainer)
        self.client.post(reverse('plans:product_create'), {'name': 'Creatina', 'url': 'https://x.com'})
        new = Product.objects.get(name='Creatina')
        self.assertEqual(new.center, self.a.center)
        res = self.client.post(reverse('plans:product_create'), {'name': 'X', 'url': 'javascript:alert(1)'})
        self.assertIn('url', res.context['form'].errors)
        # El que está en un plan se archiva y se puede recuperar; el otro se borra.
        PlanProduct.objects.create(plan=self.a.plan, product=new)
        for product in (new, self.a.product):
            self.client.post(reverse('plans:product_remove', args=[product.pk]))
        self.assertFalse(Product.objects.filter(pk=self.a.product.pk).exists())
        self.assertFalse(Product.objects.get(pk=new.pk).active)
        self.client.post(reverse('plans:product_restore', args=[new.pk]))
        self.assertTrue(Product.objects.get(pk=new.pk).active)
        self.client.force_login(self.a.client_user)
        self.assertEqual(self.client.get(reverse('plans:products')).status_code, 403)

    def test_nutrition_plan_with_products_on_the_web(self):
        self.client.force_login(self.a.trainer)
        product = self.a.product
        res = self.client.post(reverse('plans:create', args=[self.a.profile.pk]), {
            'plan_type': 'alimentacion', 'title': 'Definición', 'date': '2026-12-01',
            'product': [str(product.pk), str(self.b.product.pk)],  # el de otro centro se ignora
            f'note_{product.pk}': '5 g al día',
        })
        self.assertEqual(res.status_code, 302)
        plan = Plan.objects.get(title='Definición')
        self.assertEqual([(pp.product, pp.note) for pp in plan.plan_products.all()], [(product, '5 g al día')])
        html = self.client.get(reverse('clients:detail', args=[self.a.profile.pk])).content.decode()
        self.assertIn('Productos recomendados', html)
        # Al editar se quitan los que se desmarcan.
        self.client.post(reverse('plans:edit', args=[plan.pk]), {
            'plan_type': 'alimentacion', 'title': 'Definición', 'date': '2026-12-01', 'content': 'Dieta'})
        self.assertFalse(plan.plan_products.exists())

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
        res = api.post('/api/v1/trainer/clients/', {'first_name': 'Eva', 'email': 'eva@x.com'}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(User.objects.get(email='eva@x.com').center, self.a.center)
        self.assertIn('Centro a', res.json()['invite']['message'])
        self.client.force_login(self.b.trainer)
        self.client.post(reverse('clients:create'), {
            'first_name': 'Leo', 'email': 'leo@x.com', 'profile_type': 'completo',
            'start_date': '2026-01-01', 'active': 'on'})
        self.assertEqual(User.objects.get(email='leo@x.com').center, self.b.center)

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
        self.assertRedirects(self.client.get(reverse('dashboard:home')), reverse('platform:centers'))

    def test_superuser_with_center_only_sees_it(self):
        User.objects.filter(pk=self.a.trainer.pk).update(is_superuser=True, is_staff=True)
        res = self.a.api(User.objects.get(pk=self.a.trainer.pk)).get('/api/v1/trainer/clients/')
        self.assertEqual([c['id'] for c in res.json()], [str(self.a.profile.pk)])

    def test_admin_is_only_for_the_platform(self):
        User.objects.filter(pk=self.a.trainer.pk).update(is_staff=True, is_superuser=True)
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


class PanelTests(CenterTestCase):
    """El panel de la plataforma (/plataforma/)."""

    def setUp(self):
        super().setUp()
        self.root = User.objects.create_superuser(username='root', email='root@x.com', password='x')
        self.client.force_login(self.root)
        self.url = reverse('platform:customize', args=[self.a.center.pk])

    def save(self, **data):
        return self.client.post(self.url, {'name': 'Centro a', **data})

    def center(self):
        return Center.objects.get(pk=self.a.center.pk)

    def test_login_lands_on_the_panel(self):
        self.client.logout()
        res = self.client.post(reverse('accounts:login'), {'username': 'root@x.com', 'password': 'x'}, follow=True)
        self.assertEqual(res.redirect_chain[-1][0], reverse('platform:centers'))
        self.assertContains(res, 'Centro a')
        self.assertContains(res, 'Centro b')

    def test_nobody_else_gets_in(self):
        User.objects.filter(pk=self.b.trainer.pk).update(is_superuser=True, is_staff=True)
        pages = [reverse('platform:centers'), reverse('platform:center_create'), self.url,
                 reverse('platform:center', args=[self.a.center.pk]),
                 reverse('platform:trainer_create', args=[self.a.center.pk]),
                 reverse('platform:trainer_invite', args=[self.a.trainer.pk]),
                 reverse('platform:trainer_revoke', args=[self.a.trainer.pk])]
        for who in (self.a.trainer, self.a.client_user, self.b.trainer):
            self.client.force_login(User.objects.get(pk=who.pk))
            for page in pages:
                self.assertEqual(self.client.get(page).status_code, 403, page)
                self.assertEqual(self.client.post(page).status_code, 403, page)
        self.client.logout()
        for page in pages:
            self.assertEqual(self.client.get(page).status_code, 302, page)

    def test_platform_account_does_not_enter_the_app(self):
        res = APIClient().post('/api/v1/auth/login/', {'email': 'root@x.com', 'password': 'x'}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_list_counts(self):
        res = self.client.get(reverse('platform:centers'))
        a = next(c for c in res.context['centers'] if c.slug == 'a')
        self.assertEqual((a.client_count, a.trainer_count, a.recent_sessions), (1, 1, 1))

    def test_new_center_and_its_trainer_can_start(self):
        res = self.client.post(reverse('platform:center_create'), {
            'name': 'Centro A', 'first_name': 'Nuria', 'email': 'Nuria@x.com', 'phone': '600111222'}, follow=True)
        trainer = User.objects.get(email='nuria@x.com')
        self.assertEqual(trainer.center.slug, 'centro-a')
        self.assertContains(res, 'Centro A')
        self.assertIn('wa.me/34600111222', res.context['invite']['whatsapp_url'])
        self.client.logout()
        link = res.context['invite']['url']
        self.client.post(link, {'new_password1': 'Secreta-123-x', 'new_password2': 'Secreta-123-x'})
        html = self.client.get(reverse('clients:list')).content.decode()
        self.assertNotIn('Clientea', html)

    def test_repeated_email_is_rejected_without_leaving_a_center_behind(self):
        res = self.client.post(reverse('platform:center_create'), {
            'name': 'X', 'first_name': 'X', 'email': 'ROOT@x.com'})
        self.assertIn('email', res.context['form'].errors)
        self.assertEqual(Center.objects.count(), 2)

    def test_revoked_trainer_is_out_even_with_an_old_invite(self):
        page = reverse('platform:trainer_invite', args=[self.a.trainer.pk])
        link = self.client.get(page).context['invite']['url']
        session = self.client_class()
        session.force_login(self.a.trainer)
        self.client.post(reverse('platform:trainer_revoke', args=[self.a.trainer.pk]))
        self.assertEqual(session.get(reverse('clients:list')).status_code, 403)
        self.assertEqual(self.client_class().get(link).status_code, 400)

    def test_customization_reaches_web_and_app(self):
        res = self.save(brand_color='#E11D48', tagline='Frase', phone='600', logo=png(), hours_0='9:00-14:00')
        self.assertEqual(res.status_code, 302, getattr(res, 'context', None) and res.context['form'].errors)
        data = self.a.api(User.objects.get(pk=self.a.client_user.pk)).get('/api/v1/me/').json()['center']
        self.assertEqual((data['tagline'], data['phone']), ('Frase', '600'))
        self.assertEqual(data['hours'][0], {'day': 'Lunes', 'range': '09:00–14:00'})
        self.assertEqual(data['hours'][6]['range'], 'Cerrado')
        self.assertTrue(data['theme']['dark']['brand'].startswith('#'))
        self.client.logout()
        logo = self.client.get(data['logo_url'])
        self.assertEqual((logo.status_code, logo['Content-Type']), (200, 'image/png'))
        self.client.force_login(self.a.client_user)
        self.assertContains(self.client.get(reverse('dashboard:home')), '--brand-500: 225 29 72')
        self.client.force_login(self.b.client_user)
        self.assertNotContains(self.client.get(reverse('dashboard:home')), ':root')
        # Un centro sin personalizar lleva los colores de TraCoach.
        other = self.b.api(self.b.client_user).get('/api/v1/me/').json()['center']
        self.assertEqual((other['theme'], other['logo_url'], other['hours']), (None, None, []))

    def test_logo_is_kept_replaced_and_removed(self):
        self.save(logo=png())
        first = self.center().logo.name
        self.save(tagline='otra')
        self.assertEqual(self.center().logo.name, first)
        self.save(remove_logo='on')
        self.assertFalse(self.center().logo)
        self.assertEqual(self.client.get(reverse('center_logo', args=['a'])).status_code, 404)

    def test_bad_data_is_rejected(self):
        svg = SimpleUploadedFile('x.svg', b'<svg onload="alert(1)"/>', content_type='image/svg+xml')
        for field, value in (('logo', svg), ('brand_color', 'red;}'), ('hours_0', 'por la mañana'),
                             ('hours_1', '14:00-10:00'), ('hours_2', '10:00-14:00, 13:00-15:00'),
                             ('website', 'javascript:alert(1)'), ('rating', '7')):
            res = self.save(**{field: value})
            self.assertEqual(res.status_code, 200, field)
            self.assertIn(field, res.context['form'].errors)
        self.assertEqual(self.center().brand_color, '')

    def test_every_palette_color_is_readable(self):
        from .theme import APP_DARK_SURFACE, app_theme, contrast, web_scale
        from .views import PALETTE
        for color in [*PALETTE, '#ffffff', '#000000', '#ffff00', '#00ff00', '#808080']:
            app, web = app_theme(color), web_scale(color)
            self.assertGreaterEqual(contrast(app['dark']['brand'], APP_DARK_SURFACE), 4.5, color)
            self.assertGreaterEqual(contrast(app['light']['brand'], '#ffffff'), 4.5, color)
            self.assertGreaterEqual(contrast(web[600], '#ffffff'), 4.5, color)
            for tone in app.values():
                self.assertGreaterEqual(contrast(tone['brand'], tone['onBrand']), 4.5, color)
                self.assertGreaterEqual(contrast(tone['brand'], tone['brandSoft']), 4.5, color)


class RoleTests(CenterTestCase):
    """Entrenador, quien administra el centro y lo que puede cada uno."""

    def setUp(self):
        super().setUp()
        self.coach = self.a.user('coach-a', 'admin', first_name='Marta')
        self.api = self.a.api(self.coach)
        self.admin = self.a.api()
        self.base = f'/api/v1/trainer/clients/{self.a.profile.pk}/'

    def test_what_a_trainer_cannot_do(self):
        calls = [
            ('post', '/api/v1/trainer/clients/', {'first_name': 'X', 'email': 'x@x.com'}),
            ('post', f'{self.base}bonos/', {'sessions_total': 5}),
            ('patch', f'/api/v1/trainer/bonos/{self.a.bono.pk}/', {'sessions_total': 50}),
            ('delete', f'/api/v1/trainer/bonos/{self.a.bono.pk}/', None),
            ('get', '/api/v1/trainer/center/', None),
            ('post', '/api/v1/trainer/team/', {'first_name': 'X', 'email': 'y@x.com'}),
            ('patch', f'/api/v1/trainer/team/{self.coach.pk}/', {'is_center_admin': True}),
            ('delete', f'/api/v1/trainer/team/{self.a.trainer.pk}/', None),
        ]
        for method, url, data in calls:
            res = getattr(self.api, method)(url, data, format='json')
            self.assertEqual(res.status_code, 403, f'{method} {url}')
        for field, value in (('email', 'otro@x.com'), ('active', False), ('trainer', str(self.coach.pk))):
            res = self.api.patch(self.base, {field: value}, format='json')
            self.assertEqual((res.status_code, list(res.json())), (400, [field]))
        self.client.force_login(self.coach)
        for name, args in (('clients:create', []), ('bonos:create', [self.a.profile.pk]),
                           ('bonos:edit', [self.a.bono.pk]), ('bonos:delete', [self.a.bono.pk]),
                           ('center:team', []), ('center:customize', []), ('center:team_add', []),
                           ('center:team_revoke', [self.a.trainer.pk])):
            self.assertEqual(self.client.post(reverse(name, args=args)).status_code, 403, name)
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403, name)
        # La ficha web tampoco le deja colar lo que no ve en el formulario.
        self.client.post(reverse('clients:edit', args=[self.a.profile.pk]), {
            'first_name': 'Nuevo', 'profile_type': 'completo', 'start_date': '2026-01-01',
            'email': 'hack@x.com', 'initial_password': 'Secreta-123-x'})
        user = User.objects.get(pk=self.a.client_user.pk)
        self.assertEqual((user.first_name, user.email), ('Nuevo', 'client-a'))
        self.assertTrue(user.check_password('x'))
        self.assertTrue(ClientProfile.objects.get(pk=self.a.profile.pk).active)

    def test_prices_are_only_for_who_manages(self):
        self.a.bono.price = 300
        self.a.bono.save()
        self.assertIsNone(self.api.get(f'{self.base}bonos/').json()[0]['price'])
        self.assertEqual(self.admin.get(f'{self.base}bonos/').json()[0]['price'], '300.00')

    def test_what_a_trainer_can_do(self):
        res = self.api.patch(self.base, {'phone': '600', 'goal': 'Correr', 'last_name': 'López', 'sex': 'mujer'}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual((res.json()['phone'], res.json()['goal'], res.json()['last_name']), ('600', 'Correr', 'López'))
        for path, data, obj, field in (
                ('sessions', {'notes': 'ok'}, self.a.session, 'notes'),
                ('metrics/body', {'weight_kg': '71.5'}, self.a.body, 'weight_kg'),
                ('metrics/circumference', {'waist_cm': '79'}, self.a.circumference, 'waist_cm'),
                ('metrics/strength', {'weight_kg': '55'}, self.a.pr, 'weight_kg'),
                ('metrics/endurance', {'value': '12'}, self.a.test, 'value'),
                ('plans', {'title': 'Otro'}, self.a.plan, 'title')):
            url = f'/api/v1/trainer/{path}/{obj.pk}/'
            res = self.api.patch(url, data, format='json')
            self.assertEqual(res.status_code, 200, f'{path} {res.content}')
            obj.refresh_from_db()
            self.assertEqual(str(getattr(obj, field)).rstrip('0').rstrip('.'), str(data[field]).rstrip('0').rstrip('.'))
            self.assertEqual(self.api.delete(url).status_code, 204, path)
            self.assertFalse(type(obj).objects.filter(pk=obj.pk).exists())
        self.assertEqual(self.a.profile.sessions_left, 10)

    def test_bad_corrections_are_rejected(self):
        for path, data, obj in (('metrics/body', {'weight_kg': '-1'}, self.a.body),
                                ('metrics/strength', {'date': '2999-01-01'}, self.a.pr),
                                ('sessions', {'date': '2999-01-01T10:00'}, self.a.session),
                                ('metrics/circumference', {'waist_cm': None}, self.a.circumference)):
            self.assertEqual(self.api.patch(f'/api/v1/trainer/{path}/{obj.pk}/', data, format='json').status_code, 400, path)
        bono = f'/api/v1/trainer/bonos/{self.a.bono.pk}/'
        self.assertEqual(self.admin.delete(bono).status_code, 400)  # tiene sesiones
        Session.objects.create(bono=self.a.bono, date=timezone.now())
        self.assertEqual(self.admin.patch(bono, {'sessions_total': 1}, format='json').status_code, 400)
        self.assertEqual(self.admin.patch(bono, {'archived': True}, format='json').json()['status'], 'archivado')

    def test_group_session_is_all_or_nothing_and_can_be_undone(self):
        other = ClientProfile.objects.create(user=self.a.user('c2', 'cliente', first_name='Leo'), profile_type='completo')
        both = {'clients': [str(self.a.profile.pk), str(other.pk)], 'notes': 'Pierna'}
        res = self.api.post('/api/v1/trainer/sessions/', both, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('Leo', res.json()[0])
        self.assertEqual(self.a.profile.sessions_left, 9)
        Bono.objects.create(client=other, sessions_total=3)
        res = self.api.post('/api/v1/trainer/sessions/', both, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        ids = res.json()['sessions']
        made = Session.objects.filter(pk__in=ids)
        self.assertEqual({s.trainer for s in made}, {self.coach})
        self.assertEqual(len({s.group for s in made}), 1)
        self.assertEqual((self.a.profile.sessions_left, other.sessions_left), (8, 2))
        today = self.api.get('/api/v1/trainer/today/').json()
        self.assertEqual({s['trainer_name'] for s in today['sessions'] if s['id'] in ids}, {'Marta'})
        # Otro centro no puede ni marcar a estos clientes ni deshacer.
        stranger = self.b.api()
        self.assertEqual(stranger.post('/api/v1/trainer/sessions/', both, format='json').status_code, 400)
        stranger.post('/api/v1/trainer/sessions/undo/', {'sessions': ids}, format='json')
        self.assertEqual(Session.objects.filter(pk__in=ids).count(), 2)
        self.api.post('/api/v1/trainer/sessions/undo/', {'sessions': ids}, format='json')
        self.assertEqual((self.a.profile.sessions_left, other.sessions_left), (9, 3))
        for bad in ([], ['x'], 'x', None):
            self.assertEqual(self.api.post('/api/v1/trainer/sessions/undo/', {'sessions': bad}, format='json').status_code, 400)

    def test_single_session_keeps_who_gave_it(self):
        res = self.api.post(f'{self.base}sessions/mark/', {}, format='json')
        session = Session.objects.get(pk=res.json()['session'])
        self.assertEqual((session.trainer, session.group), (self.coach, None))

    def test_team_from_the_app(self):
        res = self.admin.post('/api/v1/trainer/team/', {
            'first_name': 'Nico', 'email': 'Nico@x.com', 'phone': '600111222'}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        nico = User.objects.get(email='nico@x.com')
        self.assertEqual((nico.center, nico.is_manager), (self.a.center, False))
        self.assertIn('/app/', res.json()['invite']['message'])
        url = f'/api/v1/trainer/team/{nico.pk}/'
        self.assertTrue(self.admin.patch(url, {'is_center_admin': True}, format='json').json()['is_manager'])
        self.admin.patch(self.base, {'trainer': str(self.coach.pk)}, format='json')
        self.assertEqual(self.admin.get(self.base).json()['trainer_name'], 'Marta')
        self.assertEqual(self.admin.delete(f'/api/v1/trainer/team/{self.coach.pk}/').status_code, 204)
        self.coach.refresh_from_db()
        self.assertFalse(self.coach.is_active)
        self.assertIsNone(ClientProfile.objects.get(pk=self.a.profile.pk).trainer)
        # Ni uno mismo, ni Trackaria, ni otro centro.
        root = self.a.user('soporte', 'admin', is_superuser=True)
        for who in (self.a.trainer, root):
            self.assertEqual(self.admin.delete(f'/api/v1/trainer/team/{who.pk}/').status_code, 400)
        self.assertEqual(self.admin.delete(f'/api/v1/trainer/team/{self.b.trainer.pk}/').status_code, 404)
        res = self.admin.patch(self.base, {'trainer': str(self.b.trainer.pk)}, format='json')
        self.assertEqual(res.status_code, 400)

    def grant(self, **perms):
        for name, value in perms.items():
            setattr(self.coach, f'perm_{name}', value)
        self.coach.save()

    def test_permissions_open_what_a_trainer_can_do(self):
        self.grant(add_clients=True, client_access=True, bonos=True)
        res = self.api.post('/api/v1/trainer/clients/', {'first_name': 'X', 'email': 'x@x.com'}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.api.patch(self.base, {'active': False}, format='json').status_code, 200)
        self.assertEqual(self.api.post(f'{self.base}bonos/', {'sessions_total': 5}, format='json').status_code, 201)
        self.assertIsNotNone(self.api.get(f'{self.base}bonos/').json()[0]['price'] or 0)
        self.assertTrue(self.api.get('/api/v1/me/').json()['permissions']['bonos'])
        self.assertEqual(self.api.get('/api/v1/trainer/center/').status_code, 403)  # sigue sin administrar

    def test_without_products_only_reads_them(self):
        self.grant(products=False)
        self.assertEqual(self.api.get('/api/v1/trainer/products/').status_code, 200)
        res = self.api.post('/api/v1/trainer/products/', {'name': 'Creatina'}, format='json')
        self.assertEqual(res.status_code, 403)
        self.client.force_login(self.coach)
        self.assertEqual(self.client.get(reverse('plans:product_create')).status_code, 403)

    def test_only_own_clients(self):
        self.grant(all_clients=False)
        self.assertEqual(len(self.api.get('/api/v1/trainer/clients/').json()), 0)
        self.assertEqual(self.api.get(self.base).status_code, 404)
        self.a.profile.trainer = self.coach
        self.a.profile.save()
        self.assertEqual(self.api.get(self.base).status_code, 200)

    def test_manager_changes_permissions(self):
        url = f'/api/v1/trainer/team/{self.coach.pk}/'
        res = self.admin.patch(url, {'permissions': {'bonos': True, 'products': False}}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual((res.json()['permissions']['bonos'], res.json()['permissions']['products']), (True, False))
        self.assertEqual(self.admin.patch(url, {'permissions': {'volar': True}}, format='json').status_code, 400)
        res = self.admin.post('/api/v1/trainer/team/', {
            'first_name': 'Sebas', 'email': 's@x.com', 'permissions': {'add_clients': True}}, format='json')
        self.assertTrue(User.objects.get(email='s@x.com').perm_add_clients)

    def test_role_and_permissions_from_the_web(self):
        self.client.force_login(self.a.trainer)
        url = reverse('center:team_role', args=[self.coach.pk])
        self.assertContains(self.client.get(url), 'Entrena y administra')
        res = self.client.post(url, {'role': 'trainer', 'perm_add_clients': 'on', 'perm_all_clients': 'on'})
        self.assertRedirects(res, reverse('center:team'))
        self.coach.refresh_from_db()
        self.assertEqual((self.coach.perm_add_clients, self.coach.perm_products, self.coach.is_manager),
                         (True, False, False))
        self.client.post(url, {'role': 'admin'})
        self.coach.refresh_from_db()
        self.assertTrue(self.coach.is_manager)
        res = self.client.post(reverse('center:team_add'), {
            'first_name': 'Sebas', 'email': 'sebas@x.com', 'role': 'trainer', 'perm_bonos': 'on'})
        sebas = User.objects.get(email='sebas@x.com')
        self.assertEqual((sebas.perm_bonos, sebas.perm_add_clients, sebas.is_center_admin), (True, False, False))

    def test_team_and_branding_from_the_web(self):
        self.client.force_login(self.a.trainer)
        self.assertContains(self.client.get(reverse('center:team')), 'Marta')
        res = self.client.post(reverse('center:team_add'), {'first_name': 'Nico', 'email': 'n@x.com'}, follow=True)
        self.assertContains(res, 'Invitación de Nico')
        self.client.post(reverse('center:team_admin', args=[self.coach.pk]), {'admin': '1'})
        self.coach.refresh_from_db()
        self.assertTrue(self.coach.is_manager)
        self.assertEqual(self.client.post(reverse('center:team_revoke', args=[self.b.trainer.pk])).status_code, 404)
        self.assertContains(self.client.get(reverse('center:customize')), 'Vista previa')
        self.client.post(reverse('center:customize'), {'name': 'Centro nuevo', 'brand_color': '#e11d48'})
        self.a.center.refresh_from_db()
        self.assertEqual((self.a.center.name, self.a.center.brand_color), ('Centro nuevo', '#e11d48'))

    def test_summary_counts_the_month(self):
        Bono.objects.create(client=self.a.profile, sessions_total=5, price=100)
        data = self.admin.get('/api/v1/trainer/center/').json()
        self.assertEqual((data['active_clients'], data['bonos_month'], float(data['income_month'])), (1, 2, 100.0))

    def test_today_points_out_who_needs_attention(self):
        Session.objects.filter(pk=self.a.session.pk).update(date=timezone.now() - timedelta(days=30))
        self.a.bono.sessions_total = 2
        self.a.bono.save()
        data = self.api.get('/api/v1/trainer/today/').json()
        self.assertEqual([r['sessions_left'] for r in data['renew']], [1])
        self.assertEqual([r['days'] for r in data['idle']], [30])
        self.assertEqual(data['sessions'], [])

    def test_app_page_shows_the_stores(self):
        self.assertContains(self.client.get('/app/'), 'muy pronto')
        with override_settings(APP_IOS_URL='https://apps.apple.com/app/id1'):
            self.assertContains(self.client.get('/app/'), 'https://apps.apple.com/app/id1')


class OpenStatusTests(SimpleTestCase):
    def test_status(self):
        hours = ['10:30–14:30, 17:00–21:00'] * 5 + ['', '']
        for day, hour, expected in ((30, 11, 'Abierto · cierra a las 14:30'), (30, 15, 'Cerrado · abre a las 17:00'),
                                    (30, 22, 'Cerrado · abre mañana a las 10:30'),
                                    (28, 12, 'Cerrado · abre el lunes a las 10:30')):
            self.assertEqual(status(hours, datetime(2026, 11, day, hour))['label'], expected)
        self.assertIsNone(status([], datetime(2026, 11, 30)))


class DemoFeedbackTests(CenterTestCase):
    """Invitación de un solo enlace, cuestionario del futbolista, pruebas y calendario."""

    def test_new_client_without_password_goes_straight_to_the_invite(self):
        self.client.force_login(self.a.trainer)
        res = self.client.post(reverse('clients:create'), {
            'first_name': 'Ana', 'last_name': 'Ruiz', 'email': 'ana@x.com', 'phone': '600111222',
            'profile_type': 'completo', 'start_date': '2026-12-09'})
        ana = ClientProfile.objects.get(user__email='ana@x.com')
        self.assertRedirects(res, reverse('clients:invite_link', args=[ana.pk]) + '?nuevo=1')
        html = self.client.get(res.url).content.decode()
        self.assertIn('¡Ana ya tiene su cuenta!', html)
        self.assertIn('Copiar mensaje', html)
        self.assertIn('elegir tu contraseña y descargar la app', html)

    def test_invite_leads_to_the_app_download(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        user = self.a.client_user
        user.set_unusable_password()
        user.save()
        url = reverse('accounts:accept_invite', args=[
            urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)])
        res = self.client.post(url, {'new_password1': 'Cl4ve-segura!', 'new_password2': 'Cl4ve-segura!',
                                     'health_consent': 'on'})
        self.assertRedirects(res, reverse('accounts:welcome'))
        self.assertContains(self.client.get(res.url), 'Tu cuenta ya está activa')

    def test_football_player_fills_the_questionnaire_first(self):
        profile = self.a.profile
        profile.profile_type = 'futbolista'
        profile.save()
        self.client.force_login(self.a.client_user)
        self.assertRedirects(self.client.get(reverse('dashboard:home')), reverse('dashboard:my_questionnaire'))
        api = self.a.api(self.a.client_user)
        self.assertTrue(api.get('/api/v1/me/').json()['needs_questionnaire'])
        data = api.get('/api/v1/me/questionnaire/').json()
        self.assertTrue(data['first_time'])
        fields = {f['name']: f for s in data['sections'] for f in s['fields']}
        self.assertEqual(fields['dominant_foot']['kind'], 'choice')
        self.assertEqual(fields['goal_faster']['kind'], 'bool')
        self.assertEqual(fields['wake_time']['kind'], 'time')
        res = api.put('/api/v1/me/questionnaire/', {'answers': {
            'team': 'Alevín A', 'dominant_foot': 'izquierdo', 'wake_time': '07:30', 'height_cm': '150',
            'goal_faster': True, 'sleep_hours': None}}, format='json')
        self.assertEqual(res.status_code, 204, res.content)
        q = PlayerQuestionnaire.objects.get(client=profile)
        self.assertEqual((q.team, q.dominant_foot, q.height_cm, q.goal_faster), ('Alevín A', 'izquierdo', 150, True))
        self.a.client_user.refresh_from_db()  # como en una petición nueva
        self.assertFalse(api.get('/api/v1/me/').json()['needs_questionnaire'])
        self.assertEqual(self.client.get(reverse('dashboard:home')).status_code, 200)
        # Los que no son futbolistas no tienen cuestionario.
        self.assertEqual(self.b.api(self.b.client_user).get('/api/v1/me/questionnaire/').status_code, 404)

    def test_trainer_manages_physical_tests(self):
        api = self.a.api()
        res = api.post('/api/v1/trainer/test-types/', {'name': 'CMJ', 'unit': 'centimetros'}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual((res.json()['unit_short'], res.json()['own']), ('cm', True))
        self.assertEqual(api.post('/api/v1/trainer/test-types/', {'name': 'plancha', 'unit': 'segundos'},
                                  format='json').status_code, 400)  # ya existe la común
        data = api.get('/api/v1/trainer/test-types/').json()
        names = {t['name'] for t in data['tests']}
        self.assertIn('CMJ', names)
        self.assertNotIn(cmj := res.json()['id'], {t['id'] for t in self.b.api().get('/api/v1/trainer/test-types/').json()['tests']})
        self.assertIn('kilos', {u['value'] for u in data['units']})
        self.assertEqual(api.patch(f'/api/v1/trainer/test-types/{cmj}/', {'lower_is_better': True},
                                   format='json').json()['lower_is_better'], True)
        self.assertEqual(self.b.api().delete(f'/api/v1/trainer/test-types/{cmj}/').status_code, 404)
        self.assertEqual(api.delete(f'/api/v1/trainer/test-types/{self.a.test_type.pk}/').status_code, 400)  # con resultados
        self.assertEqual(api.delete(f'/api/v1/trainer/test-types/{cmj}/').status_code, 204)
        # En la web
        self.client.force_login(self.a.trainer)
        self.client.post(reverse('metrics:test_type_create'), {'name': 'Salto horizontal', 'unit': 'centimetros'})
        self.assertContains(self.client.get(reverse('metrics:test_types')), 'Salto horizontal')

    def test_calendar_shows_the_center_sessions(self):
        sessions = self.a.api().get('/api/v1/trainer/calendar/').json()['sessions']
        self.assertEqual([s['clients'][0]['name'] for s in sessions], [self.a.profile.full_name])
        self.client.force_login(self.a.trainer)
        html = self.client.get(reverse('dashboard:calendar')).content.decode()
        self.assertIn(self.a.profile.full_name, html)
        self.assertNotIn(self.b.profile.full_name, html)
        self.assertEqual(self.a.api().get('/api/v1/trainer/calendar/?month=2020-01').json()['sessions'], [])
