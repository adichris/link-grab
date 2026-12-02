"""LinkGrab settings. Configure with environment variables; see README."""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file(path):
    """Read KEY=value lines from .env (comments allowed). Real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.removeprefix('export ').split('=', 1)
        value = value.split(' #', 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


if sys.argv[1:2] != ['test']:  # tests use built-in defaults, not a developer's .env
    _load_env_file(BASE_DIR / '.env')

DEBUG = os.environ.get('DJANGO_DEBUG') == '1'  # off unless explicitly turned on
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY') or ('dev-only-insecure-key' if DEBUG else '')
if not SECRET_KEY:
    raise RuntimeError('Set DJANGO_SECRET_KEY (or DJANGO_DEBUG=1 for local development).')
ALLOWED_HOSTS = ['localhost','127.0.0.1', "adichriz.alwaysdata.net", *[h for h in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',') if h]]
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',') if o]

INSTALLED_APPS = ['django.contrib.staticfiles', 'grabber']
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'linkgrab.urls'
WSGI_APPLICATION = 'linkgrab.wsgi.application'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': ['django.template.context_processors.request', 'grabber.context.developer']},
}]
# No database is needed: results and rate limits live in the cache.
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'
                            if not DEBUG else 'django.contrib.staticfiles.storage.StaticFilesStorage'}}

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = os.environ.get('DJANGO_SSL_REDIRECT', '1') == '1'

LINK_GRABBER_RATE = int(os.environ.get('LINK_GRABBER_RATE', 20))
LINK_GRABBER_FILE_RATE = int(os.environ.get('LINK_GRABBER_FILE_RATE', 30))
LINK_GRABBER_MAX_MB = int(os.environ.get('LINK_GRABBER_MAX_MB', 500))
LINK_GRABBER_TRUST_PROXY = os.environ.get('LINK_GRABBER_TRUST_PROXY') == '1'

# Developer credits (footer, About section, contact and report links). Override with environment variables.
DEVELOPER_NAME = os.environ.get('DEVELOPER_NAME', 'Adi Chris')
DEVELOPER_EMAIL = os.environ.get('DEVELOPER_EMAIL', 'adichriz@gmail.com')
DEVELOPER_GITHUB = os.environ.get('DEVELOPER_GITHUB', 'https://github.com/adichris')
DEVELOPER_LINKEDIN = os.environ.get('DEVELOPER_LINKEDIN', '')
DEVELOPER_WEBSITE = os.environ.get('DEVELOPER_WEBSITE', '')
PROJECT_REPO = os.environ.get('PROJECT_REPO', 'https://github.com/adichris/link-grab')
