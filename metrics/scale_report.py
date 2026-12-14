"""
Lectura del informe de composición corporal de la báscula (RENPHO).

El cliente lo recibe como PDF o como imagen. Del PDF se saca el texto; si no
lo tiene (o es una foto metida en un PDF), se pasa a imagen y se lee con OCR
(Tesseract), igual que las imágenes. Todo se hace en el servidor: el informe
no sale de aquí.

Lo que se devuelve es una propuesta: el entrenador la revisa antes de guardar.
"""
import io
import os
import re
import unicodedata
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError

MAX_BYTES = 15 * 1024 * 1024
MAX_SIZE = (2400, 4800)
IMAGE_TYPES = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp', 'HEIF': 'image/heic', 'MPO': 'image/jpeg'}

# Orden de las filas de «Análisis de composición corporal»: cada una es
# «valor  rango-óptimo  evaluación», y ese par valor/rango es fácil de encontrar.
TABLE_ROWS = ['weight', 'fat_mass', 'bone_mass', 'protein_mass', 'water_mass', 'muscle_mass', 'skeletal_muscle']

MONTHS = {
    'ene': 1, 'feb': 2, 'mar': 3, 'abr': 4, 'may': 5, 'jun': 6,
    'jul': 7, 'ago': 8, 'sep': 9, 'set': 9, 'oct': 10, 'nov': 11, 'dic': 12,
    'jan': 1, 'apr': 4, 'aug': 8, 'dec': 12,
}


class ReportError(Exception):
    """El archivo no es un informe que se pueda leer; el mensaje es para el usuario."""


def file_kind(raw):
    """('application/pdf' | 'image/…', extensión) o ReportError si no es ni una cosa ni la otra."""
    if raw[:5] == b'%PDF-':
        return 'application/pdf', 'pdf'
    try:
        with Image.open(io.BytesIO(raw)) as im:
            fmt = im.format
    except (UnidentifiedImageError, OSError) as exc:
        raise ReportError('Sube el informe en PDF o como imagen (JPG, PNG o WEBP).') from exc
    if fmt not in IMAGE_TYPES:
        raise ReportError('Sube el informe en PDF o como imagen (JPG, PNG o WEBP).')
    mime = IMAGE_TYPES[fmt]
    return mime, mime.split('/')[1].replace('jpeg', 'jpg')


def read(raw):
    """
    Los valores del informe: {'date', 'weight_kg', 'body_fat_pct', 'muscle_mass_pct',
    'water_pct', 'visceral_fat', 'basal_metabolism', 'extra': {...}}. Lo que no se
    encuentre no aparece. ReportError si no se reconoce como informe de la báscula.
    """
    if len(raw) > MAX_BYTES:
        raise ReportError('El archivo es demasiado grande (máximo 15 MB).')
    mime, _ = file_kind(raw)
    if mime == 'application/pdf':
        text, pages = _pdf_text(raw)
        values = parse(text)
        if 'weight_kg' not in values:
            # El informe va en una página: se para en la primera que se lee.
            for page in pages():
                values = _read_image(page)
                if 'weight_kg' in values:
                    break
    else:
        with Image.open(io.BytesIO(raw)) as im:
            values = _read_image(im)
    if 'weight_kg' not in values:
        raise ReportError(
            'No hemos encontrado los datos en el informe. Comprueba que es el de la báscula '
            'y que se lee bien, o mételos a mano.')
    return values


# -- Lectura --------------------------------------------------------------------

def _pdf_text(raw):
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(raw)
    except pdfium.PdfiumError as exc:
        raise ReportError('No se ha podido abrir el PDF.') from exc
    pages = [pdf[i] for i in range(min(len(pdf), 3))]
    text = '\n'.join(page.get_textpage().get_text_range() for page in pages)

    def images():
        for page in pages:
            yield page.render(scale=2.5).to_pil()

    return text, images


def _read_image(image):
    """
    Primero por zonas: se localiza la tabla del informe y se lee cada parte por
    separado, que es más rápido y no depende de la resolución. Si no es la
    plantilla de siempre (una foto torcida, un recorte), se lee la página entera.
    """
    image = _flatten(image)
    values = _read_by_zones(image)
    if 'weight_kg' in values:
        return values
    # Tesseract puede perder un número a un tamaño y verlo a otro.
    for width in (1500, 1800):
        height = round(image.height * width / image.width)
        if height > 8000:  # captura larguísima: no es el informe
            break
        full = parse(_tesseract(image.convert('L').resize((width, height), Image.LANCZOS), '--psm 11'))
        if 'weight_kg' in full:
            return full
    return values


def _flatten(image):
    """Derecha y en RGB; lo transparente, en blanco (si no, saldría negro)."""
    # Con esto sobra para leerlo; una imagen enorme agotaría la memoria del servidor.
    image.draft('RGB', MAX_SIZE)
    image.thumbnail(MAX_SIZE, Image.LANCZOS)
    image = ImageOps.exif_transpose(image)
    if image.mode in ('RGBA', 'LA', 'PA') or 'transparency' in image.info:
        image = image.convert('RGBA')
        white = Image.new('RGBA', image.size, 'white')
        image = Image.alpha_composite(white, image)
    return image.convert('RGB')


def _tesseract(image, config, lang=None):
    import pytesseract

    # Con varios hilos, en un servidor pequeño tarda entre cinco y diez veces más.
    os.environ.setdefault('OMP_THREAD_LIMIT', '1')
    try:
        if lang is None:
            # spa+eng tarda más y no lee mejor
            lang = 'spa' if 'spa' in pytesseract.get_languages(config='') else 'eng'
        return pytesseract.image_to_string(image, lang=lang, config=config, timeout=45)
    except pytesseract.TesseractNotFoundError as exc:
        raise ReportError('La lectura de informes no está disponible ahora mismo. Mete los datos a mano.') from exc
    except RuntimeError as exc:  # timeout
        raise ReportError('El informe ha tardado demasiado en leerse. Prueba con otra imagen.') from exc


# Plantilla del informe, en píxeles de la imagen original (1131 de ancho). La
# cabecera azul de la primera tabla sirve de ancla: dice dónde está y a qué escala.
HEADER_LEFT, HEADER_TOP, HEADER_WIDTH, HEADER_HEIGHT = 46, 215, 608, 38
SECOND_HEADER_GAP = 1201  # hasta la otra cabecera igual, la de «Impedancia bioeléctrica»
ZONE_VALUES = (222, 255, 368, 518)
ZONE_DATE = (810, 136, 1100, 168)
ZONE_SCORE = (725, 222, 1100, 275)
ZONE_OBESITY = (725, 606, 1100, 718)
ZONE_OTHERS = (725, 1334, 1100, 1518)
ZONE_WHR = (725, 1520, 1100, 1546)  # aparte: lleva la nota del pie pegada


def _table_headers(image):
    """(izquierda, arriba, ancho) de las franjas azules que pueden ser la cabecera de la tabla."""
    scale = min(1, 1200 / image.width)
    small = image.resize((round(image.width * scale), round(image.height * scale))) if scale < 1 else image
    red, green, blue = small.split()
    mask = ImageChops.multiply(
        ImageChops.multiply(red.point(lambda v: 255 * (v < 125)), green.point(lambda v: 255 * (60 < v < 150))),
        blue.point(lambda v: 255 * (v > 180)))
    width, data = small.width, mask.tobytes()

    slack = max(3, width // 100)  # los bordes bailan con la compresión JPEG
    # Tramo azul seguido, con los huecos de las letras. La nota («81»), también azul,
    # cae a la misma altura que la cabecera, pero más separada.
    stretch = re.compile(rb'\xff+(?:\x00{1,%d}\xff+)*' % max(2, width * 4 // 100))
    bands = []
    for y in range(small.height):
        longest = max(stretch.finditer(data, y * width, (y + 1) * width), key=lambda m: m.end() - m.start(), default=None)
        if not longest:
            continue
        left, right = longest.start() - y * width, longest.end() - 1 - y * width
        if right - left < width * 0.2 or longest.group().count(b'\xff') < (right - left) * 0.5:
            continue
        # Las letras de la cabecera estropean alguna fila: la franja sigue si vuelve enseguida.
        band = next((b for b in bands if y - b[3] <= slack + 1
                     and abs(left - b[0]) <= slack and abs(right - b[1]) <= slack), None)
        if band:
            band[3] = y
        else:
            bands.append([left, right, y, y])
    ratio = HEADER_WIDTH / HEADER_HEIGHT
    return [
        (left / scale, top / scale, (right - left + 1) / scale)
        for left, right, top, bottom in bands
        if 0.75 * ratio < (right - left + 1) / (bottom - top + 1) < 1.3 * ratio
    ]


def _read_by_zones(image):
    headers = _table_headers(image)
    for left, top, width in headers[:2]:
        scale = width / HEADER_WIDTH
        # Un 1 % de error en el ancho son 13 píxeles al pie de la página: con las dos
        # cabeceras la escala sale mucho más fina.
        for _, other, _ in headers:
            fine = (other - top) / SECOND_HEADER_GAP
            if abs(fine / scale - 1) < 0.04:
                scale = fine
                break

        def zone(box, zoom=3):
            x0, y0, x1, y1 = box
            crop = image.crop((
                round(left + (x0 - HEADER_LEFT) * scale), round(top + (y0 - HEADER_TOP) * scale),
                round(left + (x1 - HEADER_LEFT) * scale), round(top + (y1 - HEADER_TOP) * scale)))
            size = (round((x1 - x0) * zoom), round((y1 - y0) * zoom))
            # Un margen blanco: pegado al borde, Tesseract se come letras.
            return ImageOps.expand(crop.convert('L').resize(size, Image.LANCZOS), 30, 255)

        table = _zone_table(zone)
        if not table:
            continue
        text = '\n'.join([
            _tesseract(zone(ZONE_SCORE, 2), '--psm 7'), _tesseract(zone(ZONE_OBESITY), '--psm 6'),
            _tesseract(zone(ZONE_WHR), '--psm 7')])
        # Si falta algo importante se repite a otra escala. Lo que no salga, no aparece.
        for box, psm, wanted in [
            (ZONE_DATE, 7, {'date'}), (ZONE_OTHERS, 6, {'visceral_fat', 'basal_metabolism'}),
        ]:
            for zoom in (3, 2, 4):
                text += '\n' + _tesseract(zone(box, zoom), f'--psm {psm}')
                if wanted <= parse(text).keys():
                    break
        return parse(text, table)
    return {}


def _zone_table(zone):
    """Los siete pesos de la tabla, o {} si no salen todos o no cuadran entre sí."""
    for zoom in (3, 4, 2):
        text = _tesseract(zone(ZONE_VALUES, zoom), '--psm 6 -c tessedit_char_whitelist=0123456789.', 'eng')
        # Siempre llevan dos decimales, así que da igual si se ha perdido el punto.
        numbers = [Decimal(d) / 100 for d in (re.sub(r'\D', '', line) for line in text.splitlines()) if len(d) >= 2]
        if len(numbers) == len(TABLE_ROWS):
            table = dict(zip(TABLE_ROWS, numbers))
            if _adds_up(table):
                return table
    return {}


def _adds_up(table):
    """Músculo = agua + proteína, y peso = grasa + músculo + hueso: un dígito mal leído se nota."""
    return (
        20 <= table['weight'] <= 300
        and table['skeletal_muscle'] < table['muscle_mass']
        and abs(table['water_mass'] + table['protein_mass'] - table['muscle_mass']) <= Decimal('0.3')
        and abs(table['fat_mass'] + table['muscle_mass'] + table['bone_mass'] - table['weight']) <= Decimal('0.3')
    )


# -- Interpretación ---------------------------------------------------------------

def _plain(text):
    """Sin acentos, en minúsculas y con los saltos de línea como espacios."""
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', text.lower())


def _num(value):
    return Decimal(value.replace(',', '.'))


def _first(pattern, text):
    match = re.search(pattern, text)
    return _num(match.group(1)) if match else None


def _pct(part, whole):
    return (part * 100 / whole).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def parse(text, table=None):
    """Los valores que hay en el texto. `table`: los pesos de la tabla, si ya se han leído aparte."""
    text = _plain(text)
    out, extra = {}, {}

    # Tabla de composición: «83.15 63.30-85.70», en el orden de TABLE_ROWS.
    pairs = re.findall(r'(\d{1,3}[.,]\d{1,2}) (\d{1,3}[.,]\d{1,2}) ?- ?\d{1,3}[.,]\d{1,2}', text)
    table = table or {}
    if not table and len(pairs) >= len(TABLE_ROWS):
        table = {key: _num(value) for key, (value, _) in zip(TABLE_ROWS, pairs)}
        weight = table['weight']
        # Si algo no cuadra (OCR que se ha comido una fila), no se usa la tabla.
        if not (20 <= weight <= 300 and all(v < weight for k, v in table.items() if k != 'weight')):
            table = {}

    if table:
        weight = table['weight']
        out['weight_kg'] = weight.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
        out['muscle_mass_pct'] = _pct(table['skeletal_muscle'], weight)
        out['water_pct'] = _pct(table['water_mass'], weight)
        for key in TABLE_ROWS[1:]:
            extra[f'{key}_kg'] = float(table[key])

    fat_pct = _first(r'porcentaje de grasa corporal ?: ?(\d{1,2}[.,]\d)', text)
    if fat_pct is None and table:
        fat_pct = _pct(table['fat_mass'], table['weight'])
    if fat_pct is not None and 2 <= fat_pct <= 70:
        out['body_fat_pct'] = fat_pct

    visceral = _first(r'grasa visceral (\d{1,2}(?:[.,]\d)?)\b', text)
    if visceral is not None and visceral <= 60:
        out['visceral_fat'] = visceral
    bmr = _first(r'basal (\d{3,4}) ?kcal', text)
    if bmr is not None and 600 <= bmr <= 5000:
        out['basal_metabolism'] = int(bmr)

    for key, pattern in [
        ('bmi', r'imc ?: ?(\d{2}[.,]\d)'),
        ('score', r'(\d{2,3}) ?/ ?100 puntos'),
        ('metabolic_age', r'edad metab\w* (\d{2})\b'),
        ('subcutaneous_fat_pct', r'grasa subcut\w* (\d{1,2}[.,]\d)'),
        ('fat_free_mass_kg', r'peso corporal sin grasa (\d{2,3}[.,]\d{1,2})'),
        ('whr', r'cintura-cadera\)? (\d[.,]\d{2})'),
    ]:
        value = _first(pattern, text)
        if value is not None:
            extra[key] = float(value)

    match = re.search(r'de la prueba ?: ?(\d{1,2}) (\w{3})\w*\.? (\d{4})', text)
    if match and match.group(2) in MONTHS:
        try:
            measured = date(int(match.group(3)), MONTHS[match.group(2)], int(match.group(1)))
        except ValueError:
            measured = None
        if measured and measured <= date.today():
            out['date'] = measured

    if extra:
        out['extra'] = extra
    return out


# -- Guardar y enseñar el informe ----------------------------------------------------

REPORT_SALT = 'metrics.scale-report'
MIME_BY_EXT = {'pdf': 'application/pdf', 'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp', 'heic': 'image/heic'}
REPORT_MAX_AGE = 12 * 60 * 60


def attach(measurement, uploaded, values=None):
    """
    Guarda el archivo subido como informe de la medición (sin guardar la medición).
    `values` es lo leído si ya se tiene; si no, se intenta leer para guardar los extras.
    """
    import uuid

    from django.core.files.base import ContentFile

    raw = uploaded.read()
    if len(raw) > MAX_BYTES:
        raise ReportError('El archivo es demasiado grande (máximo 15 MB).')
    _, ext = file_kind(raw)
    if values is None:
        try:
            values = read(raw)
        except ReportError:
            values = {}
    measurement.report_data = values.get('extra', {})
    # Nombre propio: el del móvil puede llevar datos personales o repetirse.
    measurement.report.save(f'{uuid.uuid4().hex}.{ext}', ContentFile(raw), save=False)


def report_url(measurement, request=None):
    """Enlace firmado y con caducidad al informe (para la app, que lo abre sin sesión)."""
    if not measurement.report:
        return None
    from django.core import signing
    from django.urls import reverse

    token = signing.dumps(str(measurement.pk), salt=REPORT_SALT)
    path = reverse('metrics:report_file', kwargs={'token': token})
    return request.build_absolute_uri(path) if request else path


def read_report_token(token):
    from django.core import signing

    try:
        return signing.loads(token, salt=REPORT_SALT, max_age=REPORT_MAX_AGE)
    except signing.BadSignature:
        return None


def as_json(values):
    """Los valores leídos, listos para JSON (para rellenar el formulario)."""
    out = {}
    for key, value in values.items():
        if isinstance(value, Decimal):
            out[key] = float(value)
        elif isinstance(value, date):
            out[key] = value.isoformat()
        else:
            out[key] = value
    return out


# --- Subida por el cliente desde una página web (apps sin acceso a la galería) ---

UPLOAD_SALT = 'metrics.client-upload'
UPLOAD_MAX_AGE = 30 * 60


def upload_url(profile, request=None, trainer=None):
    """
    Enlace firmado (30 min) a la página donde se sube el informe de un cliente sin
    sesión. Con `trainer`, lo sube el entrenador desde la ficha.
    """
    from django.core import signing
    from django.urls import reverse

    payload = {'client': str(profile.pk), 'trainer': str(trainer.pk) if trainer else None}
    path = reverse('metrics:client_upload', kwargs={'token': signing.dumps(payload, salt=UPLOAD_SALT)})
    return request.build_absolute_uri(path) if request else path


def read_upload_token(token):
    """{'client': pk, 'trainer': pk o None}, o None si no vale o ha caducado."""
    from django.core import signing

    try:
        payload = signing.loads(token, salt=UPLOAD_SALT, max_age=UPLOAD_MAX_AGE)
    except signing.BadSignature:
        return None
    return payload if isinstance(payload, dict) else None


def notify_trainer(profile, measurement):
    """Avisa al entrenador de que su cliente ha subido un informe."""
    if not profile.trainer_id:
        return
    from accounts.services import send_push_to_user

    send_push_to_user(
        profile.trainer,
        title='Nuevo informe de la báscula',
        body=f'{profile.full_name} ha subido su informe: {measurement.weight_kg} kg.',
        data={'type': 'body_report', 'client_id': str(profile.pk)},
    )
