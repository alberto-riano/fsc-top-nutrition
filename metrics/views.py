from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, JsonResponse
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.decorators import trainer_required
from accounts.models import User
from clients.models import ClientProfile
from .body_map import POINTS, FIELD_NAMES
from .forms import (
    BodyMeasurementForm, CircumferenceMeasurementForm, EnduranceTestForm, StrengthPRForm, TestTypeForm)
from . import scale_report
from .models import BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, StrengthPR


def _detail(client_pk, tab='metricas'):
    return redirect(f"{reverse('clients:detail', kwargs={'pk': client_pk})}?tab={tab}")


def _quick_add(request, client_pk, form_class, template, title, **form_kwargs):
    client = get_object_or_404(ClientProfile.objects.for_user(request.user), pk=client_pk)
    if request.method == 'POST':
        form = form_class(request.POST, request.FILES, **form_kwargs)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.client = client
            obj.save()
            messages.success(request, f'{title} registrado.')
            return _detail(client_pk)
    else:
        form = form_class(**form_kwargs)
    return render(request, template, {'form': form, 'client': client, 'title': title})


@trainer_required
def body_create(request, client_pk):
    return _quick_add(request, client_pk, BodyMeasurementForm,
                      'metrics/body_form.html', 'Medición corporal')


@trainer_required
@require_POST
def body_read_report(request, client_pk):
    """Lee el informe de la báscula y devuelve los valores para rellenar el formulario."""
    get_object_or_404(ClientProfile.objects.for_user(request.user), pk=client_pk)
    uploaded = request.FILES.get('report')
    if not uploaded:
        return JsonResponse({'error': 'Elige el informe.'}, status=400)
    try:
        values = scale_report.read(uploaded.read())
    except scale_report.ReportError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    return JsonResponse(scale_report.as_json(values))


def _report_response(request, measurement):
    """El nombre lo pone scale_report.attach, así que la extensión dice qué es. Con ?descargar, se baja."""
    ext = measurement.report.name.rsplit('.', 1)[-1] if measurement.report else ''
    mime = scale_report.MIME_BY_EXT.get(ext)
    if not mime:
        raise Http404
    try:
        handle = measurement.report.open('rb')
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(
        handle, content_type=mime, as_attachment='descargar' in request.GET,
        filename=f'informe-{measurement.date.isoformat()}.{ext}')
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
def body_report(request, pk):
    """El informe: lo ve un entrenador del centro o el propio cliente."""
    m = get_object_or_404(BodyMeasurement.objects.for_user(request.user).select_related('client'), pk=pk)
    if not (request.user.is_trainer or m.client.user_id == request.user.pk):
        raise PermissionDenied
    return _report_response(request, m)


def body_report_file(request, token):
    """Con enlace firmado y que caduca: el que abre la app en el navegador del móvil."""
    return _report_response(request, get_object_or_404(BodyMeasurement, pk=scale_report.read_report_token(token)))


@trainer_required
def pr_create(request, client_pk):
    return _quick_add(request, client_pk, StrengthPRForm,
                      'metrics/pr_form.html', 'Récord de fuerza', center=request.user.center)


@trainer_required
def test_create(request, client_pk):
    return _quick_add(request, client_pk, EnduranceTestForm,
                      'metrics/test_form.html', 'Test de resistencia', center=request.user.center)


@trainer_required
def circumference_create(request, client_pk):
    client = get_object_or_404(ClientProfile.objects.for_user(request.user), pk=client_pk)
    last = client.circumference_measurements.first()
    if request.method == 'POST':
        form = CircumferenceMeasurementForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.client = client
            obj.save()
            messages.success(request, 'Medidas corporales registradas.')
            return _detail(client_pk)
    else:
        form = CircumferenceMeasurementForm()

    field_points = []
    for p in POINTS:
        fp = dict(p)
        fp['bound_field'] = form[p['field']]
        field_points.append(fp)

    last_values = None
    if last:
        last_values = {f: (float(v) if (v := getattr(last, f)) is not None else None) for f in FIELD_NAMES}

    return render(request, 'metrics/circumference_form.html', {
        'form': form, 'client': client, 'title': 'Medidas corporales',
        'field_points': field_points, 'last': last, 'last_values': last_values,
    })


@trainer_required
@require_POST
def body_delete(request, pk):
    obj = get_object_or_404(BodyMeasurement.objects.for_user(request.user), pk=pk)
    client_id = obj.client_id
    obj.delete()
    messages.success(request, 'Medición eliminada.')
    return _detail(client_id)


@trainer_required
@require_POST
def pr_delete(request, pk):
    obj = get_object_or_404(StrengthPR.objects.for_user(request.user), pk=pk)
    client_id = obj.client_id
    obj.delete()
    messages.success(request, 'Récord eliminado.')
    return _detail(client_id)


@trainer_required
@require_POST
def test_delete(request, pk):
    obj = get_object_or_404(EnduranceTest.objects.for_user(request.user), pk=pk)
    client_id = obj.client_id
    obj.delete()
    messages.success(request, 'Test eliminado.')
    return _detail(client_id)


@trainer_required
@require_POST
def circumference_delete(request, pk):
    obj = get_object_or_404(CircumferenceMeasurement.objects.for_user(request.user), pk=pk)
    client_id = obj.client_id
    obj.delete()
    messages.success(request, 'Medidas eliminadas.')
    return _detail(client_id)


# -- Catálogo de pruebas físicas ---------------------------------------------
def _own_test_type(request, pk):
    """Solo las del propio centro se editan; las comunes son de todos."""
    return get_object_or_404(EnduranceTestType.objects.filter(center=request.user.center), pk=pk)


@trainer_required
def test_type_list(request):
    tests = EnduranceTestType.objects.for_user(request.user).annotate(uses=Count('results'))
    return render(request, 'metrics/test_types.html', {
        'own': [t for t in tests if t.center_id], 'common': [t for t in tests if not t.center_id]})


@trainer_required
def test_type_create(request):
    form = TestTypeForm(request.POST or None, center=request.user.center)
    if request.method == 'POST' and form.is_valid():
        test = form.save()
        messages.success(request, f'«{test.name}» añadida. Ya puedes apuntarla a tus clientes.')
        back = request.GET.get('volver') or ''
        if url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
            return redirect(back)
        return redirect('metrics:test_types')
    return render(request, 'metrics/test_type_form.html', {'form': form, 'is_create': True})


@trainer_required
def test_type_edit(request, pk):
    test = _own_test_type(request, pk)
    form = TestTypeForm(request.POST or None, instance=test)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Prueba actualizada.')
        return redirect('metrics:test_types')
    return render(request, 'metrics/test_type_form.html', {'form': form, 'test': test})


@trainer_required
@require_POST
def test_type_delete(request, pk):
    test = _own_test_type(request, pk)
    if test.results.exists():
        messages.error(request, f'«{test.name}» tiene resultados apuntados: bórralos antes desde las fichas.')
    else:
        test.delete()
        messages.success(request, f'«{test.name}» eliminada.')
    return redirect('metrics:test_types')


# --- Subida del informe desde el navegador del móvil (cliente o entrenador) ---
# La app no lleva módulo de portapapeles (ni de galería en la 1.0.1); abre esta
# página con un enlace firmado (sin sesión) y el navegador sí deja pegar y elegir de Fotos.

UPLOAD_FIELDS = ('date', 'weight_kg', 'body_fat_pct', 'muscle_mass_pct', 'water_pct', 'visceral_fat', 'basal_metabolism')


def _upload_target(token):
    """(cliente, entrenador o None) del enlace; (None, None) si ya no vale."""
    payload = scale_report.read_upload_token(token)
    if not payload:
        return None, None
    if payload['trainer']:
        trainer = User.objects.filter(pk=payload['trainer'], is_active=True).first()
        if trainer is None or not trainer.is_trainer:
            return None, None
        return ClientProfile.objects.for_user(trainer).filter(pk=payload['client']).first(), trainer
    profile = ClientProfile.objects.select_related('user').filter(pk=payload['client']).first()
    if profile is None or not profile.user.is_active or not profile.shows_body_composition:
        return None, None
    return profile, None


def client_upload(request, token):
    profile, trainer = _upload_target(token)
    if profile is None:
        return render(request, 'metrics/client_upload_invalid.html', status=404)
    return render(request, 'metrics/client_upload.html', {
        'profile': profile, 'token': token, 'by_trainer': trainer is not None})


@csrf_exempt  # el enlace firmado hace de credencial: no hay sesión ni cookie que proteger
@require_POST
def client_upload_read(request, token):
    if _upload_target(token)[0] is None:
        return JsonResponse({'error': 'El enlace ha caducado. Vuelve a abrirlo desde la app.'}, status=403)
    uploaded = request.FILES.get('report')
    if not uploaded:
        return JsonResponse({'error': 'Elige el informe.'}, status=400)
    try:
        values = scale_report.read(uploaded.read())
    except scale_report.ReportError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    if values.get('weight_kg') is None:
        return JsonResponse({'error': 'No encuentro el peso en el informe.'}, status=400)
    return JsonResponse(scale_report.as_json(values))


@csrf_exempt
@require_POST
def client_upload_save(request, token):
    from api.serializers import BodyMeasurementSerializer

    profile, trainer = _upload_target(token)
    if profile is None:
        return JsonResponse({'error': 'El enlace ha caducado. Vuelve a abrirlo desde la app.'}, status=403)
    if not request.FILES.get('report'):
        return JsonResponse({'error': 'Elige el informe.'}, status=400)
    data = {name: request.POST[name] for name in UPLOAD_FIELDS if request.POST.get(name)}
    data['report'] = request.FILES['report']
    serializer = BodyMeasurementSerializer(data=data, context={'request': request})
    if not serializer.is_valid():
        first = next(iter(serializer.errors.values()))
        return JsonResponse({'error': str(first[0] if isinstance(first, list) else first)}, status=400)
    measurement = serializer.save(client=profile)
    if trainer is None:
        scale_report.notify_trainer(profile, measurement)
    return JsonResponse({'ok': True})
