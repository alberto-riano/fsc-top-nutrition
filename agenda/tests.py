from datetime import timedelta
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from django.core import signing
from django.db import connection as db
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bonos.models import Bono, Session
from centers.tests import CenterTestCase
from clients.models import ClientProfile

from . import services
from .models import CalendarSyncJob, GoogleCalendarConnection, PlannedSession
from .views import OAUTH_SALT

KEY = Fernet.generate_key().decode()
GOOGLE = dict(GOOGLE_CLIENT_ID='id', GOOGLE_CLIENT_SECRET='secret', GOOGLE_SYNC_ASYNC=False,
              GOOGLE_TOKEN_ENCRYPTION_KEY=KEY)


def response(status=200, json=None):
    r = MagicMock(status_code=status)
    r.json.return_value = json or {}
    return r


class AgendaTests(CenterTestCase):
    def setUp(self):
        super().setUp()
        self.when = (timezone.localtime() + timedelta(days=2)).replace(hour=18, minute=0, second=0, microsecond=0)
        self.api = self.a.api()

    def plan(self, **extra):
        data = {'clients': [str(self.a.profile.pk)], 'date': self.when.date().isoformat(), 'time': '18:00',
                'duration_minutes': 60, 'notes': 'Pierna'}
        data.update(extra)
        return self.api.post('/api/v1/trainer/planned/', data, format='json')

    def test_plan_shows_in_calendar_without_using_the_bono(self):
        res = self.plan()
        self.assertEqual(res.status_code, 201, res.content)
        self.assertTrue(res.json()['planned'])
        self.assertEqual(self.a.bono.sessions.count(), 1)  # la del World, nada más
        month = self.api.get('/api/v1/trainer/calendar/', {'month': f'{self.when:%Y-%m}'}).json()['sessions']
        planned = [e for e in month if e['planned']]
        self.assertEqual(len(planned), 1)
        self.assertEqual((planned[0]['time'], planned[0]['clients'][0]['id']), ('18:00', str(self.a.profile.pk)))

    def test_done_registers_the_session_and_leaves_the_agenda(self):
        planned_id = self.plan().json()['id']
        res = self.api.post(f'/api/v1/trainer/planned/{planned_id}/done/')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.a.bono.sessions.count(), 2)
        # Aún no había llegado la hora: se apunta ahora, no en el futuro.
        self.assertLessEqual(Session.objects.get(pk=res.json()['sessions'][0]).date, timezone.now())
        self.assertEqual(PlannedSession.objects.get(pk=planned_id).status, 'done')
        self.assertEqual(self.api.post(f'/api/v1/trainer/planned/{planned_id}/done/').status_code, 404)

    def test_done_without_sessions_left_keeps_it_planned(self):
        planned_id = self.plan().json()['id']
        Bono.objects.filter(pk=self.a.bono.pk).update(sessions_total=1)
        res = self.api.post(f'/api/v1/trainer/planned/{planned_id}/done/')
        self.assertEqual(res.status_code, 400)
        self.assertIn('no tiene sesiones', res.json()[0])
        self.assertEqual(PlannedSession.objects.get(pk=planned_id).status, 'planned')

    def test_cancel_and_edit(self):
        planned_id = self.plan().json()['id']
        res = self.api.patch(f'/api/v1/trainer/planned/{planned_id}/', {
            'clients': [str(self.a.profile.pk)], 'date': self.when.date().isoformat(), 'time': '19:30',
            'duration_minutes': 90}, format='json')
        self.assertEqual((res.status_code, res.json()['time'], res.json()['duration_minutes']), (200, '19:30', 90))
        self.assertEqual(self.api.delete(f'/api/v1/trainer/planned/{planned_id}/').status_code, 204)
        self.assertEqual(PlannedSession.objects.get(pk=planned_id).status, 'cancelled')

    def test_validation_and_isolation(self):
        res = self.plan(clients=[str(self.b.profile.pk)])
        self.assertEqual(res.status_code, 400)
        self.assertIn('clients', res.json())
        self.assertEqual(self.plan(time='').json(), {'time': 'Elige la hora.'})
        planned_id = self.plan().json()['id']
        other = self.b.api()
        self.assertEqual(other.get(f'/api/v1/trainer/planned/{planned_id}/').status_code, 404)
        self.assertEqual(other.post(f'/api/v1/trainer/planned/{planned_id}/done/').status_code, 404)

    def test_trainer_without_all_clients_only_plans_his_own(self):
        coach = self.a.user('coach-a', 'admin', first_name='Marta', perm_all_clients=False)
        api = self.a.api(coach)
        res = api.post('/api/v1/trainer/planned/', {
            'clients': [str(self.a.profile.pk)], 'date': self.when.date().isoformat(), 'time': '10:00',
            'trainer': str(self.a.trainer.pk)}, format='json')
        self.assertEqual(res.status_code, 400)
        ClientProfile.objects.filter(pk=self.a.profile.pk).update(trainer=coach)
        res = api.post('/api/v1/trainer/planned/', {
            'clients': [str(self.a.profile.pk)], 'date': self.when.date().isoformat(), 'time': '10:00',
            'trainer': str(self.a.trainer.pk)}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        # No elige entrenador: la sesión es suya aunque mande otro.
        self.assertEqual(PlannedSession.objects.get(pk=res.json()['id']).trainer, coach)

    def test_web_flow(self):
        self.client.force_login(self.a.trainer)
        page = self.client.get(reverse('agenda:create') + f'?dia={self.when.date()}')
        self.assertContains(page, self.a.profile.full_name)
        res = self.client.post(reverse('agenda:create'), {
            'clients': [self.a.profile.pk], 'date': self.when.date().isoformat(), 'time': '18:00',
            'duration_minutes': 45})
        self.assertRedirects(res, reverse('dashboard:calendar') + f'?mes={self.when:%Y-%m}', fetch_redirect_response=False)
        planned = PlannedSession.objects.get()
        self.assertContains(self.client.get(reverse('dashboard:calendar') + f'?mes={self.when:%Y-%m}'), 'Programada')
        self.assertEqual(self.client.get(reverse('agenda:edit', args=[planned.pk])).status_code, 200)
        self.client.post(reverse('agenda:done', args=[planned.pk]))
        self.assertEqual(self.a.bono.sessions.count(), 2)


@override_settings(**GOOGLE)
class GoogleCalendarTests(CenterTestCase):
    def setUp(self):
        super().setUp()
        self.conn = GoogleCalendarConnection.objects.create(
            user=self.a.trainer, is_connected=True, access_token='at', refresh_token='rt',
            token_expiry=timezone.now() + timedelta(hours=1), account_email='coach@gmail.com')
        self.when = timezone.now() + timedelta(days=1)

    def plan(self):
        return services.plan_session(self.a.trainer, [self.a.profile], starts_at=self.when, notes='Lesión de rodilla')

    @patch('agenda.google.requests.request')
    def test_event_follows_the_session(self, request):
        request.return_value = response(200, {'id': 'evt1'})
        with self.captureOnCommitCallbacks(execute=True):
            planned = self.plan()
        method, url = request.call_args.args
        body = request.call_args.kwargs['json']
        self.assertEqual(method, 'POST')
        self.assertIn(self.a.profile.full_name, body['summary'])
        self.assertNotIn('rodilla', body['description'])  # las notas no salen de TraCoach
        planned.refresh_from_db()
        self.assertEqual((planned.google_event_id, planned.google_connection_id), ('evt1', self.conn.connection_id))

        with self.captureOnCommitCallbacks(execute=True):
            services.update_planned(planned, duration_minutes=90)
        self.assertEqual(request.call_args.args[0], 'PUT')

        with self.captureOnCommitCallbacks(execute=True):
            services.complete_planned(planned, self.a.trainer)
        self.assertTrue(request.call_args.kwargs['json']['summary'].startswith('✓'))

    @patch('agenda.google.requests.request')
    def test_cancel_deletes_and_reassign_moves_it(self, request):
        request.return_value = response(200, {'id': 'evt1'})
        with self.captureOnCommitCallbacks(execute=True):
            planned = self.plan()
        coach = self.a.user('coach-a', 'admin')
        request.return_value = response(204)
        with self.captureOnCommitCallbacks(execute=True):
            services.update_planned(planned, trainer=coach)  # Marta no ha conectado Google
        self.assertEqual(request.call_args.args[0], 'DELETE')
        planned.refresh_from_db()
        self.assertEqual(planned.google_event_id, '')

    @patch('agenda.google.requests.post')
    @patch('agenda.google.requests.request')
    def test_revoked_permission_asks_to_reconnect(self, request, post):
        GoogleCalendarConnection.objects.filter(pk=self.conn.pk).update(token_expiry=timezone.now())
        post.return_value = response(400, {'error': 'invalid_grant'})
        with self.captureOnCommitCallbacks(execute=True):
            planned = self.plan()
        request.assert_not_called()
        self.conn.refresh_from_db()
        self.assertEqual((self.conn.is_connected, self.conn.authorization_error), (False, 'reconnect_required'))
        self.assertEqual(CalendarSyncJob.objects.get(planned_session_id=planned.pk).status, 'blocked')
        self.client.force_login(self.a.trainer)
        self.assertContains(self.client.get(reverse('dashboard:calendar')), 'Volver a conectar')

    @patch('agenda.google.requests.request')
    def test_google_down_retries_later(self, request):
        request.return_value = response(503)
        with self.captureOnCommitCallbacks(execute=True):
            planned = self.plan()
        job = CalendarSyncJob.objects.get(planned_session_id=planned.pk)
        self.assertEqual((job.status, job.attempts), ('pending', 1))
        request.return_value = response(200, {'id': 'evt2'})
        CalendarSyncJob.objects.filter(pk=job.pk).update(available_at=timezone.now())
        self.assertEqual(services.process_pending(), 1)
        planned.refresh_from_db()
        self.assertEqual(planned.google_event_id, 'evt2')

    def test_tokens_are_encrypted_at_rest(self):
        with db.cursor() as cursor:
            cursor.execute('SELECT refresh_token FROM agenda_googlecalendarconnection WHERE id = %s', [self.conn.pk])
            stored = cursor.fetchone()[0]
        self.assertTrue(stored.startswith('enc:v1:'))
        self.assertEqual(GoogleCalendarConnection.objects.get(pk=self.conn.pk).refresh_token, 'rt')

    @patch('agenda.google.requests.get')
    @patch('agenda.google.requests.post')
    @patch('agenda.google.requests.request')
    def test_connect_from_the_app_sends_upcoming_sessions(self, request, post, get):
        GoogleCalendarConnection.objects.all().delete()
        planned = self.plan()  # programada antes de conectar
        status = self.a.api().get('/api/v1/trainer/google-calendar/').json()
        self.assertEqual((status['enabled'], status['connected']), (True, False))
        start = self.client.get(status['connect_url'])
        self.assertEqual(start.status_code, 302)
        self.assertIn('accounts.google.com', start['Location'])
        self.assertIn('code_challenge_method=S256', start['Location'])

        post.return_value = response(200, {
            'access_token': 'at2', 'refresh_token': 'rt2', 'expires_in': 3600,
            'scope': 'openid https://www.googleapis.com/auth/calendar.events email'})
        get.return_value = response(200, {'email': 'coach@gmail.com', 'email_verified': True})
        request.return_value = response(200, {'id': 'evt9'})
        state = signing.dumps({'u': str(self.a.trainer.pk), 'cv': 'v' * 64, 'app': True}, salt=OAUTH_SALT)
        with self.captureOnCommitCallbacks(execute=True):
            page = self.client.get(reverse('agenda:google_callback'), {'code': 'c', 'state': state})
        self.assertContains(page, 'Google Calendar conectado')
        planned.refresh_from_db()
        self.assertEqual(planned.google_event_id, 'evt9')
        self.assertEqual(self.a.api().get('/api/v1/trainer/google-calendar/').json()['email'], 'coach@gmail.com')

    @patch('agenda.google.requests.post')
    def test_callback_rejects_missing_scope_and_forged_state(self, post):
        post.return_value = response(200, {'access_token': 'x', 'scope': 'openid email', 'expires_in': 3600})
        state = signing.dumps({'u': str(self.b.trainer.pk), 'cv': 'v' * 64, 'app': True}, salt=OAUTH_SALT)
        page = self.client.get(reverse('agenda:google_callback'), {'code': 'c', 'state': state})
        self.assertContains(page, 'ver y editar eventos')
        self.assertFalse(GoogleCalendarConnection.objects.filter(user=self.b.trainer).exists())
        page = self.client.get(reverse('agenda:google_callback'), {'code': 'c', 'state': 'falso'})
        self.assertFalse(GoogleCalendarConnection.objects.filter(user=self.b.trainer).exists())

    @patch('agenda.google.requests.post')
    def test_disconnect_revokes(self, post):
        post.return_value = response(200)
        self.assertEqual(self.a.api().delete('/api/v1/trainer/google-calendar/').status_code, 204)
        self.assertEqual(post.call_args.args[0], 'https://oauth2.googleapis.com/revoke')
        self.conn.refresh_from_db()
        self.assertEqual((self.conn.is_connected, self.conn.refresh_token), (False, ''))
