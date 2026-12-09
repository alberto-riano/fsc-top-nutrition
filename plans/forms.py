from django import forms
from django.db import models

from .models import Plan, PlanProduct, Product

INPUT = (
    'block w-full rounded-xl border-gray-300 bg-white px-3 py-2.5 '
    'text-gray-900 placeholder:text-gray-400 shadow-sm focus:border-brand-500 '
    'focus:ring-brand-500 sm:text-sm'
)


class PlanForm(forms.ModelForm):
    archive_previous = forms.BooleanField(
        label='Archivar el plan anterior de este tipo', required=False, initial=True)

    class Meta:
        model = Plan
        fields = ['plan_type', 'title', 'content', 'pdf', 'date']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'content': forms.Textarea(attrs={'rows': 10}),
        }

    def __init__(self, *args, products=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Productos recomendados (solo en planes de alimentación): los del catálogo
        # activos y los que ya tiene este plan aunque se hayan archivado.
        current = {pp.product_id: pp.note for pp in self.instance.plan_products.all()} if self.instance.pk else {}
        products = products if products is not None else Product.objects.none()
        self.products = list(
            products.filter(models.Q(active=True) | models.Q(pk__in=current)).order_by('name'))
        self.product_rows = [
            {'product': p, 'checked': p.pk in current, 'note': current.get(p.pk, '')} for p in self.products]
        if self.is_bound:
            picked = set(self.data.getlist('product'))
            for row in self.product_rows:
                row['checked'] = str(row['product'].pk) in picked
                row['note'] = self.data.get(f'note_{row["product"].pk}', '').strip()[:160]
        self.chosen = []
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = (
                    'h-5 w-5 rounded border-gray-300 bg-white '
                    'text-brand-500 focus:ring-brand-500')
            else:
                css = field.widget.attrs.get('class', '')
                field.widget.attrs['class'] = (css + ' ' + INPUT).strip()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('plan_type') == Plan.TYPE_NUTRITION:
            self.chosen = [(r['product'], r['note']) for r in self.product_rows if r['checked']]
        has_pdf = cleaned.get('pdf') or (self.instance.pk and self.instance.pdf)
        if not cleaned.get('content') and not has_pdf and not self.chosen:
            raise forms.ValidationError('Añade contenido de texto, un PDF o algún producto recomendado.')
        return cleaned

    def save_products(self, plan):
        """Deja en el plan justo los productos elegidos, con su pauta."""
        plan.plan_products.all().delete()
        PlanProduct.objects.bulk_create([
            PlanProduct(plan=plan, product=product, note=note, order=i)
            for i, (product, note) in enumerate(self.chosen)])


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ['icon', 'name', 'brand', 'url', 'description']
        labels = {'url': 'Enlace de compra'}
        widgets = {'url': forms.URLInput(attrs={'placeholder': 'https://'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'input'
