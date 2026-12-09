from datetime import datetime

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from bonos.models import SESSION_TYPE_CHOICES
from clients.models import ClientProfile

DURATIONS = [(30, '30 min'), (45, '45 min'), (60, '1 h'), (90, '1 h 30'), (120, '2 h')]


def team_of(user):
    return get_user_model().objects.filter(center=user.center, role='admin', is_active=True).order_by('first_name')


class PlannedSessionForm(forms.Form):
    """Programar (o cambiar) una sesión. La web y la app validan con este mismo formulario."""

    clients = forms.ModelMultipleChoiceField(
        queryset=ClientProfile.objects.none(), label='Quién viene',
        error_messages={'required': 'Elige al menos una persona.',
                        'invalid_choice': 'Algún cliente ya no está activo. Vuelve a elegirlos.',
                        'invalid_pk_value': 'Algún cliente ya no está activo. Vuelve a elegirlos.'})
    date = forms.DateField(label='Día', widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                           error_messages={'required': 'Elige el día.'})
    time = forms.TimeField(label='Hora', widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
                           error_messages={'required': 'Elige la hora.'})
    duration_minutes = forms.TypedChoiceField(label='Duración', choices=DURATIONS, coerce=int, initial=60,
                                                required=False, empty_value=60)
    session_type = forms.ChoiceField(label='Tipo', choices=[('', 'Según su bono')] + SESSION_TYPE_CHOICES,
                                     required=False)
    trainer = forms.ModelChoiceField(queryset=get_user_model().objects.none(), label='Entrenador', required=False)
    notes = forms.CharField(label='Notas', required=False, max_length=1000,
                            widget=forms.Textarea(attrs={'rows': 2, 'placeholder': 'Opcional: qué vais a trabajar'}))

    def __init__(self, *args, user, instance=None, **kwargs):
        if instance is not None and 'initial' not in kwargs:
            local = timezone.localtime(instance.starts_at)
            kwargs['initial'] = {
                'clients': list(instance.clients.all()), 'date': local.date(), 'time': local.time(),
                'duration_minutes': instance.duration_minutes, 'session_type': instance.session_type,
                'trainer': instance.trainer, 'notes': instance.notes,
            }
        super().__init__(*args, **kwargs)
        self.user = user
        self.instance = instance
        clients = ClientProfile.objects.for_user(user).filter(active=True)
        if instance is not None:
            # Quien ya estaba apuntado sigue siendo válido aunque lo hayan dado de baja.
            clients = clients | ClientProfile.objects.filter(pk__in=instance.clients.values('pk'))
        self.fields['clients'].queryset = clients.select_related('user').distinct() \
            .order_by('user__first_name', 'user__last_name')
        if user.sees_all_clients:
            self.fields['trainer'].queryset = team_of(user)
            self.fields['trainer'].empty_label = None
            self.fields['trainer'].initial = self.initial.get('trainer') or user
        else:
            del self.fields['trainer']

    def clean(self):
        data = super().clean()
        day, time = data.get('date'), data.get('time')
        if day and time:
            data['starts_at'] = timezone.make_aware(datetime.combine(day, time))
        return data

    def values(self):
        """Lo que hay que pasar a `plan_session` / `update_planned`."""
        data = self.cleaned_data
        return {
            'clients': list(data['clients']),
            'starts_at': data['starts_at'],
            'duration_minutes': data['duration_minutes'],
            'notes': data.get('notes', '').strip(),
            'trainer': data.get('trainer') or (self.instance.trainer if self.instance else None) or self.user,
            'session_type': data.get('session_type') or '',
        }
