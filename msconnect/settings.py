import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-secret-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)

def env_csv(name: str, default: str = "") -> list[str]:
    value = os.environ.get(name, default).strip()
    if not value:
        value = default
    return [item.strip() for item in value.split(",") if item.strip()]


def env_key_values(name: str) -> dict[str, str]:
    values = {}
    for item in env_csv(name):
        key, separator, value = item.partition("=")
        if separator and key.strip() and value.strip():
            values[key.strip()] = value.strip()
    return values


def discover_capability_apps() -> list[str]:
    if not env_bool("MSCONNECT_AUTO_DISCOVER_CAPABILITIES", True):
        return []
    capabilities_root = BASE_DIR / "capabilities"
    if not capabilities_root.exists():
        return []
    apps = []
    for child in sorted(capabilities_root.iterdir()):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        if (child / "apps.py").exists() and (child / "__init__.py").exists():
            apps.append(f"capabilities.{child.name}")
    return apps


ALLOWED_HOSTS = env_csv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")

CSRF_TRUSTED_ORIGINS = env_csv(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000,http://localhost:8080,http://127.0.0.1:8080",
)

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
]

LOCAL_APPS = [
    "core",
    "ingest",
    "ui",
]

MSCONNECT_CAPABILITY_APPS = [*discover_capability_apps(), *env_csv("MSCONNECT_EXTRA_APPS")]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS + MSCONNECT_CAPABILITY_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "msconnect.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "msconnect.wsgi.application"

_db_engine = os.environ.get("DJANGO_DB_ENGINE", "django.db.backends.sqlite3")
if _db_engine == "django.db.backends.postgresql":
    DATABASES = {
        "default": {
            "ENGINE": _db_engine,
            "NAME": os.environ.get("DJANGO_DB_NAME", "msconnect"),
            "USER": os.environ.get("DJANGO_DB_USER", "msconnect"),
            "PASSWORD": os.environ.get("DJANGO_DB_PASSWORD", ""),
            "HOST": os.environ.get("DJANGO_DB_HOST", "localhost"),
            "PORT": os.environ.get("DJANGO_DB_PORT", "5432"),
            "OPTIONS": {"sslmode": os.environ.get("DJANGO_DB_SSLMODE", "prefer")},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": _db_engine,
            "NAME": os.environ.get("SQLITE_PATH", os.environ.get("DJANGO_DB_NAME", str(BASE_DIR / "db.sqlite3"))),
            "OPTIONS": {
                "timeout": int(os.environ.get("SQLITE_TIMEOUT_SECONDS", "20")),
            },
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "America/Denver")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = os.environ.get("STATIC_ROOT", str(BASE_DIR / "staticfiles"))

MEDIA_URL = "media/"
MEDIA_ROOT = os.environ.get("MEDIA_ROOT", str(BASE_DIR / "media"))
DIRECT_UPLOAD_STAGING_ROOT = os.environ.get(
    "DIRECT_UPLOAD_STAGING_ROOT",
    str(Path(MEDIA_ROOT) / "direct-uploads"),
)
DATA_UPLOAD_MAX_MEMORY_SIZE = int(os.environ.get("DATA_UPLOAD_MAX_MEMORY_SIZE", str(32 * 1024 * 1024)))
FILE_UPLOAD_MAX_MEMORY_SIZE = int(os.environ.get("FILE_UPLOAD_MAX_MEMORY_SIZE", str(32 * 1024 * 1024)))

RAW_FILE_STORAGE_ROOT = os.environ.get("RAW_FILE_STORAGE_ROOT", str(BASE_DIR / "raw-storage"))
INCOMING_RAW_ROOT = os.environ.get("INCOMING_RAW_ROOT", str(BASE_DIR / "incoming"))
RESULTS_ROOT = os.environ.get("RESULTS_ROOT", "/data/results")
PROCESSOR_SHARED_STORAGE_ROOT = os.environ.get("PROCESSOR_SHARED_STORAGE_ROOT", RESULTS_ROOT)
MSCONNECT_REFERENCE_MAX_UPLOAD_BYTES = int(os.environ.get("MSCONNECT_REFERENCE_MAX_UPLOAD_BYTES", str(25 * 1024**3)))
MSCONNECT_ARCHIVE_ROOTS = env_csv("MSCONNECT_ARCHIVE_ROOTS", str(BASE_DIR / "archives"))
MSCONNECT_BACKUP_ROOTS = env_csv("MSCONNECT_BACKUP_ROOTS")
MSCONNECT_STORAGE_WARN_PERCENT = int(os.environ.get("MSCONNECT_STORAGE_WARN_PERCENT", "80"))
MSCONNECT_STORAGE_BLOCK_PERCENT = int(os.environ.get("MSCONNECT_STORAGE_BLOCK_PERCENT", "95"))
MSCONNECT_DEFAULT_FACILITY_SLUG = os.environ.get("MSCONNECT_DEFAULT_FACILITY_SLUG", "")

MSCONNECT_ACQUISITION_AGENT_TOKEN = os.environ.get(
    "MSCONNECT_ACQUISITION_AGENT_TOKEN", os.environ.get("MSCONNECT_WATCHER_TOKEN", "")
)
MSCONNECT_ACQUISITION_AGENT_TOKENS = env_key_values(
    "MSCONNECT_ACQUISITION_AGENT_TOKENS"
) or env_key_values("MSCONNECT_WATCHER_TOKENS")
# Backward-compatible aliases for existing deployments and integrations.
MSCONNECT_WATCHER_TOKEN = MSCONNECT_ACQUISITION_AGENT_TOKEN
MSCONNECT_WATCHER_TOKENS = MSCONNECT_ACQUISITION_AGENT_TOKENS
MSCONNECT_PROCESSOR_TOKEN = os.environ.get("MSCONNECT_PROCESSOR_TOKEN", "")
MSCONNECT_API_BASE_URL = os.environ.get("MSCONNECT_API_BASE_URL", "http://web:8000/api")
MSCONNECT_AGENT_NAME = os.environ.get("MSCONNECT_AGENT_NAME", "")
MSCONNECT_AGENT_TOKEN = os.environ.get("MSCONNECT_AGENT_TOKEN", "")
MSCONNECT_AGENT_HEARTBEAT_SECONDS = int(os.environ.get("MSCONNECT_AGENT_HEARTBEAT_SECONDS", "30"))
MSCONNECT_AGENT_HEALTH_DIR = os.environ.get("MSCONNECT_AGENT_HEALTH_DIR", str(BASE_DIR / "data" / "agent-health"))
MSCONNECT_PROCESSOR_ENGINE = os.environ.get("MSCONNECT_PROCESSOR_ENGINE", "processor")
MSCONNECT_PROCESSOR_ENGINE_VERSION = os.environ.get("MSCONNECT_PROCESSOR_ENGINE_VERSION", "")
MSCONNECT_PROCESSOR_ENGINE_PROFILE = os.environ.get("MSCONNECT_PROCESSOR_ENGINE_PROFILE", "")
MSCONNECT_PROCESSOR_EXECUTION_BACKEND = os.environ.get("MSCONNECT_PROCESSOR_EXECUTION_BACKEND", "local").strip().lower()
MSCONNECT_SLURM_HOST = os.environ.get("MSCONNECT_SLURM_HOST", "").strip()
MSCONNECT_SLURM_USER = os.environ.get("MSCONNECT_SLURM_USER", "").strip()
MSCONNECT_SLURM_PORT = int(os.environ.get("MSCONNECT_SLURM_PORT", "22"))
MSCONNECT_SLURM_REMOTE_ROOT = os.environ.get("MSCONNECT_SLURM_REMOTE_ROOT", "").strip()
MSCONNECT_SLURM_CONTAINER_IMAGE = os.environ.get("MSCONNECT_SLURM_CONTAINER_IMAGE", "").strip()
MSCONNECT_SLURM_PARTITION = os.environ.get("MSCONNECT_SLURM_PARTITION", "").strip()
MSCONNECT_SLURM_ACCOUNT = os.environ.get("MSCONNECT_SLURM_ACCOUNT", "").strip()
MSCONNECT_SLURM_CPUS = int(os.environ.get("MSCONNECT_SLURM_CPUS", "16"))
MSCONNECT_SLURM_MEMORY = os.environ.get("MSCONNECT_SLURM_MEMORY", "64G").strip()
MSCONNECT_SLURM_TIME = os.environ.get("MSCONNECT_SLURM_TIME", "24:00:00").strip()
MSCONNECT_SLURM_POLL_SECONDS = int(os.environ.get("MSCONNECT_SLURM_POLL_SECONDS", "20"))
MSCONNECT_SLURM_TIMEOUT_SECONDS = int(os.environ.get("MSCONNECT_SLURM_TIMEOUT_SECONDS", str(3 * 24 * 60 * 60)))
MSCONNECT_API_DISCOVERY_BASE_URLS = env_csv("MSCONNECT_API_DISCOVERY_BASE_URLS")
MSCONNECT_API_DISCOVERY_HOSTS = env_csv("MSCONNECT_API_DISCOVERY_HOSTS", "web,server,msconnect-web,django,msconnect")
ACQUISITION_AGENT_INTERVAL_SECONDS = int(
    os.environ.get("ACQUISITION_AGENT_INTERVAL_SECONDS", os.environ.get("WATCHER_INTERVAL_SECONDS", "60"))
)
ACQUISITION_AGENT_STABILITY_CHECKS = int(
    os.environ.get("ACQUISITION_AGENT_STABILITY_CHECKS", os.environ.get("WATCHER_STABILITY_CHECKS", "2"))
)
WATCHER_INTERVAL_SECONDS = ACQUISITION_AGENT_INTERVAL_SECONDS
WATCHER_STABILITY_CHECKS = ACQUISITION_AGENT_STABILITY_CHECKS
MSCONNECT_UPLOAD_PROJECT_ID = os.environ.get("MSCONNECT_UPLOAD_PROJECT_ID", "")
MSCONNECT_UPLOAD_SOURCE_ROOT = os.environ.get("MSCONNECT_UPLOAD_SOURCE_ROOT", INCOMING_RAW_ROOT)
MSCONNECT_UPLOAD_CHUNK_SIZE_BYTES = int(os.environ.get("MSCONNECT_UPLOAD_CHUNK_SIZE_BYTES", str(8 * 1024 * 1024)))
MSCONNECT_ACQUISITION_SOURCE_ROOT = os.environ.get("MSCONNECT_ACQUISITION_SOURCE_ROOT", MSCONNECT_UPLOAD_SOURCE_ROOT)
MSCONNECT_ALLOWED_SOURCE_ROOTS = env_csv("MSCONNECT_ALLOWED_SOURCE_ROOTS", MSCONNECT_ACQUISITION_SOURCE_ROOT)
MSCONNECT_SPOOL_ROOT = os.environ.get("MSCONNECT_SPOOL_ROOT", str(BASE_DIR / "spool"))
MSCONNECT_AGENT_STATE_DB = os.environ.get("MSCONNECT_AGENT_STATE_DB", str(BASE_DIR / "data" / "upload-state.sqlite3"))
MSCONNECT_CONFIG_REFRESH_SECONDS = int(os.environ.get("MSCONNECT_CONFIG_REFRESH_SECONDS", "60"))
MSCONNECT_DELETE_SPOOL_AFTER_UPLOAD = env_bool("MSCONNECT_DELETE_SPOOL_AFTER_UPLOAD", True)
PROCESSOR_POLL_INTERVAL_SECONDS = int(os.environ.get("PROCESSOR_POLL_INTERVAL_SECONDS", "15"))
MSCONNECT_PROCESSING_LEASE_SECONDS = int(os.environ.get("MSCONNECT_PROCESSING_LEASE_SECONDS", "300"))
MSCONNECT_LOCAL_DIANN_THREADS = int(os.environ.get("MSCONNECT_LOCAL_DIANN_THREADS", "6"))
MSCONNECT_PROCESSING_RECOVERY_GRACE_SECONDS = int(
    os.environ.get("MSCONNECT_PROCESSING_RECOVERY_GRACE_SECONDS", "900")
)
MSCONNECT_IMAGE = os.environ.get("MSCONNECT_IMAGE", "msconnect:local")
MSCONNECT_RELEASE_VERSION = os.environ.get("MSCONNECT_RELEASE_VERSION", "unmanaged")
MSCONNECT_UPGRADE_HOOK = os.environ.get("MSCONNECT_UPGRADE_HOOK", "")
MSCONNECT_NOTIFICATION_EMAILS = env_csv("MSCONNECT_NOTIFICATION_EMAILS")
MSCONNECT_EMAIL_FAIL_SILENT = env_bool("MSCONNECT_EMAIL_FAIL_SILENT", not DEBUG)
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", False)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "msconnect@localhost")
MSCONNECT_AUTO_QUEUE_SPECTRA_CONVERSION = env_bool("MSCONNECT_AUTO_QUEUE_SPECTRA_CONVERSION", True)
MSCONNECT_PUBLIC_SIGNUP_ENABLED = env_bool("MSCONNECT_PUBLIC_SIGNUP_ENABLED", False)
MSCONNECT_MSCONVERT_EXECUTABLE = os.environ.get("MSCONNECT_MSCONVERT_EXECUTABLE", "msconvert")
MSCONNECT_MSCONVERT_OUTPUT_FORMAT = os.environ.get("MSCONNECT_MSCONVERT_OUTPUT_FORMAT", "mzML")
MSCONNECT_PWIZ_VERSION = os.environ.get("MSCONNECT_PWIZ_VERSION", "site-configured")
MSCONNECT_PRTC_SKYLINE_PIPELINE_ID = os.environ.get("MSCONNECT_PRTC_SKYLINE_PIPELINE_ID", "")
MSCONNECT_FINDINGS_WORKSPACE_ROOT = os.environ.get("MSCONNECT_FINDINGS_WORKSPACE_ROOT", str(BASE_DIR / "findings_workspaces"))
MSCONNECT_ASSISTANT_OPENAI_API_KEY = os.environ.get("MSCONNECT_ASSISTANT_OPENAI_API_KEY", "")
MSCONNECT_ASSISTANT_OPENAI_BASE_URL = os.environ.get("MSCONNECT_ASSISTANT_OPENAI_BASE_URL", "https://api.openai.com/v1/chat/completions")
MSCONNECT_ASSISTANT_OPENAI_MODELS = env_csv("MSCONNECT_ASSISTANT_OPENAI_MODELS")
MSCONNECT_ASSISTANT_ANTHROPIC_API_KEY = os.environ.get("MSCONNECT_ASSISTANT_ANTHROPIC_API_KEY", "")
MSCONNECT_ASSISTANT_ANTHROPIC_BASE_URL = os.environ.get("MSCONNECT_ASSISTANT_ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1/messages")
MSCONNECT_ASSISTANT_ANTHROPIC_MODELS = env_csv("MSCONNECT_ASSISTANT_ANTHROPIC_MODELS")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_REDIRECT_URL = "/app/dashboard"
LOGOUT_REDIRECT_URL = "/accounts/login/"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "core.agent_auth.AgentTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}
