import mimetypes

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.tokens import default_token_generator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode

from . import consent
from .forms import InviteForm, ProfileForm, StyledPasswordChangeForm

AVATAR_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}


@login_required
def profile(request):
    """El usuario edita sus propios datos (nombre, teléfono, foto)."""
    if request.method == 'POST':
        form = ProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Perfil actualizado correctamente.')
            return redirect('accounts:profile')
    else:
        form = ProfileForm(instance=request.user)
    return render(request, 'accounts/profile.html', {'form': form})


@login_required
def avatar(request, pk):
    """Foto de un usuario: la ve él mismo y los entrenadores de su centro."""
    users = get_user_model().objects.filter(center_id=request.user.center_id, center__isnull=False)
    user = request.user if pk == request.user.pk else get_object_or_404(users, pk=pk)
    if user.pk != request.user.pk and not request.user.is_trainer:
        raise Http404
    # El tipo sale de la extensión: solo se sirven imágenes, nunca HTML ni SVG.
    content_type = mimetypes.guess_type(user.avatar.name)[0] if user.avatar else None
    if content_type not in AVATAR_TYPES:
        raise Http404
    try:
        response = FileResponse(user.avatar.open('rb'), content_type=content_type)
    except FileNotFoundError as exc:
        raise Http404 from exc
    response['Cache-Control'] = 'private, max-age=300'
    return response


@login_required
def password_change(request):
    """Cambio de contraseña del propio usuario."""
    if request.method == 'POST':
        form = StyledPasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Contraseña actualizada correctamente.')
            return redirect('accounts:profile')
    else:
        form = StyledPasswordChangeForm(request.user)
    return render(request, 'accounts/password_change.html', {'form': form})


def accept_invite(request, uidb64, token):
    """
    El cliente establece su contraseña desde el enlace de invitación que le
    genera el entrenador. Valida el token (mismo generador que el reset de
    contraseña), activa la cuenta y deja la sesión iniciada.
    """
    try:
        user_id = urlsafe_base64_decode(uidb64).decode()
        user = get_user_model().objects.get(pk=user_id)
    except (ValueError, TypeError, OverflowError, get_user_model().DoesNotExist):
        user = None

    if user is None or not default_token_generator.check_token(user, token):
        return render(request, 'accounts/invite_invalid.html', status=400)

    if request.method == 'POST':
        form = InviteForm(user, request.POST)
        if form.is_valid():
            form.save()
            if form.cleaned_data.get('health_consent'):
                consent.give(user, guardian=consent.is_minor_profile(user))
            if not user.is_active:
                user.is_active = True
                user.save(update_fields=['is_active'])
            login(request, user, backend='accounts.backends.EmailBackend')
            profile = getattr(user, 'client_profile', None) if user.is_client else None
            if profile is None:
                messages.success(request, '¡Bienvenido/a! Tu cuenta ya está activa.')
                return redirect('dashboard:home')
            # Cliente: el cuestionario si es futbolista y después, a por la app.
            if profile.needs_questionnaire:
                return redirect(reverse('dashboard:my_questionnaire') + '?next=app')
            return redirect('accounts:welcome')
    else:
        form = InviteForm(user)
    return render(request, 'accounts/invite_set_password.html', {
        'form': form, 'invited_user': user, 'consent': consent.text(user) if consent.required(user) else None})


@login_required
def welcome(request):
    """Tras activar la cuenta desde la invitación: descargar la app y con qué entrar."""
    return render(request, 'center/app.html', {
        'ios_url': settings.APP_IOS_URL, 'android_url': settings.APP_ANDROID_URL,
        'welcome_user': request.user})


@login_required
def health_consent(request):
    """Pedir, dar o retirar el consentimiento de salud desde la web."""
    user = request.user
    if not user.is_client:
        return redirect('dashboard:home')
    nxt = request.GET.get('next') or ''
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = ''
    if request.method == 'POST':
        if request.POST.get('action') == 'withdraw':
            consent.withdraw(user)
            messages.success(request, 'Has retirado tu consentimiento. Tu centro ya no puede guardar tus datos de salud.')
        elif request.POST.get('accept'):
            consent.give(user, guardian=consent.is_minor_profile(user))
            return redirect(nxt or 'dashboard:home')
    return render(request, 'accounts/consent.html', {
        'consent': consent.text(user), 'pending': consent.required(user), 'given_at': user.health_consent_at})
