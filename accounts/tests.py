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
