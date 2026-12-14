"""The ground computer's stored runtime host (``iii host set``): one shared reader.

The III CLI writes ``$XDG_CONFIG_HOME/iii/host.json`` (by default
``~/.config/iii/host.json``) with ``iii host set``, ``iii host clear`` and
``iii host provision``. Every ground-computer component that acts on the Pi
(the CLI, the ground-control GUI launcher, proxy and companion, the HIL
workstation tools) takes the Pi's host from there, never from a built-in
name. With no stored host there is no Pi: the local runtime (the SIM
devcontainer) is the target, or the component says that no host is set.

This module uses the standard library only, so a shell can run it as a script
without importing the package (which needs pydantic)::

    python3 .../iii_drone_contracts/stored_host.py          # the host, or nothing
    python3 .../iii_drone_contracts/stored_host.py --json   # host, source, file, error
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any, Mapping

SCHEMA = "iii.stored-host/v1"
FILE_NAME = "host.json"
SOURCE_STORED = "stored"
SOURCE_NONE = "none"
SOURCE_INVALID = "invalid"


class StoredHostError(ValueError):
    """A host that cannot be stored, or a stored host file that cannot be used."""


def path(environment: Mapping[str, str] | None = None, *, default_config_home: Path | None = None) -> Path:
    """Where the ground computer stores its runtime host."""

    env = os.environ if environment is None else environment
    explicit = env.get("III_STORED_HOST_FILE")
    if explicit:
        return Path(explicit).expanduser()
    xdg = env.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg).expanduser() / "iii" / FILE_NAME
    home = env.get("HOME")
    if home:
        base = Path(home).expanduser() / ".config"
    else:
        base = default_config_home if default_config_home is not None else Path.home() / ".config"
    return base / "iii" / FILE_NAME


def validate(host: str) -> str:
    """A hostname or IPv4 address: letters, digits, '.' and '-' only."""

    value = (host or "").strip()
    if not value or not value[0].isalnum() or not all(
        character.isascii() and (character.isalnum() or character in ".-")
        for character in value
    ):
        raise StoredHostError(
            f"{host!r} is not a hostname or IPv4 address (letters, digits, '.' and '-' only)."
        )
    return value


def read_record(file: Path) -> dict[str, Any] | None:
    """The stored record (host, set_by, set_at), or None when none is stored.

    A file that exists but cannot be used is an error, never silently "no host".
    """

    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StoredHostError(f"the stored host file {file} cannot be read: {exc}") from exc
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise StoredHostError(
            f"the stored host file {file} is not valid JSON ({exc}); run 'iii host set <host>' "
            "or 'iii host clear'."
        ) from exc
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise StoredHostError(
            f"the stored host file {file} has an unknown format; run 'iii host set <host>' "
            "or 'iii host clear'."
        )
    try:
        host = validate(str(value.get("host") or ""))
    except StoredHostError as exc:
        raise StoredHostError(f"the stored host file {file} holds an invalid host: {exc}") from exc
    return {
        "host": host,
        "set_by": str(value.get("set_by") or "unknown"),
        "set_at": str(value.get("set_at") or ""),
    }


def resolve(environment: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The stored host as ``{host, source, file, error}``; never raises.

    ``source`` is ``stored`` (``host`` set), ``none`` (no file) or ``invalid``
    (the file exists but cannot be used; ``error`` says why).
    """

    file = path(environment)
    try:
        record = read_record(file)
    except StoredHostError as exc:
        return {"host": None, "source": SOURCE_INVALID, "file": str(file), "error": str(exc)}
    if record is None:
        return {"host": None, "source": SOURCE_NONE, "file": str(file), "error": None}
    return {**record, "source": SOURCE_STORED, "file": str(file), "error": None}


def describe(resolution: Mapping[str, Any]) -> str:
    """The host and where it came from, or why there is none, for messages."""

    file = resolution.get("file") or "~/.config/iii/host.json"
    if resolution.get("source") == SOURCE_STORED and resolution.get("host"):
        return f"{resolution['host']} (stored host, {file})"
    if resolution.get("source") == SOURCE_INVALID:
        return f"no usable host: {resolution.get('error')}"
    return f"no host is set (nothing stored in {file}; 'iii host set <host>' stores one)"


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    resolution = resolve()
    if "--json" in arguments:
        print(json.dumps(resolution, sort_keys=True))
    elif resolution["host"]:
        print(resolution["host"])
    elif resolution["source"] == SOURCE_INVALID:
        print(resolution["error"], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
