"""Settings. Every deployment-specific value comes from the environment (see .env.example)."""

from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()

DEBUG = env.bool("DEBUG", default=False)
SECRET_KEY = env("SECRET_KEY")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.postgres",
    "django.contrib.sessions",
    "rest_framework",
    "drf_spectacular",
    "channels",
    "apps.accounts",
    "apps.audit",
    "apps.model_registry",
    "apps.documents",
    "apps.retrieval",
    "apps.chat",
    "apps.styles",
    "apps.monitoring",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = []

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_URL = env("REDIS_URL", default="")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": f"{REDIS_URL}/1",
        }
    }
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            # The layer waits up to 5 seconds for a message, which equals redis-py's default read
            # timeout. Without a longer one, every idle live-update connection drops.
            "CONFIG": {"hosts": [{"address": f"{REDIS_URL}/2", "socket_timeout": 30}]},
        }
    }
else:  # tests only: a deployment always sets REDIS_URL
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# Authentication
AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_MAX_FAILURES = env.int("LOGIN_MAX_FAILURES", default=5)
LOGIN_LOCKOUT_SECONDS = env.int("LOGIN_LOCKOUT_SECONDS", default=900)

SESSION_COOKIE_AGE = env.int("SESSION_HOURS", default=8) * 3600
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
HTTPS_ENABLED = env.bool("HTTPS_ENABLED", default=False)
SESSION_COOKIE_SECURE = HTTPS_ENABLED
CSRF_COOKIE_SECURE = HTTPS_ENABLED
if HTTPS_ENABLED:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["apps.accounts.permissions.HasCapability"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "config.pagination.Pagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Enterprise Offline AI Platform API",
    "VERSION": "0.4.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "JobStatusEnum": "apps.model_registry.models.ModelJob.Status",
        "ModelKindEnum": "apps.model_registry.models.LLMModel.Kind",
        "KnowledgeBaseKindEnum": "apps.documents.models.KnowledgeBase.Kind",
        "DocumentVisibilityEnum": "apps.documents.models.Visibility",
        "MessageStatusEnum": "apps.chat.models.Message.Status",
        "EntityKindEnum": "apps.retrieval.models.GraphEntity.Kind",
        "IndexStatusEnum": "apps.retrieval.models.DocumentIndex.Status",
        "StyleVersionStatusEnum": "apps.styles.models.StyleVersion.Status",
        "StyleRuleKindEnum": "ai.style.rules.KIND_CHOICES",
        "StyleRuleOriginEnum": "apps.styles.models.StyleRule.Origin",
        "ModelOriginEnum": "apps.model_registry.models.LLMModel.Origin",
        "TermStatusEnum": "apps.styles.models.Term.Status",
        "DocumentStatusEnum": "apps.documents.models.DocumentVersion.Status",
    },
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

# Storage. Large files live on volumes; the database only holds paths and metadata.
DATA_DIR = Path(env("DATA_DIR", default="/data"))
UPLOAD_DIR = DATA_DIR / "uploads"
CHECKPOINT_DIR = DATA_DIR / "checkpoints"
DOCUMENT_DIR = DATA_DIR / "documents"
# Administrators drop large model files here instead of uploading through the browser.
MODEL_IMPORT_DIR = Path(env("MODEL_IMPORT_DIR", default="/imports"))
# Read-only view of Ollama's own model folder. Needed only to export weights.
OLLAMA_MODELS_DIR = Path(env("OLLAMA_MODELS_DIR", default="/ollama-models"))
MAX_UPLOAD_BYTES = env.int("MAX_UPLOAD_GB", default=200) * 1024**3
MIN_FREE_DISK_BYTES = env.int("MIN_FREE_DISK_GB", default=5) * 1024**3
UPLOAD_CHUNK_BYTES = 8 * 1024**2
UPLOAD_TTL_HOURS = 24

# Documents. The time and memory limits apply to reading one document.
MAX_DOCUMENT_BYTES = env.int("MAX_DOCUMENT_MB", default=200) * 1024**2
DOCUMENT_TIMEOUT_MINUTES = env.int("DOCUMENT_TIMEOUT_MINUTES", default=60)
DOCUMENT_MEMORY_BYTES = env.int("DOCUMENT_MEMORY_GB", default=4) * 1024**3
DOCUMENT_MAX_PAGES = env.int("DOCUMENT_MAX_PAGES", default=2000)
# Tesseract language codes joined with "+", for example "eng+hin". More languages make OCR slower.
OCR_LANGUAGES = env("OCR_LANGUAGES", default="eng")

OLLAMA_BASE_URL = env("OLLAMA_BASE_URL", default="http://ollama:11434").rstrip("/")
DEFAULT_MAX_OUTPUT_TOKENS = env.int("DEFAULT_MAX_OUTPUT_TOKENS", default=4096)
OLLAMA_TIMEOUT_SECONDS = env.int("OLLAMA_TIMEOUT_SECONDS", default=600)

# Search. The AI service turns text into vectors and judges relevance; Qdrant stores the index.
AI_SERVICE_URL = env("AI_SERVICE_URL", default="http://ai-service:8100").rstrip("/")
QDRANT_URL = env("QDRANT_URL", default="http://qdrant:6333").rstrip("/")
MAX_PASSAGES_PER_DOCUMENT = env.int("MAX_PASSAGES_PER_DOCUMENT", default=20_000)
# How much of the model's context window an answer with sources may use. More costs memory and time.
ANSWER_CONTEXT_TOKENS = env.int("ANSWER_CONTEXT_TOKENS", default=8192)
ANSWER_MAX_TOKENS = env.int("ANSWER_MAX_TOKENS", default=1024)

# Celery
CELERY_BROKER_URL = f"{REDIS_URL}/0" if REDIS_URL else "memory://"
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_EAGER", default=False)
CELERY_TIMEZONE = "UTC"
CELERY_TASK_ROUTES = {
    "model_registry.import": {"queue": "models"},
    "documents.process": {"queue": "documents"},
    "retrieval.*": {"queue": "index"},
    # Reads stored text, like indexing, and must not delay the short tasks.
    "styles.*": {"queue": "index"},
}
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
METRIC_INTERVAL_SECONDS = 10
METRIC_RETENTION_DAYS = 30
CELERY_BEAT_SCHEDULE = {
    "sample-system": {
        "task": "monitoring.sample_system",
        "schedule": METRIC_INTERVAL_SECONDS,
        # A late sample is worthless: drop it instead of building a backlog.
        "options": {"expires": METRIC_INTERVAL_SECONDS},
    },
    "prune-metrics": {"task": "monitoring.prune", "schedule": 3600},
    "sync-ollama": {"task": "model_registry.sync", "schedule": 60, "options": {"expires": 60}},
    "model-housekeeping": {"task": "model_registry.housekeeping", "schedule": 600},
    "document-housekeeping": {"task": "documents.housekeeping", "schedule": 600},
    "index-check": {"task": "retrieval.check", "schedule": 60, "options": {"expires": 60}},
    "index-housekeeping": {"task": "retrieval.housekeeping", "schedule": 3600, "options": {"expires": 3600}},
    "style-check": {"task": "styles.check", "schedule": 60, "options": {"expires": 60}},
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"httpx": {"level": "WARNING"}},
}
