"""El panel de la plataforma: los centros que usan TraCoach."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Max, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import platform_required
from bonos.models import Session
from clients.models import ClientProfile

from . import services
from .forms import CenterCreateForm, CenterForm, TrainerForm
from .models import Center
from .theme import HEX, app_theme, web_scale

User = get_user_model()

PALETTE = ['#e11d48', '#dc2626', '#ea580c', '#d97706', '#ca8a04', '#65a30d', '#16a34a', '#0d9488',
           '#0891b2', '#2563eb', '#4f46e5', '#7c3aed', '#c026d3', '#db2777', '#475569', '#171717']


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


def _trainers(center):
    return User.objects.filter(center=center).filter(Q(role='admin') | Q(is_superuser=True))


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
        'trainers': _trainers(center).order_by('-is_active', 'first_name'),
        'active_clients': clients.filter(active=True).count(),
        'total_clients': clients.count(),
        'recent_sessions': row['recent'] if row else 0,
        'last_session': row['last'] if row else None,
        'checklist': checklist,
        'pending': sum(1 for _, done in checklist if not done),
        'nav': 'centers',
    })


@platform_required
def center_customize(request, pk):
    center = get_object_or_404(Center, pk=pk)
    form = CenterForm(request.POST or None, request.FILES or None, instance=center)
    if request.method == 'POST':
        old = center.logo.name
        if form.is_valid():
            center = form.save()
            if old and old != center.logo.name:
                center.logo.storage.delete(old)
            messages.success(request, 'Personalización guardada.')
            return redirect('platform:customize', pk=center.pk)
        # El form ha tocado la instancia: la cabecera debe seguir con lo guardado.
        center = Center.objects.get(pk=pk)
    return render(request, 'platform/customize.html', {
        'center': center, 'form': form, 'palette': PALETTE, 'nav': 'centers',
        'theme': {'color': form['brand_color'].value() or '', 'name': form['name'].value() or '',
                  'tagline': form['tagline'].value() or '', 'logo': center.logo_url},
    })


@platform_required
def trainer_create(request, pk):
    center = get_object_or_404(Center, pk=pk)
    form = TrainerForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        trainer = services.create_trainer(center, **form.cleaned_data)
        messages.success(request, f'{trainer.first_name} ya tiene cuenta. Mándale la invitación.')
        return redirect('platform:trainer_invite', pk=trainer.pk)
    return render(request, 'platform/trainer_form.html', {'center': center, 'form': form, 'nav': 'centers'})


def _trainer_or_404(pk):
    return get_object_or_404(
        User.objects.select_related('center').filter(center__isnull=False, role='admin'), pk=pk)


@platform_required
@require_GET
def trainer_invite(request, pk):
    trainer = _trainer_or_404(pk)
    return render(request, 'platform/trainer_invite.html', {
        'center': trainer.center, 'trainer': trainer, 'invite': services.trainer_invite(request, trainer),
        'nav': 'centers',
    })


@platform_required
@require_POST
def trainer_revoke(request, pk):
    trainer = _trainer_or_404(pk)
    services.revoke_access(trainer)
    messages.success(request, f'{trainer.display_name} ya no puede entrar.')
    return redirect('platform:center', pk=trainer.center_id)


@platform_required
@require_GET
def theme_preview(request):
    """Los tonos que salen de un color, para la vista previa."""
    color = (request.GET.get('color') or '').lower()
    if not HEX.match(color):
        return JsonResponse({'detail': 'Color no válido.'}, status=400)
    return JsonResponse({'app': app_theme(color), 'web': web_scale(color)})
