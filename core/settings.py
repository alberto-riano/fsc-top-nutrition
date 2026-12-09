"""
Django settings para TraCoach (FSC Top Nutrition).

Multicentro: cada usuario pertenece a un centro y solo ve lo suyo (centers/).
Mismas convenciones que el resto de verticales: python-dotenv,
usuario custom con login por email, WhiteNoise y PostgreSQL en producción.
"""

from pathlib import Path
import os
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Cargar variables de entorno desde .env
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DEBUG', 'True').lower() in ('true', '1', 'yes')

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'django-insecure-local-development-only'
    else:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY es obligatoria en producción.')

ALLOWED_HOSTS = os.environ.get('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

# Detrás de nginx con terminación SSL: confiar en X-Forwarded-Proto para que
# request.build_absolute_uri() genere URLs https.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

CSRF_TRUSTED_ORIGINS = os.environ.get(
    'CSRF_TRUSTED_ORIGINS',
    'http://localhost,http://127.0.0.1'
).split(',')

SECURE_SSL_REDIRECT = os.environ.get(
    'SECURE_SSL_REDIRECT', 'False' if DEBUG else 'True'
).lower() in ('true', '1', 'yes')
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '0' if DEBUG else '3600'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get(
    'SECURE_HSTS_INCLUDE_SUBDOMAINS', 'False'
).lower() in ('true', '1', 'yes')
SECURE_HSTS_PRELOAD = False


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    # Terceros
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    # Apps propias
    'centers',
    'accounts',
    'clients',
    'bonos',
    'metrics',
    'plans',
    'dashboard',
    'agenda',
    'api',
]

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

# Login por email (EmailBackend) con fallback a username para /admin y superadmin.
AUTHENTICATION_BACKENDS = [
    'accounts.backends.EmailBackend',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'accounts.middleware.HealthConsentMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.branding',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'


# Database: PostgreSQL si DATABASE_URL está definido, si no SQLite (desarrollo).
DATABASE_URL = os.environ.get('DATABASE_URL', '')

if DATABASE_URL:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'tracoach'),
            'USER': os.environ.get('DB_USER', 'tracoach'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }


# Las reglas normales, o cualquiera si el centro tiene «contraseñas sencillas».
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'accounts.passwords.CenterPasswordValidator'},
]


# Internationalization
LANGUAGE_CODE = 'es-es'
TIME_ZONE = 'Europe/Madrid'
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Archivos subidos. MEDIA_URL no se sirve: las fotos y los PDFs pasan por vistas que
# comprueban quién los pide (accounts:avatar, plans:download y plans:file).
MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Login URLs
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'dashboard:home'
LOGOUT_REDIRECT_URL = 'accounts:login'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Tamaño máximo de subida (planes PDF)
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024  # 20 MB

# API REST (app móvil nativa). La web sigue usando sesión/cookie; la API usa
# JWT porque la consume un cliente nativo (iOS/Android), no un navegador.
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_THROTTLE_CLASSES': (
        'rest_framework.throttling.ScopedRateThrottle',
    ),
    'DEFAULT_THROTTLE_RATES': {
        'auth': '10/min',
    },
}

from datetime import timedelta  # noqa: E402

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
}

# Expo Push API (notificaciones nativas para la app móvil). Vacío = deshabilitadas.
EXPO_PUSH_URL = 'https://exp.host/--/api/v2/push/send'

# Branding del producto (centralizado para reutilizar el repo en otros verticales)
SITE_NAME = os.environ.get('SITE_NAME', 'TraCoach')
# La app en cada tienda (o el enlace público de TestFlight). Las invitaciones llevan
# a /app/, que las enseña; mientras no haya ninguna, esa página lo explica.
APP_IOS_URL = os.environ.get('APP_IOS_URL', '')
APP_ANDROID_URL = os.environ.get('APP_ANDROID_URL', '')
SITE_TAGLINE = os.environ.get('SITE_TAGLINE', 'FSC Top Nutrition')
APP_BUILD = os.environ.get('APP_BUILD', '')
SUPPORT_EMAIL = os.environ.get('SUPPORT_EMAIL', 'info@fsctopnutrition.com')
# Dirección del centro, que es el responsable de los datos de sus clientes
# (política de privacidad).
SITE_ADDRESS = os.environ.get('SITE_ADDRESS', 'C. de la Libertad, 59, 28100 Alcobendas, Madrid')
# Quién hace y aloja la app («TraCoach by Trackaria»). Trata los datos por encargo
# del centro; los datos del titular están en el aviso legal de su web.
SITE_PROVIDER = os.environ.get('SITE_PROVIDER') or 'Trackaria'
SITE_PROVIDER_URL = (os.environ.get('SITE_PROVIDER_URL') or 'https://www.trackaria.com').rstrip('/')
# La web de TraCoach: qué es, privacidad y términos.
SITE_PRODUCT_URL = f'{SITE_PROVIDER_URL}/coach'

# Email (reset de contraseña, invitaciones). Se activa el backend SMTP solo si
# hay endpoint Y credenciales; si no, cae al backend de consola (útil en local).
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
if EMAIL_HOST and EMAIL_HOST_USER and EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
    EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() in ('true', '1', 'yes')
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL') or f'{SITE_NAME} <no-reply@example.com>'

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': os.environ.get('LOG_LEVEL', 'INFO').upper(),
    },
    'loggers': {
        'django.request': {
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
}


# --- Google Calendar (agenda) ---
# Sin GOOGLE_CLIENT_ID la agenda funciona igual, solo que sin el botón de Google.
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '')
GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET', '')
# Vacío = se construye con el dominio de la petición (/agenda/google/callback/).
GOOGLE_REDIRECT_URI = os.environ.get('GOOGLE_REDIRECT_URI', '')
GOOGLE_TOKEN_ENCRYPTION_KEY = os.environ.get('GOOGLE_TOKEN_ENCRYPTION_KEY', '')
GOOGLE_TOKEN_ENCRYPTION_REQUIRED = not DEBUG
# Los envíos a Google se hacen en un hilo para no hacer esperar a la petición.
GOOGLE_SYNC_ASYNC = True
