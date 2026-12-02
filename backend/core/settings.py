"""
Django settings for core project.
"""

import os
import dj_database_url
from pathlib import Path
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# ── Security (до Sentry — DEBUG нужен для environment) ────────────────────
SECRET_KEY = os.environ.get('SECRET_KEY')
DEBUG = os.environ.get('DEBUG', 'True').lower() in ('true', '1', 'yes')

if not DEBUG and not SECRET_KEY:
    raise RuntimeError('SECRET_KEY must be set when DEBUG=False')

if not SECRET_KEY:
    SECRET_KEY = 'django-insecure-ent-prep-dev-key-change-in-production-2024!'

ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get('ALLOWED_HOSTS', '*').split(',') if h.strip()
]

# HTTPS/SSL — за Reverse Proxy (Render, Nginx)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = os.environ.get('SECURE_SSL_REDIRECT', 'False').lower() in ('true', '1')
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',')
    if o.strip()
] if not DEBUG else []

# ── Sentry (мониторинг ошибок) ────────────────────────────────────────────
_sentry_dsn = os.environ.get('SENTRY_DSN')
if _sentry_dsn:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    sentry_sdk.init(
        dsn=_sentry_dsn,
        integrations=[DjangoIntegration()],
        traces_sample_rate=0.1,
        send_default_pii=False,
        environment='production' if not DEBUG else 'development',
    )

INSTALLED_APPS = [
    # Local apps (должны быть до admin для переопределения шаблонов)
    'subjects',
    # Grappelli — должен быть до admin
    'grappelli',
    # Django
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third party
    'rest_framework',
    'rest_framework_simplejwt',
    'corsheaders',
    'whitenoise.runserver_nostatic',  # WhiteNoise в dev тоже
    # Local apps
    'users',
    'tests',
    'dashboard',
    'grant_calc',
    'gamification',
    'ingest',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',  # Статика через WhiteNoise
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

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

WSGI_APPLICATION = 'core.wsgi.application'

# Database — PostgreSQL через DATABASE_URL, иначе SQLite
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

database_url = os.environ.get('DATABASE_URL')
if database_url:
    DATABASES['default'] = dj_database_url.parse(database_url)
    DATABASES['default']['CONN_MAX_AGE'] = 60

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'ru'

TIME_ZONE = 'Asia/Almaty'

USE_I18N = True

USE_TZ = True

# Static files (WhiteNoise)
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Media files (загруженные картинки вопросов)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'users.User'

# REST Framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticatedOrReadOnly',
    ),
    # За nginx: определяем реальный IP клиента из X-Forwarded-For
    # (иначе все ученики делят общий лимит логина с адреса 127.0.0.1)
    'NUM_PROXIES': 1,
    'DEFAULT_THROTTLE_RATES': {
        # Класс заходит со одного Wi-Fi, то есть с одного IP: лимит на IP здесь
        # ограничивает не перебор паролей, а весь класс одновременно.
        'login': '60/min',
        'register': '40/hour',
        # Вход по подписи Telegram — тот же школьный Wi-Fi: класс из 30 человек,
        # нажавших кнопку, не должен упираться в лимит перебора.
        'telegram_auth': '60/min',
        'ai_explain': '20/day',
    },
}

# JWT settings
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=60),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
}

# CORS — из env или дефолт для localhost
_cors_origins = os.environ.get('CORS_ALLOWED_ORIGINS', 'http://localhost:5173,http://localhost:3000')
CORS_ALLOWED_ORIGINS = [url.strip() for url in _cors_origins.split(',') if url.strip()]
CORS_ALLOW_CREDENTIALS = True

# AI (Gemini) — ключ для AI-разбора ошибок (https://aistudio.google.com/apikey)
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
HF_API_TOKEN = os.environ.get('HF_API_TOKEN', '')

# Google Forms API — сервисный аккаунт для правильных ответов.
# Без этого настройки импорт по ссылке работает только через скрапинг
# (вопросы + картинки, но без правильных ответов).
GOOGLE_SERVICE_ACCOUNT_FILE = os.environ.get('GOOGLE_SERVICE_ACCOUNT_FILE', '')
if GOOGLE_SERVICE_ACCOUNT_FILE and not os.path.isabs(GOOGLE_SERVICE_ACCOUNT_FILE):
    # Относительный путь резолвим от BASE_DIR, а не от CWD процесса
    GOOGLE_SERVICE_ACCOUNT_FILE = str(BASE_DIR / GOOGLE_SERVICE_ACCOUNT_FILE)

# ── Оцифровка книг (ingest) ───────────────────────────────────────────────
# Конвейер говорит с Gemini напрямую и просит ключ файлом, поэтому здесь путь,
# а не сам ключ: секрет не попадает ни в репозиторий, ни в аргументы процесса.
GEMINI_KEY_FILE = os.environ.get('GEMINI_KEY_FILE', 'C:/Ocifrovka/key.txt')
# Папка прогонов вне media: страницы скана и выкройки не должны отдаваться наружу
# тем же путём, каким отдаются картинки вопросов.
INGEST_RUNS_DIR = os.environ.get('INGEST_RUNS_DIR') or str(BASE_DIR / 'ingest-runs')
INGEST_MODEL = os.environ.get('INGEST_MODEL', 'gemini-3.7-flash')
# 300 dpi — принятый компромисс: ниже знаки формул сливаются, выше деньги растут,
# а распознаваемого содержимого не добавляется.
INGEST_DPI = int(os.environ.get('INGEST_DPI', '300'))
INGEST_WORKERS = int(os.environ.get('INGEST_WORKERS', '4'))
# Ставка за миллион токенов. Нули означают «ставки нет»: тогда деньги в отчёте
# прогона не показаны, а не равны нулю — выдуманный тариф хуже отсутствующего.
INGEST_PRICE_IN = float(os.environ.get('INGEST_PRICE_IN', '0') or 0)
INGEST_PRICE_OUT = float(os.environ.get('INGEST_PRICE_OUT', '0') or 0)
INGEST_MAX_PDF_MB = int(os.environ.get('INGEST_MAX_PDF_MB', '60'))

# ── Автопроверка открытых ответов урока (Конструктор, Шаг 4.3) ─────────────
# Ответ ученика без единицы при эталоне «2575 км»: False — зачитываем число,
# True — такой ответ уходит преподавателю, а не получает вердикт машины.
# Политика округления — относительный допуск 0,5% (внутри `openanswer.compare`):
# абсолютного порога нет намеренно, он проглатывал атомные ответы вида 1e-10 м.
OPEN_ANSWER_STRICT_UNITS = os.environ.get('OPEN_ANSWER_STRICT_UNITS', '0') == '1'

# ── GetCourse ⇄ платформа (Шаг 6) ─────────────────────────────────────────
# Секрет подписи перехода живёт в `.env`, как ключ Gemini: в ссылку он не
# попадает и с сервера наружу не уходит. Пустой секрет = вход по ссылке закрыт,
# а не «подпись не проверяется».
GC_SSO_SECRET = os.environ.get('GC_SSO_SECRET', '')
# Окно жизни подписанного перехода в секундах: ссылку из урока могут переслать,
# и оно тем короче, чем меньше времени у чужого человека ей воспользоваться.
GC_SSO_MAX_AGE = int(os.environ.get('GC_SSO_MAX_AGE', '300'))
# Домены GetCourse, которым разрешено встроить платформу в iframe. Пусто —
# значит фростим по-прежнему DENY: право встраивать дают только названному домену.
GC_FRAME_ANCESTORS = [o.strip() for o in os.environ.get('GC_FRAME_ANCESTORS', '').split(',') if o.strip()]
# Пути SPA, для которых снимается X-Frame-Options (см. `core.urls._serve_frontend`).
GC_FRAME_PATHS = tuple(p.strip() for p in os.environ.get('GC_FRAME_PATHS', '/sso,/assignments').split(',') if p.strip())
# Дежурный аккаунт, которым тренер и методист смотрят урок глазами ученика (Шаг 6.6).
# Право войти в него даёт только верная подпись урока, поэтому адрес не секрет; но
# это отдельный аккаунт-«мандрык», и его ответы видны тренеру в матрице результатов.
GC_DEMO_STUDENT_EMAIL = os.environ.get('GC_DEMO_STUDENT_EMAIL', 'demo_student@pmci.kz')

# Lesson API (Tech API v1): пока токена или номера поля нет, модуль ничего не
# отправляет — он пишет строку в журнал и на этом останавливается (никакого падения
# урока). Транспорт утверждён владельцем 16.10 вместо `tech-api.php`: итог ложится
# на карточку ученика по `gc_uid`, поэтому новых макросов в ссылку урока не нужно.
GETCOURSE_API_URL = os.environ.get('GETCOURSE_API_URL', 'https://pmci-test.getcourse.ru/pl/api/v1')
GETCOURSE_API_TOKEN = os.environ.get('GETCOURSE_API_TOKEN', '')
# Доп. поле пользователя «Тренажёр: последний результат» — его числовой id назван
# владельцем 19.10; для другого аккаунта GetCourse поле имеет свой номер, поэтому
# он и здесь настройка, а не константа в коде.
GC_CUSTOM_FIELD_ID = os.environ.get('GC_CUSTOM_FIELD_ID', '22383558')

# ── Вход через Telegram (24-й деплой) ───────────────────────────────────────
# Ученики сидят в учебном чате Telegram, поэтому вход без пароля идёт по подписи
# Telegram Login Widget. Секрет — токен бота: по нему считается SHA256-ключ подписи,
# наружу он не отдаётся никогда, в сборку фронта не попадает.
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
# Имя бота виджет подставляет в кнопку (`data-telegram-login`); оно не секрет и
# читается с сервера, чтобы не пересобирать фронт ради смены ника бота.
TELEGRAM_BOT_USERNAME = os.environ.get('TELEGRAM_BOT_USERNAME', '')
# Окно жизни ответа Telegram в секундах: перехваченный набор полей не должен
# становиться вечным пропуском. Telegram рекомендует сутки.
TELEGRAM_AUTH_MAX_AGE = int(os.environ.get('TELEGRAM_AUTH_MAX_AGE', '86400'))


def _telegram_owner_bindings(raw):
    """Ники Telegram, которые привязываются к существующему аккаунту, а не к новому ученику.

    Формат: `ник:логин_на_платформе,ник2:логин2` (регистр ника не значим).
    """
    pairs = {}
    for chunk in (raw or '').split(','):
        nick, _, login = chunk.partition(':')
        nick, login = nick.strip().lower(), login.strip()
        if nick and login:
            pairs[nick] = login
    return pairs


# Владелец центра входит через тот же виджет, что и ученики, но его аккаунт уже
# заведён вручную. Без этого правила первый тап создал бы пустого `student`-а
# вместо входа в его кабинет. Пустая строка — правило выключено.
TELEGRAM_OWNER_BINDINGS = _telegram_owner_bindings(
    os.environ.get('TELEGRAM_OWNER_BINDINGS', 'mr.axmetov:bolatkhan'))

# ── Код преподавателя при регистрации ────────────────────────────────────────
# Роль «преподаватель» даёт не форма, а этот код: без него любой школьник
# зарегистрировал бы себе тренерский вход, а там лежат ответы и разборы банка.
# Боевое значение лежит в `.env` и может отличаться от дефолта; пустая строка
# закрывает ветку преподавателя вовсе (ученики регистрируются как раньше).
TEACHER_INVITE_CODE = os.environ.get('TEACHER_INVITE_CODE', 'PMCI')
