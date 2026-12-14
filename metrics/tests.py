import io
import shutil
import tempfile
from datetime import date
from decimal import Decimal
from unittest import mock, skipUnless

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image, ImageDraw

from centers.tests import CenterTestCase

from . import scale_report
from .models import BodyMeasurement

# Lo que devuelve el OCR de un informe real de RENPHO (recortado), con sus fallos.
OCR = """
Identificacién: P26120402_ | Género: Hombre | Edad: 24 | Altura: 184.0cm
| Fecha de la prueba: 4 dic 2026, 10:13:59
Analisis de composici6n corporal
Peso
83.15
63.30-85.70
Estandar
Masa grasa
* La puntuacidn total refleja el valor evaluado de
16.05
9.00-17.90
Estandar
Masa dsea
4.50
3.60-4.50
Estandar
13.39
10.90-13.50
Estandar
Masa proteica
49.14
39.80-49.70
Estandar
agua corporal
Peso éptimo
74.50 kg
Masa muscular
62.53
50.70-63.20
Estandar
Masa muscular
38.33
32.00-39.20
Estandar
IMC: 24.6
Porcentaje de grasa corporal: 19.3 %
Grasa visceral
5
Tasa Metabdlica Basal
1818 kcal
Edad metabdlica
23
"""

def png_bytes():
    out = io.BytesIO()
    Image.new('RGB', (40, 40), 'white').save(out, 'PNG')
    return out.getvalue()


class ParseTests(SimpleTestCase):
    def test_reads_the_renpho_report(self):
        values = scale_report.parse(OCR)
        self.assertEqual(values['weight_kg'], Decimal('83.2'))
        self.assertEqual(values['body_fat_pct'], Decimal('19.3'))
        # «% músculo» en TraCoach es el esquelético: 38,33 de 83,15 kg.
        self.assertEqual(values['muscle_mass_pct'], Decimal('46.1'))
        self.assertEqual(values['water_pct'], Decimal('59.1'))
        self.assertEqual(values['visceral_fat'], Decimal('5'))
        self.assertEqual(values['basal_metabolism'], 1818)
        self.assertEqual(values['date'], date(2026, 12, 4))
        self.assertEqual(values['extra']['bone_mass_kg'], 4.5)
        self.assertEqual(values['extra']['metabolic_age'], 23)

    def test_text_that_is_not_a_report_gives_nothing(self):
        self.assertNotIn('weight_kg', scale_report.parse('Factura nº 12 · Total 83.15 €'))

    def test_a_missing_row_does_not_shift_the_values(self):
        # Si el OCR pierde una fila, mejor no rellenar la tabla que rellenarla mal.
        broken = OCR.replace('4.50\n3.60-4.50', '')
        values = scale_report.parse(broken)
        self.assertNotIn('water_pct', values)

    def test_rejects_files_that_are_not_pdf_or_image(self):
        with self.assertRaises(scale_report.ReportError):
            scale_report.read(b'MZ\x90\x00 not an image')


@skipUnless(shutil.which('tesseract'), 'Necesita Tesseract')
class OcrTests(SimpleTestCase):
    def test_image_inside_a_pdf_goes_through_ocr(self):
        image = Image.new('RGB', (1400, 500), 'white')
        draw = ImageDraw.Draw(image)
        lines = ['Peso 83.15 63.30-85.70', 'Masa grasa 16.05 9.00-17.90', 'Masa osea 4.50 3.60-4.50',
                 'Masa proteica 13.39 10.90-13.50', 'Agua 49.14 39.80-49.70',
                 'Masa muscular 62.53 50.70-63.20', 'Esqueletica 38.33 32.00-39.20']
        for i, line in enumerate(lines):
            draw.text((40, 30 + i * 60), line, fill='black', font_size=40)
        pdf = io.BytesIO()
        image.save(pdf, 'PDF')
        values = scale_report.read(pdf.getvalue())
        self.assertEqual(values['weight_kg'], Decimal('83.2'))
        self.assertEqual(values['muscle_mass_pct'], Decimal('46.1'))


class MediaTestCase(CenterTestCase):
    """Los archivos subidos van a una carpeta temporal."""

    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.url = f'/api/v1/trainer/clients/{self.a.profile.pk}/metrics/body/'

    def upload(self, name='informe.png', content=None):
        return SimpleUploadedFile(name, content or png_bytes(), content_type='image/png')


class ReportUploadTests(MediaTestCase):

    def test_read_report_returns_the_values_to_review(self):
        values = scale_report.parse(OCR)
        with mock.patch.object(scale_report, 'read', return_value=values):
            res = self.a.api().post(self.url + 'read-report/', {'report': self.upload()}, format='multipart')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['weight_kg'], 83.2)
        self.assertEqual(res.json()['date'], '2026-12-04')

    def test_unreadable_report_explains_why(self):
        res = self.a.api().post(self.url + 'read-report/', {'report': self.upload()}, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('No hemos encontrado', res.json()['report'])

    def test_measurement_keeps_the_report_and_the_client_can_open_it(self):
        with mock.patch.object(scale_report, 'read', return_value=scale_report.parse(OCR)):
            res = self.a.api().post(self.url, {
                'date': '2026-12-04', 'weight_kg': '83.2', 'body_fat_pct': '19.3', 'report': self.upload(),
            }, format='multipart')
        self.assertEqual(res.status_code, 201, res.content)
        m = BodyMeasurement.objects.get(pk=res.json()['id'])
        self.assertTrue(m.report.name.endswith('.png'))
        self.assertNotIn('informe', m.report.name)  # nombre propio, no el del móvil
        self.assertEqual(m.report_data['bone_mass_kg'], 4.5)

        # El cliente ve el enlace en su app y lo abre sin sesión (enlace firmado).
        mine = self.a.api(self.a.client_user).get('/api/v1/metrics/body/').json()
        row = next(r for r in mine if r['id'] == str(m.pk))
        file = self.client.get(row['report_url'])
        self.assertEqual(file.status_code, 200)
        self.assertEqual(file['Content-Type'], 'image/png')

        # Desde la web, el cliente sí; otro centro, no.
        self.client.force_login(self.a.client_user)
        self.assertEqual(self.client.get(reverse('metrics:body_report', args=[m.pk])).status_code, 200)
        self.client.force_login(self.b.trainer)
        self.assertEqual(self.client.get(reverse('metrics:body_report', args=[m.pk])).status_code, 404)

        # Al borrar la medición se borra el archivo.
        path = m.report.path
        self.assertEqual(self.a.api().delete(f'/api/v1/trainer/metrics/body/{m.pk}/').status_code, 204)
        self.assertFalse(shutil.os.path.exists(path))

    def test_rejects_a_file_that_is_not_a_report(self):
        res = self.a.api().post(self.url, {
            'weight_kg': '80', 'report': SimpleUploadedFile('x.exe', b'MZ\x90\x00', content_type='image/png'),
        }, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('report', res.json())

    def test_tampered_link_does_not_open_anything(self):
        self.assertEqual(self.client.get(reverse('metrics:report_file', args=['abc'])).status_code, 404)

    def test_web_form_saves_the_report(self):
        self.client.force_login(self.a.trainer)
        with mock.patch.object(scale_report, 'read', side_effect=scale_report.ReportError('x')):
            res = self.client.post(reverse('metrics:body_create', args=[self.a.profile.pk]), {
                'date': '2026-12-04', 'weight_kg': '83.2', 'report_file': self.upload(),
            })
        self.assertEqual(res.status_code, 302)
        m = self.a.profile.body_measurements.latest('created_at')
        self.assertTrue(m.report)
        self.assertEqual(m.report_data, {})


class ClientUploadTests(MediaTestCase):
    """El cliente sube su informe desde la galería, confirma los datos y se guarda."""

    def test_client_reads_and_saves_their_report(self):
        api = self.a.api(self.a.client_user)
        values = scale_report.parse(OCR)
        with mock.patch.object(scale_report, 'read', return_value=values):
            read = api.post('/api/v1/metrics/body/read-report/', {'report': self.upload()}, format='multipart')
        self.assertEqual(read.status_code, 200, read.content)
        self.assertEqual(read.json()['body_fat_pct'], 19.3)

        with mock.patch.object(scale_report, 'read', return_value=values), \
                mock.patch('accounts.services.send_push_to_user') as push:
            res = api.post('/api/v1/metrics/body/', {
                'date': '2026-12-04', 'weight_kg': '83.2', 'body_fat_pct': '19.3', 'report': self.upload(),
            }, format='multipart')
        self.assertEqual(res.status_code, 201, res.content)
        m = BodyMeasurement.objects.get(pk=res.json()['id'])
        self.assertEqual(m.client, self.a.profile)
        self.assertTrue(m.report)
        if self.a.profile.trainer_id:
            push.assert_called_once()

    def test_client_cannot_add_measurements_without_a_report(self):
        res = self.a.api(self.a.client_user).post('/api/v1/metrics/body/', {'weight_kg': '70'}, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.a.profile.body_measurements.filter(weight_kg=70).count(), 1)  # solo la de antes

    def test_trainer_has_no_client_upload(self):
        res = self.a.api().post('/api/v1/metrics/body/read-report/', {'report': self.upload()}, format='multipart')
        self.assertEqual(res.status_code, 403)


class ClientWebUploadTests(MediaTestCase):
    """La página web de subida para la app 1.0.1 (sin galería)."""

    def link(self):
        res = self.a.api(self.a.client_user).post('/api/v1/metrics/body/upload-link/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()['url']

    def test_upload_page_reads_and_saves(self):
        from urllib.parse import urlparse
        path = urlparse(self.link()).path
        self.assertEqual(self.client.get(path).status_code, 200)
        values = scale_report.parse(OCR)
        with mock.patch.object(scale_report, 'read', return_value=values):
            read = self.client.post(path + 'leer/', {'report': self.upload()})
        self.assertEqual(read.status_code, 200, read.content)
        before = self.a.profile.body_measurements.count()
        with mock.patch.object(scale_report, 'read', return_value=values), \
                mock.patch('accounts.services.send_push_to_user'):
            save = self.client.post(path + 'guardar/', {
                'date': '2026-12-04', 'weight_kg': '83.2', 'body_fat_pct': '19.3', 'report': self.upload()})
        self.assertEqual(save.status_code, 200, save.content)
        self.assertEqual(self.a.profile.body_measurements.count(), before + 1)
        self.assertTrue(self.a.profile.body_measurements.latest('created_at').report)

    def test_bad_token_is_rejected(self):
        self.assertEqual(self.client.get('/metricas/subir-informe/nope/').status_code, 404)
        res = self.client.post('/metricas/subir-informe/nope/guardar/', {'weight_kg': '80', 'report': self.upload()})
        self.assertEqual(res.status_code, 403)

    def test_trainer_link_saves_without_notifying(self):
        from urllib.parse import urlparse
        url = f'/api/v1/trainer/clients/{self.a.profile.pk}/metrics/body/upload-link/'
        self.assertEqual(self.a.api(self.a.client_user).post(url).status_code, 403)
        self.assertEqual(self.b.api().post(url).status_code, 404)
        path = urlparse(self.a.api().post(url).json()['url']).path
        self.assertContains(self.client.get(path), 'Pegar informe copiado')
        before = self.a.profile.body_measurements.count()
        with mock.patch.object(scale_report, 'read', return_value=scale_report.parse(OCR)), \
                mock.patch('accounts.services.send_push_to_user') as push:
            save = self.client.post(path + 'guardar/', {
                'date': '2026-12-04', 'weight_kg': '83.2', 'report': self.upload()})
        self.assertEqual(save.status_code, 200, save.content)
        self.assertEqual(self.a.profile.body_measurements.count(), before + 1)
        push.assert_not_called()

    def test_trainer_gets_no_link(self):
        self.assertEqual(self.a.api().post('/api/v1/metrics/body/upload-link/').status_code, 403)
