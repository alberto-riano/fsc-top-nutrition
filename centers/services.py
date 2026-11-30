"""Alta de centros y de sus entrenadores."""
import uuid
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils.text import slugify

from clients.services import invitation_url, invite_expiry_days, whatsapp_number

from .models import Center

User = get_user_model()


def unique_slug(name):
    base = slugify(name)[:50] or 'centro'
    slug, n = base, 1
    while Center.objects.filter(slug=slug).exists():
        n += 1
        slug = f'{base}-{n}'
    return slug


def create_trainer(center, *, first_name, last_name, email, phone):
    """Entrenador sin contraseña: la elige él desde su invitación."""
    user = User(
        username=f'entrenador-{uuid.uuid4().hex[:12]}', role='admin', center=center, is_active=False,
        first_name=first_name, last_name=last_name, email=email, phone=phone)
    user.set_unusable_password()
    user.save()
    return user


@transaction.atomic
def create_center(*, name, **trainer):
    center = Center.objects.create(name=name, slug=unique_slug(name))
    return center, create_trainer(center, **trainer)


def revoke_access(user):
    """
    Deja fuera a un entrenador. Sin contraseña válida caen también sus sesiones
    y cualquier invitación que tuviera pendiente.
    """
    user.is_active = False
    user.set_unusable_password()
    user.save(update_fields=['is_active', 'password'])


def trainer_invite(request, user):
    """Enlace y mensaje para que el entrenador active su cuenta."""
    url = invitation_url(request, user)
    days = invite_expiry_days()
    steps = [f'Activa tu cuenta y elige tu contraseña:\n{url}']
    if settings.APP_DOWNLOAD_URL:
        steps.append(f'Descarga la app:\n{settings.APP_DOWNLOAD_URL}')
    steps.append(f'Entra con tu usuario: {user.email}')
    numbered = '\n\n'.join(f'{i}. {step}' for i, step in enumerate(steps, start=1))
    message = (
        f'¡Hola {user.first_name}! 👋 Ya puedes gestionar {user.center.name} con {settings.SITE_NAME}.\n\n'
        f'{numbered}\n\nEl enlace vale {days} {"día" if days == 1 else "días"}.')
    return {
        'url': url,
        'message': message,
        'whatsapp_url': f'https://wa.me/{whatsapp_number(user.phone)}?text={quote(message)}',
    }
