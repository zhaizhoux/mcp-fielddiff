# mcp-fielddiff

Compare the MCP servers declared in two or more JSON and TOML files, and see which clients disagree without printing launch settings.

## Try it

Python 3.11+ is the only runtime requirement. Install the tagged version with pip.

```sh
python -m pip install https://github.com/zhaizhoux/mcp-fielddiff/archive/refs/tags/v0.1.0.zip
```

From a checkout, run the included three-client example directly.

```sh
python -m mcp_fielddiff examples/claude.json examples/codex.toml examples/vscode.json
```

```text
3 files, 2 servers with differences
"docs"
  args: [1, 3] != [2]
"search"
  missing in [3]
  enabled: [1] != [2]
```

File numbers follow command-line order. Claude and VS Code use the same arguments for `docs`. Codex differs. Only the first two files define `search`, and they disagree on whether it is enabled. The example exits with **1** because these differences are intentional.

## Use it in a project

- Compare Claude-style `mcpServers`, VS Code `servers` and Codex `[mcp_servers]` in a single run.
- Group every matching set of files for each field, without designating a source of truth.
- Require a shared subset with repeatable `--server` flags. A required server missing everywhere also fails the check.
- Use `--anonymous` to replace server names with sorted, numbered labels and `--json` for machine-readable output.
- Read only the files you specify. No server startup, shell expansion, environment lookup or configuration writes.

```sh
mcp-fielddiff --server docs --server search .mcp.json .codex/config.toml .vscode/mcp.json
```

Compare only the shared server in the two matching example files.

```sh
mcp-fielddiff --server docs examples/claude.json examples/vscode.json
```

```text
2 files, 0 servers with differences
```

| Exit | Meaning |
| --- | --- |
| 0 | All selected declarations agree |
| 1 | A server is missing or at least one compared field differs |
| 2 | Usage error, unreadable input or unsupported configuration shape |

JSON reports contain `inputs` and `differences`. Each difference has a server label, a list of missing file numbers and a map of field names to groups of matching file numbers. Errors go to stderr. Use `--anonymous --json` in shared logs. Server names appear by default. Anonymous reports still reveal which fields differ and how many files agree.

## What counts as a difference?

The reader accepts strict UTF-8 JSON or TOML (identified by a `.toml` suffix). Provide exactly one supported server table per file. An explicit empty table is valid. JSON comments, trailing commas and duplicate keys are rejected.

| Settings | Comparison |
| --- | --- |
| `command`, `url`, `cwd`, `envFile` | Literal strings. Each server needs one command or URL |
| `type` | A command implies `stdio`, a URL implies `http`. `streamable-http` maps to `http`, `sse` stays distinct |
| `enabled`, `disabled` | Normalized to one boolean, enabled by default |
| `args`, `env_vars` | Argument order matters. Environment variable lists are sorted |
| `env`, `headers`, `http_headers` | Compare names and values in memory. Header names ignore case and both header spellings share a field |
| `env_http_headers`, `bearer_token_env_var` | Compare references literally, without reading variables |

Empty maps and lists match omitted ones. Other options, including tool permissions and timeouts, are outside the comparison. Placeholders are literal. The tool cannot tell which files a client actually loaded or whether a server is reachable.

## Development

```sh
python -m pip install ruff==0.17.8 mypy build
python -m unittest discover -s tests -v
ruff check .
ruff format --check .
python -m mypy mcp_fielddiff.py
python -m build
```

[MIT license](LICENSE)
