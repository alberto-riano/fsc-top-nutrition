"""
Cuestionario inicial de futbolistas: sus secciones y el formato que usa la app
para pintarlo (el mismo formulario valida en la web y en la API).
"""
from django import forms
from django.utils import timezone

SECTIONS = [
    ('Datos personales', None, [
        'team', 'category', 'dominant_foot', 'height_cm', 'weight_kg', 'guardian_email']),
    ('Fútbol', None, [
        'years_playing', 'weekly_trainings', 'weekly_matches', 'other_sports',
        'strengths', 'areas_to_improve', 'season_goals']),
    ('Hábitos diarios', None, [
        'wake_time', 'sleep_time', 'sleep_hours', 'daily_routine', 'screen_time']),
    ('Entrenamiento', None, [
        'gym_experience', 'trainer_experience', 'trainer_experience_detail',
        'weekly_availability_days', 'session_duration_minutes']),
    ('¿Cómo te ves?', 'Del 1 (flojo) al 5 (muy bien).', [
        'rating_endurance', 'rating_strength', 'rating_speed', 'rating_jump_power',
        'rating_agility', 'rating_change_of_direction', 'rating_balance', 'rating_flexibility']),
    ('Salud y lesiones', None, [
        'had_major_injury', 'injury_ankle_sprain', 'injury_knee', 'injury_muscle_tear',
        'injury_hamstring', 'injury_pubalgia', 'injury_lower_back', 'injury_fracture',
        'injury_other', 'injury_other_detail', 'current_pain', 'painful_movements',
        'physio_treatment', 'medication', 'medical_conditions', 'doctor_restricted_exercise']),
    ('Alimentación', None, [
        'meals_per_day', 'water_intake', 'breakfast', 'pre_training_meal', 'post_training_dinner',
        'liked_foods', 'disliked_foods', 'junk_food_frequency', 'supplements']),
    ('Objetivos', 'Marca todos los que quieras.', [
        'goal_faster', 'goal_more_strength', 'goal_jump_higher', 'goal_better_acceleration',
        'goal_change_direction', 'goal_less_fatigue', 'goal_prevent_injuries',
        'goal_injury_recovery', 'goal_season_fitness', 'goal_trials_prep', 'goal_other']),
    ('Disponibilidad', None, ['available_days', 'available_schedule', 'important_dates']),
    ('Para los padres', 'Solo lo lee tu entrenador.', ['parent_notes']),
]


def _kind(field):
    widget = field.widget
    if isinstance(widget, forms.CheckboxInput):
        return 'bool'
    if isinstance(field, forms.TypedChoiceField) or isinstance(field, forms.ChoiceField):
        return 'choice'
    if isinstance(field, forms.TimeField):
        return 'time'
    if isinstance(field, forms.IntegerField):
        return 'int'
    if isinstance(field, forms.DecimalField):
        return 'decimal'
    if isinstance(widget, forms.Textarea):
        return 'textarea'
    return 'email' if isinstance(field, forms.EmailField) else 'text'


def _value(value):
    if value is None:
        return None
    if hasattr(value, 'strftime') and not hasattr(value, 'year'):
        return value.strftime('%H:%M')
    if isinstance(value, bool):
        return value
    return str(value) if not isinstance(value, (int, str)) else value


def schema(form):
    """Secciones con sus campos y valores actuales, para la app."""
    sections = []
    for title, hint, names in SECTIONS:
        fields = []
        for name in names:
            field = form.fields[name]
            item = {'name': name, 'label': field.label, 'kind': _kind(field),
                    'value': _value(getattr(form.instance, name))}
            if item['kind'] == 'choice':
                item['choices'] = [{'value': v, 'label': str(l)} for v, l in field.choices if v != '']
            fields.append(item)
        sections.append({'title': title, 'hint': hint, 'fields': fields})
    return sections


def save(form):
    """Guarda el cuestionario y lo da por rellenado."""
    questionnaire = form.save(commit=False)
    if questionnaire.completed_at is None:
        questionnaire.completed_at = timezone.now()
    questionnaire.save()
    return questionnaire
