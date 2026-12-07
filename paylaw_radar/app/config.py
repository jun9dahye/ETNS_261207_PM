import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Vercel 서버리스: 프로젝트 폴더는 읽기 전용이고 /tmp만 쓸 수 있음 (인스턴스가 바뀌면 초기화됨)
IS_VERCEL = bool(os.environ.get("VERCEL"))
RUNTIME_DIR = Path("/tmp/paylaw") if IS_VERCEL else BASE_DIR


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "sqlite:///" + str(RUNTIME_DIR / "instance" / "app.db").replace("\\", "/")
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # 업로드 20MB 제한
    PERMANENT_SESSION_LIFETIME = 30 * 60   # 세션 30분
    STORAGE_DIR = str(RUNTIME_DIR / "storage")
    INSTANCE_DIR = str(RUNTIME_DIR / "instance")
    # 빈 DB로 시작하면 기본 + 데모 데이터를 자동 생성 (Vercel 데모용)
    AUTO_SEED = os.environ.get("AUTO_SEED", "1" if IS_VERCEL else "0") == "1"

    LAW_GO_KR_OC = os.environ.get("LAW_GO_KR_OC", "")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
    AI_MODEL = os.environ.get("AI_MODEL", "claude-opus-5-5")
    AI_MAX_TOKENS = int(os.environ.get("AI_MAX_TOKENS", "4096"))
    AI_PSEUDONYMIZE_CLIENT = os.environ.get("AI_PSEUDONYMIZE_CLIENT", "1") == "1"

    SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "0" if IS_VERCEL else "1") == "1"
    COLLECT_HOUR = int(os.environ.get("COLLECT_HOUR", "6"))
    WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    SCHEDULER_ENABLED = False
    ANTHROPIC_API_KEY = ""
    AUTO_SEED = False
