"""Horario semanal de un centro: siete textos, de lunes a domingo; vacío = cerrado."""
import re

DAYS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
SLOT = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)\s*[-–—]\s*([01]?\d|2[0-3]):([0-5]\d)$')


def clean_day(text):
    """«10:30-14:30,17:00-21:00» → «10:30–14:30, 17:00–21:00». ValueError si no se entiende."""
    text = (text or '').strip()
    if not text or text.lower() == 'cerrado':
        return ''
    slots, last = [], -1
    for part in text.split(','):
        match = SLOT.match(part.strip())
        if not match:
            raise ValueError('Escríbelo así: 10:30–14:30, 17:00–21:00')
        h1, m1, h2, m2 = map(int, match.groups())
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if start >= end or start <= last:
            raise ValueError('Revisa las horas: cada tramo debe acabar después de empezar y sin solaparse.')
        last = end
        slots.append(f'{h1:02d}:{m1:02d}–{h2:02d}:{m2:02d}')
    return ', '.join(slots)


def as_list(hours):
    """Formato de la app: [{day, range}], o [] si el centro no ha puesto horario."""
    if not any(hours or []):
        return []
    return [{'day': day, 'range': value or 'Cerrado'} for day, value in zip(DAYS, hours, strict=True)]


def _minutes(text):
    h, m = text.split(':')
    return int(h) * 60 + int(m)


def status(hours, now):
    """«Abierto · cierra a las 21:00» / «Cerrado · abre mañana a las 10:30»; None sin horario."""
    if not any(hours or []):
        return None
    week = [[slot.split('–') for slot in day.split(', ')] if day else [] for day in hours]
    today, minute = now.weekday(), now.hour * 60 + now.minute
    for start, end in week[today]:
        if _minutes(start) <= minute < _minutes(end):
            return {'open': True, 'label': f'Abierto · cierra a las {end}'}
    for start, _ in week[today]:
        if _minutes(start) > minute:
            return {'open': False, 'label': f'Cerrado · abre a las {start}'}
    for offset in range(1, 8):
        day = (today + offset) % 7
        if week[day]:
            when = 'mañana' if offset == 1 else f'el {DAYS[day].lower()}'
            return {'open': False, 'label': f'Cerrado · abre {when} a las {week[day][0][0]}'}
