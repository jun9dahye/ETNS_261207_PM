import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "sqlite:///" + str(BASE_DIR / "instance" / "app.db").replace("\\", "/")
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # 업로드 20MB 제한
    PERMANENT_SESSION_LIFETIME = 30 * 60   # 세션 30분
    STORAGE_DIR = str(BASE_DIR / "storage")

    LAW_GO_KR_OC = os.environ.get("LAW_GO_KR_OC", "")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
    AI_MODEL = os.environ.get("AI_MODEL", "claude-opus-5-5")
    AI_MAX_TOKENS = int(os.environ.get("AI_MAX_TOKENS", "4096"))
    AI_PSEUDONYMIZE_CLIENT = os.environ.get("AI_PSEUDONYMIZE_CLIENT", "1") == "1"

    SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "1") == "1"
    COLLECT_HOUR = int(os.environ.get("COLLECT_HOUR", "6"))
    WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    SCHEDULER_ENABLED = False
    ANTHROPIC_API_KEY = ""
