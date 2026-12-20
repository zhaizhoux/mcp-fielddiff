import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp_fielddiff import Difference, InvalidInput, compare, load, normalize

ROOT = Path(__file__).resolve().parents[1]


class CompareTests(unittest.TestCase):
    def test_groups_retain_input_order(self):
        inputs = [{"srv": normalize({"command": v})} for v in ["b", "a", "b", "c"]]
        self.assertEqual(
            compare(inputs), [Difference("srv", [], {"command": [[1, 3], [2], [4]]})]
        )

    def test_missing_files_are_excluded_from_field_groups(self):
        a = {"srv": normalize({"command": "one"})}
        b = {"srv": normalize({"command": "two"})}
        self.assertEqual(
            compare([{}, a, {}, b]),
            [Difference("srv", [1, 3], {"command": [[2], [4]]})],
        )

    def test_require_all_missing(self):
        self.assertEqual(
            compare([{}, {}], ["docs", "docs"]), [Difference("docs", [1, 2], {})]
        )

    def test_anonymous_labels_are_stable_with_sorted_names(self):
        a = {"b": {}, "a": {}}
        self.assertEqual(compare([a, {"a": {}}], anonymous=True)[0].server, "server-2")

    def test_empty_optional_values(self):
        a = normalize({"command": "runner"})
        b = normalize(
            {
                "command": "runner",
                "args": [],
                "env": {},
                "type": "stdio",
                "disabled": False,
            }
        )
        self.assertEqual(a, b)

    def test_header_alias_and_case(self):
        a = normalize(
            {"type": "streamable-http", "url": "x", "headers": {"X-Mode": "one"}}
        )
        b = normalize({"url": "x", "http_headers": {"x-mode": "one"}})
        self.assertEqual(a, b)

    def test_header_value_difference(self):
        self.assertNotEqual(
            normalize({"url": "x", "headers": {"Accept": "one"}}),
            normalize({"url": "x", "headers": {"Accept": "two"}}),
        )

    def test_order_matters_only_for_arguments(self):
        order = ["one", "two"]
        for key in ("args", "env_vars"):
            left = normalize({"command": "run", key: order})
            right = normalize({"command": "run", key: order[::-1]})
            self.assertEqual(left == right, key == "env_vars")

    def test_transport_and_flags(self):
        a = normalize({"url": "x", "enabled": False})
        b = normalize({"url": "x", "type": "sse", "disabled": True})
        self.assertEqual(
            compare([{"x": a}, {"x": b}])[0].fields, {"transport": [[1], [2]]}
        )

    def test_unsupported_fields_are_out_of_scope(self):
        self.assertEqual(
            normalize({"command": "x", "timeout": 30}), normalize({"command": "x"})
        )

    def test_invalid_server_definitions(self):
        for entry in (
            None,
            [],
            {},
            {"command": ""},
            {"url": False},
            {"command": "x", "url": "y"},
            {"command": "x", "args": "wrong"},
            {"command": "x", "args": [1]},
            {"command": "x", "env": {"key": 0}},
            {"url": "x", "type": "stdio"},
            {"url": "x", "enabled": 1},
            {"url": "x", "enabled": True, "disabled": True},
            {"url": "x", "headers": {"H": "a", "h": "b"}},
            {"url": "x", "headers": {}, "http_headers": {}},
            {"command": "x", "env_vars": ["a", None]},
            {"command": "x", "env": []},
        ):
            with self.subTest(entry=entry), self.assertRaises(InvalidInput):
                normalize(entry)


class FileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "input.json"
        self.file.write_text('{"servers":{}}', encoding="utf-8")

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "mcp_fielddiff", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def test_cross_client_parity(self):
        other = self.folder / "input.TOML"
        self.file.write_text(
            '{"mcpServers":{"文档":{"command":"run"}}}', encoding="utf-8-sig"
        )
        other.write_text('[mcp_servers."文档"]\ncommand = "run"', encoding="utf-8")
        result = self.cli("--json", self.file, other)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"inputs": 2, "differences": []})

    def test_examples(self):
        result = self.cli(
            "examples/claude.json", "examples/codex.toml", "examples/vscode.json"
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout,
            '3 files, 2 servers with differences\n"docs"\n  args: [1, 3] != [2]\n'
            '"search"\n  missing in [3]\n  enabled: [1] != [2]\n',
        )

    def test_filter(self):
        result = self.cli(
            "--server", "docs", "examples/vscode.json", "examples/claude.json"
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("0 servers", result.stdout)

    def test_server_required_even_if_absent_everywhere(self):
        result = self.cli("--server", "ghost", self.file, self.file)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing in [1, 2]", result.stdout)

    def test_redacted_output_and_no_side_effects(self):
        other = self.folder / "private-marker.json"
        marker = self.folder / "created"
        data = {
            "servers": {
                "private-name": {
                    "command": sys.executable,
                    "args": ["-c", f"open({str(marker)!r},'w')"],
                    "env": {"private-key": "private-value"},
                },
                "remote": {
                    "url": "https://example.org/private-query",
                    "headers": {"private-header": "private-content"},
                },
            }
        }
        other.write_text(json.dumps(data), encoding="utf-8")
        before = other.read_bytes()
        self.file.write_text(
            '{"servers":{"private-name":{"command":"x"},"remote":{"url":"y"}}}',
            encoding="utf-8",
        )
        for flag in ([], ["--json"]):
            result = self.cli(*flag, "--anonymous", self.file, other)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("private-", result.stdout + result.stderr)
            self.assertNotIn(sys.executable, result.stdout)
            self.assertIn("env", result.stdout)
            self.assertIn("headers", result.stdout)
            self.assertIn("server-1", result.stdout)
        self.assertFalse(marker.exists())
        self.assertEqual(other.read_bytes(), before)

    def test_json_rejects_duplicates_nonfinite_and_wrong_shapes(self):
        for raw in (
            "{}",
            "[]",
            '{"servers":[]}',
            '{"servers":{},"mcpServers":{}}',
            '{"servers":{},"servers":{}}',
            '{"servers":{"":{"command":"x"}}}',
            '{"servers":{},"x":NaN}',
            '{"servers":{"x":{"url":"x","url":"y"}}}',
        ):
            self.file.write_text(raw, encoding="utf-8")
            with self.subTest(raw=raw), self.assertRaises(InvalidInput):
                load(self.file)

    def test_parse_errors_never_echo_inputs_or_paths(self):
        for name, raw in (
            ("private.json", b'{"private":'),
            ("private.toml", b"[private"),
            ("private.txt", b"private\\xff"),
            ("private.json", b"\xff"),
        ):
            bad = self.folder / name
            bad.write_bytes(raw)
            result = self.cli("--json", self.file, bad)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn("input 2", result.stderr)
            self.assertNotIn("private", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_unreadable(self):
        result = self.cli(self.file, self.folder / "absent")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "input 2: cannot read file\n")

    def test_one_file_is_usage_error(self):
        self.assertEqual(self.cli(self.file).returncode, 2)

    def test_terminal_control_characters_are_escaped(self):
        self.file.write_text(
            json.dumps({"servers": {"\x1b[2J": {"command": "x"}}}), encoding="utf-8"
        )
        result = self.cli(self.file, "examples/claude.json")
        self.assertNotIn("\x1b", result.stdout)
        self.assertIn(r"\u001b", result.stdout)
