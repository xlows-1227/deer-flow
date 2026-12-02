"""Security-status state machine: persistence, rescan selection, visibility."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from deerflow.agents.lead_agent.prompt import _exclude_failed_security_skills
from deerflow.skills.installer import ScreeningOutcome
from deerflow.skills.security_report import (
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_UNSCANNED,
    mark_skill_unscanned,
    read_security_report,
    read_security_status,
    record_scan_result,
    write_security_report,
)
from deerflow.skills.security_rescan import (
    DEFAULT_MAX_SCAN_ATTEMPTS,
    RESCAN_BUDGET_EXHAUSTED_REASON,
    list_unscanned_skill_dirs,
    rescan_skill_dir,
    rescan_unscanned_skills,
)
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage
from deerflow.skills.types import Skill, SkillCategory


def _make_skill_dir(tmp_path: Path, name: str = "demo-skill") -> Path:
    skill_dir = tmp_path / "skills" / "custom" / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Demo\n---\n\n# {name}\n",
        encoding="utf-8",
    )
    return skill_dir


def test_missing_report_is_treated_as_passed_for_legacy_skills(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)

    status = read_security_status(skill_dir)

    assert status["status"] == STATUS_PASSED
    assert status["reason"] is None
    assert status["checked_at"] is None
    assert status["override"] is None


def test_status_transitions_are_persisted_and_readable(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)

    write_security_report(skill_dir, content_hash="hash-1", warnings=[], status=STATUS_PASSED)
    assert read_security_status(skill_dir)["status"] == STATUS_PASSED

    record_scan_result(
        skill_dir,
        status=STATUS_FAILED,
        reason="llm flagged prompt injection",
        warnings=[{"code": "llm_security_flag", "severity": "warn", "message": "flagged"}],
    )
    failed = read_security_status(skill_dir)
    assert failed["status"] == STATUS_FAILED
    assert failed["reason"] == "llm flagged prompt injection"

    mark_skill_unscanned(skill_dir, reason="edited")
    unscanned = read_security_status(skill_dir)
    assert unscanned["status"] == STATUS_UNSCANNED
    assert unscanned["reason"] == "edited"


def test_only_unscanned_skills_enter_the_rescan_queue(tmp_path):
    skills_root = tmp_path / "skills"
    passed_dir = _make_skill_dir(tmp_path, "passed-skill")
    failed_dir = _make_skill_dir(tmp_path, "failed-skill")
    unscanned_dir = _make_skill_dir(tmp_path, "unscanned-skill")
    legacy_dir = _make_skill_dir(tmp_path, "legacy-skill")

    write_security_report(passed_dir, content_hash="h", warnings=[], status=STATUS_PASSED)
    write_security_report(failed_dir, content_hash="h", warnings=[], status=STATUS_FAILED)
    mark_skill_unscanned(unscanned_dir)

    assert list_unscanned_skill_dirs(skills_root) == [unscanned_dir]
    assert read_security_status(legacy_dir)["status"] == STATUS_PASSED


def test_rescan_skips_passed_and_failed(tmp_path, monkeypatch):
    skill_dir = _make_skill_dir(tmp_path)
    write_security_report(skill_dir, content_hash="h", warnings=[], status=STATUS_PASSED)

    calls: list[Path] = []

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        calls.append(path)
        return ScreeningOutcome(warnings=[], status=STATUS_PASSED, reason=None)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    result = asyncio.run(rescan_skill_dir(skill_dir))

    assert result["scanned"] is False
    assert calls == []


def test_rescan_promotes_unscanned_to_passed(tmp_path, monkeypatch):
    skill_dir = _make_skill_dir(tmp_path)
    mark_skill_unscanned(skill_dir)

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        return ScreeningOutcome(warnings=[], status=STATUS_PASSED, reason=None)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    result = asyncio.run(rescan_skill_dir(skill_dir))

    assert result == {"scanned": True, "status": STATUS_PASSED, "reason": None, "changed": True}
    assert read_security_status(skill_dir)["status"] == STATUS_PASSED


def test_rescan_does_not_scan_the_same_skill_twice_concurrently(tmp_path, monkeypatch):
    skill_dir = _make_skill_dir(tmp_path)
    mark_skill_unscanned(skill_dir)
    calls = 0

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.1)
        return ScreeningOutcome(warnings=[], status=STATUS_PASSED, reason=None)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    async def _run() -> list[dict]:
        return await asyncio.gather(rescan_skill_dir(skill_dir), rescan_skill_dir(skill_dir))

    first, second = asyncio.run(_run())

    assert calls == 1
    assert {first["scanned"], second["scanned"]} == {True, False}


def test_rescan_keeps_skill_unscanned_when_content_changes_mid_scan(tmp_path, monkeypatch):
    skill_dir = _make_skill_dir(tmp_path)
    mark_skill_unscanned(skill_dir)

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        (path / "references").mkdir()
        (path / "references" / "new.md").write_text("edited during scan", encoding="utf-8")
        return ScreeningOutcome(warnings=[], status=STATUS_PASSED, reason=None)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    result = asyncio.run(rescan_skill_dir(skill_dir))

    assert result["scanned"] is False
    assert read_security_status(skill_dir)["status"] == STATUS_UNSCANNED


def test_rescan_batch_is_bounded(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills"
    for index in range(5):
        mark_skill_unscanned(_make_skill_dir(tmp_path, f"skill-{index}"))

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        return ScreeningOutcome(warnings=[], status=STATUS_PASSED, reason=None)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    summary = asyncio.run(rescan_unscanned_skills(skills_root, batch_size=2))

    assert summary["candidates"] == 5
    assert summary["processed"] == 2


def test_rescan_refreshes_prompt_cache_when_a_status_flips(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills"
    flipped = _make_skill_dir(tmp_path, "flipped-skill")
    offline = _make_skill_dir(tmp_path, "offline-skill")
    mark_skill_unscanned(flipped)
    mark_skill_unscanned(offline)

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        if name == "offline-skill":
            return ScreeningOutcome(warnings=[], status=STATUS_UNSCANNED, reason="model unavailable")
        return ScreeningOutcome(warnings=[], status=STATUS_FAILED, reason="llm flagged")

    refreshes: list[bool] = []

    async def _refresh() -> None:
        refreshes.append(True)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)
    monkeypatch.setattr("deerflow.agents.lead_agent.prompt.refresh_skills_system_prompt_cache_async", _refresh)

    summary = asyncio.run(rescan_unscanned_skills(skills_root, batch_size=10))

    assert summary["changed"] == 1
    assert refreshes == [True]


def test_rescan_does_not_refresh_prompt_cache_without_a_status_change(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills"
    mark_skill_unscanned(_make_skill_dir(tmp_path, "offline-skill"))

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        return ScreeningOutcome(warnings=[], status=STATUS_UNSCANNED, reason="model unavailable")

    refreshes: list[bool] = []

    async def _refresh() -> None:
        refreshes.append(True)

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)
    monkeypatch.setattr("deerflow.agents.lead_agent.prompt.refresh_skills_system_prompt_cache_async", _refresh)

    summary = asyncio.run(rescan_unscanned_skills(skills_root, batch_size=10))

    assert summary["changed"] == 0
    assert refreshes == []


class _FakeConfig:
    """Minimal AppConfig stand-in for the rescan owner-config merge."""

    def __init__(self, names: list[str]) -> None:
        self.models = [SimpleNamespace(name=name) for name in names]
        self.skill_evolution = SimpleNamespace(moderation_model_name=None)

    def get_model_config(self, name: str):
        return next((model for model in self.models if model.name == name), None)

    def model_copy(self, update: dict | None = None):
        clone = _FakeConfig([])
        clone.models = list((update or {}).get("models", self.models))
        clone.skill_evolution = self.skill_evolution
        return clone


def test_rescan_uses_owner_newest_custom_model(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills"
    skill_dir = _make_skill_dir(tmp_path, "owned-skill")
    mark_skill_unscanned(skill_dir)
    owners_dir = skill_dir.parent / ".owners"
    owners_dir.mkdir()
    (owners_dir / "owned-skill.json").write_text(json.dumps({"owner_id": "user-1"}), encoding="utf-8")

    captured: dict[str, object] = {}

    async def _screen(path: Path, name: str, **kwargs: object) -> ScreeningOutcome:
        captured.update(kwargs)
        return ScreeningOutcome(
            warnings=[],
            status=STATUS_PASSED,
            reason=None,
            scan_model=kwargs.get("model_name"),
            scan_model_source="creator",
        )

    async def _load(user_id: str):
        return [SimpleNamespace(name="my-model")]

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)
    monkeypatch.setattr("deerflow.config.effective_config.load_user_model_configs", _load)

    asyncio.run(rescan_unscanned_skills(skills_root, batch_size=1, app_config=_FakeConfig(["sys-model"])))

    assert captured["model_name"] == "my-model"
    assert captured["allow_system_fallback"] is True
    report = read_security_report(skill_dir)
    assert report["scan_model"] == "my-model"
    assert report["scan_model_source"] == "creator"
    assert report["scan_attempts"] == 1


def test_skills_that_exhausted_scan_attempts_leave_the_queue(tmp_path):
    skills_root = tmp_path / "skills"
    skill_dir = _make_skill_dir(tmp_path, "exhausted-skill")
    mark_skill_unscanned(skill_dir)
    record_scan_result(
        skill_dir,
        status=STATUS_UNSCANNED,
        reason="model unavailable",
        warnings=[],
        scan_attempts=6,
    )

    assert list_unscanned_skill_dirs(skills_root) == []
    assert list_unscanned_skill_dirs(skills_root, max_attempts=7) == [skill_dir]


def test_content_edit_resets_scan_attempts(tmp_path):
    skill_dir = _make_skill_dir(tmp_path)
    mark_skill_unscanned(skill_dir)
    record_scan_result(skill_dir, status=STATUS_UNSCANNED, reason="model unavailable", warnings=[], scan_attempts=6)

    mark_skill_unscanned(skill_dir, reason="edited")

    assert read_security_report(skill_dir)["scan_attempts"] == 0


def test_rescan_writes_terminal_reason_on_the_last_budget_attempt(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills"
    skill_dir = _make_skill_dir(tmp_path)
    mark_skill_unscanned(skill_dir)

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        return ScreeningOutcome(warnings=[], status=STATUS_UNSCANNED, reason="model unavailable")

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    # Attempt N-1: still queued, reason keeps the scanner's pending wording.
    asyncio.run(rescan_skill_dir(skill_dir, max_attempts=2))
    report = read_security_report(skill_dir)
    assert report["scan_attempts"] == 1
    assert report["reason"] == "model unavailable"
    assert list_unscanned_skill_dirs(skills_root, max_attempts=2) == [skill_dir]

    # Attempt N: budget exhausted -> terminal reason, status stays unscanned.
    asyncio.run(rescan_skill_dir(skill_dir, max_attempts=2))
    report = read_security_report(skill_dir)
    assert report["scan_attempts"] == 2
    assert report["reason"] == RESCAN_BUDGET_EXHAUSTED_REASON
    assert read_security_status(skill_dir)["status"] == STATUS_UNSCANNED

    # Attempt N+1: no longer a candidate.
    assert list_unscanned_skill_dirs(skills_root, max_attempts=2) == []


def test_rescan_batch_does_not_pick_up_exhausted_skills(tmp_path, monkeypatch):
    skills_root = tmp_path / "skills"
    skill_dir = _make_skill_dir(tmp_path)
    mark_skill_unscanned(skill_dir)
    record_scan_result(
        skill_dir,
        status=STATUS_UNSCANNED,
        reason="model unavailable",
        warnings=[],
        scan_attempts=DEFAULT_MAX_SCAN_ATTEMPTS,
    )

    calls: list[Path] = []

    async def _screen(path: Path, name: str, **_: object) -> ScreeningOutcome:
        calls.append(path)
        return ScreeningOutcome(warnings=[], status=STATUS_UNSCANNED, reason="model unavailable")

    monkeypatch.setattr("deerflow.skills.security_rescan._screen_skill_archive_contents", _screen)

    summary = asyncio.run(rescan_unscanned_skills(skills_root))

    assert calls == []
    assert summary["candidates"] == 0


def _skill(name: str, skill_dir: Path) -> Skill:
    return Skill(
        name=name,
        description="demo",
        license=None,
        skill_dir=skill_dir,
        skill_file=skill_dir / "SKILL.md",
        relative_path=Path(name),
        category=SkillCategory.CUSTOM,
        enabled=True,
    )


def test_failed_skills_are_excluded_from_prompt_injection(tmp_path):
    passed_dir = _make_skill_dir(tmp_path, "passed-skill")
    failed_dir = _make_skill_dir(tmp_path, "failed-skill")
    unscanned_dir = _make_skill_dir(tmp_path, "unscanned-skill")
    legacy_dir = _make_skill_dir(tmp_path, "legacy-skill")

    write_security_report(passed_dir, content_hash="h", warnings=[], status=STATUS_PASSED)
    write_security_report(failed_dir, content_hash="h", warnings=[], status=STATUS_FAILED)
    mark_skill_unscanned(unscanned_dir)

    visible = _exclude_failed_security_skills(
        [
            _skill("passed-skill", passed_dir),
            _skill("failed-skill", failed_dir),
            _skill("unscanned-skill", unscanned_dir),
            _skill("legacy-skill", legacy_dir),
        ]
    )

    assert [skill.name for skill in visible] == [
        "passed-skill",
        "unscanned-skill",
        "legacy-skill",
    ]


def test_edit_save_resets_status_to_unscanned_without_calling_the_model(tmp_path):
    """Writing a support file resets the status; no LLM call is made on save."""
    from app.gateway.routers.skills import _write_custom_skill_support_file

    skills_root = tmp_path / "skills"
    skill_dir = _make_skill_dir(tmp_path, "demo-skill")
    write_security_report(skill_dir, content_hash="h", warnings=[], status=STATUS_PASSED)
    storage = LocalSkillStorage(host_path=str(skills_root))

    normalized = asyncio.run(
        _write_custom_skill_support_file(
            storage=storage,
            skill_name="demo-skill",
            path="references/notes.md",
            content="# Notes\n",
            config=SimpleNamespace(),
            author="human",
        )
    )

    assert normalized == "references/notes.md"
    status = read_security_status(skill_dir)
    assert status["status"] == STATUS_UNSCANNED
    assert status["reason"] == "content changed; pending background rescan"
    history = storage.read_history("demo-skill")
    assert history[-1]["scanner"]["status"] == STATUS_UNSCANNED


def test_edit_save_still_blocks_structural_rules(tmp_path):
    from fastapi import HTTPException

    from app.gateway.routers.skills import _write_custom_skill_support_file

    skill_dir = _make_skill_dir(tmp_path, "demo-skill")
    storage = LocalSkillStorage(host_path=str(tmp_path / "skills"))

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            _write_custom_skill_support_file(
                storage=storage,
                skill_name="demo-skill",
                path="scripts/run.sh",
                content="rm -rf /\n",
                config=SimpleNamespace(),
                author="human",
            )
        )

    assert exc_info.value.status_code == 400
    assert "destructive_command" in str(exc_info.value.detail)
    assert not (skill_dir / "scripts" / "run.sh").exists()
