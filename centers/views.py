"""El panel de la plataforma: los centros que usan TraCoach."""
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Max, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import manager_required, platform_required
from bonos.models import Session
from clients.models import ClientProfile

from . import services
from .forms import CenterCreateForm, CenterForm, MemberPasswordForm, MemberRoleForm, TeamMemberForm
from .models import Center
from .theme import HEX, app_theme, web_scale

User = get_user_model()

PALETTE = ['#e11d48', '#dc2626', '#ea580c', '#d97706', '#ca8a04', '#65a30d', '#16a34a', '#0d9488',
           '#0891b2', '#2563eb', '#4f46e5', '#7c3aed', '#c026d3', '#db2777', '#475569', '#171717']

PASSWORD_SET = '{name} ya puede entrar con su email y la contraseña que le has puesto.'
ROLE_SAVED = 'Guardado lo que puede hacer {name}.'


def center_logo(request, slug):
    """El logo es público: es la marca del centro."""
    center = get_object_or_404(Center, slug=slug)
    if not center.logo:
        raise Http404
    try:
        response = FileResponse(center.logo.open('rb'), content_type='image/png')
    except FileNotFoundError as exc:
        raise Http404 from exc
    response['Cache-Control'] = 'public, max-age=86400'
    return response


def _activity(centers):
    """Sesiones de los últimos 30 días y la última, por centro."""
    since = timezone.now() - timedelta(days=30)
    rows = (Session.objects.filter(bono__client__user__center__in=centers, date__lte=timezone.now())
            .values('bono__client__user__center')
            .annotate(last=Max('date'), recent=Count('pk', filter=Q(date__gte=since))))
    return {r['bono__client__user__center']: r for r in rows}


@platform_required
@require_GET
def center_list(request):
    centers = list(Center.objects.annotate(
        trainer_count=Count('users', filter=Q(users__is_active=True) & (
            Q(users__role='admin') | Q(users__is_superuser=True)), distinct=True),
        client_count=Count('users__client_profile', filter=Q(users__client_profile__active=True), distinct=True),
    ))
    activity = _activity(centers)
    for center in centers:
        row = activity.get(center.pk)
        center.last_session = row['last'] if row else None
        center.recent_sessions = row['recent'] if row else 0
    return render(request, 'platform/center_list.html', {
        'centers': centers,
        'stats': [
            ('Centros', len(centers)),
            ('Con actividad en 30 días', sum(1 for c in centers if c.recent_sessions)),
            ('Clientes activos', sum(c.client_count for c in centers)),
            ('Sesiones en 30 días', sum(c.recent_sessions for c in centers)),
        ],
        'nav': 'centers',
    })


@platform_required
def center_create(request):
    form = CenterCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        center, trainer = services.create_center(**form.cleaned_data)
        if trainer.has_usable_password():
            messages.success(request, f'«{center.name}» ya está creado. {trainer.first_name} ya puede entrar '
                                      'con su email y la contraseña que le has puesto.')
            return redirect('platform:center', pk=center.pk)
        messages.success(request, f'«{center.name}» ya está creado. Manda la invitación a {trainer.first_name}.')
        return redirect('platform:trainer_invite', pk=trainer.pk)
    return render(request, 'platform/center_create.html', {'form': form, 'nav': 'centers'})


@platform_required
@require_GET
def center_detail(request, pk):
    center = get_object_or_404(Center, pk=pk)
    row = _activity([center]).get(center.pk)
    clients = ClientProfile.objects.for_center(center.pk)
    # Lo que le falta para que la app se vea suya.
    checklist = [
        ('Logo', bool(center.logo)), ('Color', bool(center.brand_color)), ('Teléfono', bool(center.phone)),
        ('Dirección', bool(center.address)), ('Horario', bool(center.opening_hours)),
        ('Email de contacto', bool(center.support_email)),
    ]
    return render(request, 'platform/center_detail.html', {
        'center': center,
        'trainers': services.members(center.pk),
        'active_clients': clients.filter(active=True).count(),
        'total_clients': clients.count(),
        'recent_sessions': row['recent'] if row else 0,
        'last_session': row['last'] if row else None,
        'checklist': checklist,
        'pending': sum(1 for _, done in checklist if not done),
        'nav': 'centers',
    })


def _customize(request, center, *, layout, url, back_url, theme_url):
    form = CenterForm(request.POST or None, request.FILES or None, instance=center)
    if request.method == 'POST':
        old = center.logo.name
        if form.is_valid():
            center = form.save()
            if old and old != center.logo.name:
                center.logo.storage.delete(old)
            messages.success(request, 'Personalización guardada.')
            return redirect(url)
        # El form ha tocado la instancia: la cabecera debe seguir con lo guardado.
        center = Center.objects.get(pk=center.pk)
    return render(request, 'platform/customize.html', {
        'center': center, 'form': form, 'palette': PALETTE, 'nav': 'centers',
        'layout': layout, 'back_url': back_url, 'theme_url': theme_url,
        'theme': {'color': form['brand_color'].value() or '', 'name': form['name'].value() or '',
                  'tagline': form['tagline'].value() or '', 'logo': center.logo_url},
    })


@platform_required
def center_customize(request, pk):
    center = get_object_or_404(Center, pk=pk)
    return _customize(
        request, center, layout='platform/base.html', url=reverse('platform:customize', args=[pk]),
        back_url=reverse('platform:center', args=[pk]), theme_url=reverse('platform:theme'))


@platform_required
def trainer_create(request, pk):
    center = get_object_or_404(Center, pk=pk)
    form = TeamMemberForm(request.POST or None, center=center)
    if request.method == 'POST' and form.is_valid():
        trainer = services.create_trainer(center, **form.trainer_data())
        if trainer.has_usable_password():
            messages.success(request, PASSWORD_SET.format(name=trainer.first_name))
            return redirect('platform:center', pk=center.pk)
        messages.success(request, f'{trainer.first_name} ya tiene cuenta. Mándale la invitación.')
        return redirect('platform:trainer_invite', pk=trainer.pk)
    return render(request, 'platform/trainer_form.html', {'center': center, 'form': form, 'nav': 'centers'})


def _trainer_or_404(pk):
    return get_object_or_404(
        User.objects.select_related('center').filter(center__isnull=False, role='admin'), pk=pk)


@platform_required
def trainer_invite(request, pk):
    """La invitación para mandarle, o ponerle tú la contraseña."""
    trainer = _trainer_or_404(pk)
    form = MemberPasswordForm(request.POST or None, member=trainer)
    if request.method == 'POST' and form.is_valid():
        services.set_member_password(trainer, form.cleaned_data['password'])
        messages.success(request, PASSWORD_SET.format(name=trainer.first_name or trainer.display_name))
        return redirect('platform:center', pk=trainer.center_id)
    return render(request, 'platform/trainer_invite.html', {
        'center': trainer.center, 'trainer': trainer, 'invite': services.trainer_invite(request, trainer),
        'form': form, 'nav': 'centers',
    })


@platform_required
@require_POST
def trainer_revoke(request, pk):
    trainer = _trainer_or_404(pk)
    services.revoke_access(trainer)
    messages.success(request, f'{trainer.display_name} ya no puede entrar.')
    return redirect('platform:center', pk=trainer.center_id)


@platform_required
@require_POST
def trainer_admin(request, pk):
    trainer = _trainer_or_404(pk)
    trainer.is_center_admin = request.POST.get('admin') == '1'
    trainer.save(update_fields=['is_center_admin'])
    messages.success(request, f'{trainer.display_name} {"ya administra" if trainer.is_center_admin else "ya no administra"} el centro.')
    return redirect('platform:center', pk=trainer.center_id)


@platform_required
def trainer_role(request, pk):
    """Su papel y lo que puede hacer."""
    trainer = _trainer_or_404(pk)
    form = MemberRoleForm(request.POST or None, member=trainer)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, ROLE_SAVED.format(name=trainer.display_name))
        return redirect('platform:center', pk=trainer.center_id)
    return render(request, 'platform/member_role.html', {
        'center': trainer.center, 'member': trainer, 'form': form, 'nav': 'centers',
        'base': 'platform/base.html', 'back_url': reverse('platform:center', args=[trainer.center_id])})


@login_required
@require_GET
def theme_preview(request):
    """Los tonos que salen de un color, para la vista previa."""
    if not (request.user.is_platform or request.user.is_manager):
        raise PermissionDenied
    color = (request.GET.get('color') or '').lower()
    if not HEX.match(color):
        return JsonResponse({'detail': 'Color no válido.'}, status=400)
    return JsonResponse({'app': app_theme(color), 'web': web_scale(color)})


# -- El propio centro, para quien lo administra -------------------------------

@manager_required
@require_GET
def my_team(request):
    return render(request, 'center/team.html', {'members': services.members(request.user.center_id)})


@manager_required
def my_team_add(request):
    form = TeamMemberForm(request.POST or None, center=request.user.center)
    if request.method == 'POST' and form.is_valid():
        member = services.create_trainer(request.user.center, **form.trainer_data())
        if member.has_usable_password():
            messages.success(request, PASSWORD_SET.format(name=member.first_name))
            return redirect('center:team')
        messages.success(request, f'{member.first_name} ya tiene cuenta. Mándale la invitación.')
        return redirect('center:team_invite', pk=member.pk)
    return render(request, 'center/member_form.html', {'form': form})


def _my_member(request, pk):
    """Del propio equipo, menos uno mismo y las cuentas de Trackaria."""
    return get_object_or_404(
        services.team(request.user.center_id).filter(is_superuser=False).exclude(pk=request.user.pk), pk=pk)


@manager_required
def my_team_invite(request, pk):
    """La invitación para mandarle, o ponerle tú la contraseña."""
    member = _my_member(request, pk)
    form = MemberPasswordForm(request.POST or None, member=member)
    if request.method == 'POST' and form.is_valid():
        services.set_member_password(member, form.cleaned_data['password'])
        messages.success(request, PASSWORD_SET.format(name=member.first_name or member.display_name))
        return redirect('center:team')
    return render(request, 'center/invite.html', {
        'member': member, 'invite': services.trainer_invite(request, member), 'form': form})


@manager_required
@require_POST
def my_team_admin(request, pk):
    member = _my_member(request, pk)
    member.is_center_admin = request.POST.get('admin') == '1'
    member.save(update_fields=['is_center_admin'])
    messages.success(request, f'{member.display_name} {"ya administra" if member.is_center_admin else "ya no administra"} el centro.')
    return redirect('center:team')


@manager_required
def my_team_role(request, pk):
    """Su papel y lo que puede hacer."""
    member = _my_member(request, pk)
    form = MemberRoleForm(request.POST or None, member=member)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, ROLE_SAVED.format(name=member.display_name))
        return redirect('center:team')
    return render(request, 'platform/member_role.html', {
        'member': member, 'form': form, 'base': 'base.html', 'back_url': reverse('center:team')})


@manager_required
@require_POST
def my_team_revoke(request, pk):
    member = _my_member(request, pk)
    services.revoke_access(member)
    messages.success(request, f'{member.display_name} ya no puede entrar.')
    return redirect('center:team')


@manager_required
def my_customize(request):
    return _customize(
        request, request.user.center, layout='base.html', url=reverse('center:customize'),
        back_url=reverse('center:team'), theme_url=reverse('platform:theme'))


def app_download(request):
    """El enlace de descarga de las invitaciones: no cambia aunque cambien las tiendas."""
    return render(request, 'center/app.html', {
        'ios_url': settings.APP_IOS_URL, 'android_url': settings.APP_ANDROID_URL})
