import os
import secrets
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or secrets.token_urlsafe(48)
ALLOWED_HOSTS = os.getenv(
    "ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver"
).split(",")
ROOT_URLCONF = "planner.urls"
INSTALLED_APPS = ["planner"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]
TEMPLATES = [
    {"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}
]
DATA_UPLOAD_MAX_MEMORY_SIZE = 4096
OSRM = os.getenv("OSRM_URL", "https://router.project-osrm.org").rstrip("/")
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
