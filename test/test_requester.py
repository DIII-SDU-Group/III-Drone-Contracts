"""The requester of a state-changing request (docs/flight-data.md "Requests")."""

import ast
import os
from pathlib import Path

from iii_drone_contracts import requester


def test_module_is_standard_library_only():
    # The CLI and the daemon client load it by file, without pydantic.
    tree = ast.parse(Path(requester.__file__).read_text(encoding="utf-8"))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    assert modules <= {"__future__", "getpass", "json", "os", "shlex", "socket", "typing", "sys", "pwd"}


def test_command_line_masks_secrets_and_is_cut():
    text = requester.command_line(["iii", "login", "--token", "abc123", "API_KEY=xyz", "--password=pw", "ok"])
    assert "abc123" not in text and "xyz" not in text and "pw" not in text.split("--password=")[1]
    assert "<masked>" in text and text.endswith("ok")
    assert len(requester.command_line(["x" * 1000])) == requester.MAX_TEXT


def test_for_process_names_this_process():
    found = requester.for_process("cli", argv=["/home/iii/.local/bin/iii", "system", "shutdown"], environ={})
    assert found["kind"] == "cli"
    assert found["pid"] == os.getpid()
    assert found["command_line"] == "/home/iii/.local/bin/iii system shutdown"
    assert found["host"] and found["user"]


def test_kind_inferred_from_environment_and_command_line():
    assert requester.infer_kind(["/home/iii/.local/bin/iii", "system", "boot"], {}) == "cli"
    assert requester.infer_kind(["/usr/bin/python3", "/x/bin/iii-runtime-api"], {}) == "runtime_api"
    assert requester.infer_kind(["/home/iii/.local/bin/iii", "system", "boot"], {"III_AGENT_TOOL": "iii-drone-mcp"}) == "mcp"
    assert requester.infer_kind(["bash", "run.sh"], {"III_REQUESTER_KIND": "deploy"}) == "deploy"
    assert requester.infer_kind(["bash", "run.sh"], {}) == "script"


def test_child_environment_carries_the_origin():
    mcp = requester.for_process("mcp", argv=["python3", "-m", "iii_drone_mcp.mcp_server"], environ={})
    env = requester.child_environment(mcp, {}, tool="system shutdown", call_id="mcp-7")
    child = requester.for_process(argv=["/home/iii/.local/bin/iii", "system", "shutdown"], environ=env)
    assert child["kind"] == "mcp"
    assert child["tool"] == "system shutdown" and child["call_id"] == "mcp-7"
    assert child["origin"]["pid"] == mcp["pid"]
    assert "origin" not in child["origin"]
    text = requester.describe(child)
    assert text.startswith("mcp tool system shutdown ") and "started by mcp" in text


def test_sanitize_keeps_known_fields_and_masks_again():
    clean = requester.sanitize({
        "kind": "Hacker", "pid": "12", "user": "u" * 999, "command_line": "iii x --token secret",
        "evil": "x", "origin": {"kind": "gui", "origin": {"kind": "cli"}},
    })
    assert clean["kind"] == "unknown" and clean["pid"] == 12
    assert len(clean["user"]) == requester.MAX_TEXT
    assert "secret" not in clean["command_line"]
    assert "evil" not in clean
    assert clean["origin"] == {"kind": "gui"}


def test_header_round_trip_and_limits():
    value = {"kind": "cli", "pid": 3, "host": "laptop"}
    assert requester.decode(requester.encode(value)) == value
    assert requester.decode("not json") is None
    assert requester.decode("x" * (requester.MAX_HEADER_BYTES + 1)) is None


def test_describe_relay_and_peer():
    relayed = {"kind": "gui", "via": "runtime_api", "client": "iii-gc-v2-browser", "address": "10.0.0.5",
               "request_id": "r-1"}
    assert requester.describe(relayed) == "gui via runtime_api (client iii-gc-v2-browser, address 10.0.0.5, request_id r-1)"
    merged = requester.merge_peer(None, {"pid": 9, "command_line": "/home/iii/.local/bin/iii system stop", "user": "iii"})
    assert merged["kind"] == "cli" and merged["pid"] == 9
    merged = requester.merge_peer({"kind": "cli", "pid": 5}, {"pid": 9, "command_line": "python3 x", "user": "iii"})
    assert merged["peer"] == "9 python3 x (iii)"
    assert requester.describe(None) == "an unknown requester"
