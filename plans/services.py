"""Enlaces firmados a los PDFs de los planes."""
from django.core import signing
from django.urls import reverse

PDF_SALT = 'plans.pdf'
PDF_MAX_AGE = 12 * 60 * 60  # 12 h: lo que puede quedarse abierta la pantalla de planes.


def pdf_url(plan, request=None):
    """URL del PDF para quien ya puede ver el plan, o None si no tiene."""
    if not plan.pdf:
        return None
    path = reverse('plans:file', kwargs={'token': signing.dumps(str(plan.pk), salt=PDF_SALT)})
    return request.build_absolute_uri(path) if request else path


def read_pdf_token(token):
    """Id del plan de un enlace válido; None si está caducado o manipulado."""
    try:
        return signing.loads(token, salt=PDF_SALT, max_age=PDF_MAX_AGE)
    except signing.BadSignature:
        return None
