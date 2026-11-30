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
