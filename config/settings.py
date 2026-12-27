

# SECURITY WARNING: keep the secret key used in production secret!

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

TESTS = "test" in sys.argv
# Apagado salvo que se pida: con DEBUG prendido, un error muestra la configuración a cualquiera
DEBUG = os.getenv("DJANGO_DEBUG", "False").strip().lower() in ("1", "true")
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or ("solo-desarrollo" if DEBUG or TESTS else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Falta DJANGO_SECRET_KEY en el entorno (en desarrollo alcanza con DJANGO_DEBUG=True).")
ALLOWED_HOSTS = ["*"]
if not DEBUG:  # nginx termina el https
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    # Local apps
    "audit.apps.AuditConfig",
    "arca_engine.apps.ArcaEngineConfig",
]

# Configuración REST Framework
REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

# Configuración ARCA / AFIP
ARCA_CUIT_FACTURAR = os.getenv("ARCA_CUIT_FACTURAR", "20446699696")
ARCA_CERT_PATH = os.getenv("ARCA_CERT_PATH", str(BASE_DIR / "arca_engine" / "certificates" / "facturar.crt"))
ARCA_KEY_PATH = os.getenv("ARCA_KEY_PATH", str(BASE_DIR / "arca_engine" / "certificates" / "facturar.key"))
ARCA_AMBIENTE = os.getenv("ARCA_AMBIENTE", "HOMOLOGACION")
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Database
# https://docs.djangoproject.com/en/6.1/ref/settings/#databases

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}


# --- Límite de intentos de ingreso (audit/limite_ingreso.py) ---
AUTHENTICATION_BACKENDS = ["audit.limite_ingreso.BackendConLimite", "django.contrib.auth.backends.ModelBackend"]
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
# Compartida entre los workers de gunicorn; en los tests, en memoria
CACHES["ingresos"] = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "ingresos"} if TESTS else {
    "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
    "LOCATION": os.getenv("INGRESOS_CACHE_DIR") or str(BASE_DIR / ".cache" / "ingresos"),
    "OPTIONS": {"MAX_ENTRIES": 20000},
}


# Password validation
# https://docs.djangoproject.com/en/6.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.1/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.1/howto/static-files/

STATIC_URL = 'static/'


# Email
# https://docs.djangoproject.com/en/6.1/topics/email/#topic-email-configuration

MAILERS = {
    'default': {
        'BACKEND': 'django.core.mail.backends.console.EmailBackend',
    },
}
# Cada sistema entra con su clave. Sin valor en el entorno, ese sistema queda deshabilitado: no hay claves por defecto,
# porque con una se emiten facturas.
INTERNAL_API_KEYS = {
    "Avany": os.getenv("API_KEY_AVANY", ""),
    "NexoRetail": os.getenv("API_KEY_NEXORETAIL", ""),
    "CoreXIT": os.getenv("API_KEY_COREXIT", ""),
    "GestionAR": os.getenv("API_KEY_GESTIONAR", ""),
}
