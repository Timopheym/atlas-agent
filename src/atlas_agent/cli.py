"""JSON CLI for connecting AI agents to a hosted Progress Atlas."""

from __future__ import annotations

import argparse
import json
import os
import platform
import stat
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Never
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from uuid import uuid4

import httpx
from websockets.sync.client import connect

from atlas_agent.version import __version__

SKILL_NAME = "atlas"
PROTOCOL_VERSION = "1.0"


class AtlasCliError(RuntimeError):
    """A safe, credential-redacted CLI error."""


def _state_root() -> Path:
    configured = os.environ.get("ATLAS_STATE_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "state" / "atlas"


def _store_path() -> Path:
    return _state_root() / "landscape-sessions.json"


def _load_store() -> dict[str, Any]:
    path = _store_path()
    if not path.exists():
        return {"version": 1, "active": None, "sessions": {}}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise AtlasCliError("unsupported Atlas credential store")
    return raw


def _write_store(store: dict[str, Any]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".landscape-", dir=path.parent)
    try:
        os.fchmod(descriptor, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(store, handle, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _loopback(host: str | None) -> bool:
    return host in {"127.0.0.1", "::1", "localhost"}


def _safe_origin(raw: str) -> str:
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AtlasCliError("Atlas URL must use HTTP or HTTPS")
    if parsed.scheme != "https" and not _loopback(parsed.hostname):
        raise AtlasCliError("hosted Atlas environments require HTTPS")
    return urlunparse((parsed.scheme, parsed.netloc, "", "", "", "")).rstrip("/")


def _json_response(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise AtlasCliError(
            f"Atlas returned HTTP {response.status_code} without JSON"
        ) from exc
    if not response.is_success:
        detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
        raise AtlasCliError(
            f"Atlas returned HTTP {response.status_code}: {json.dumps(detail, default=str)}"
        )
    if not isinstance(payload, dict):
        raise AtlasCliError("Atlas returned a non-object JSON response")
    return payload


def _request(
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    headers = {"Accept": "application/json", "User-Agent": f"atlas-agent/{__version__}"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = httpx.request(
            method,
            url,
            headers=headers,
            json=payload,
            params=params,
            timeout=15,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise AtlasCliError(f"cannot reach Atlas: {type(exc).__name__}") from exc
    return _json_response(response)


def _discovery(origin: str) -> dict[str, Any]:
    payload = _request("GET", f"{origin}/.well-known/atlas-agent.json")
    if payload.get("protocolVersion") != PROTOCOL_VERSION:
        raise AtlasCliError(f"Atlas agent protocol {PROTOCOL_VERSION} is required")
    return payload


def _api_base(origin: str) -> str:
    configured = _discovery(origin).get("apiBaseUrl")
    return _safe_origin(str(configured)) if configured else origin


def _skill_candidates() -> list[tuple[str, Path]]:
    candidates: list[tuple[str, Path]] = []
    configured = os.environ.get("ATLAS_SKILL_DIR")
    if configured:
        candidates.append(("configured", Path(configured).expanduser()))

    current = Path.cwd().resolve()
    roots = [current, *current.parents]
    for root in roots:
        candidates.append(("agents-project", root / ".agents" / "skills" / SKILL_NAME))
        candidates.append(("claude-project", root / ".claude" / "skills" / SKILL_NAME))

    home = Path.home()
    candidates.extend(
        [
            ("agents", home / ".agents" / "skills" / SKILL_NAME),
            ("codex", home / ".codex" / "skills" / SKILL_NAME),
            ("claude-code", home / ".claude" / "skills" / SKILL_NAME),
            ("cursor", home / ".cursor" / "skills" / SKILL_NAME),
            ("copilot", home / ".copilot" / "skills" / SKILL_NAME),
            ("gemini-cli", home / ".gemini" / "skills" / SKILL_NAME),
            ("opencode", home / ".config" / "opencode" / "skills" / SKILL_NAME),
        ]
    )
    return candidates


def _valid_skill(path: Path) -> bool:
    skill = path / "SKILL.md"
    if not skill.is_file():
        return False
    try:
        text = skill.read_text(encoding="utf-8")
    except OSError:
        return False
    return text.startswith("---\n") and "\nname: atlas\n" in text


def skill_report(*, include_paths: bool) -> dict[str, Any]:
    """Inspect standard Agent Skills locations without following unknown code."""
    installations: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for harness, path in _skill_candidates():
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen or not path.exists():
            continue
        seen.add(resolved)
        installation: dict[str, Any] = {
            "harness": harness,
            "valid": _valid_skill(path),
        }
        if include_paths:
            installation["path"] = str(path)
        installations.append(installation)
    return {
        "name": SKILL_NAME,
        "installed": bool(installations),
        "valid": any(item["valid"] for item in installations),
        "installations": installations,
    }


def doctor(_args: argparse.Namespace) -> dict[str, Any]:
    skill = skill_report(include_paths=True)
    return {
        "status": "ok" if skill["valid"] else "skill_missing",
        "cli": {"name": "atlas-agent", "version": __version__},
        "skill": skill,
        "runtime": {"python": platform.python_version(), "platform": platform.system()},
        "_exitCode": 0 if skill["valid"] else 1,
    }


def connect_test(args: argparse.Namespace) -> dict[str, Any]:
    raw = sys.stdin.read() if args.url in {None, "-"} else str(args.url)
    parsed = urlparse(raw.strip())
    origin = _safe_origin(raw.strip())
    query = parse_qs(parsed.query)
    fragment = parse_qs(parsed.fragment)
    check = query.get("check", [])
    token = fragment.get("atlas-connect", [])
    if len(check) != 1 or len(token) != 1:
        raise AtlasCliError("URL is not an Atlas connection check")

    skill = skill_report(include_paths=False)
    api_base = _api_base(origin)
    result = _request(
        "POST",
        f"{api_base}/api/agent-connection-checks/{check[0]}/complete",
        token=token[0],
        payload={
            "cliVersion": __version__,
            "skill": skill,
            "runtime": {
                "python": platform.python_version(),
                "platform": platform.system(),
            },
        },
    )
    result["local"] = {
        "cli": {"name": "atlas-agent", "version": __version__},
        "skill": skill,
    }
    if not skill["valid"]:
        result["_exitCode"] = 1
    return result


def _invitation(raw: str) -> tuple[str, str, str]:
    parsed = urlparse(raw.strip())
    origin = _safe_origin(raw.strip())
    query = parse_qs(parsed.query)
    fragment = parse_qs(parsed.fragment)
    sessions = query.get("live", [])
    tokens = fragment.get("atlas-agent", [])
    if len(sessions) != 1 or len(tokens) != 1:
        raise AtlasCliError("URL is not an Atlas Landscape agent invitation")
    return origin, sessions[0], tokens[0]


def _resolve_session(reference: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    store = _load_store()
    key = reference or store.get("active")
    sessions = store.get("sessions", {})
    if key and key not in sessions:
        key = next(
            (alias for alias, record in sessions.items() if record.get("sessionId") == key),
            None,
        )
    if not key or key not in sessions:
        raise AtlasCliError("no attached Landscape session matches the requested reference")
    return store, sessions[key]


def landscape_attach(args: argparse.Namespace) -> dict[str, Any]:
    raw = sys.stdin.read() if args.url in {None, "-"} else str(args.url)
    origin, session_id, invitation_token = _invitation(raw)
    api_base = _api_base(origin)
    payload = _request(
        "POST",
        f"{api_base}/api/landscape-sessions/{session_id}/attach",
        payload={"invitationToken": invitation_token, "label": args.name},
    )
    envelope = payload["session"]
    alias = args.name or session_id
    store = _load_store()
    sessions = store.setdefault("sessions", {})
    sessions[alias] = {
        "alias": alias,
        "sessionId": session_id,
        "domainKey": envelope["domainKey"],
        "apiBaseUrl": payload.get("apiBaseUrl") or api_base,
        "agentToken": payload["agentToken"],
        "hardExpiresAt": envelope["hardExpiresAt"],
    }
    store["active"] = alias
    _write_store(store)
    return {
        "status": "attached",
        "session": {
            "alias": alias,
            "sessionId": session_id,
            "domainKey": envelope["domainKey"],
            "revision": envelope["revision"],
            "hardExpiresAt": envelope["hardExpiresAt"],
        },
    }


def landscape_sessions(_args: argparse.Namespace) -> dict[str, Any]:
    store = _load_store()
    return {
        "status": "ok",
        "active": store.get("active"),
        "sessions": [
            {key: value for key, value in record.items() if key != "agentToken"}
            for record in store.get("sessions", {}).values()
        ],
    }


def landscape_state(args: argparse.Namespace) -> dict[str, Any]:
    _store, record = _resolve_session(args.session)
    return _request(
        "GET",
        f"{record['apiBaseUrl']}/api/landscape-sessions/{record['sessionId']}",
    )


def landscape_describe(args: argparse.Namespace) -> dict[str, Any]:
    _store, record = _resolve_session(args.session)
    return _request(
        "GET",
        f"{record['apiBaseUrl']}/api/landscape-sessions/{record['sessionId']}/describe",
    )


def landscape_targets(args: argparse.Namespace) -> dict[str, Any]:
    _store, record = _resolve_session(args.session)
    return _request(
        "GET",
        f"{record['apiBaseUrl']}/api/landscape-sessions/{record['sessionId']}/targets",
        params={
            "kind": args.kind,
            "q": args.query,
            "limit": args.limit,
            "offset": args.offset,
        },
    )


def landscape_apply(args: argparse.Namespace) -> dict[str, Any]:
    _store, record = _resolve_session(args.session)
    raw = sys.stdin.read() if args.payload in {None, "-"} else str(args.payload)
    try:
        patch = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AtlasCliError(f"invalid patch JSON: {exc.msg}") from exc
    if not isinstance(patch, dict):
        raise AtlasCliError("Landscape patch must be a JSON object")
    revision = args.revision
    if revision is None:
        revision = landscape_state(args)["revision"]
    try:
        return _request(
            "PATCH",
            f"{record['apiBaseUrl']}/api/landscape-sessions/{record['sessionId']}/state",
            token=record["agentToken"],
            payload={
                "commandId": str(uuid4()),
                "expectedRevision": revision,
                "patch": patch,
                "clientId": f"atlas-cli:{record['alias']}",
            },
        )
    except AtlasCliError as exc:
        if "HTTP 409" not in str(exc):
            raise
        return {
            "status": "revision_conflict",
            "error": str(exc),
            "current": landscape_state(args),
            "_exitCode": 1,
        }


def landscape_watch(args: argparse.Namespace) -> dict[str, Any]:
    _store, record = _resolve_session(args.session)
    parsed = urlparse(str(record["apiBaseUrl"]))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    query = urlencode({"after": args.after}) if args.after is not None else ""
    url = urlunparse(
        (
            scheme,
            parsed.netloc,
            f"/api/landscape-sessions/{record['sessionId']}/events",
            "",
            query,
            "",
        )
    )
    with connect(url, open_timeout=15) as socket:
        for message in socket:
            print(message)
    return {"status": "ended", "sessionId": record["sessionId"]}


def landscape_detach(args: argparse.Namespace) -> dict[str, Any]:
    store, record = _resolve_session(args.session)
    server = "not_requested"
    if not args.local_only:
        try:
            _request(
                "DELETE",
                f"{record['apiBaseUrl']}/api/landscape-sessions/"
                f"{record['sessionId']}/attachment",
                token=record["agentToken"],
            )
            server = "revoked"
        except AtlasCliError:
            raise AtlasCliError(
                "server revocation failed; use --local-only to discard only this credential"
            ) from None
    alias = record["alias"]
    del store["sessions"][alias]
    if store.get("active") == alias:
        store["active"] = next(iter(store["sessions"]), None)
    _write_store(store)
    return {"status": "detached", "sessionId": record["sessionId"], "server": server}


def _landscape_dispatch(args: argparse.Namespace) -> dict[str, Any]:
    command = args.landscape_command
    handlers = {
        "attach": landscape_attach,
        "sessions": landscape_sessions,
        "state": landscape_state,
        "describe": landscape_describe,
        "targets": landscape_targets,
        "apply": landscape_apply,
        "watch": landscape_watch,
        "detach": landscape_detach,
    }
    return handlers[command](args)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="atlas", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check the CLI and local Atlas skill")
    connect_parser = sub.add_parser("connect", help="test hosted Atlas connectivity")
    connect_sub = connect_parser.add_subparsers(dest="connect_command", required=True)
    connect_test_parser = connect_sub.add_parser("test", help="complete a browser connection check")
    connect_test_parser.add_argument("url", nargs="?", help="connection-check URL ('-' reads stdin)")

    landscape = sub.add_parser("landscape", help="control a live Atlas Landscape")
    landscape_sub = landscape.add_subparsers(dest="landscape_command", required=True)
    attach = landscape_sub.add_parser("attach", help="exchange a one-time invitation")
    attach.add_argument("url", nargs="?", help="invitation URL ('-' reads stdin)")
    attach.add_argument("--name", help="local alias and agent label")
    landscape_sub.add_parser("sessions", help="list locally attached sessions")
    for command, help_text in (
        ("state", "read canonical live state"),
        ("describe", "read state schema and possible values"),
    ):
        command_parser = landscape_sub.add_parser(command, help=help_text)
        command_parser.add_argument("--session", help="session alias (defaults to active)")
    targets = landscape_sub.add_parser("targets", help="discover semantic target ids")
    targets.add_argument("--session", help="session alias (defaults to active)")
    targets.add_argument(
        "--kind",
        choices=("territory", "parcel", "finding", "artifact", "occurrence"),
        required=True,
    )
    targets.add_argument("--query", help="case-insensitive id/name search")
    targets.add_argument("--limit", type=int, default=50)
    targets.add_argument("--offset", type=int, default=0)
    apply_parser = landscape_sub.add_parser("apply", help="apply a semantic state patch")
    apply_parser.add_argument("payload", nargs="?", help="patch JSON ('-' reads stdin)")
    apply_parser.add_argument("--session", help="session alias (defaults to active)")
    apply_parser.add_argument("--revision", type=int, help="expected revision")
    watch = landscape_sub.add_parser("watch", help="stream live events as JSON Lines")
    watch.add_argument("--session", help="session alias (defaults to active)")
    watch.add_argument("--after", type=int, help="last observed revision")
    detach = landscape_sub.add_parser("detach", help="revoke and forget an agent credential")
    detach.add_argument("--session", help="session alias (defaults to active)")
    detach.add_argument("--local-only", action="store_true")
    return parser


def _fail(exc: Exception) -> Never:
    payload = {
        "status": "error",
        "errorType": type(exc).__name__,
        "error": str(exc),
    }
    print(json.dumps(payload, sort_keys=True))
    raise SystemExit(1)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        if args.command == "doctor":
            result = doctor(args)
        elif args.command == "connect" and args.connect_command == "test":
            result = connect_test(args)
        elif args.command == "landscape":
            result = _landscape_dispatch(args)
        else:
            raise AtlasCliError("unknown Atlas command")
        exit_code = int(result.pop("_exitCode", 0))
        print(json.dumps(result, sort_keys=True))
        return exit_code
    except (AtlasCliError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        _fail(exc)
