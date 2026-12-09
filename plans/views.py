from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST

from accounts.decorators import can_required, trainer_required
from clients.models import ClientProfile
from .forms import PlanForm, ProductForm
from .models import Plan, Product
from .services import read_pdf_token, remove_product


def _detail(client_pk, tab='planes'):
    return redirect(f"{reverse('clients:detail', kwargs={'pk': client_pk})}?tab={tab}")


@trainer_required
def plan_create(request, client_pk):
    client = get_object_or_404(ClientProfile.objects.for_user(request.user), pk=client_pk)
    if request.method == 'POST':
        form = PlanForm(request.POST, request.FILES, products=_catalog(request))
        if form.is_valid():
            plan = form.save(commit=False)
            plan.client = client
            if form.cleaned_data.get('archive_previous'):
                client.plans.filter(plan_type=plan.plan_type, archived=False).update(archived=True)
            plan.save()
            form.save_products(plan)
            messages.success(request, 'Plan guardado.')
            return _detail(client_pk)
    else:
        form = PlanForm(products=_catalog(request), initial={'plan_type': request.GET.get('tipo') or None})
    return render(request, 'plans/form.html', {'form': form, 'client': client, 'is_create': True})


@trainer_required
def plan_edit(request, pk):
    plan = get_object_or_404(Plan.objects.for_user(request.user).select_related('client'), pk=pk)
    if request.method == 'POST':
        form = PlanForm(request.POST, request.FILES, instance=plan, products=_catalog(request))
        if form.is_valid():
            plan = form.save()
            form.save_products(plan)
            messages.success(request, 'Plan actualizado.')
            return _detail(plan.client_id)
    else:
        form = PlanForm(instance=plan, products=_catalog(request))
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


# -- Productos que recomienda el centro -------------------------------------

def _product(request, pk):
    return get_object_or_404(Product.objects.for_user(request.user), pk=pk)


@trainer_required
def product_list(request):
    q = (request.GET.get('q') or '').strip()
    products = Product.objects.for_user(request.user).annotate(plans_count=Count('plan_products'))
    if q:
        products = products.filter(Q(name__icontains=q) | Q(brand__icontains=q) | Q(description__icontains=q))
    return render(request, 'products/list.html', {
        'q': q,
        'products': [p for p in products if p.active],
        'archived': [p for p in products if not p.active],
    })


@can_required('products')
def product_create(request):
    form = ProductForm(request.POST or None, instance=Product(center=request.user.center))
    if request.method == 'POST' and form.is_valid():
        product = form.save()
        messages.success(request, f'«{product.name}» añadido.')
        return redirect('plans:products')
    return render(request, 'products/form.html', {'form': form, 'is_create': True, **_icon_options()})


@can_required('products')
def product_edit(request, pk):
    product = _product(request, pk)
    form = ProductForm(request.POST or None, instance=product)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Producto actualizado.')
        return redirect('plans:products')
    return render(request, 'products/form.html', {'form': form, 'product': product, **_icon_options()})


@can_required('products')
@require_POST
def product_remove(request, pk):
    product = _product(request, pk)
    name = product.name
    if remove_product(product):
        messages.success(request, f'«{name}» está en planes de clientes: se archiva y ellos lo siguen viendo.')
    else:
        messages.success(request, f'«{name}» eliminado.')
    return redirect('plans:products')


@can_required('products')
@require_POST
def product_restore(request, pk):
    product = _product(request, pk)
    product.active = True
    product.save(update_fields=['active', 'updated_at'])
    messages.success(request, f'«{product.name}» vuelve al catálogo.')
    return redirect('plans:products')


def _icon_options():
    """Los iconos del selector y sus nombres (para el texto «Icono: Proteína»)."""
    import json
    from .models import PRODUCT_ICONS
    return {'icon_choices': PRODUCT_ICONS, 'icon_labels': json.dumps(dict(PRODUCT_ICONS))}


def _catalog(request):
    return Product.objects.for_user(request.user)
