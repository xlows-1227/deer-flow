import hashlib
import io
import zipfile

import pytest
from fastapi import FastAPI, File, UploadFile
from starlette.testclient import TestClient

from app.gateway.external.agent_auth import AgentAPIAuthMiddleware
from app.gateway.external.audit import ExternalAuditMiddleware


class AuditRepo:
    def __init__(self):
        self.rows = []

    async def append(self, values):
        self.rows.append(values)
        return values


def test_external_request_gets_request_id_and_metadata_only_audit():
    app = FastAPI()
    repository = AuditRepo()
    app.state.external_audit_repo = repository
    app.add_middleware(ExternalAuditMiddleware)

    @app.post("/api/v1/external/test")
    async def test_route():
        return {"answer": "secret answer"}

    response = TestClient(app).post(
        "/api/v1/external/test",
        headers={
            "Authorization": "Bearer secret-key",
            "X-Request-ID": "request_1234",
            "User-Agent": "client dfk_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa_secret",
        },
        json={"message": "secret prompt"},
    )
    assert response.headers["X-Request-ID"] == "request_1234"
    assert response.headers["Cache-Control"] == "no-store"
    assert len(repository.rows) == 1
    serialized = str(repository.rows[0])
    assert "secret-key" not in serialized
    assert "secret prompt" not in serialized
    assert "secret answer" not in serialized
    assert "dfk_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa_secret" not in serialized
    assert "[redacted-api-key]" in serialized
    assert repository.rows[0]["client_ip_hash"]


def test_invalid_request_id_is_replaced():
    app = FastAPI()
    app.add_middleware(ExternalAuditMiddleware)

    @app.get("/api/v1/external/test")
    async def test_route():
        return {"ok": True}

    response = TestClient(app).get("/api/v1/external/test", headers={"X-Request-ID": "../unsafe"})
    assert response.headers["X-Request-ID"].startswith("req_")


def test_unhandled_error_is_sanitized_and_audited():
    app = FastAPI()
    repository = AuditRepo()
    app.state.external_audit_repo = repository
    app.add_middleware(ExternalAuditMiddleware)

    @app.get("/api/v1/external/test")
    async def test_route():
        raise RuntimeError("database password leaked")

    response = TestClient(app, raise_server_exceptions=False).get("/api/v1/external/test")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "database password leaked" not in response.text
    assert response.headers["X-Request-ID"].startswith("req_")
    assert repository.rows[0]["status_code"] == 500


def test_oversized_external_request_is_rejected_before_route():
    app = FastAPI()
    repository = AuditRepo()
    app.state.external_audit_repo = repository
    app.add_middleware(ExternalAuditMiddleware)

    @app.post("/api/v1/external/test")
    async def test_route():
        raise AssertionError("route must not execute")

    response = TestClient(app).post(
        "/api/v1/external/test",
        headers={"Content-Length": str(256 * 1024 + 1)},
        content=b"{}",
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    # The browser clients read ``detail.message``; the ``error`` envelope stays
    # for the documented External API contract. Both must be present.
    detail = response.json()["detail"]
    assert detail["code"] == "request_too_large"
    assert "请求体超过网关限制" in detail["message"]
    assert str(256 * 1024) in detail["message"]
    assert repository.rows[0]["status_code"] == 413


def test_upload_route_is_exempt_from_the_256kb_precheck() -> None:
    """Multipart uploads are capped by uploads.max_file_size, not by audit."""
    app = FastAPI()
    repository = AuditRepo()
    app.state.external_audit_repo = repository
    app.add_middleware(ExternalAuditMiddleware)
    seen: list[str] = []

    @app.post("/api/v1/agents/{agent_id}/conversations/{conversation_id}/uploads")
    async def upload_route(agent_id: str, conversation_id: str):
        seen.append(conversation_id)
        return {"ok": True}

    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/c_1/uploads",
        headers={"Content-Length": str(2 * 1024 * 1024)},
        content=b"x",
    )

    assert response.status_code == 200
    assert seen == ["c_1"]
    assert repository.rows[0]["status_code"] == 200


def test_run_route_body_limit_follows_public_api_total_bytes(monkeypatch) -> None:
    """One reflect-able ceiling: public_api.total_bytes, not a second constant."""
    from app.gateway.external import audit

    monkeypatch.setattr(audit, "_run_message_byte_cap", lambda: 4_000_000)

    run_limit = audit.request_body_limit("/api/v1/agents/pa_1/conversations/c_1/runs/wait")
    assert run_limit is not None and run_limit > 4_000_000

    app = FastAPI()
    app.add_middleware(ExternalAuditMiddleware)

    @app.post("/api/v1/agents/{agent_id}/conversations/{conversation_id}/runs/wait")
    async def wait_route(agent_id: str, conversation_id: str):
        return {"ok": True}

    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/c_1/runs/wait",
        headers={"Content-Length": str(4_000_000)},
        content=b"{}",
    )
    assert response.status_code == 200


def test_other_managed_routes_keep_the_prompt_only_limit() -> None:
    from app.gateway.external import audit

    assert audit.request_body_limit("/api/v1/external/prompt") == audit._MAX_REQUEST_BYTES
    assert audit.request_body_limit("/api/v1/agents/pa_1/conversations") == audit._MAX_REQUEST_BYTES


def test_agent_audit_separates_owner_and_hashed_external_actor():
    class KeyRepo:
        async def verify(self, credential):
            if credential == "valid":
                return {"id": "key_1", "agent_id": "pa_1"}
            return None

        async def touch_last_used(self, key_id):
            assert key_id == "key_1"

    class AgentRepo:
        async def get_owner(self, agent_id):
            return "owner-1" if agent_id == "pa_1" else None

    app = FastAPI()
    repository = AuditRepo()
    app.state.external_audit_repo = repository
    app.state.agent_api_key_repo = KeyRepo()
    app.state.published_agent_repo = AgentRepo()
    app.add_middleware(AgentAPIAuthMiddleware)
    app.add_middleware(ExternalAuditMiddleware)

    @app.get("/api/v1/agents/{agent_id}")
    async def agent_route(agent_id: str):
        return {"agent_id": agent_id}

    response = TestClient(app).get(
        "/api/v1/agents/pa_1",
        headers={
            "Authorization": "Bearer valid",
            "User-Agent": "client dfa_aaaaaaaa_secret-value",
        },
    )
    assert response.status_code == 200
    row = repository.rows[0]
    assert row["user_id"] is None
    assert row["owner_user_id"] == "owner-1"
    assert row["agent_id"] == "pa_1"
    assert row["credential_id"] == "key_1"
    assert row["source"] == "api"
    assert row["external_actor_hash"] == hashlib.sha256(b"agent-key:key_1").hexdigest()
    assert "agent-key:key_1" not in repr(row)
    assert "dfa_aaaaaaaa_secret-value" not in row["user_agent"]
    assert "[redacted-api-key]" in row["user_agent"]


def test_failed_agent_auth_is_scoped_to_target_owner_without_response_leakage():
    class KeyRepo:
        async def verify(self, credential):
            if credential == "other-agent-key":
                return {"id": "key_other", "agent_id": "pa_2"}
            return None

        async def touch_last_used(self, _key_id):
            raise AssertionError("failed authentication must not touch a key")

    class AgentRepo:
        async def get_owner(self, agent_id):
            return {
                "pa_1": "owner-1",
                "pa_2": "owner-2",
            }.get(agent_id)

    app = FastAPI()
    repository = AuditRepo()
    app.state.external_audit_repo = repository
    app.state.agent_api_key_repo = KeyRepo()
    app.state.published_agent_repo = AgentRepo()
    app.add_middleware(AgentAPIAuthMiddleware)
    app.add_middleware(ExternalAuditMiddleware)

    @app.get("/api/v1/agents/{agent_id}")
    async def agent_route(agent_id: str):
        return {"agent_id": agent_id}

    client = TestClient(app)
    cases = [
        ({}, 401, "missing_agent_key", None),
        (
            {"Authorization": "Bearer wrong-key"},
            401,
            "invalid_agent_key",
            None,
        ),
        (
            {"Authorization": "Bearer other-agent-key"},
            404,
            "agent_not_found",
            None,
        ),
    ]
    for headers, status_code, error_code, credential_id in cases:
        response = client.get("/api/v1/agents/pa_1", headers=headers)
        assert response.status_code == status_code
        assert response.json() == {
            "error": {
                "code": error_code,
                "message": response.json()["error"]["message"],
            }
        }
        row = repository.rows[-1]
        assert row["owner_user_id"] == "owner-1"
        assert row["agent_id"] == "pa_1"
        assert row["source"] == "api"
        assert row["credential_id"] == credential_id
        assert row["status_code"] == status_code
        if headers.get("Authorization") == "Bearer other-agent-key":
            assert "key_other" not in repr(row)
        serialized_response = response.text
        assert "owner-1" not in serialized_response
        assert "pa_2" not in serialized_response


def test_run_route_body_limit_follows_the_configured_message_cap(monkeypatch) -> None:
    """One reflect-able ceiling: the configured message cap, not a second constant."""
    from app.gateway.external import audit

    monkeypatch.setattr(audit, "_run_message_byte_cap", lambda: 4_000_000)

    run_limit = audit.request_body_limit("/api/v1/agents/pa_1/conversations/c_1/runs/wait")
    assert run_limit == 4_000_000 + audit._RUN_BODY_ENVELOPE_ALLOWANCE


def test_run_route_body_limit_is_not_clamped_to_a_second_constant(monkeypatch) -> None:
    """A configured budget of eight inline images must reach the body ceiling."""
    from app.gateway.external import audit

    monkeypatch.setattr(audit, "_run_message_byte_cap", lambda: 120_000_000)

    run_limit = audit.request_body_limit("/api/v1/agents/pa_1/conversations/c_1/runs/wait")
    assert run_limit == 120_000_000 + audit._RUN_BODY_ENVELOPE_ALLOWANCE


def _oversized_zip(prefix: str = "skill") -> bytes:
    """A real ~400 KiB archive: one stored member, well past the 256 KiB cap."""
    buffer = io.BytesIO()
    payload = bytes(index % 251 for index in range(400 * 1024))
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr(f"{prefix}/SKILL.md", payload)
    return buffer.getvalue()


# Every route in ``audit._UPLOAD_ROUTE_PATTERNS`` that accepts a multipart body.
# A new upload route must be added here and in the exemption table together,
# otherwise this matrix silently stops protecting it.
_UPLOAD_ROUTE_MATRIX = [
    ("/api/skills/upload", "file", "quality-recognition-fixed.zip"),
    ("/api/skills/custom/quality-recognition/upload", "files", "references/notes.md"),
    ("/api/files/upload", "files", "report.zip"),
]


@pytest.mark.parametrize(("path", "field", "filename"), _UPLOAD_ROUTE_MATRIX)
def test_upload_route_matrix_accepts_a_body_over_the_prompt_ceiling(path: str, field: str, filename: str) -> None:
    """A >256 KiB multipart body must reach every exempt upload route."""
    app = FastAPI()
    app.state.external_audit_repo = AuditRepo()
    app.add_middleware(ExternalAuditMiddleware)
    seen: list[int] = []

    if field == "file":

        async def single_file_handler(file: UploadFile = File(...)):
            seen.append(len(await file.read()))
            return {"ok": True}

        handler = single_file_handler
    else:

        async def multi_file_handler(files: list[UploadFile] = File(...)):
            total = 0
            for upload in files:
                total += len(await upload.read())
            seen.append(total)
            return {"ok": True}

        handler = multi_file_handler

    app.add_api_route(path, handler, methods=["POST"])

    archive = _oversized_zip()
    assert len(archive) > 256 * 1024

    response = TestClient(app).post(
        path,
        files={field: (filename, archive, "application/zip")},
        data={"folder_path": ""} if field == "files" else None,
    )

    assert response.status_code == 200, response.text
    assert seen == [len(archive)]


def test_upload_route_query_string_does_not_lose_the_exemption() -> None:
    """``scope["path"]`` excludes the query, so ``?token=...`` must not re-cap."""
    app = FastAPI()
    app.state.external_audit_repo = AuditRepo()
    app.add_middleware(ExternalAuditMiddleware)
    seen: list[int] = []

    @app.post("/api/skills/upload")
    async def upload_route(file: UploadFile = File(...)):
        seen.append(len(await file.read()))
        return {"ok": True}

    archive = _oversized_zip()

    response = TestClient(app).post(
        "/api/skills/upload?token=abc",
        files={"file": ("archive.zip", archive, "application/zip")},
    )

    assert response.status_code == 200, response.text
    assert seen == [len(archive)]


def test_upload_exemption_table_is_explicit_and_does_not_leak() -> None:
    """Only the enumerated upload routes are uncapped; look-alikes stay capped."""
    from app.gateway.external import audit

    for path in (
        "/api/skills/upload",
        "/api/skills/upload/",
        "/api/skills/custom/quality-recognition/upload",
        "/api/files/upload",
        "/api/files/upload/",
        "/api/threads/t_1/uploads",
        "/api/v1/agents/pa_1/conversations/c_1/uploads",
    ):
        assert audit.request_body_limit(path) is None, path

    for path in (
        # Sibling names that only share a prefix.
        "/api/skills/upload-archive",
        "/api/skills/custom/quality-recognition/uploads",
        "/api/files/upload/all",
        "/api/skills",
        "/api/v1/external/prompt",
        "/api/v1/agents/pa_1/conversations",
        # Sub-paths below an exempt route (the patterns are not ``startswith``).
        "/api/skills/upload/extra",
        "/api/skills/custom/quality-recognition/upload/extra",
        "/api/files/upload/extra",
        # Dot segments and encoded separators must fail closed.
        "/api/skills/upload/../..",
        "/api/skills/upload/..;/..",
        "/api/skills/upload%2Fextra",
    ):
        assert audit.request_body_limit(path) == audit._MAX_REQUEST_BYTES, path


def test_managed_json_route_still_rejects_a_body_over_the_ceiling() -> None:
    """The exemption must not widen the guard for ordinary managed routes."""
    app = FastAPI()
    app.state.external_audit_repo = AuditRepo()
    app.add_middleware(ExternalAuditMiddleware)

    @app.post("/api/v1/external/test")
    async def managed_route(payload: dict):
        raise AssertionError("route must not execute")

    oversized = _oversized_zip()

    declared = TestClient(app).post(
        "/api/v1/external/test",
        headers={"Content-Type": "application/json"},
        content=oversized,
    )
    assert declared.status_code == 413
    assert declared.json()["detail"]["message"].startswith("请求体超过网关限制")

    def chunked_body():
        yield oversized

    streamed = TestClient(app).post(
        "/api/v1/external/test",
        headers={"Content-Type": "application/json"},
        content=chunked_body(),
    )
    assert streamed.status_code == 413
    assert str(256 * 1024) in streamed.json()["detail"]["message"]
