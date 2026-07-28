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
