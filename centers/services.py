"""Alta de centros y de sus entrenadores."""
import uuid
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.text import slugify

from clients.services import app_url, invitation_url, invite_expiry_days, whatsapp_number

from .models import Center

User = get_user_model()


def unique_slug(name):
    base = slugify(name)[:50] or 'centro'
    slug, n = base, 1
    while Center.objects.filter(slug=slug).exists():
        n += 1
        slug = f'{base}-{n}'
    return slug


def create_trainer(center, *, first_name, last_name, email, phone, is_center_admin=False, password='',
                   permissions=None):
    """
    Sin contraseña, la elige él desde su invitación. Con una, ya puede entrar
    (con una sencilla, la app le recomienda cambiarla).
    """
    user = User(
        username=f'entrenador-{uuid.uuid4().hex[:12]}', role='admin', center=center, is_active=bool(password),
        first_name=first_name, last_name=last_name, email=email, phone=phone, is_center_admin=is_center_admin)
    user.set_permissions(permissions or {})
    if password:
        user.set_password(password)
    else:
        user.set_unusable_password()
    user.save()
    return user


@transaction.atomic
def create_center(*, name, simple_passwords=False, **trainer):
    center = Center.objects.create(name=name, slug=unique_slug(name), simple_passwords=simple_passwords)
    return center, create_trainer(center, is_center_admin=True, **trainer)


def team(center_id):
    """Quien entrena o administra en el centro, también quien aún no ha activado su cuenta."""
    return User.objects.filter(center_id=center_id, center__isnull=False).filter(
        Q(role='admin') | Q(is_superuser=True))


def members(center_id):
    """El equipo, con cuántos clientes lleva y cuántas sesiones ha dado este mes cada uno."""
    start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return team(center_id).annotate(
        clients_count=Count('clients', filter=Q(clients__active=True), distinct=True),
        sessions_month=Count('sessions_given', filter=Q(
            sessions_given__date__gte=start, sessions_given__date__lte=timezone.now()), distinct=True),
    ).order_by('-is_active', 'first_name', 'last_name')


def revoke_access(user):
    """
    Deja fuera a un entrenador. Sin contraseña válida caen también sus sesiones
    y cualquier invitación que tuviera pendiente.
    """
    user.is_active = False
    user.is_center_admin = False
    user.set_unusable_password()
    user.save(update_fields=['is_active', 'is_center_admin', 'password'])
    # Sus clientes quedan sin entrenador habitual, a la espera de otro.
    user.clients.update(trainer=None)


def set_member_password(user, password):
    """Le pone la contraseña quien gestiona el centro: ya puede entrar, sin invitación."""
    user.set_password(password)
    user.is_active = True
    user.save(update_fields=['password', 'password_weak', 'password_weak_warned', 'is_active'])


def trainer_invite(request, user):
    """Enlace y mensaje para que el entrenador active su cuenta."""
    url = invitation_url(request, user)
    days = invite_expiry_days()
    steps = [f'Activa tu cuenta y elige tu contraseña:\n{url}']
    steps.append(f'Descarga la app:\n{app_url(request)}')
    steps.append(f'Entra con tu email: {user.email}')
    numbered = '\n\n'.join(f'{i}. {step}' for i, step in enumerate(steps, start=1))
    message = (
        f'¡Hola {user.first_name}! 👋 Ya puedes gestionar {user.center.name} con {settings.SITE_NAME}.\n\n'
        f'{numbered}\n\nEl enlace vale {days} {"día" if days == 1 else "días"}.')
    return {
        'url': url,
        'message': message,
        'whatsapp_url': f'https://wa.me/{whatsapp_number(user.phone)}?text={quote(message)}',
    }
