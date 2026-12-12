"""Who asked: the requester of a state-changing request (docs/flight-data.md "Requests").

Every request that can stop or change the running system or the vehicle
names its requester, so the flight record says who asked for it: the system
daemon logs it and writes it into the open flight's timeline
(``system_request``), the Runtime API logs it with each command decision.

A requester is a small dictionary::

    {"kind": "cli", "user": "ffn", "host": "int1", "pid": 4242,
     "command_line": "/home/iii/.local/bin/iii system shutdown",
     "parent": "4100 bash run_w7.sh"}

``kind`` is the client kind (``KINDS``): the III CLI, the GUI (a browser
through the Runtime API), an MCP tool, the Runtime API itself, the daemon's
auto-boot or automatic recovery, a deployment or provisioning, systemd, a
script, ``unknown``. Optional fields: ``tool`` (the MCP tool), ``call_id``
(the MCP tool call), ``client`` (the Runtime API client label), ``address``
(the client's network address), ``request_id`` (the Runtime API request,
which is also the daemon's operation id), ``via`` (``runtime_api`` when the
Runtime API relays the request), ``parent`` (the requesting process's parent:
pid and command line) and ``origin`` (the requester that started this
process, one level: the MCP tool that ran a CLI command).

A process passes its own identity to the processes it starts through the
environment (``child_environment``: ``III_REQUESTER_KIND``,
``III_REQUESTER_TOOL``, ``III_REQUESTER_CALL``, ``III_REQUESTER_ORIGIN``), and
to the Runtime API in the ``X-III-Requester`` header (JSON).

Secrets stay out: a command line's value after an option naming a secret
(``--token``, ``--password``, ...) and ``NAME=value`` pairs whose name names
one are masked, and every text is cut to ``MAX_TEXT`` characters. A requester
from a client is ``sanitize``d before it is logged.

Standard library only: the CLI and the daemon client load it by file,
without the Contracts package and pydantic.
"""

from __future__ import annotations

import getpass
import json
import os
import shlex
import socket
from typing import Any, Iterable, Mapping

HEADER = "X-III-Requester"
ENV_KIND = "III_REQUESTER_KIND"
ENV_TOOL = "III_REQUESTER_TOOL"
ENV_CALL = "III_REQUESTER_CALL"
ENV_ORIGIN = "III_REQUESTER_ORIGIN"
# The MCP server marks the CLI commands it runs (agent_tools).
ENV_AGENT_TOOL = "III_AGENT_TOOL"

KINDS = (
    "cli", "gui", "mcp", "runtime_api", "autoboot", "recovery", "deploy", "provision",
    "daemon", "systemd", "script", "unknown",
)
TEXT_FIELDS = ("kind", "user", "host", "command_line", "tool", "call_id", "client", "address", "request_id",
               "via", "parent")
INT_FIELDS = ("pid", "uid")
MAX_TEXT = 300
MAX_HEADER_BYTES = 4096
SECRET_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "PRIVATE_KEY", "API_KEY", "AUTH_KEY",
                  "APIKEY", "BEARER")
MASK = "<masked>"


def _secret(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in SECRET_MARKERS)


def mask_argv(argv: Iterable[str]) -> list[str]:
    """The command line with every secret value masked."""
    masked: list[str] = []
    hide_next = False
    for arg in argv:
        arg = str(arg)
        if hide_next:
            arg, hide_next = MASK, False
        elif "=" in arg and _secret(arg.split("=", 1)[0]):
            arg = arg.split("=", 1)[0] + "=" + MASK
        elif arg.startswith("-") and _secret(arg):
            hide_next = True
        elif arg.lower().startswith("bearer"):
            arg = MASK
        masked.append(arg)
    return masked


def _cut(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def command_line(argv: Iterable[str]) -> str:
    """A shell-quoted, secret-masked, length-limited command line."""
    return _cut(" ".join(shlex.quote(arg) for arg in mask_argv(argv)))


def _mask_text(text: str) -> str:
    """A command line received as text, masked again (a client may not have)."""
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = text.split()
    return command_line(parts)


def process_argv(pid: int) -> list[str] | None:
    """A process's arguments from /proc (None when it is gone or unreadable)."""
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as stream:
            raw = stream.read(16384)
    except (OSError, ValueError):  # silent: the process is gone or not ours
        return None
    parts = [part.decode("utf-8", errors="replace") for part in raw.split(b"\0") if part]
    return parts or None


def parent_pid(pid: int) -> int | None:
    """A process's parent pid from /proc (None when unreadable)."""
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="utf-8", errors="replace") as stream:
            stat = stream.read()
        # pid (comm) state ppid ...: comm may hold spaces and parentheses.
        return int(stat.rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):  # silent: the process is gone or not ours
        return None


def describe_process(pid: int | None) -> str | None:
    """``"<pid> <command line>"`` of a live process, or None (pid 0 or 1, gone)."""
    if not pid or pid <= 1:
        return None
    argv = process_argv(pid)
    return _cut(f"{pid} {command_line(argv)}") if argv else None


def user_name(uid: int | None = None) -> str | None:
    try:
        if uid is None:
            return getpass.getuser()
        import pwd

        return pwd.getpwuid(int(uid)).pw_name
    except (KeyError, OSError, ImportError, ValueError):
        return str(uid) if uid is not None else os.environ.get("USER")


def infer_kind(argv: Iterable[str] | None, environ: Mapping[str, str] | None = None) -> str:
    """The client kind of a process from its command line and environment."""
    environ = os.environ if environ is None else environ
    declared = str(environ.get(ENV_KIND) or "").strip().lower()
    if declared in KINDS:
        return declared
    if environ.get(ENV_AGENT_TOOL):
        return "mcp"
    words = [os.path.basename(str(arg)) for arg in list(argv or [])[:3]]
    text = " ".join(words)
    if "iii-runtime-api" in text or "iii_drone_runtime" in text:
        return "runtime_api"
    if "mcp" in text:
        return "mcp"
    if "iii_drone_supervision" in text or "system_daemon" in text:
        return "daemon"
    if any(word in ("iii", "iii.py") for word in words) or "iii.cli" in text:
        return "cli"
    return "script"


def for_process(kind: str | None = None, *, argv: Iterable[str] | None = None,
                environ: Mapping[str, str] | None = None, **fields: Any) -> dict[str, Any]:
    """This process as a requester; ``fields`` add or override (``tool``, ``client``, ...)."""
    environ = os.environ if environ is None else environ
    if argv is None:
        import sys

        # The kernel's view (interpreter included), else Python's.
        argv = process_argv(os.getpid()) or list(sys.argv)
    argv = list(argv)
    requester: dict[str, Any] = {
        "kind": kind or infer_kind(argv, environ),
        "user": user_name(),
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command_line": command_line(argv),
    }
    parent = describe_process(os.getppid())
    if parent:
        requester["parent"] = parent
    if environ.get(ENV_TOOL):
        requester["tool"] = _cut(str(environ[ENV_TOOL]))
    if environ.get(ENV_CALL):
        requester["call_id"] = _cut(str(environ[ENV_CALL]))
    origin = decode(environ.get(ENV_ORIGIN))
    if origin:
        requester["origin"] = origin
    for key, value in fields.items():
        if value not in (None, ""):
            requester[key] = value
    return sanitize(requester) or requester


def child_environment(requester: Mapping[str, Any], environ: Mapping[str, str] | None = None, *,
                      kind: str | None = None, tool: str | None = None,
                      call_id: str | None = None) -> dict[str, str]:
    """``environ`` (default: this process's) with ``requester`` as the origin of a child process."""
    env = dict(os.environ if environ is None else environ)
    origin = {key: value for key, value in dict(requester).items() if key != "origin"}
    env[ENV_ORIGIN] = encode(origin)
    env[ENV_KIND] = kind or str(requester.get("kind") or "script")
    for name, value in ((ENV_TOOL, tool or requester.get("tool")), (ENV_CALL, call_id or requester.get("call_id"))):
        if value:
            env[name] = str(value)
        else:
            env.pop(name, None)
    return env


def sanitize(value: Any, *, depth: int = 0) -> dict[str, Any] | None:
    """A requester from a client, cut to its known fields, texts masked and limited."""
    if not isinstance(value, Mapping):
        return None
    clean: dict[str, Any] = {}
    for key in TEXT_FIELDS:
        item = value.get(key)
        if item in (None, ""):
            continue
        text = str(item)
        clean[key] = _mask_text(text) if key in ("command_line", "parent") else _cut(text)
    for key in INT_FIELDS:
        item = value.get(key)
        if isinstance(item, bool):
            continue
        try:
            if item is not None:
                clean[key] = int(item)
        except (TypeError, ValueError):  # silent: not a number; left out
            pass
    kind = str(clean.get("kind") or "").lower()
    clean["kind"] = kind if kind in KINDS else "unknown"
    if depth == 0:
        origin = sanitize(value.get("origin"), depth=1)
        if origin:
            clean["origin"] = origin
    return clean


def encode(requester: Mapping[str, Any]) -> str:
    """The header or environment form (compact ASCII JSON)."""
    return json.dumps(dict(requester), separators=(",", ":"), ensure_ascii=True, sort_keys=True)


def decode(text: str | bytes | None) -> dict[str, Any] | None:
    """A requester from the header or environment form (None when absent or invalid)."""
    if not text:
        return None
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    if len(text) > MAX_HEADER_BYTES:
        return None
    try:
        return sanitize(json.loads(text))
    except ValueError:  # silent: not a requester; the caller names the peer instead
        return None


def describe(requester: Mapping[str, Any] | None) -> str:
    """One line: ``cli ffn@int1 pid 4242 "iii system shutdown" (parent 4100 bash run.sh)``."""
    if not requester:
        return "an unknown requester"
    parts = [str(requester.get("kind") or "unknown")]
    if requester.get("tool"):
        parts.append(f"tool {requester['tool']}")
    if requester.get("via"):
        via = f"via {requester['via']}"
        extra = [f"{key} {requester[key]}" for key in ("client", "address", "request_id") if requester.get(key)]
        parts.append(via + (f" ({', '.join(extra)})" if extra else ""))
    else:
        if requester.get("client"):
            parts.append(f"client {requester['client']}")
        if requester.get("address"):
            parts.append(f"from {requester['address']}")
    who = ""
    if requester.get("user") or requester.get("host"):
        who = f"{requester.get('user') or '?'}@{requester.get('host') or '?'}"
    if who:
        parts.append(who)
    if requester.get("pid"):
        parts.append(f"pid {requester['pid']}")
    if requester.get("command_line"):
        parts.append(f"\"{requester['command_line']}\"")
    if requester.get("call_id"):
        parts.append(f"call {requester['call_id']}")
    text = " ".join(parts)
    if requester.get("parent"):
        text += f" (parent {requester['parent']})"
    origin = requester.get("origin")
    if isinstance(origin, Mapping) and origin:
        text += f"; started by {describe(origin)}"
    return text


def merge_peer(requester: Mapping[str, Any] | None, peer: Mapping[str, Any] | None) -> dict[str, Any]:
    """A request's requester with the socket peer the kernel named (``peer``).

    The client's own claim (``requester``) is kept as sent; the peer (pid, uid,
    user, command line, parent of the process on the other end of the socket)
    is authoritative. A request without a requester (an older client, a
    script) gets its kind from the peer's command line.
    """
    clean = sanitize(requester) if requester else None
    peer_clean = sanitize(peer) if peer else None
    if clean is None:
        if peer_clean is None:
            return {"kind": "unknown"}
        clean = dict(peer_clean)
        if clean.get("kind") in (None, "unknown"):
            clean["kind"] = infer_kind(shlex.split(str(clean.get("command_line") or "")) or None, {})
        return clean
    if peer_clean and peer_clean.get("pid") not in (None, clean.get("pid")):
        clean["peer"] = describe_peer(peer_clean)
    return clean


def describe_peer(peer: Mapping[str, Any]) -> str:
    """``"<pid> <command line> (uid <uid>)"`` of a socket peer."""
    text = f"{peer.get('pid')}"
    if peer.get("command_line"):
        text += f" {peer['command_line']}"
    if peer.get("user"):
        text += f" ({peer['user']})"
    return _cut(text)
