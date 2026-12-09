from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from accounts.decorators import can_required, trainer_required
from bonos.services import sessions_calendar_data
from metrics import charts
from metrics.models import Exercise, EnduranceTestType
from . import questionnaire as questionnaire_service
from .forms import ClientForm, PlayerQuestionnaireForm
from .models import ClientProfile, PlayerQuestionnaire
from .services import (
    app_url, create_client_user, invitation_url, invite_expiry_days, invite_message, whatsapp_invite_url)


@trainer_required
def client_list(request):
    q = (request.GET.get('q') or '').strip()
    profile_type = request.GET.get('tipo') or ''
    show = request.GET.get('estado') or 'activos'
    mine = request.GET.get('de') == 'mios'

    clients = ClientProfile.objects.for_user(request.user).select_related('user', 'trainer').prefetch_related('bonos__sessions')
    if q:
        clients = clients.filter(
            Q(user__first_name__icontains=q)
            | Q(user__last_name__icontains=q)
            | Q(user__email__icontains=q)
            | Q(user__phone__icontains=q)
        )
    if profile_type:
        clients = clients.filter(profile_type=profile_type)
    if mine:
        clients = clients.filter(trainer=request.user)
    if show == 'activos':
        clients = clients.filter(active=True)
    elif show == 'inactivos':
        clients = clients.filter(active=False)

    clients = list(clients)
    low_alerts = [c for c in clients if c.active and c.low_sessions_alert]

    context = {
        'clients': clients,
        'q': q,
        'profile_type': profile_type,
        'show': show,
        'mine': mine,
        'profile_choices': ClientProfile.PROFILE_CHOICES,
        'low_alerts': low_alerts,
        'total': len(clients),
    }
    return render(request, 'clients/list.html', context)


@can_required('add_clients')
def client_create(request):
    if request.method == 'POST':
        form = ClientForm(request.POST, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                user = create_client_user(
                    center=request.user.center,
                    email=form.cleaned_data['email'],
                    first_name=form.cleaned_data['first_name'],
                    last_name=form.cleaned_data['last_name'],
                    phone=form.cleaned_data['phone'],
                    password=form.cleaned_data.get('initial_password') or None,
                )
                profile = form.save(commit=False)
                profile.user = user
                profile.save()
            if not form.cleaned_data.get('initial_password'):
                # Sin contraseña: directo a mandarle la invitación.
                return redirect(reverse('clients:invite_link', kwargs={'pk': profile.pk}) + '?nuevo=1')
            messages.success(request, f'Cliente «{profile.full_name}» creado.')
            return redirect('clients:detail', pk=profile.pk)
    else:
        form = ClientForm(user=request.user)
    return render(request, 'clients/form.html', {'form': form, 'is_create': True, **_form_options()})


@trainer_required
def client_edit(request, pk):
    profile = get_object_or_404(ClientProfile.objects.for_user(request.user).select_related('user'), pk=pk)
    if request.method == 'POST':
        form = ClientForm(request.POST, instance=profile, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                user = profile.user
                user.first_name = form.cleaned_data['first_name']
                user.last_name = form.cleaned_data['last_name']
                user.email = form.cleaned_data.get('email', user.email)
                user.phone = form.cleaned_data['phone']
                new_password = form.cleaned_data.get('initial_password')
                if new_password:
                    user.set_password(new_password)
                    user.is_active = True
                user.save()
                form.save()
            messages.success(request, 'Ficha actualizada.')
            return redirect('clients:detail', pk=profile.pk)
    else:
        form = ClientForm(instance=profile, user=request.user)
    return render(request, 'clients/form.html', {'form': form, 'is_create': False, 'client': profile, **_form_options()})


@trainer_required
def client_invite_link(request, pk):
    profile = get_object_or_404(ClientProfile.objects.for_user(request.user).select_related('user'), pk=pk)
    url, download = invitation_url(request, profile.user), app_url(request)
    context = {
        'client': profile,
        'fresh': request.GET.get('nuevo') == '1',
        'invite_url': url,
        'message': invite_message(profile.user, url, download),
        'whatsapp_url': whatsapp_invite_url(profile.user, url, download),
        'expires_in_days': invite_expiry_days(),
    }
    return render(request, 'clients/invite_link.html', context)


@trainer_required
def questionnaire_edit(request, pk):
    """Cuestionario inicial de futbolistas: se crea la primera vez que se edita."""
    client = get_object_or_404(ClientProfile.objects.for_user(request.user), pk=pk)
    questionnaire, _ = PlayerQuestionnaire.objects.get_or_create(client=client)
    if request.method == 'POST':
        form = PlayerQuestionnaireForm(request.POST, instance=questionnaire)
        if form.is_valid():
            questionnaire_service.save(form)
            messages.success(request, 'Cuestionario guardado.')
            return redirect(f"{reverse('clients:detail', kwargs={'pk': client.pk})}?tab=cuestionario")
    else:
        form = PlayerQuestionnaireForm(instance=questionnaire)
    return render(request, 'clients/questionnaire_form.html', {'form': form, 'client': client})


@trainer_required
def client_detail(request, pk):
    profile = get_object_or_404(ClientProfile.objects.for_user(request.user).select_related('user', 'trainer'), pk=pk)
    tab = request.GET.get('tab') or 'resumen'

    bonos = list(profile.bonos.prefetch_related('sessions').all())
    active_bono = profile.active_bono
    recent_sessions = []
    for b in bonos:
        for s in b.sessions.all():
            recent_sessions.append(s)
    recent_sessions.sort(key=lambda s: s.date, reverse=True)

    context = {
        'client': profile,
        'tab': tab,
        'bonos': bonos,
        'active_bono': active_bono,
        'sessions': recent_sessions[:30],
        'sessions_calendar': sessions_calendar_data(recent_sessions),
        'session_count': len(recent_sessions),
        # Métricas
        'body_measurements': list(profile.body_measurements.all()[:20]),
        'strength_prs': list(profile.strength_prs.select_related('exercise').all()[:30]),
        'endurance_tests': list(profile.endurance_tests.select_related('test_type').all()[:30]),
        'circumference_measurements': list(profile.circumference_measurements.all()[:20]),
        'plans': list(profile.plans.prefetch_related('plan_products__product')),
        'questionnaire': getattr(profile, 'questionnaire', None),
        # Catálogos para los formularios rápidos
        'exercises': list(Exercise.objects.for_user(request.user)),
        'test_types': list(EnduranceTestType.objects.for_user(request.user)),
        # Gráficas (dicts; la plantilla las incrusta con json_script)
        'body_chart': charts.body_series(profile),
        'strength_chart': charts.strength_series(profile),
        'endurance_chart': charts.endurance_series(profile),
        'circumference_chart': charts.circumference_series(profile),
        'circumference_snapshot': charts.circumference_snapshot(profile),
    }
    return render(request, 'clients/detail.html', context)


PROFILE_TEXTS = {
    ClientProfile.PROFILE_COMPLETO: 'Medidas, fuerza, tests y planes de alimentación.',
    ClientProfile.PROFILE_BASICO: 'Sesiones, bonos y composición corporal.',
    ClientProfile.PROFILE_FUTBOLISTA: 'Tests físicos y datos del tutor (menores).',
}


def _form_options():
    """Las tarjetas de tipo de perfil y los botones de sexo del formulario."""
    return {
        'profile_options': [(v, label, PROFILE_TEXTS[v]) for v, label in ClientProfile.PROFILE_CHOICES],
        'sex_options': [('', 'Sin indicar'), *ClientProfile.SEX_CHOICES],
    }
