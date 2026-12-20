"""Compare the declared launch settings of MCP clients offline."""

import argparse
import json
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, NoReturn

VERSION = "0.1.0"
Config = dict[str, dict[str, object]]


class InvalidInput(Exception):
    """Only static diagnostic text may be passed here."""


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidInput("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_: str) -> NoReturn:
    raise InvalidInput("invalid JSON number")


def string_map(value: object, *, headers: bool = False) -> dict[str, str]:
    if not isinstance(value, dict):
        raise InvalidInput("expected a string map")
    result: dict[str, str] = {}
    for key, item in value.items():
        if not key.strip() or not isinstance(item, str):
            raise InvalidInput("invalid environment or header entry")
        name = key.lower() if headers else key
        if name in result:
            raise InvalidInput("duplicate HTTP header")
        result[name] = item
    return result


def strings(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise InvalidInput("expected a list of strings")
    return value


def normalize(entry: object) -> dict[str, object]:
    if not isinstance(entry, dict):
        raise InvalidInput("expected a server object")
    if ("command" in entry) == ("url" in entry):
        raise InvalidInput("expected exactly one of command or url")
    local = "command" in entry
    transport = entry.get("type", "stdio" if local else "http")
    if transport == "streamable-http":
        transport = "http"
    if transport not in (("stdio",) if local else ("http", "sse")):
        raise InvalidInput("unsupported or conflicting transport")
    if "enabled" in entry and "disabled" in entry:
        raise InvalidInput("conflicting enabled and disabled flags")
    for flag in ("enabled", "disabled"):
        if flag in entry and not isinstance(entry[flag], bool):
            raise InvalidInput("invalid enable flag")
    result: dict[str, object] = {
        "transport": transport,
        "enabled": entry.get("enabled", not entry.get("disabled", False)),
    }
    for key in ("command", "url", "cwd", "envFile", "bearer_token_env_var"):
        if key in entry:
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise InvalidInput("expected a nonempty launch setting")
            result[key] = entry[key]
    if "headers" in entry and "http_headers" in entry:
        raise InvalidInput("ambiguous header maps")
    if "args" in entry:
        result["args"] = strings(entry["args"])
    if "env_vars" in entry:
        result["env_vars"] = sorted(strings(entry["env_vars"]))
    if "env" in entry:
        result["env"] = string_map(entry["env"])
    for key in ("headers", "http_headers", "env_http_headers"):
        if key in entry:
            target = "headers" if key == "http_headers" else key
            result[target] = string_map(entry[key], headers=True)
    return {k: v for k, v in result.items() if v != [] and v != {}}


def load(path: Path) -> Config:
    keys: tuple[str, ...]
    try:
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".toml":
            data = tomllib.loads(text)
            keys = ("mcp_servers",)
        else:
            data = json.loads(
                text, object_pairs_hook=unique_object, parse_constant=reject_constant
            )
            keys = ("mcpServers", "servers")
    except OSError:
        raise InvalidInput("cannot read file") from None
    except (ValueError, RecursionError, OverflowError):
        raise InvalidInput("invalid UTF-8, JSON or TOML") from None
    if not isinstance(data, dict):
        raise InvalidInput("expected a configuration object")
    found = [data[k] for k in keys if k in data]
    if len(found) != 1 or not isinstance(found[0], dict):
        raise InvalidInput("expected one MCP server table")
    if any(not name.strip() for name in found[0]):
        raise InvalidInput("empty server name")
    return {name: normalize(entry) for name, entry in found[0].items()}


@dataclass(frozen=True)
class Difference:
    server: str
    missing: list[int]
    fields: dict[str, list[list[int]]]


def compare(
    configs: Sequence[Config], only: Sequence[str] = (), anonymous: bool = False
) -> list[Difference]:
    names = set(only) if only else {key for config in configs for key in config}
    results: list[Difference] = []
    for number, name in enumerate(sorted(names), 1):
        present = {i: c[name] for i, c in enumerate(configs, 1) if name in c}
        missing = [i for i in range(1, len(configs) + 1) if i not in present]
        changes: dict[str, list[list[int]]] = {}
        for key in sorted({k for server in present.values() for k in server}):
            # Group by equality in memory. No server values enter the report.
            values: list[object] = []
            groups: list[list[int]] = []
            for i, server in present.items():
                value = server.get(key)
                if value not in values:
                    values.append(value)
                    groups.append([])
                groups[values.index(value)].append(i)
            if len(groups) > 1:
                changes[key] = groups
        if changes or missing:
            label = f"server-{number}" if anonymous else name
            results.append(Difference(label, missing, changes))
    return results


def render(changes: list[Difference], count: int, as_json: bool) -> str:
    if as_json:
        return json.dumps(
            {"inputs": count, "differences": [asdict(change) for change in changes]}
        )
    noun = "server" if len(changes) == 1 else "servers"
    lines = [f"{count} files, {len(changes)} {noun} with differences"]
    for change in changes:
        lines.append(json.dumps(change.server))
        if change.missing:
            lines.append(f"  missing in {change.missing}")
        for field, groups in change.fields.items():
            lines.append(f"  {field}: " + " != ".join(map(str, groups)))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "files", type=Path, nargs="+", help="JSON or .toml files, in order"
    )
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--json", action="store_true", help="emit JSON on stdout")
    parser.add_argument("--anonymous", action="store_true", help="hide server names")
    parser.add_argument(
        "--server",
        action="append",
        default=[],
        help="require this server in every file (repeatable)",
    )
    args = parser.parse_args(argv)
    if len(args.files) < 2:
        parser.error("provide at least two files")
    configs: list[Config] = []
    for index, path in enumerate(args.files, 1):
        try:
            configs.append(load(path))
        except InvalidInput as exc:
            print(f"input {index}: {exc}", file=sys.stderr)
            return 2
    changes = compare(configs, args.server, args.anonymous)
    print(render(changes, len(configs), args.json))
    return int(bool(changes))


if __name__ == "__main__":
    sys.exit(main())
