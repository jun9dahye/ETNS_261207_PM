import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402
from app.config import TestConfig  # noqa: E402
from app.extensions import db  # noqa: E402


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp()

    class Cfg(TestConfig):
        STORAGE_DIR = tmp

    app = create_app(Cfg)
    with app.app_context():
        from app.seed import seed_base, seed_demo
        seed_base()
        seed_demo(app)
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, email="admin@paylaw.local", pw="Admin1234!"):
    return client.post("/login", data={"email": email, "password": pw}, follow_redirects=True)
