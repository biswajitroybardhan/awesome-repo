"""WSGI entrypoint for Gunicorn / Waitress multi-worker hospital deployments."""

from khai_hospital import create_app

app = create_app()
