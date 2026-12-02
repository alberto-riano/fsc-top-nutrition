"""
Un centro con vida: equipo, clientes con meses de historial y el día de hoy.

Para las capturas de las tiendas y para la cuenta del revisor de Apple, que
tienen que enseñar algo que parezca un centro de verdad y no «ana / ana».

Todo es inventado. Los emails son de example.com (reservado, nunca llega un
correo) y las cuentas se crean SIN contraseña: cada una se activa con su
enlace de invitación, que el comando imprime al acabar.

    python manage.py seed_showcase --center fsc-top-nutrition --base-url https://coach.trackaria.com
    python manage.py seed_showcase --create "Norte Training Club"        # un centro nuevo
    python manage.py seed_showcase --center norte-training-club --reset  # rehacerlo

`--reset` borra solo lo que creó este comando (los emails de example.com de
la lista de abajo) y lo vuelve a crear con las fechas de hoy.
"""
import random
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import consent
from bonos.models import Bono, Session
from centers.models import Center
from centers.services import unique_slug
from clients.models import ClientProfile
from metrics.models import (BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType,
                            Exercise, StrengthPR)
from plans.models import Plan, PlanProduct, Product

User = get_user_model()
DOMAIN = 'example.com'

TEAM = [
    # nombre, apellidos, email, administra
    ('Javier', 'Ortega', 'javier.ortega', True),
    ('Marta', 'Gil', 'marta.gil', False),
    ('Dani', 'Romero', 'dani.romero', False),
]

# nombre, apellidos, email, perfil, sexo, entrenador (índice en TEAM), meses con nosotros,
# sesiones por semana, sesiones que le quedan en el bono actual, bonos en cola, días desde la última
CLIENTS = [
    ('Lucía', 'Fernández', 'lucia.fernandez', 'completo', 'mujer', 0, 7, 3, 3, 1, 1),
    ('Pablo', 'Moreno', 'pablo.moreno', 'completo', 'hombre', 1, 5, 2, 6, 0, 0),
    ('Irene', 'Castro', 'irene.castro', 'completo', 'mujer', 1, 9, 3, 4, 0, 0),
    ('Sergio', 'Navarro', 'sergio.navarro', 'basico', 'hombre', 1, 3, 2, 8, 0, 0),
    ('Elena', 'Ruiz', 'elena.ruiz', 'completo', 'mujer', 0, 12, 2, 1, 0, 2),
    ('Álvaro', 'Prieto', 'alvaro.prieto', 'completo', 'hombre', 0, 4, 3, 2, 0, 1),
    ('Carmen', 'Vidal', 'carmen.vidal', 'basico', 'mujer', 2, 6, 2, 5, 0, 3),
    ('Hugo', 'Sanz', 'hugo.sanz', 'futbolista', 'hombre', 2, 5, 2, 7, 0, 2),
    ('Nerea', 'Molina', 'nerea.molina', 'completo', 'mujer', 2, 8, 2, 9, 0, 1),
    ('Raúl', 'Iglesias', 'raul.iglesias', 'completo', 'hombre', 0, 10, 2, 6, 1, 0),
    ('Sofía', 'Méndez', 'sofia.mendez', 'basico', 'mujer', 1, 2, 2, 7, 0, 4),
    ('Marcos', 'Herrera', 'marcos.herrera', 'completo', 'hombre', 2, 7, 1, 4, 0, 26),
    ('Laura', 'Domínguez', 'laura.dominguez', 'completo', 'mujer', 0, 14, 3, 5, 0, 0),
]

GOALS = {
    'lucia.fernandez': 'Perder grasa sin perder fuerza y llegar a la boda en septiembre.',
    'pablo.moreno': 'Ganar masa muscular y corregir la postura.',
    'irene.castro': 'Preparar la Behobia en noviembre.',
    'elena.ruiz': 'Volver a correr sin dolor de rodilla.',
    'hugo.sanz': 'Ganar velocidad y no lesionarse esta temporada.',
    'laura.dominguez': 'Fuerza y salud: entrenar para estar bien.',
}

PRODUCTS = [
    ('Creatina monohidrato', 'HSN', 'Fuerza y recuperación', 'https://www.hsnstore.com'),
    ('Whey Isolate', 'Myprotein', 'Proteína después de entrenar', 'https://www.myprotein.es'),
    ('Omega 3', 'Prozis', 'Salud cardiovascular', 'https://www.prozis.com'),
]

ROUTINE = """Día A · Pierna
Sentadilla 4×6 · Hip thrust 4×8 · Zancada búlgara 3×10 · Plancha 3×45 s

Día B · Torso
Press banca 4×6 · Remo con barra 4×8 · Press militar 3×8 · Dominadas asistidas 3×8

Día C · Full body
Peso muerto 4×5 · Press inclinado 3×10 · Remo en polea 3×12 · Circuito metabólico 12 min"""

DIET = """Desayuno · avena con yogur griego, fruta y nueces
Comida · arroz o patata, proteína (pollo, pescado o legumbre) y verdura
Merienda · tostada integral con aguacate y pavo
Cena · tortilla o pescado con ensalada

2 litros de agua al día. Un día libre a la semana, sin culpa."""

HOURS = [time(7, 30), time(8, 30), time(9, 0), time(10, 0), time(13, 30), time(18, 0), time(19, 0), time(20, 0)]


class Command(BaseCommand):
    help = 'Crea un centro de demostración creíble (equipo, clientes, historial y el día de hoy).'

    def add_arguments(self, parser):
        parser.add_argument('--center', help='Identificador (slug) del centro donde crearlo.')
        parser.add_argument('--create', help='Crea un centro nuevo con este nombre.')
        parser.add_argument('--reset', action='store_true', help='Borra antes lo que creó este comando.')
        parser.add_argument('--base-url', default='http://localhost:8000',
                            help='Para imprimir los enlaces de invitación.')
        parser.add_argument('--local-password',
                            help='Solo en local: pone esta contraseña a todas las cuentas, para hacer capturas.')

    def handle(self, *args, **opts):
        from django.conf import settings
        if opts['local_password'] and not settings.DEBUG:
            raise CommandError('--local-password solo se puede usar en local (DEBUG).')
        if bool(opts['center']) == bool(opts['create']):
            raise CommandError('Indica --center <slug> o --create "<nombre>".')
        if opts['create']:
            center = Center(name=opts['create'], slug=unique_slug(opts['create']))
        else:
            center = Center.objects.filter(slug=opts['center']).first()
            if center is None:
                raise CommandError(f'No existe el centro «{opts["center"]}».')

        emails = [f'{e}@{DOMAIN}' for *_, e, _ in TEAM] + [f'{c[2]}@{DOMAIN}' for c in CLIENTS]
        existing = User.objects.filter(email__in=emails)
        if existing.exclude(center_id=center.pk).exists():
            raise CommandError('Estas cuentas de demostración ya existen en otro centro.')
        if existing.exists() and not opts['reset']:
            raise CommandError('Ya están creadas. Usa --reset para rehacerlas con las fechas de hoy.')

        random.seed(7)
        with transaction.atomic():
            if center._state.adding:
                center.save()
            if opts['reset']:
                existing.delete()
            team = [self.member(center, *row) for row in TEAM]
            products = self.products(center)
            clients = [self.client(center, row, team, products) for row in CLIENTS]
            self.today(team, clients)

        users = team + [c.user for c in clients]
        if opts['local_password']:
            for user in users:
                user.set_password(opts['local_password'])
                user.is_active = True
                user.save(update_fields=['password', 'is_active'])
            self.stdout.write(self.style.SUCCESS(f'{len(users)} cuentas con la contraseña de pruebas.'))
            return

        self.stdout.write(self.style.SUCCESS(f'Centro «{center.name}» listo. Enlaces para elegir contraseña:'))
        for user in (team[0], clients[0].user):
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            link = reverse('accounts:accept_invite', args=[uid, default_token_generator.make_token(user)])
            self.stdout.write(f'  {user.display_name} <{user.email}>: {opts["base_url"].rstrip("/")}{link}')
        self.stdout.write('Las demás cuentas quedan sin activar: se invitan desde la app si hacen falta.')

    # -- piezas ---------------------------------------------------------------

    def member(self, center, first, last, email, manager):
        user = User(username=f'demo-{email}', email=f'{email}@{DOMAIN}', first_name=first, last_name=last,
                    role='admin', center=center, is_center_admin=manager, is_active=False,
                    phone=f'6{random.randint(10000000, 99999999)}')
        user.set_unusable_password()
        user.save()
        return user

    def products(self, center):
        out = []
        for name, brand, description, url in PRODUCTS:
            product, _ = Product.objects.get_or_create(
                center=center, name=name, defaults={'brand': brand, 'description': description, 'url': url})
            out.append(product)
        return out

    def client(self, center, row, team, products):
        first, last, email, kind, sex, coach, months, per_week, left, queued, since = row
        today = timezone.localdate()
        start = today - timedelta(days=round(months * 30.4))
        user = User(username=f'demo-{email}', email=f'{email}@{DOMAIN}', first_name=first, last_name=last,
                    role='cliente', center=center, is_active=False, phone=f'6{random.randint(10000000, 99999999)}')
        user.set_unusable_password()
        # Han entrado y han dado su consentimiento: así es como se verá el centro de verdad.
        user.health_consent_at = timezone.now() - timedelta(days=months * 30)
        user.health_consent_version = consent.VERSION
        user.health_consent_guardian = kind == 'futbolista'
        user.save()
        extra = {}
        if kind == 'futbolista':
            extra = {'birth_date': today.replace(year=today.year - 15), 'position': 'Extremo',
                     'guardian_name': 'Ana Sanz', 'guardian_phone': f'6{random.randint(10000000, 99999999)}'}
        profile = ClientProfile.objects.create(
            user=user, profile_type=kind, sex=sex, start_date=start, trainer=team[coach],
            goal=GOALS.get(email, ''), **extra)

        # Los días de entreno: cada semana, `per_week` días laborables al azar.
        last_day = today - timedelta(days=since) if since else today - timedelta(days=1)
        days, monday = [], start - timedelta(days=start.weekday())
        while monday <= last_day:
            for weekday in sorted(random.sample(range(5), per_week)):
                day = monday + timedelta(days=weekday)
                if start <= day <= last_day:
                    days.append(day)
            monday += timedelta(days=7)
        if since and days:
            days[-1] = last_day

        # Bonos de 10 gastados en orden: los antiguos enteros y el actual con `left`
        # libres. Se recortan los primeros días para que cuadre.
        size = 10
        spent = size - left
        full = max(0, (len(days) - spent) // size)
        days = days[len(days) - (full * size + spent):] if full * size + spent <= len(days) else days
        chunks = [days[k * size:(k + 1) * size] for k in range(full)] + [days[full * size:]]
        sessions = []
        for chunk in chunks:
            bono = Bono.objects.create(
                client=profile, sessions_total=size, price=Decimal('300'),
                purchase_date=chunk[0] if chunk else today - timedelta(days=2),
                notes=random.choice(['Pagado con tarjeta', 'Pagado en efectivo', 'Bizum']))
            sessions += [Session(bono=bono, session_type='individual', trainer=team[coach],
                                 date=timezone.make_aware(datetime.combine(day, random.choice(HOURS))))
                         for day in chunk]
        # Renovó antes de acabar el actual: el nuevo espera su turno.
        for _ in range(queued):
            Bono.objects.create(client=profile, sessions_total=size, price=Decimal('300'),
                                purchase_date=today - timedelta(days=1), notes='Pagado con tarjeta')
        Session.objects.bulk_create(sessions)

        if kind != 'futbolista':
            self.body(profile, start, months, sex)
        if kind == 'completo':
            self.strength(center, profile, start, months, sex)
            self.plans(profile, products, today)
        if kind in ('completo', 'futbolista'):
            self.tests(center, profile, start, months)
        return profile

    def body(self, profile, start, months, sex):
        weight = 68.4 if sex == 'mujer' else 84.0
        fat = 31.0 if sex == 'mujer' else 24.0
        muscle = 33.0 if sex == 'mujer' else 38.0
        points = min(8, max(2, months))
        for i in range(points):
            day = start + timedelta(days=round(i * months * 30.4 / max(1, points - 1)))
            day = min(day, timezone.localdate())
            progress = i / max(1, points - 1)
            BodyMeasurement.objects.create(
                client=profile, date=day,
                weight_kg=Decimal(str(round(weight - 4.5 * progress + random.uniform(-0.3, 0.3), 1))),
                body_fat_pct=Decimal(str(round(fat - 5.2 * progress + random.uniform(-0.2, 0.2), 1))),
                muscle_mass_pct=Decimal(str(round(muscle + 3.1 * progress, 1))),
                water_pct=Decimal(str(round(52 + 2 * progress, 1))))
            if i in (0, points // 2, points - 1):
                CircumferenceMeasurement.objects.create(
                    client=profile, date=day,
                    waist_cm=Decimal(str(round((78 if sex == 'mujer' else 92) - 7 * progress, 1))),
                    hip_cm=Decimal(str(round((102 if sex == 'mujer' else 100) - 5 * progress, 1))),
                    chest_cm=Decimal(str(round((92 if sex == 'mujer' else 104) - 2 * progress, 1))),
                    arm_r_cm=Decimal(str(round((29 if sex == 'mujer' else 35) + 1.2 * progress, 1))),
                    thigh_r_cm=Decimal(str(round((58 if sex == 'mujer' else 60) - 2 * progress, 1))))

    def strength(self, center, profile, start, months, sex):
        lifts = [('Sentadilla', 40, 65), ('Hip thrust', 60, 110), ('Peso muerto', 50, 80), ('Press banca', 25, 37.5)]
        if sex == 'hombre':
            lifts = [(n, a * 1.7, b * 1.6) for n, a, b in lifts]
        for name, first, best in lifts:
            exercise = (Exercise.objects.for_user(profile.user).filter(name__iexact=name).first()
                        or Exercise.objects.create(center=center, name=name, order=99))
            steps = min(6, max(2, months))
            for i in range(steps):
                weight = first + (best - first) * i / (steps - 1)
                StrengthPR.objects.create(
                    client=profile, exercise=exercise, reps=5,
                    weight_kg=Decimal(str(round(weight * 2) / 2)),
                    date=min(timezone.localdate(), start + timedelta(days=round((i + 0.5) * months * 30.4 / steps))))

    def tests(self, center, profile, start, months):
        plank = (EnduranceTestType.objects.for_user(profile.user).filter(name__iexact='Plancha').first()
                 or EnduranceTestType.objects.create(center=center, name='Plancha', unit='segundos'))
        for i in range(min(5, max(2, months))):
            EnduranceTest.objects.create(
                client=profile, test_type=plank, value=Decimal(45 + i * 16),
                date=min(timezone.localdate(), start + timedelta(days=round((i + 0.5) * months * 30.4 / 5))))

    def plans(self, profile, products, today):
        Plan.objects.create(client=profile, plan_type='rutina', title='Fuerza 3 días · fase 2',
                            content=ROUTINE, date=today - timedelta(days=9))
        diet = Plan.objects.create(client=profile, plan_type='alimentacion', title='Recomposición · 1.900 kcal',
                                   content=DIET, date=today - timedelta(days=9))
        PlanProduct.objects.bulk_create([
            PlanProduct(plan=diet, product=products[0], note='5 g al día, con el desayuno', order=0),
            PlanProduct(plan=diet, product=products[1], note='1 cacito (30 g) después de entrenar', order=1),
        ])

    def today(self, team, clients):
        """Lo que ya ha pasado hoy: una sesión suelta y un grupo de tres."""
        now = timezone.localtime()
        moment = lambda h, m: min(now - timedelta(minutes=5), now.replace(hour=h, minute=m))  # noqa: E731
        by_email = {c.user.email.split('@')[0]: c for c in clients}

        def give(client, trainer, when, notes='', group=None):
            bono = client.active_bono
            Session.objects.create(bono=bono, date=when, session_type='grupo' if group else 'individual',
                                   trainer=trainer, notes=notes, group=group)

        give(by_email['laura.dominguez'], team[0], moment(7, 30), 'Pierna: sentadilla 4×6 a 60 kg')
        group = uuid.uuid4()
        for email in ('pablo.moreno', 'irene.castro', 'sergio.navarro'):
            give(by_email[email], team[1], moment(9, 0), 'Circuito metabólico', group)
        give(by_email['raul.iglesias'], team[0], moment(8, 30))
