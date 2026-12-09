from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from centers.testing import make_center

User = get_user_model()


class EmailLoginTests(TestCase):
    def test_email_is_normalized_lowercase(self):
        user = User.objects.create_user(center=make_center(), username='u1', email='MiXeD@Example.COM', password='x', role='cliente')
        user.refresh_from_db()
        self.assertEqual(user.email, 'mixed@example.com')

    def test_login_by_email_case_insensitive(self):
        User.objects.create_user(center=make_center(), username='u2', email='trainer@tracoach.com', password='secret123', role='admin')
        ok = self.client.login(username='TRAINER@tracoach.com', password='secret123')
        self.assertTrue(ok)

    def test_the_internal_username_does_not_log_in(self):
        User.objects.create_user(center=make_center(), username='admin', email='a@x.com', password='secret123', role='admin')
        self.assertFalse(self.client.login(username='admin', password='secret123'))
        resp = self.client.post(reverse('accounts:login'), {'username': 'A@x.com', 'password': 'secret123'})
        self.assertRedirects(resp, reverse('dashboard:home'))

    def test_password_reset_reaches_a_client(self):
        User.objects.create_user(center=make_center(), username='c', email='c@x.com', password='secret123')
        self.client.post(reverse('accounts:password_reset'), {'email': 'C@x.com'})
        self.assertEqual(mail.outbox[0].to, ['c@x.com'])

    def test_role_helpers(self):
        trainer = User.objects.create_user(center=make_center(), username='t', email='t@t.com', password='x', role='admin')
        client_user = User.objects.create_user(center=make_center(), username='c', email='c@c.com', password='x', role='cliente')
        self.assertTrue(trainer.is_trainer)
        self.assertFalse(trainer.is_client)
        self.assertTrue(client_user.is_client)
        self.assertFalse(client_user.is_trainer)


class ProfileAccessTests(TestCase):
    def test_profile_requires_login(self):
        resp = self.client.get(reverse('accounts:profile'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('accounts:login'), resp.url)


class LegalTests(TestCase):
    def test_legal_texts_live_on_the_product_site(self):
        for name, page in (('privacy', 'privacidad'), ('terms', 'terminos')):
            resp = self.client.get(reverse(name))
            self.assertRedirects(resp, f'https://www.trackaria.com/coach/{page}/', fetch_redirect_response=False)


class HealthConsentTests(TestCase):
    def setUp(self):
        from clients.models import ClientProfile
        center = make_center()
        self.user = User.objects.create_user(center=center, username='c', email='c@x.com', password='secret123')
        self.profile = ClientProfile.objects.create(user=self.user)

    def test_web_asks_a_client_before_anything_else(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse('dashboard:home'))
        self.assertRedirects(resp, f"{reverse('accounts:consent')}?next=/", fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('accounts:consent')), 'Doy mi consentimiento')
        self.client.post(f"{reverse('accounts:consent')}?next=/", {'accept': '1'})
        self.user.refresh_from_db()
        self.assertEqual((self.user.health_consent_version, self.user.health_consent_guardian), ('2026-12', False))
        self.assertEqual(self.client.get(reverse('dashboard:home')).status_code, 200)
        self.client.post(reverse('accounts:consent'), {'action': 'withdraw'})
        self.assertEqual(self.client.get(reverse('dashboard:home')).status_code, 302)

    def test_trainers_are_not_asked(self):
        trainer = User.objects.create_user(center=self.user.center, username='t', email='t@x.com', password='x', role='admin')
        self.client.force_login(trainer)
        self.assertEqual(self.client.get(reverse('dashboard:home')).status_code, 200)

    def test_app_gives_and_withdraws_it(self):
        from rest_framework.test import APIClient
        api = APIClient()
        api.force_authenticate(self.user)
        self.assertTrue(api.get('/api/v1/me/').json()['consent']['required'])
        self.assertFalse(api.post('/api/v1/me/consent/').json()['consent']['required'])
        self.assertTrue(api.delete('/api/v1/me/consent/').json()['consent']['required'])

    def test_a_minor_needs_their_guardian(self):
        self.profile.profile_type = 'futbolista'
        self.profile.save()
        from rest_framework.test import APIClient
        api = APIClient()
        api.force_authenticate(self.user)
        self.assertIn('tutor legal', api.get('/api/v1/me/').json()['consent']['accept'])
        api.post('/api/v1/me/consent/')
        self.user.refresh_from_db()
        self.assertTrue(self.user.health_consent_guardian)

    def test_invitation_asks_for_it_with_the_password(self):
        from clients.services import invitation_url
        from django.test import RequestFactory
        self.user.set_unusable_password()
        self.user.is_active = False
        self.user.save()
        link = invitation_url(RequestFactory().get('/'), self.user).split('testserver')[1]
        data = {'new_password1': 'Entrena-2026!', 'new_password2': 'Entrena-2026!'}
        resp = self.client.post(link, data)
        self.assertIn('health_consent', resp.context['form'].errors)
        self.client.post(link, {**data, 'health_consent': 'on'})
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active and self.user.health_consent_at)


class SimplePasswordTests(TestCase):
    """Un centro puede aceptar cualquier contraseña; a quien entra con una sencilla se le avisa."""

    def setUp(self):
        from rest_framework.test import APIClient
        self.center = make_center()
        self.manager = User.objects.create_user(
            center=self.center, username='m', email='m@x.com', password='Clave-Larga-2026', role='admin',
            is_center_admin=True)
        self.api = APIClient()
        self.api.force_authenticate(self.manager)

    def relax(self, value=True):
        self.center.simple_passwords = value
        self.center.save(update_fields=['simple_passwords'])

    def new_client(self, password):
        return self.api.post('/api/v1/trainer/clients/', {
            'first_name': 'Fer', 'email': 'fer@x.com', 'password': password}, format='json')

    def test_normal_center_rejects_a_short_password(self):
        resp = self.new_client('fer')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('password', resp.data)

    def test_simple_center_accepts_any_and_marks_it_weak(self):
        self.relax()
        self.assertEqual(self.new_client('fer').status_code, 201)
        fer = User.objects.get(email='fer@x.com')
        self.assertTrue(fer.check_password('fer'))
        self.assertTrue(fer.password_weak)

    def test_a_strong_password_is_not_weak(self):
        self.relax()
        self.new_client('Otra-Clave-Larga-77')
        self.assertFalse(User.objects.get(email='fer@x.com').password_weak)

    def test_login_remembers_if_it_is_weak(self):
        from rest_framework.test import APIClient
        self.relax()
        self.new_client('fer')
        User.objects.filter(email='fer@x.com').update(password_weak=False)  # cuentas de antes del cambio
        anon = APIClient()
        token = anon.post('/api/v1/auth/login/', {'email': 'fer@x.com', 'password': 'fer'}, format='json').data
        anon.credentials(HTTP_AUTHORIZATION=f'Bearer {token["access"]}')
        self.assertTrue(anon.get('/api/v1/me/').data['password_weak'])

    def test_change_password_from_the_app(self):
        url = '/api/v1/me/password/'
        bad = self.api.post(url, {'current_password': 'nope', 'new_password': 'Nueva-Clave-99'}, format='json')
        self.assertEqual(bad.status_code, 400)
        short = self.api.post(url, {'current_password': 'Clave-Larga-2026', 'new_password': 'abc'}, format='json')
        self.assertIn('new_password', short.data)
        self.relax()
        ok = self.api.post(url, {'current_password': 'Clave-Larga-2026', 'new_password': 'abc'}, format='json')
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.data['password_weak'])
        self.manager.refresh_from_db()
        self.assertTrue(self.manager.check_password('abc'))

    def test_trainer_with_a_password_needs_no_invite(self):
        self.relax()
        resp = self.api.post('/api/v1/trainer/team/', {
            'first_name': 'Sebas', 'email': 'sebas@x.com', 'password': 'sebas'}, format='json')
        self.assertEqual(resp.status_code, 201)
        self.assertIsNone(resp.data['invite'])
        self.assertTrue(self.client.login(username='sebas@x.com', password='sebas'))

    def test_trainer_without_a_password_gets_the_invite(self):
        resp = self.api.post('/api/v1/trainer/team/', {'first_name': 'Sebas', 'email': 'sebas@x.com'}, format='json')
        self.assertIsNotNone(resp.data['invite'])
        self.assertFalse(User.objects.get(email='sebas@x.com').is_active)

    def test_web_team_form_follows_the_center(self):
        self.client.force_login(self.manager)
        data = {'first_name': 'Sebas', 'email': 'sebas@x.com', 'password': 'sebas'}
        resp = self.client.post(reverse('center:team_add'), data)
        self.assertEqual(resp.status_code, 200)  # rechazada: el centro pide contraseñas normales
        self.relax()
        resp = self.client.post(reverse('center:team_add'), data)
        self.assertRedirects(resp, reverse('center:team'))
        self.assertTrue(User.objects.get(email='sebas@x.com').is_active)

    def test_platform_creates_a_center_with_simple_passwords(self):
        boss = User.objects.create_superuser(username='p', email='p@x.com', password='Clave-Larga-2026')
        self.client.force_login(boss)
        resp = self.client.post(reverse('platform:center_create'), {
            'name': 'Box Norte', 'first_name': 'Fer', 'email': 'fer@x.com',
            'simple_passwords': 'on', 'password': 'fer'})
        fer = User.objects.get(email='fer@x.com')
        self.assertRedirects(resp, reverse('platform:center', args=[fer.center_id]))
        self.assertTrue(fer.center.simple_passwords)
        self.assertTrue(fer.is_center_admin and fer.is_active)

    def test_invite_accepts_a_simple_password_in_a_simple_center(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        self.relax()
        sebas = User.objects.create_user(center=self.center, username='s', email='s@x.com', role='admin')
        sebas.set_unusable_password()
        sebas.save()
        url = reverse('accounts:accept_invite', args=[
            urlsafe_base64_encode(force_bytes(sebas.pk)), default_token_generator.make_token(sebas)])
        self.client.post(url, {'new_password1': 'seb', 'new_password2': 'seb'})
        sebas.refresh_from_db()
        self.assertTrue(sebas.check_password('seb'))

    def test_web_login_warns_about_a_weak_password(self):
        self.relax()
        self.new_client('fer')
        resp = self.client.post(reverse('accounts:login'), {'username': 'fer@x.com', 'password': 'fer'}, follow=True)
        self.assertContains(resp, 'Tu contraseña es muy sencilla')
        self.client.logout()
        resp = self.client.post(reverse('accounts:login'), {'username': 'fer@x.com', 'password': 'fer'}, follow=True)
        self.assertNotContains(resp, 'Tu contraseña es muy sencilla')  # solo una vez

    def test_the_app_warns_once(self):
        self.relax()
        self.manager.set_password('abc')
        self.manager.save()
        self.assertTrue(self.api.get('/api/v1/me/').data['warn_weak_password'])
        self.assertEqual(self.api.post('/api/v1/me/password/warned/').status_code, 204)
        self.assertFalse(self.api.get('/api/v1/me/').data['warn_weak_password'])
        self.manager.refresh_from_db()
        self.manager.set_password('xyz')  # otra contraseña sencilla: se avisa de nuevo
        self.assertTrue(self.manager.warn_weak_password)

    def test_set_a_member_password_from_the_invite_page(self):
        sebas = User.objects.create_user(center=self.center, username='s', email='s@x.com', role='admin',
                                         is_active=False)
        sebas.set_unusable_password()
        sebas.save()
        self.client.force_login(self.manager)
        url = reverse('center:team_invite', args=[sebas.pk])
        self.assertContains(self.client.get(url), 'O ponle tú la contraseña')
        self.assertEqual(self.client.post(url, {'password': 'seb'}).status_code, 200)  # muy corta aquí
        self.relax()
        self.assertRedirects(self.client.post(url, {'password': 'seb'}), reverse('center:team'))
        sebas.refresh_from_db()
        self.assertTrue(sebas.is_active and sebas.check_password('seb') and sebas.password_weak)

    def test_platform_sets_a_trainer_password(self):
        boss = User.objects.create_superuser(username='p', email='p@x.com', password='Clave-Larga-2026')
        self.client.force_login(boss)
        url = reverse('platform:trainer_invite', args=[self.manager.pk])
        resp = self.client.post(url, {'password': 'Otra-Clave-Muy-Larga-1'})
        self.assertRedirects(resp, reverse('platform:center', args=[self.center.pk]))
        self.manager.refresh_from_db()
        self.assertTrue(self.manager.check_password('Otra-Clave-Muy-Larga-1'))
        self.assertContains(self.client.get(reverse('platform:center', args=[self.center.pk])), 'm@x.com')
