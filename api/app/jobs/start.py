"""Starts a worker when there is something to do. Nothing polls, so the database can sleep."""

import subprocess
import sys

import google.auth
from google.auth.transport.requests import AuthorizedSession

from app.settings import get_settings

LOCAL = "local"


def start_worker() -> None:
    """Start one more worker. Too many is safe: each task is claimed by only one of them."""
    job = get_settings().worker_job
    if job == LOCAL:
        subprocess.Popen([sys.executable, "-m", "app.worker"])
        return
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    response = AuthorizedSession(credentials).post(
        f"https://run.googleapis.com/v2/{job}:run", timeout=15
    )
    response.raise_for_status()
