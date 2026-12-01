"""Router tests for the admin log-viewer / clear endpoints."""

import os
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.gateway.auth.models import User
from app.gateway.deps import get_current_user_from_request
from app.gateway.routers import admin_logs


def _make_app(*, admin: bool) -> tuple[FastAPI, User]:
    user = User(
        email="admin@example.com" if admin else "user@example.com",
        password_hash="x",
        system_role="admin" if admin else "user",
        id=uuid4(),
    )
    app = FastAPI()
    app.dependency_overrides[get_current_user_from_request] = lambda: user
    app.include_router(admin_logs.router)
    return app, user


def _redirect_logs(monkeypatch, tmp_path: Path) -> Path:
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    monkeypatch.setattr(admin_logs, "project_root", lambda: tmp_path)
    return logs_dir


def test_get_log_requires_admin(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    app, _ = _make_app(admin=False)

    with TestClient(app) as client:
        response = client.get("/api/admin/logs", params={"source": "backend"})

    assert response.status_code == 403


def test_get_log_returns_missing_file_as_empty_payload(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    app, _ = _make_app(admin=True)

    with TestClient(app) as client:
        response = client.get("/api/admin/logs", params={"source": "frontend"})

    assert response.status_code == 200
    body = response.json()
    assert body["content"] == ""
    assert body["size"] == 0


def test_get_log_rejects_unknown_source(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    app, _ = _make_app(admin=True)

    with TestClient(app) as client:
        response = client.get("/api/admin/logs", params={"source": "other"})

    assert response.status_code == 400


def test_clear_log_requires_admin(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    app, _ = _make_app(admin=False)

    with TestClient(app) as client:
        response = client.post("/api/admin/logs/clear", params={"source": "backend"})

    assert response.status_code == 403


def test_clear_log_truncates_file_and_returns_empty_payload(monkeypatch, tmp_path):
    logs_dir = _redirect_logs(monkeypatch, tmp_path)
    log_path = logs_dir / "gateway.log"
    log_path.write_text("line one\nline two\nline three\n", encoding="utf-8")
    app, _ = _make_app(admin=True)

    with TestClient(app) as client:
        response = client.post("/api/admin/logs/clear", params={"source": "backend"})

    assert response.status_code == 200
    body = response.json()
    assert (body["source"], body["size"], body["content"]) == ("backend", 0, "")
    assert log_path.exists()
    assert log_path.read_bytes() == b""


def test_clear_log_on_missing_file_returns_empty_payload(monkeypatch, tmp_path):
    _redirect_logs(monkeypatch, tmp_path)
    app, _ = _make_app(admin=True)

    with TestClient(app) as client:
        response = client.post("/api/admin/logs/clear", params={"source": "frontend"})

    assert response.status_code == 200
    assert response.json()["content"] == ""


def test_get_log_strips_leading_null_padding(monkeypatch, tmp_path):
    # External truncation (e.g. a shell `> file` on a redirected writer) can
    # leave NUL padding at the head of the file; the read path must skip it.
    logs_dir = _redirect_logs(monkeypatch, tmp_path)
    log_path = logs_dir / "gateway.log"
    log_path.write_bytes(b"\x00\x00\x00real line\n")
    app, _ = _make_app(admin=True)

    with TestClient(app) as client:
        response = client.get("/api/admin/logs", params={"source": "backend"})

    assert response.status_code == 200
    assert response.json()["content"] == "real line\n"


def test_clear_log_realigns_matching_fd_instead_of_reopening(monkeypatch, tmp_path):
    # Windows: a shell `> logs/gateway.log` redirect holds the file with a
    # read-only share mode, so reopening it fails with PermissionError. When
    # fd 1/2 point at the log, the endpoint must truncate through the fd and
    # never fall back to a fresh open of the path.
    logs_dir = _redirect_logs(monkeypatch, tmp_path)
    log_path = logs_dir / "gateway.log"
    log_path.write_bytes(b"line one\nline two\n")
    app, _ = _make_app(admin=True)

    target = log_path.stat()
    calls = []

    class _FakeOs:
        SEEK_SET = os.SEEK_SET

        def fstat(self, fd):
            return target if fd == 1 else os.fstat(fd)

        def lseek(self, fd, offset, whence):
            calls.append(("lseek", fd, offset, whence))

        def ftruncate(self, fd, size):
            calls.append(("ftruncate", fd, size))

        def __getattr__(self, name):
            return getattr(os, name)

    monkeypatch.setattr(admin_logs, "os", _FakeOs())

    with TestClient(app) as client:
        response = client.post("/api/admin/logs/clear", params={"source": "backend"})

    assert response.status_code == 200
    assert ("lseek", 1, 0, os.SEEK_SET) in calls
    assert ("ftruncate", 1, 0) in calls
    # The fd path must leave the on-disk bytes untouched (no open/truncate).
    assert log_path.read_bytes() == b"line one\nline two\n"
