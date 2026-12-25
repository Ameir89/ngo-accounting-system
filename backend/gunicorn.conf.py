# backend/gunicorn.conf.py - gunicorn -c gunicorn.conf.py app:app
"""Production process settings.

With several workers, Prometheus metrics are collected per process. Set
PROMETHEUS_MULTIPROC_DIR to an empty, writable directory (the Docker image
uses /tmp/prometheus) so /metrics adds up every worker; the hooks below
reset it on start and drop the files of workers that exit.
"""
import os
import shutil

bind = os.environ.get('GUNICORN_BIND', '0.0.0.0:5000')
workers = int(os.environ.get('GUNICORN_WORKERS', '4'))
timeout = int(os.environ.get('GUNICORN_TIMEOUT', '120'))
accesslog = None  # the app writes one structured line per request


def on_starting(server):
    path = os.environ.get('PROMETHEUS_MULTIPROC_DIR')
    if path:
        shutil.rmtree(path, ignore_errors=True)
        os.makedirs(path, exist_ok=True)


def child_exit(server, worker):
    if os.environ.get('PROMETHEUS_MULTIPROC_DIR'):
        from prometheus_client import multiprocess
        multiprocess.mark_process_dead(worker.pid)
