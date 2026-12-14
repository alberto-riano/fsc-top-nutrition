from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from accounts import consent, passwords
from accounts.models import DeviceToken, User
from centers.models import Center
from bonos.models import Bono, Session
from clients.models import ClientProfile
from metrics.body_map import FIELD_NAMES
from centers.services import team
from clients.services import create_client_user
from metrics.models import (
    BodyMeasurement, CircumferenceMeasurement, EnduranceTest, EnduranceTestType, Exercise, StrengthPR,
)
from plans.models import Plan, PlanProduct, Product
from metrics import scale_report
from plans.services import pdf_url


def validate_new_password(attrs, center):
    """La contraseña de un alta, con las reglas de su centro (accounts/passwords.py)."""
    if not attrs.get('password'):
        return
    try:
        passwords.check_new(attrs['password'], center=center, email=attrs.get('email', ''),
                            first_name=attrs.get('first_name', ''), last_name=attrs.get('last_name', ''))
    except DjangoValidationError as exc:
        raise serializers.ValidationError({'password': list(exc.messages)})


class CenterSerializer(serializers.ModelSerializer):
    """La marca y la ficha del centro, con las que la app se personaliza."""

    logo_url = serializers.SerializerMethodField()
    hours = serializers.ReadOnlyField(source='opening_hours')
    theme = serializers.ReadOnlyField(source='app_theme')
    rating = serializers.FloatField(read_only=True)

    class Meta:
        model = Center
        fields = ('id', 'name', 'slug', 'tagline', 'logo_url', 'theme', 'phone', 'website', 'maps_url',
                  'address', 'support_email', 'rating', 'hours', 'simple_passwords')

    def get_logo_url(self, obj):
        request = self.context.get('request')
        return request.build_absolute_uri(obj.logo_url) if obj.logo_url and request else obj.logo_url or None


class UserSerializer(serializers.ModelSerializer):
    display_name = serializers.ReadOnlyField()
    is_trainer = serializers.ReadOnlyField()
    is_manager = serializers.ReadOnlyField()
    permissions = serializers.ReadOnlyField()
    warn_weak_password = serializers.ReadOnlyField()
    needs_questionnaire = serializers.SerializerMethodField()
    consent = serializers.SerializerMethodField()
    center = CenterSerializer(read_only=True)

    class Meta:
        model = User
        fields = ('id', 'email', 'first_name', 'last_name', 'phone', 'role',
                  'display_name', 'is_trainer', 'is_manager', 'permissions', 'center', 'consent',
                  'password_weak', 'warn_weak_password', 'needs_questionnaire')
        read_only_fields = ('password_weak',)

    def get_needs_questionnaire(self, obj):
        profile = getattr(obj, 'client_profile', None) if obj.is_client else None
        return bool(profile and profile.needs_questionnaire)

    def get_consent(self, obj):
        """Solo a los clientes: lo que se les pide y si ya lo dieron."""
        if not obj.is_client:
            return None
        return {**consent.text(obj), 'required': consent.required(obj), 'given_at': obj.health_consent_at}


class ClientProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.ReadOnlyField()
    initials = serializers.ReadOnlyField()
    age = serializers.ReadOnlyField()
    sessions_left = serializers.ReadOnlyField()
    low_sessions_alert = serializers.ReadOnlyField()
    shows_body_composition = serializers.ReadOnlyField()
    shows_strength_prs = serializers.ReadOnlyField()
    shows_endurance_tests = serializers.ReadOnlyField()
    shows_plans = serializers.ReadOnlyField()
    shows_metrics = serializers.ReadOnlyField()
    queued_sessions = serializers.ReadOnlyField()
    active_bono_id = serializers.SerializerMethodField()
    username = serializers.CharField(source='user.email', read_only=True)
    phone = serializers.CharField(source='user.phone', read_only=True)
    first_name = serializers.CharField(source='user.first_name', read_only=True)
    last_name = serializers.CharField(source='user.last_name', read_only=True)
    trainer_name = serializers.CharField(source='trainer.display_name', read_only=True, default=None)
    health_consent = serializers.SerializerMethodField()
    access_pending = serializers.SerializerMethodField()

    def get_health_consent(self, obj):
        return not consent.required(obj.user)

    class Meta:
        model = ClientProfile
        fields = (
            'id', 'profile_type', 'sex', 'start_date', 'goal', 'active',
            'birth_date', 'position', 'full_name', 'initials', 'age',
            'sessions_left', 'queued_sessions', 'active_bono_id', 'low_sessions_alert',
            'shows_body_composition', 'shows_strength_prs', 'shows_endurance_tests',
            'shows_plans', 'shows_metrics', 'username', 'phone', 'access_pending',
            'first_name', 'last_name', 'trainer', 'trainer_name', 'guardian_name', 'guardian_phone',
            'health_consent',
        )

    def get_active_bono_id(self, obj):
        bono = obj.active_bono
        return str(bono.id) if bono else None

    def get_access_pending(self, obj):
        return access_pending(obj.user)


def access_pending(user):
    """Todavía no ha puesto su contraseña (se le dio de alta con invitación)."""
    return not user.is_active or not user.has_usable_password()


class SessionSerializer(serializers.ModelSerializer):
    trainer_name = serializers.CharField(source='trainer.display_name', read_only=True, default=None)

    class Meta:
        model = Session
        fields = ('id', 'date', 'session_type', 'notes', 'trainer', 'trainer_name', 'group')
        read_only_fields = ('session_type', 'trainer', 'group')

    def validate_date(self, value):
        if value > timezone.now():
            raise serializers.ValidationError('La fecha no puede ser futura.')
        return value


class BonoSerializer(serializers.ModelSerializer):
    sessions = SessionSerializer(many=True, read_only=True)
    sessions_used = serializers.ReadOnlyField()
    sessions_left = serializers.ReadOnlyField()
    progress_pct = serializers.ReadOnlyField()
    status = serializers.ReadOnlyField()
    status_display = serializers.ReadOnlyField()

    class Meta:
        model = Bono
        fields = (
            'id', 'bono_type', 'sessions_total', 'purchase_date', 'expiry_date',
            'archived', 'sessions', 'sessions_used', 'sessions_left',
            'progress_pct', 'status', 'status_display',
        )


class BodyMeasurementSerializer(serializers.ModelSerializer):
    # El informe de la báscula (PDF o imagen) se sube con la medición y se lee con
    # un enlace firmado: el cliente lo abre desde su app.
    report = serializers.FileField(write_only=True, required=False)
    report_url = serializers.SerializerMethodField()
    report_ext = serializers.SerializerMethodField()

    class Meta:
        model = BodyMeasurement
        fields = (
            'id', 'date', 'weight_kg', 'body_fat_pct', 'muscle_mass_pct',
            'water_pct', 'visceral_fat', 'basal_metabolism', 'notes',
            'report', 'report_url', 'report_ext', 'report_data',
        )
        read_only_fields = ('report_data',)

    def get_report_url(self, obj):
        return scale_report.report_url(obj, self.context.get('request'))

    def get_report_ext(self, obj):
        """'pdf', 'jpg'…: la app enseña la imagen y pone nombre al descargar."""
        return obj.report.name.rsplit('.', 1)[-1] if obj.report else None

    def validate_report(self, uploaded):
        if uploaded.size > scale_report.MAX_BYTES:
            raise serializers.ValidationError('El archivo es demasiado grande (máximo 15 MB).')
        try:
            scale_report.file_kind(uploaded.read())
        except scale_report.ReportError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        uploaded.seek(0)
        return uploaded

    def _save_with_report(self, instance, report):
        if report:
            scale_report.attach(instance, report)
            instance.save()
        return instance

    def create(self, validated_data):
        report = validated_data.pop('report', None)
        return self._save_with_report(super().create(validated_data), report)

    def update(self, instance, validated_data):
        report = validated_data.pop('report', None)
        old = instance.report.name if report and instance.report else ''
        instance = self._save_with_report(super().update(instance, validated_data), report)
        if old:
            instance.report.storage.delete(old)
        return instance

    def validate_weight_kg(self, value):
        if value is None or value <= 0 or value > 400:
            raise serializers.ValidationError('Indica un peso válido en kg.')
        return value

    def validate(self, attrs):
        labels = {'body_fat_pct': 'grasa', 'muscle_mass_pct': 'músculo', 'water_pct': 'agua'}
        for field, label in labels.items():
            value = attrs.get(field)
            if value is not None and not (0 < value < 100):
                raise serializers.ValidationError({field: f'El % de {label} debe estar entre 0 y 100.'})
        fat, muscle = (attrs.get(f, getattr(self.instance, f, None)) for f in ('body_fat_pct', 'muscle_mass_pct'))
        if fat is not None and muscle is not None and fat + muscle > 100:
            raise serializers.ValidationError('La grasa y el músculo juntos no pueden pasar del 100 %.')
        return attrs


class CircumferenceMeasurementSerializer(serializers.ModelSerializer):
    class Meta:
        model = CircumferenceMeasurement
        fields = ('id', 'date', *FIELD_NAMES, 'notes')

    def validate(self, attrs):
        if not any(attrs.get(f, getattr(self.instance, f, None)) is not None for f in FIELD_NAMES):
            raise serializers.ValidationError('Indica al menos una medida.')
        return attrs


class TrainerBonoReadSerializer(BonoSerializer):
    """El bono visto por el equipo, con notas. El precio solo lo ve quien administra."""

    class Meta(BonoSerializer.Meta):
        fields = BonoSerializer.Meta.fields + ('price', 'notes')

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context['request'].user.can('bonos'):
            data['price'] = None
        return data


class TrainerBonoSerializer(serializers.ModelSerializer):
    """Alta y edición de un bono desde la app."""

    class Meta:
        model = Bono
        fields = ('bono_type', 'sessions_total', 'price', 'purchase_date', 'expiry_date', 'notes', 'archived')

    def validate_sessions_total(self, value):
        if not 1 <= value <= 200:
            raise serializers.ValidationError('Indica entre 1 y 200 sesiones.')
        if self.instance and value < self.instance.sessions_used:
            raise serializers.ValidationError(f'Ya ha usado {self.instance.sessions_used}: no puede tener menos.')
        return value

    def validate_price(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError('El precio no puede ser negativo.')
        return value

    def validate(self, attrs):
        old = self.instance
        purchase = attrs.get('purchase_date') or (old.purchase_date if old else date.today())
        expiry = attrs.get('expiry_date', old.expiry_date if old else None)
        if expiry and expiry < purchase:
            raise serializers.ValidationError({'expiry_date': 'La caducidad no puede ser anterior a la compra.'})
        return attrs


class ExerciseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Exercise
        fields = ('id', 'name')


class EnduranceTestTypeSerializer(serializers.ModelSerializer):
    unit_short = serializers.ReadOnlyField()

    class Meta:
        model = EnduranceTestType
        fields = ('id', 'name', 'unit', 'unit_short', 'lower_is_better', 'description', 'own')

    own = serializers.SerializerMethodField()

    def get_own(self, obj):
        return obj.center_id is not None


def _not_in_future(value):
    if value and value > date.today():
        raise serializers.ValidationError('La fecha no puede ser futura.')
    return value


def one_rep_max(weight, reps):
    """1RM estimado (Epley), para comparar 100×5 con 110×2."""
    weight = float(weight)
    return weight if reps <= 1 else weight * (1 + reps / 30)


class TrainerStrengthPRCreateSerializer(serializers.ModelSerializer):
    """Marca de fuerza. El ejercicio va por id o, si es nuevo, por nombre."""

    exercise = serializers.PrimaryKeyRelatedField(queryset=Exercise.objects.none(), required=False)
    exercise_name = serializers.CharField(max_length=80, required=False, allow_blank=True, write_only=True)

    class Meta:
        model = StrengthPR
        fields = ('exercise', 'exercise_name', 'weight_kg', 'reps', 'date')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['exercise'].queryset = Exercise.objects.for_user(self.context['client'].user)

    validate_date = staticmethod(_not_in_future)

    def validate_weight_kg(self, value):
        if not 0 < value <= 600:
            raise serializers.ValidationError('Indica un peso entre 0 y 600 kg.')
        return value

    def validate_reps(self, value):
        if not 1 <= value <= 100:
            raise serializers.ValidationError('Indica entre 1 y 100 repeticiones.')
        return value

    def validate(self, attrs):
        name = (attrs.pop('exercise_name', '') or '').strip()
        if not attrs.get('exercise'):
            if not name:
                raise serializers.ValidationError({'exercise': 'Elige un ejercicio.'})
            owner = self.context['client'].user
            existing = Exercise.objects.for_user(owner).filter(name__iexact=name).first()
            attrs['exercise'] = existing or Exercise(center=owner.center, name=name[:1].upper() + name[1:], order=999)
        return attrs

    def create(self, validated_data):
        exercise = validated_data['exercise']
        if exercise._state.adding:
            exercise.save()
        return super().create(validated_data)


class TrainerEnduranceTestCreateSerializer(serializers.ModelSerializer):
    test_type = serializers.PrimaryKeyRelatedField(queryset=EnduranceTestType.objects.none())

    class Meta:
        model = EnduranceTest
        fields = ('test_type', 'value', 'date')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['test_type'].queryset = EnduranceTestType.objects.for_user(self.context['client'].user)

    validate_date = staticmethod(_not_in_future)

    def validate_value(self, value):
        if value <= 0:
            raise serializers.ValidationError('Indica un valor mayor que 0.')
        return value


class StrengthPRSerializer(serializers.ModelSerializer):
    exercise_name = serializers.CharField(source='exercise.name', read_only=True)

    class Meta:
        model = StrengthPR
        fields = ('id', 'date', 'exercise_name', 'weight_kg', 'reps')


class EnduranceTestSerializer(serializers.ModelSerializer):
    test_name = serializers.CharField(source='test_type.name', read_only=True)
    unit_short = serializers.CharField(source='test_type.unit_short', read_only=True)

    class Meta:
        model = EnduranceTest
        fields = ('id', 'date', 'test_name', 'unit_short', 'value')


class ProductSerializer(serializers.ModelSerializer):
    plans_count = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ('id', 'icon', 'name', 'brand', 'description', 'url', 'active', 'plans_count')

    def get_plans_count(self, obj):
        count = getattr(obj, 'plans_count', None)
        return count if count is not None else obj.plan_products.count()

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Ponle un nombre al producto.')
        return value

    def validate_url(self, value):
        if not value.lower().startswith(('http://', 'https://')):
            raise serializers.ValidationError('El enlace debe empezar por http:// o https://')
        return value


class PlanProductSerializer(serializers.ModelSerializer):
    """El producto tal y como lo ve el cliente dentro de su plan."""

    id = serializers.UUIDField(source='product.id', read_only=True)
    name = serializers.CharField(source='product.name', read_only=True)
    brand = serializers.CharField(source='product.brand', read_only=True)
    description = serializers.CharField(source='product.description', read_only=True)
    url = serializers.CharField(source='product.url', read_only=True)
    icon = serializers.CharField(source='product.icon', read_only=True)

    class Meta:
        model = PlanProduct
        fields = ('id', 'icon', 'name', 'brand', 'description', 'url', 'note')


class PlanSerializer(serializers.ModelSerializer):
    pdf_url = serializers.SerializerMethodField()
    is_routine = serializers.ReadOnlyField()
    is_nutrition = serializers.ReadOnlyField()
    products = PlanProductSerializer(source='plan_products', many=True, read_only=True)

    class Meta:
        model = Plan
        fields = (
            'id', 'plan_type', 'title', 'content', 'pdf_url', 'date',
            'archived', 'is_routine', 'is_nutrition', 'products',
        )

    def get_pdf_url(self, obj):
        return pdf_url(obj, self.context.get('request'))


class DeviceTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceToken
        fields = ('token', 'platform')

    def create(self, validated_data):
        user = self.context['request'].user
        device, _ = DeviceToken.objects.update_or_create(
            token=validated_data['token'],
            defaults={'user': user, 'platform': validated_data['platform']},
        )
        return device


# -- Entrenador ---------------------------------------------------------------

class TeamTrainerField(serializers.PrimaryKeyRelatedField):
    """Alguien del equipo del centro de quien hace la petición."""

    def get_queryset(self):
        return team(self.context['request'].user.center_id).filter(is_active=True)


class ClientEditSerializer(serializers.ModelSerializer):
    """
    Ficha de un cliente. Cualquiera del equipo corrige sus datos; el acceso (email),
    la baja y el entrenador habitual, solo quien administra.
    """

    MANAGER_FIELDS = ('email', 'active', 'trainer')
    USER_FIELDS = ('first_name', 'last_name', 'email', 'phone')

    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, allow_blank=True)
    email = serializers.EmailField(max_length=254)
    phone = serializers.CharField(max_length=20, allow_blank=True)
    trainer = TeamTrainerField(allow_null=True)

    class Meta:
        model = ClientProfile
        fields = ('first_name', 'last_name', 'email', 'phone', 'sex', 'goal', 'profile_type', 'birth_date',
                  'position', 'guardian_name', 'guardian_phone', 'active', 'trainer')

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.user_id).exists():
            raise serializers.ValidationError('Ya hay una cuenta con este email.')
        return value

    def validate(self, attrs):
        if not self.context['request'].user.can('client_access'):
            denied = [f for f in self.MANAGER_FIELDS if f in attrs]
            if denied:
                raise serializers.ValidationError({f: 'No tienes permiso para cambiarlo.' for f in denied})
        if attrs.get('profile_type', self.instance.profile_type) == ClientProfile.PROFILE_FUTBOLISTA:
            current = lambda f: attrs.get(f, getattr(self.instance, f))  # noqa: E731
            if not current('birth_date'):
                raise serializers.ValidationError({'birth_date': 'Obligatoria para un futbolista.'})
            if not (current('guardian_name') or '').strip():
                raise serializers.ValidationError({'guardian_name': 'Indica el nombre del tutor (es menor).'})
        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = {f: validated_data.pop(f) for f in self.USER_FIELDS if f in validated_data}
        if user_data:
            for field, value in user_data.items():
                setattr(instance.user, field, value.strip())
            instance.user.save(update_fields=list(user_data))
        return super().update(instance, validated_data)


class ClientListItemSerializer(serializers.ModelSerializer):
    full_name = serializers.ReadOnlyField()
    initials = serializers.ReadOnlyField()
    sessions_left = serializers.ReadOnlyField()
    low_sessions_alert = serializers.ReadOnlyField()
    access_pending = serializers.SerializerMethodField()

    class Meta:
        model = ClientProfile
        fields = (
            'id', 'full_name', 'initials', 'profile_type', 'active',
            'sessions_left', 'low_sessions_alert', 'access_pending', 'trainer',
        )

    def get_access_pending(self, obj):
        return access_pending(obj.user)


class TrainerClientCreateSerializer(serializers.Serializer):
    """
    Alta de cliente desde la app. Mismas reglas que la ficha web: el email es
    único (sin distinguir mayúsculas), la contraseña es opcional (sin ella se
    entra por invitación) y un futbolista necesita fecha de nacimiento y tutor.
    """

    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    email = serializers.EmailField(max_length=254)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    password = serializers.CharField(required=False, allow_blank=True, write_only=True, default='')
    trainer = TeamTrainerField(required=False, allow_null=True, default=None)
    profile_type = serializers.ChoiceField(ClientProfile.PROFILE_CHOICES, default=ClientProfile.PROFILE_COMPLETO)
    sex = serializers.ChoiceField(ClientProfile.SEX_CHOICES, required=False, allow_blank=True, default='')
    goal = serializers.CharField(required=False, allow_blank=True, default='')
    birth_date = serializers.DateField(required=False, allow_null=True, default=None)
    position = serializers.CharField(max_length=50, required=False, allow_blank=True, default='')
    guardian_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    guardian_phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')

    def validate_first_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Indica el nombre.')
        return value

    def to_internal_value(self, data):
        # Las apps sin actualizar lo mandan como `username`.
        if 'email' not in data and 'username' in data:
            data = {**data, 'email': data['username']}
        try:
            return super().to_internal_value(data)
        except serializers.ValidationError as exc:
            if 'username' in data and 'email' in exc.detail:
                exc.detail['username'] = exc.detail['email']
            raise

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('Ya hay una cuenta con este email.')
        return value

    def validate_birth_date(self, value):
        if value and value > date.today():
            raise serializers.ValidationError('La fecha de nacimiento no puede ser futura.')
        return value

    def validate(self, attrs):
        validate_new_password(attrs, self.context['request'].user.center)
        if attrs['profile_type'] == ClientProfile.PROFILE_FUTBOLISTA:
            errors = {}
            if not attrs.get('birth_date'):
                errors['birth_date'] = 'Obligatoria para un futbolista.'
            if not attrs.get('guardian_name', '').strip():
                errors['guardian_name'] = 'Indica el nombre del tutor (es menor).'
            if errors:
                raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user = create_client_user(
            center=self.context['request'].user.center,
            email=validated_data['email'],
            first_name=validated_data['first_name'],
            last_name=validated_data['last_name'].strip(),
            phone=validated_data['phone'].strip(),
            password=validated_data['password'] or None,
        )
        return ClientProfile.objects.create(
            user=user,
            trainer=validated_data['trainer'],
            profile_type=validated_data['profile_type'],
            sex=validated_data['sex'],
            goal=validated_data['goal'].strip(),
            birth_date=validated_data['birth_date'],
            position=validated_data['position'].strip(),
            guardian_name=validated_data['guardian_name'].strip(),
            guardian_phone=validated_data['guardian_phone'].strip(),
        )


class MarkSessionSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default='', max_length=255)


class GroupSessionSerializer(MarkSessionSerializer):
    """Una sesión dada a varios clientes a la vez."""

    clients = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=30)

    def validate_clients(self, value):
        ids = list(dict.fromkeys(value))
        found = list(ClientProfile.objects.for_user(self.context['request'].user).select_related('user')
                     .filter(pk__in=ids, active=True))
        if len(found) != len(ids):
            raise serializers.ValidationError('Algún cliente ya no está activo. Vuelve a elegirlos.')
        return found


class StrengthPREditSerializer(serializers.ModelSerializer):
    class Meta:
        model = StrengthPR
        fields = ('weight_kg', 'reps', 'date')

    validate_date = staticmethod(_not_in_future)
    validate_weight_kg = TrainerStrengthPRCreateSerializer.validate_weight_kg
    validate_reps = TrainerStrengthPRCreateSerializer.validate_reps


class EnduranceTestEditSerializer(serializers.ModelSerializer):
    class Meta:
        model = EnduranceTest
        fields = ('value', 'date')

    validate_date = staticmethod(_not_in_future)
    validate_value = TrainerEnduranceTestCreateSerializer.validate_value


class PlanEditSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = ('title', 'content', 'archived')

    def validate(self, attrs):
        plan = self.instance
        if not (attrs.get('content', plan.content) or plan.pdf or plan.plan_products.exists()):
            raise serializers.ValidationError('El plan no puede quedarse vacío: si ya no vale, archívalo o bórralo.')
        return attrs


class TeamMemberSerializer(serializers.ModelSerializer):
    display_name = serializers.ReadOnlyField()
    is_manager = serializers.ReadOnlyField()
    clients_count = serializers.IntegerField(read_only=True, default=0)
    sessions_month = serializers.IntegerField(read_only=True, default=0)
    # Las cuentas de Trackaria no se gestionan desde el centro.
    editable = serializers.SerializerMethodField()
    # Lo que tiene marcado como entrenador (si administra, puede todo igualmente).
    permissions = serializers.ReadOnlyField(source='trainer_permissions')
    password_weak = serializers.ReadOnlyField()

    class Meta:
        model = User
        fields = ('id', 'display_name', 'first_name', 'last_name', 'email', 'phone', 'is_active', 'is_manager',
                  'clients_count', 'sessions_month', 'editable', 'permissions', 'password_weak')

    def get_editable(self, obj):
        return not obj.is_superuser and obj.pk != self.context['request'].user.pk


class PermissionsField(serializers.DictField):
    """{nombre: bool} con los permisos de User.PERMISSIONS; los que falten no se tocan."""

    child = serializers.BooleanField()

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        unknown = set(value) - set(User.PERMISSION_NAMES)
        if unknown:
            raise serializers.ValidationError(f'Permisos desconocidos: {", ".join(sorted(unknown))}.')
        return value


class TeamMemberCreateSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    email = serializers.EmailField(max_length=254)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    is_center_admin = serializers.BooleanField(required=False, default=False)
    password = serializers.CharField(required=False, allow_blank=True, write_only=True, default='')
    permissions = PermissionsField(required=False, default=dict)

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('Ya hay una cuenta con este email.')
        return value

    def validate(self, attrs):
        validate_new_password(attrs, self.context['request'].user.center)
        return attrs


class TrainerPlanSerializer(serializers.ModelSerializer):
    archive_previous = serializers.BooleanField(write_only=True, required=False, default=True)
    pdf_url = serializers.SerializerMethodField()
    # Llega como texto JSON dentro del multipart: [{"product": "<uuid>", "note": "…"}].
    products = serializers.JSONField(write_only=True, required=False)

    class Meta:
        model = Plan
        fields = (
            'id', 'plan_type', 'title', 'content', 'pdf', 'pdf_url', 'date',
            'archived', 'archive_previous', 'products',
        )
        extra_kwargs = {'pdf': {'write_only': True, 'required': False}}

    def validate_products(self, value):
        if value in (None, ''):
            return []
        if not isinstance(value, list):
            raise serializers.ValidationError('Formato de productos no válido.')
        items, seen = [], set()
        for raw in value:
            if not isinstance(raw, dict) or not raw.get('product'):
                raise serializers.ValidationError('Formato de productos no válido.')
            pid = str(raw['product'])
            if pid in seen:
                continue
            seen.add(pid)
            note = str(raw.get('note') or '').strip()[:160]
            items.append((pid, note))
        found = {str(p.id): p for p in Product.objects.for_user(self.context['client'].user).filter(
            pk__in=[pid for pid, _ in items], active=True)}
        missing = [pid for pid, _ in items if pid not in found]
        if missing:
            raise serializers.ValidationError('Algún producto ya no está en el catálogo. Vuelve a elegirlos.')
        return [(found[pid], note) for pid, note in items]

    def validate(self, attrs):
        content = attrs.get('content', getattr(self.instance, 'content', ''))
        pdf = attrs.get('pdf', getattr(self.instance, 'pdf', None))
        has_products = bool(attrs.get('products'))
        if not content and not pdf and not has_products:
            raise serializers.ValidationError('Añade contenido de texto, un PDF o algún producto.')
        if has_products and attrs.get('plan_type') != Plan.TYPE_NUTRITION:
            raise serializers.ValidationError('Los productos solo se añaden a planes de alimentación.')
        return attrs

    def get_pdf_url(self, obj):
        return pdf_url(obj, self.context.get('request'))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['products'] = PlanProductSerializer(instance.plan_products.select_related('product'), many=True).data
        return data

    @transaction.atomic
    def create(self, validated_data):
        archive_previous = validated_data.pop('archive_previous', True)
        products = validated_data.pop('products', [])
        client = self.context['client']
        if archive_previous:
            client.plans.filter(plan_type=validated_data['plan_type'], archived=False).update(archived=True)
        plan = Plan.objects.create(client=client, **validated_data)
        PlanProduct.objects.bulk_create([
            PlanProduct(plan=plan, product=product, note=note, order=i)
            for i, (product, note) in enumerate(products)
        ])
        return plan
