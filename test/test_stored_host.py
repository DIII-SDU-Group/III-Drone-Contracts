"""The shared reader of the ground computer's stored runtime host."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from iii_drone_contracts import stored_host

MODULE = Path(stored_host.__file__)


def _write(file: Path, value) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")


def test_the_file_follows_the_cli_conventions(tmp_path):
    assert stored_host.path({"III_STORED_HOST_FILE": str(tmp_path / "x.json")}) == tmp_path / "x.json"
    assert stored_host.path({"XDG_CONFIG_HOME": str(tmp_path)}) == tmp_path / "iii/host.json"
    assert stored_host.path({"HOME": str(tmp_path)}) == tmp_path / ".config/iii/host.json"


def test_resolve_reports_a_stored_host_none_and_an_unusable_file(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    file = tmp_path / "iii/host.json"
    none = stored_host.resolve(env)
    assert none == {"host": None, "source": "none", "file": str(file), "error": None}
    assert stored_host.describe(none).startswith("no host is set")

    _write(file, {"schema": stored_host.SCHEMA, "host": "10.42.0.15", "set_by": "iii host set"})
    stored = stored_host.resolve(env)
    assert (stored["host"], stored["source"], stored["set_by"]) == ("10.42.0.15", "stored", "iii host set")
    assert stored_host.describe(stored) == f"10.42.0.15 (stored host, {file})"

    for bad in ("not json", {"schema": "other", "host": "x"}, {"schema": stored_host.SCHEMA, "host": "bad host"}):
        _write(file, bad)
        invalid = stored_host.resolve(env)
        assert invalid["host"] is None and invalid["source"] == "invalid" and invalid["error"]
        with pytest.raises(stored_host.StoredHostError):
            stored_host.read_record(file)


def test_a_shell_runs_it_as_a_script_without_the_package(tmp_path):
    # The package needs pydantic; the module itself only the standard library.
    file = tmp_path / "host.json"
    env = {"III_STORED_HOST_FILE": str(file), "PATH": "/usr/bin:/bin"}
    run = lambda *args: subprocess.run(  # noqa: E731
        [sys.executable, "-S", str(MODULE), *args], env=env, capture_output=True, text=True, check=False
    )
    assert run().stdout == "" and run().returncode == 0
    _write(file, {"schema": stored_host.SCHEMA, "host": "iii.local"})
    assert run().stdout == "iii.local\n"
    assert json.loads(run("--json").stdout)["source"] == "stored"
    _write(file, "not json")
    assert run().returncode == 2 and "not valid JSON" in run().stderr
