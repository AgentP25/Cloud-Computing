"""For the production server: gunicorn --chdir backend -w 2 -b 0.0.0.0:5000 wsgi:app"""
from app import app  # noqa: F401
