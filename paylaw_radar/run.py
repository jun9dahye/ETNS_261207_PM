"""실행: python run.py  (개발 서버, http://127.0.0.1:5050)
운영: waitress-serve --listen=0.0.0.0:8000 --call run:create  (pip install waitress)
"""
import os

from app import create_app, start_background_jobs

app = create_app()


def create():
    start_background_jobs(app)
    return app


if __name__ == "__main__":
    start_background_jobs(app)
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5050")),
            debug=os.environ.get("FLASK_DEBUG", "0") == "1")
