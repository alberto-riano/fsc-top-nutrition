from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST

from accounts.decorators import trainer_required
from clients.models import ClientProfile
from .forms import PlanForm
from .models import Plan
from .services import read_pdf_token


def _detail(client_pk, tab='planes'):
    return redirect(f"{reverse('clients:detail', kwargs={'pk': client_pk})}?tab={tab}")


@trainer_required
def plan_create(request, client_pk):
    client = get_object_or_404(ClientProfile.objects.for_user(request.user), pk=client_pk)
    if request.method == 'POST':
        form = PlanForm(request.POST, request.FILES)
        if form.is_valid():
            plan = form.save(commit=False)
            plan.client = client
            if form.cleaned_data.get('archive_previous'):
                client.plans.filter(plan_type=plan.plan_type, archived=False).update(archived=True)
            plan.save()
            messages.success(request, 'Plan guardado.')
            return _detail(client_pk)
    else:
        form = PlanForm()
    return render(request, 'plans/form.html', {'form': form, 'client': client, 'is_create': True})


@trainer_required
def plan_edit(request, pk):
    plan = get_object_or_404(Plan.objects.for_user(request.user).select_related('client'), pk=pk)
    if request.method == 'POST':
        form = PlanForm(request.POST, request.FILES, instance=plan)
        if form.is_valid():
            form.save()
            messages.success(request, 'Plan actualizado.')
            return _detail(plan.client_id)
    else:
        form = PlanForm(instance=plan)
    return render(request, 'plans/form.html', {'form': form, 'client': plan.client, 'is_create': False})


@trainer_required
@require_POST
def plan_archive(request, pk):
    plan = get_object_or_404(Plan.objects.for_user(request.user), pk=pk)
    plan.archived = not plan.archived
    plan.save(update_fields=['archived'])
    messages.success(request, 'Plan archivado.' if plan.archived else 'Plan reactivado.')
    return _detail(plan.client_id)


@trainer_required
@require_POST
def plan_delete(request, pk):
    plan = get_object_or_404(Plan.objects.for_user(request.user), pk=pk)
    client_id = plan.client_id
    plan.delete()
    messages.success(request, 'Plan eliminado.')
    return _detail(client_id)


def _pdf_response(plan, *, as_attachment):
    if not plan.pdf:
        raise Http404
    try:
        pdf = plan.pdf.open('rb')
    except FileNotFoundError as exc:
        raise Http404 from exc
    # Siempre como PDF: si alguien subiera otra cosa, el navegador no la ejecuta.
    response = FileResponse(
        pdf, as_attachment=as_attachment, filename=plan.pdf.name.split('/')[-1], content_type='application/pdf')
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
def plan_download(request, pk):
    """Descarga del PDF. Solo un entrenador del centro o el propio cliente dueño del plan."""
    plan = get_object_or_404(Plan.objects.for_user(request.user).select_related('client'), pk=pk)
    if not (request.user.is_trainer or plan.client.user_id == request.user.pk):
        raise PermissionDenied
    return _pdf_response(plan, as_attachment=True)


def plan_file(request, token):
    """
    El PDF con un enlace firmado que caduca: es el que recibe la app, que lo abre
    en el navegador del móvil, donde no hay sesión iniciada.
    """
    return _pdf_response(get_object_or_404(Plan, pk=read_pdf_token(token)), as_attachment=False)
