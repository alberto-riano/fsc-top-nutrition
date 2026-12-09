import uuid
from datetime import date

from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from centers.scoping import center_scoped

from .body_map import POINTS


class BodyMeasurement(models.Model):
    """Composición corporal en una fecha (datos de báscula)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        'clients.ClientProfile',
        on_delete=models.CASCADE,
        related_name='body_measurements',
        verbose_name='Cliente',
    )
    date = models.DateField('Fecha', default=date.today)

    weight_kg = models.DecimalField('Peso (kg)', max_digits=5, decimal_places=1)
    body_fat_pct = models.DecimalField(
        '% grasa corporal', max_digits=4, decimal_places=1, null=True, blank=True)
    muscle_mass_pct = models.DecimalField(
        '% masa muscular', max_digits=4, decimal_places=1, null=True, blank=True)
    water_pct = models.DecimalField(
        '% agua', max_digits=4, decimal_places=1, null=True, blank=True)
    # Campos opcionales que da la báscula.
    visceral_fat = models.DecimalField(
        'Grasa visceral', max_digits=4, decimal_places=1, null=True, blank=True)
    basal_metabolism = models.PositiveIntegerField(
        'Metabolismo basal (kcal)', null=True, blank=True)

    notes = models.CharField('Notas', max_length=255, blank=True)
    # Informe de la báscula (PDF o imagen) del que salen los datos; lo ve el cliente.
    report = models.FileField('Informe de la báscula', upload_to='scale-reports/', blank=True)
    # Todo lo demás que trae el informe (masa ósea, IMC, edad metabólica…).
    report_data = models.JSONField('Datos del informe', default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = center_scoped('client__user__center', own='client__trainer')

    class Meta:
        verbose_name = 'Medición corporal'
        verbose_name_plural = 'Mediciones corporales'
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.weight_kg} kg"


class CircumferenceMeasurement(models.Model):
    """Perímetros corporales (cm, cinta métrica) para el 'mapa corporal'."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        'clients.ClientProfile',
        on_delete=models.CASCADE,
        related_name='circumference_measurements',
        verbose_name='Cliente',
    )
    date = models.DateField('Fecha', default=date.today)

    neck_cm = models.DecimalField('Cuello (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    chest_cm = models.DecimalField('Pecho (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    waist_cm = models.DecimalField('Cintura (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    hip_cm = models.DecimalField('Cadera (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    arm_l_cm = models.DecimalField('Brazo izq. (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    arm_r_cm = models.DecimalField('Brazo der. (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    thigh_l_cm = models.DecimalField('Muslo izq. (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    thigh_r_cm = models.DecimalField('Muslo der. (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    calf_l_cm = models.DecimalField('Pantorrilla izq. (cm)', max_digits=5, decimal_places=1, null=True, blank=True)
    calf_r_cm = models.DecimalField('Pantorrilla der. (cm)', max_digits=5, decimal_places=1, null=True, blank=True)

    notes = models.CharField('Notas', max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = center_scoped('client__user__center', own='client__trainer')

    class Meta:
        verbose_name = 'Medida corporal (perímetros)'
        verbose_name_plural = 'Medidas corporales (perímetros)'
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"Perímetros · {self.date:%d/%m/%Y}"

    @property
    def summary(self):
        parts = [f"{p['label']}: {getattr(self, p['field'])} cm"
                  for p in POINTS if getattr(self, p['field']) is not None]
        return ' · '.join(parts) or 'Sin valores'


class Exercise(models.Model):
    """
    Catálogo de ejercicios de fuerza. Se siembra con los habituales y el
    entrenador puede añadir los suyos, que solo ve su centro.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    center = models.ForeignKey(
        'centers.Center',
        on_delete=models.CASCADE,
        related_name='exercises',
        null=True,
        blank=True,
        verbose_name='Centro',
        help_text='Vacío = común a todos los centros.',
    )
    name = models.CharField('Ejercicio', max_length=80)
    order = models.PositiveIntegerField('Orden', default=0)

    objects = center_scoped('center', shared=True)

    class Meta:
        verbose_name = 'Ejercicio'
        verbose_name_plural = 'Ejercicios'
        ordering = ['order', 'name']
        constraints = [
            models.UniqueConstraint(fields=['center', 'name'], name='unique_exercise_per_center'),
            models.UniqueConstraint(
                fields=['name'], condition=models.Q(center__isnull=True), name='unique_common_exercise'),
        ]

    def __str__(self):
        return self.name


class StrengthPR(models.Model):
    """Récord/registro de fuerza de un cliente en un ejercicio."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        'clients.ClientProfile',
        on_delete=models.CASCADE,
        related_name='strength_prs',
        verbose_name='Cliente',
    )
    exercise = models.ForeignKey(
        'metrics.Exercise',
        on_delete=models.PROTECT,
        related_name='prs',
        verbose_name='Ejercicio',
    )
    date = models.DateField('Fecha', default=date.today)
    weight_kg = models.DecimalField('Peso (kg)', max_digits=6, decimal_places=1)
    reps = models.PositiveIntegerField('Repeticiones', default=1)

    created_at = models.DateTimeField(auto_now_add=True)

    objects = center_scoped('client__user__center', own='client__trainer')

    class Meta:
        verbose_name = 'Récord de fuerza'
        verbose_name_plural = 'Récords de fuerza'
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"{self.exercise} · {self.weight_kg} kg × {self.reps}"


class EnduranceTestType(models.Model):
    """
    Catálogo de tests de resistencia / físicos. Se siembra con los habituales
    (incluidos los de fútbol) y es ampliable por centro desde /admin/.
    """
    UNIT_SECONDS = 'segundos'
    UNIT_REPS = 'repeticiones'
    UNIT_METERS = 'metros'
    UNIT_CM = 'centimetros'
    UNIT_KG = 'kilos'
    UNIT_CHOICES = [
        (UNIT_SECONDS, 'Segundos'),
        (UNIT_REPS, 'Repeticiones'),
        (UNIT_CM, 'Centímetros'),
        (UNIT_METERS, 'Metros'),
        (UNIT_KG, 'Kilos'),
    ]
    UNIT_SHORT = {UNIT_SECONDS: 's', UNIT_REPS: 'reps', UNIT_CM: 'cm', UNIT_METERS: 'm', UNIT_KG: 'kg'}

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    center = models.ForeignKey(
        'centers.Center',
        on_delete=models.CASCADE,
        related_name='test_types',
        null=True,
        blank=True,
        verbose_name='Centro',
        help_text='Vacío = común a todos los centros.',
    )
    name = models.CharField('Prueba', max_length=80)
    unit = models.CharField('Se mide en', max_length=20, choices=UNIT_CHOICES, default=UNIT_SECONDS)
    description = models.CharField(
        'Cómo se hace', max_length=255, blank=True,
        help_text='Para que todo el equipo la haga igual.')
    # Para segundos/metros/reps a veces "más" es mejor y a veces "menos" (sprint).
    lower_is_better = models.BooleanField('Menos es mejor', default=False)
    order = models.PositiveIntegerField('Orden', default=0)

    objects = center_scoped('center', shared=True)

    class Meta:
        verbose_name = 'Tipo de test'
        verbose_name_plural = 'Tipos de test'
        ordering = ['order', 'name']
        constraints = [
            models.UniqueConstraint(fields=['center', 'name'], name='unique_test_type_per_center'),
            models.UniqueConstraint(
                fields=['name'], condition=models.Q(center__isnull=True), name='unique_common_test_type'),
        ]

    def __str__(self):
        return self.name

    @property
    def unit_short(self):
        return self.UNIT_SHORT.get(self.unit, self.unit)


class EnduranceTest(models.Model):
    """Registro de un test de resistencia / físico de un cliente."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        'clients.ClientProfile',
        on_delete=models.CASCADE,
        related_name='endurance_tests',
        verbose_name='Cliente',
    )
    test_type = models.ForeignKey(
        'metrics.EnduranceTestType',
        on_delete=models.PROTECT,
        related_name='results',
        verbose_name='Test',
    )
    date = models.DateField('Fecha', default=date.today)
    value = models.DecimalField('Valor', max_digits=8, decimal_places=1)

    created_at = models.DateTimeField(auto_now_add=True)

    objects = center_scoped('client__user__center', own='client__trainer')

    class Meta:
        verbose_name = 'Test de resistencia'
        verbose_name_plural = 'Tests de resistencia'
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"{self.test_type} · {self.value} {self.test_type.unit_short}"


@receiver(post_delete, sender=BodyMeasurement)
def _delete_report_file(sender, instance, **kwargs):
    """Al borrar la medición (o el cliente) no se queda el informe huérfano en disco."""
    if instance.report:
        instance.report.storage.delete(instance.report.name)
