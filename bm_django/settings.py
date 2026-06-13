"""
Django settings for the Bilingual Manga (home) port.

This is a Python/Django re-implementation of the original SvelteKit + Express
app (B-M-dev/Bilingual_Manga-home--src-). It serves the same JSON databases,
reader and listing pages. The download feature has been removed; manga image
files are assumed to already exist on disk as per-CID ``.tar`` archives that
are extracted to a cache on demand.
"""

import os
from pathlib import Path

# Project root (the folder containing manage.py). Override with the
# BM_BASE_DIR environment variable to relocate the data folders (json, ipfs,
# manga_cover, wp-content, ocr) without editing this file.
BASE_DIR = Path(os.environ.get("BM_BASE_DIR", Path(__file__).resolve().parent.parent))

# --- core -------------------------------------------------------------------
SECRET_KEY = "django-insecure-change-me-for-production"
DEBUG = True
# The original app binds to 0.0.0.0:3000 and is reachable over the LAN, so we
# allow all hosts. Lock this down in a real deployment.
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "bilingual_manga",
]

MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]

ROOT_URLCONF = "bm_django.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "bilingual_manga.context_processors.site_meta",
            ],
        },
    },
]

WSGI_APPLICATION = "bm_django.wsgi.application"

# This port does not require a relational database (data lives in JSON files),
# but Django wants one configured. SQLite is fine and unused.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- app-specific -----------------------------------------------------------
# Folder holding the manga database JSON files (analogous to /json in the
# original repo). Get them from B-M-dev/Bilingual_Manga_databases.
BM_JSON_DIR = BASE_DIR / "json"
BM_META_FILE = "BM_data.manga_metadata.json"
BM_DATA_FILE = "BM_data.manga_data.json"

# Directory of already-present manga image archives. Each CID folder is stored
# as a single ``<cid>.tar`` here. There is no runtime downloading; the files
# are assumed to exist.
BM_IPFS_DIR = BASE_DIR / "tar_ipfs"

# Where tars are extracted on first use and served from. Safe to delete; it is
# repopulated on demand.
BM_IPFS_CACHE_DIR = BASE_DIR / "ipfs_cache"

# Maximum total size of the extraction cache, in bytes. When a freshly
# extracted CID pushes the cache past this, least-recently-used CID folders are
# evicted until it fits again. Set to 0 to disable the cap (unlimited).
BM_IPFS_CACHE_MAX_BYTES = 4 * 1024 ** 3  # 4 GiB

# Local cover image roots (assumed already present). Cover paths in the
# metadata (coveren / coverjp) begin with one of these top-level folder names
# and are served from the matching directory:
#   "manga_cover/en/Foo.jpg"            -> BM_COVER_DIRS["manga_cover"]/en/Foo.jpg
#   "wp-content/uploads/2022/05/x.jpg"  -> BM_COVER_DIRS["wp-content"]/uploads/2022/05/x.jpg
# The key is the first path segment; the rest of the path is preserved.
BM_COVER_DIRS = {
    "manga_cover": BASE_DIR / "manga_cover",
    "wp-content": BASE_DIR / "wp-content",
}

# Local folder of OCR JSON files (assumed already present), one per CID:
# BM_OCR_DIR / "<cid>.json".
BM_OCR_DIR = BASE_DIR / "ocr"

# Port the app is intended to run on (the original used 3000).
BM_DEFAULT_PORT = 3000
