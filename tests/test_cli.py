from __future__ import annotations

import json
import stat
from argparse import Namespace
from pathlib import Path

import httpx
import pytest
import respx

from atlas_agent.cli import (
    AtlasCliError,
    connect_test,
    doctor,
    landscape_attach,
    landscape_sessions,
    research_ask,
    research_attach,
    research_sessions,
)


@respx.mock
def test_connection_check_reports_valid_skill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: atlas\ndescription: Test\n---\n")
    monkeypatch.setenv("ATLAS_SKILL_DIR", str(skill))
    respx.get("http://localhost:3001/.well-known/atlas-agent.json").mock(
        return_value=httpx.Response(
            200,
            json={"protocolVersion": "1.0", "apiBaseUrl": "http://localhost:8000"},
        )
    )
    route = respx.post(
        "http://localhost:8000/api/agent-connection-checks/check-id/complete"
    ).mock(return_value=httpx.Response(200, json={"status": "connected"}))

    result = connect_test(
        Namespace(
            url=(
                "http://localhost:3001/agents?check=check-id"
                "#atlas-connect=connection-secret"
            )
        )
    )

    assert result["status"] == "connected"
    sent = json.loads(route.calls[0].request.content)
    assert sent["skill"]["valid"] is True
    assert route.calls[0].request.headers["Authorization"] == "Bearer connection-secret"


def test_doctor_fails_when_skill_is_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    result = doctor(Namespace())
    assert result["status"] == "skill_missing"
    assert result["_exitCode"] == 1


@respx.mock
def test_landscape_attach_redacts_output_and_secures_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATLAS_STATE_DIR", str(tmp_path / "state"))
    respx.get("http://localhost:3001/.well-known/atlas-agent.json").mock(
        return_value=httpx.Response(
            200,
            json={"protocolVersion": "1.0", "apiBaseUrl": "http://localhost:8000"},
        )
    )
    respx.post("http://localhost:8000/api/landscape-sessions/live-session/attach").mock(
        return_value=httpx.Response(
            200,
            json={
                "session": {
                    "sessionId": "live-session",
                    "domainKey": "alpha",
                    "revision": 1,
                    "hardExpiresAt": "2026-07-28T00:00:00Z",
                },
                "agentToken": "agent-secret",
                "apiBaseUrl": "http://localhost:8000",
            },
        )
    )

    result = landscape_attach(
        Namespace(
            url=(
                "http://localhost:3001/d/alpha/landscape?"
                "live=live-session#atlas-agent=invitation-secret"
            ),
            name="alpha-live",
        )
    )

    assert "agent-secret" not in json.dumps(result)
    assert "agentToken" not in json.dumps(landscape_sessions(Namespace()))
    store = tmp_path / "state" / "landscape-sessions.json"
    assert stat.S_IMODE(store.stat().st_mode) == 0o600


def test_remote_plaintext_url_is_rejected() -> None:
    with pytest.raises(AtlasCliError, match="require HTTPS"):
        landscape_attach(
            Namespace(
                url=(
                    "http://atlas.example/d/alpha/landscape?"
                    "live=live-session#atlas-agent=invitation-secret"
                ),
                name=None,
            )
        )


@respx.mock
def test_research_attach_and_ask_use_secured_capability_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATLAS_STATE_DIR", str(tmp_path / "state"))
    respx.post("https://atlas.example/api/research-sessions/research-1/attach").mock(
        return_value=httpx.Response(
            201,
            json={
                "sessionId": "research-1",
                "domainKey": "robotics",
                "capability": "research-capability-secret",
                "scopes": ["session:read", "turn:create", "job:read"],
                "expiresAt": "2026-08-04T12:00:00Z",
            },
        )
    )
    invitation = json.dumps(
        {
            "contractVersion": "atlas-research-invitation-v1",
            "apiBaseUrl": "https://atlas.example",
            "sessionId": "research-1",
            "invitationToken": "i" * 40,
            "expiresAt": "2026-08-03T12:15:00Z",
        }
    )
    attached = research_attach(Namespace(invitation=invitation, name="robotics-review"))

    assert "research-capability-secret" not in json.dumps(attached)
    assert "capability" not in json.dumps(research_sessions(Namespace()))
    store = tmp_path / "state" / "research-sessions.json"
    assert stat.S_IMODE(store.stat().st_mode) == 0o600

    turn = respx.post("https://atlas.example/api/research-sessions/research-1/turns").mock(
        return_value=httpx.Response(
            202,
            json={"turnId": "turn-1", "jobId": "job-1", "status": "queued"},
        )
    )
    queued = research_ask(
        Namespace(
            question="What evidence supports adaptive grippers?",
            session="robotics-review",
            no_wait=True,
            timeout=5,
            poll_seconds=0.01,
        )
    )

    assert queued["jobId"] == "job-1"
    assert turn.calls[0].request.headers["Authorization"] == (
        "Bearer research-capability-secret"
    )
    assert turn.calls[0].request.headers["Idempotency-Key"]
