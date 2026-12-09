from django import forms
from django.db import models

from .body_map import POINTS
from .scale_report import MAX_BYTES, ReportError, attach, file_kind
from .models import (
    BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, Exercise, StrengthPR,
)

INPUT = (
    'block w-full rounded-xl border-gray-300 bg-white px-3 py-2.5 '
    'text-gray-900 placeholder:text-gray-400 shadow-sm focus:border-brand-500 '
    'focus:ring-brand-500 sm:text-sm'
)


def _style(fields):
    for field in fields.values():
        css = field.widget.attrs.get('class', '')
        field.widget.attrs['class'] = (css + ' ' + INPUT).strip()


class BodyMeasurementForm(forms.ModelForm):
    # No es el campo del modelo: se guarda con un nombre propio (scale_report.attach).
    report_file = forms.FileField(
        label='Informe de la báscula', required=False,
        help_text='PDF o imagen del informe. Lo verá el cliente en su app.',
        widget=forms.ClearableFileInput(attrs={'accept': 'application/pdf,image/*'}))

    class Meta:
        model = BodyMeasurement
        fields = ['date', 'weight_kg', 'body_fat_pct', 'muscle_mass_pct', 'water_pct',
                  'visceral_fat', 'basal_metabolism', 'notes']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)
        self.fields['report_file'].widget.attrs['class'] = (
            'block w-full text-sm text-gray-600 file:mr-3 file:rounded-full file:border-0 '
            'file:bg-brand-50 file:px-4 file:py-2 file:font-semibold file:text-brand-700')

    def clean_report_file(self):
        uploaded = self.cleaned_data.get('report_file')
        if uploaded:
            head = uploaded.read(64 * 1024)
            uploaded.seek(0)
            if uploaded.size > MAX_BYTES:
                raise forms.ValidationError('El archivo es demasiado grande (máximo 15 MB).')
            try:
                if head[:5] != b'%PDF-':
                    file_kind(uploaded.read())
                    uploaded.seek(0)
            except ReportError as exc:
                raise forms.ValidationError(str(exc)) from exc
        return uploaded

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get('report_file'):
            attach(obj, self.cleaned_data['report_file'])
        if commit:
            obj.save()
        return obj


class StrengthPRForm(forms.ModelForm):
    class Meta:
        model = StrengthPR
        fields = ['exercise', 'date', 'weight_kg', 'reps']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, center, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['exercise'].queryset = Exercise.objects.for_center(center.pk)
        _style(self.fields)


class EnduranceTestForm(forms.ModelForm):
    class Meta:
        model = EnduranceTest
        fields = ['test_type', 'date', 'value']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, center, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['test_type'].queryset = EnduranceTestType.objects.for_center(center.pk)
        _style(self.fields)


class CircumferenceMeasurementForm(forms.ModelForm):
    class Meta:
        model = CircumferenceMeasurement
        fields = ['date'] + [p['field'] for p in POINTS] + ['notes']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)
        for p in POINTS:
            self.fields[p['field']].widget.attrs.update({
                'x-model.number': f"values.{p['field']}",
                'inputmode': 'decimal',
                'placeholder': '—',
                'step': '0.5',
                'class': ('w-12 rounded-full border-0 bg-transparent px-1 py-1.5 text-center '
                           'text-xs font-bold text-gray-900 placeholder:text-gray-400 '
                           'focus:ring-0 focus:outline-none'),
            })


class TestTypeForm(forms.ModelForm):
    """Una prueba física del catálogo del centro (saltos, plancha, isométricos...)."""

    class Meta:
        model = EnduranceTestType
        fields = ['name', 'unit', 'lower_is_better', 'description']
        widgets = {'unit': forms.RadioSelect}
        labels = {'lower_is_better': 'Menos es mejor (p. ej. un sprint: cuanto menos tiempo, mejor)'}

    def __init__(self, *args, center=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.center = center or self.instance.center
        self.fields['name'].widget.attrs.update({'placeholder': 'p. ej. Salto con contramovimiento (CMJ)', 'class': INPUT})
        self.fields['description'].widget.attrs.update({'placeholder': 'p. ej. 3 intentos, se apunta el mejor', 'class': INPUT})
        self.fields['lower_is_better'].widget.attrs['class'] = 'h-4 w-4 rounded border-gray-300 text-brand-600'

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        taken = EnduranceTestType.objects.filter(name__iexact=name).filter(
            models.Q(center=self.center) | models.Q(center__isnull=True)).exclude(pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError('Ya hay una prueba con ese nombre.')
        return name

    def save(self, commit=True):
        self.instance.center = self.center
        return super().save(commit)
