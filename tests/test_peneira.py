import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from peneira import current_session, read_usage, summarize

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "peneira.py"

FILL = "ok ... tarefa concluída\n" * 1000


def compact(s, limit=1000):
    return summarize(io.StringIO(s), limit)


def record(n, legacy=False, **fields):
    counters = dict(input_tokens=n, output_tokens=10, **fields)
    if legacy:
        event = dict(
            type="event_msg",
            payload=dict(type="token_count", info=dict(total_token_usage=counters)),
        )
    else:
        event = dict(type="token_usage_record", payload=dict(thread_token_usage=counters))
    return json.dumps(event) + "\n"


class FilterTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(compact(""), "")

    def test_small(self):
        self.assertEqual(compact("pronto\n"), "pronto\n")

    def test_colors(self):
        self.assertEqual(compact("\033[31mFAIL\033[0m\n"), "FAIL\n")

    def test_binary(self):
        with self.assertRaises(ValueError):
            compact("teste\0")

    def test_mid_log(self):
        out = compact(FILL + "origem\nTypeError: id ausente\n  at tela.ts:91\n" + FILL)
        for s in ("1001 | origem", "1002 | TypeError", "1003 |   at tela.ts:91", "1 com indício"):
            self.assertIn(s, out)

    def test_long(self):
        out = compact("a " * 4000 + "FATAL: problema no banco " + "x " * 5000, 800)
        self.assertIn("FATAL: problema", out)
        self.assertIn("…", out)
        self.assertLessEqual(len(out), 800)

    def test_distinct(self):
        out = compact("ERROR repetido\n" * 1000 + "falha ao abrir\n" + FILL)
        self.assertIn("falha ao abrir", out)
        self.assertIn("1001 com indício", out)

    def test_note(self):
        out = compact(FILL + "WARN teste desativado\n" + FILL)
        self.assertIn("WARN teste", out)

    def test_zero_and_common_words(self):
        out = compact("execução concluída em 3s, 0 errors, 0 failed\n" * 100)
        self.assertIn("0 com indício", out)

    def test_zero_in_diagnostic(self):
        for message in (
            "ERROR: 0 bytes written",
            "error: 0.0.0.0:1234 already in use",
            "worker-0 ERROR broken",
            "10:00:00.0 ERROR could not load",
        ):
            self.assertIn(message, compact(FILL + message + "\n" + FILL))
        self.assertIn("0 com indício", compact("Errors: 0, Failures: 0\n" * 200))

    def test_budget_and_edges(self):
        original = "".join(f"ERROR linha {n} " + "á" * 200 + "\n" for n in range(1000))
        for n in [800, 1000, 2000, 32000]:
            out = compact(original, n)
            self.assertLessEqual(len(out), n)
            self.assertIn("ERROR linha 0 ", out)
            self.assertIn("ERROR linha 999 ", out)
            self.assertIn("omitidas", out)

    def test_errors_keep_context_amid_repeats(self):
        text = "ERROR: erro1\n" * 300 + "origem\nTypeError: erro2\n  at arquivo.ts:90\n" + FILL
        result = compact(text, 800)
        self.assertEqual(result.count("ERROR: erro1"), 1)
        self.assertIn("301 | origem\n302 | TypeError: erro2\n303 |   at arquivo.ts:90", result)
        self.assertIn("301 com indício de falha (2 exibidas)", result)

    def test_event_noise(self):
        noise = "".join(f"EVENT {i} ENABLED ENVIRONMENT EXECUTED\n" for i in range(200))
        out = compact(noise + "TypeError: reason\n" + noise, 800)
        self.assertIn("201 | TypeError: reason", out)
        self.assertIn("1 com indício", out)
        self.assertIn("ENOENT", compact(noise + "ENOENT\n" + noise))

    def test_no_overlap_and_warnings(self):
        self.assertEqual(compact("a " * 500 + "FATAL: erro1", 800).count("FATAL: erro1"), 1)
        self.assertIn("WARN: disco", compact("a " * 600 + "WARN: disco" + " b" * 600, 800))

    def test_exact_limit(self):
        for data in ("õ" * 800, "a" * 799 + "\n"):
            self.assertEqual(compact(data, 800), data)

    def test_control_sequences(self):
        self.assertEqual(compact("\x1b]8;;https://example.com\x1b\\OK\x1b]8;;\x07\n"), "OK\n")

    def test_input_modes(self):
        raw = b"\xff\ra\r\nb\nc"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "-log com espaco"
            path.write_bytes(raw)
            for args in ([], ["--", str(path)]):
                run = subprocess.run(
                    [sys.executable, "-B", str(SCRIPT), "log", *args],
                    input=raw,
                    capture_output=True,
                    check=True,
                )
                self.assertEqual(run.stdout, "�\na\nb\nc".encode())

    def test_cli_errors(self):
        for args, data in (
            (["--limite", "799"], b""),
            (["--limite", "32001"], b""),
            ([], b"bin\x00data"),
        ):
            run = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), "log", *args], input=data, capture_output=True
            )
            self.assertEqual(run.returncode, 2)
            self.assertFalse(run.stdout)
            self.assertNotIn(b"Traceback", run.stderr)

    @unittest.skipUnless(shutil.which("bash"), "Bash indisponível")
    def test_pipeline(self):
        env = dict(os.environ, PY=sys.executable, SCRIPT=str(SCRIPT))
        result = subprocess.run(
            [
                "bash",
                "-c",
                'set -o pipefail; (echo "falhou" >&2; exit 17) 2>&1 | "$PY" -B "$SCRIPT" log',
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 17)
        self.assertEqual(result.stdout, "falhou\n")


class UsageTests(unittest.TestCase):
    def test_current_and_legacy(self):
        data = read_usage(
            [
                record(100),
                record(200, True),
                record(200, cached_input_tokens=50, reasoning_output_tokens=6),
            ]
        )
        self.assertEqual(data["entrada"], 200)
        self.assertEqual(data["entrada_sem_cache"], 150)
        self.assertEqual(data["saida"], 10)
        self.assertEqual(data["raciocinio_informado"], 6)

    def test_legacy_only(self):
        self.assertIsNone(read_usage([record(9, True)])["cache"])

    def test_broken_record(self):
        data = read_usage(
            [record(100), record(7, cached_input_tokens=8), '{"type":"token_usage_record"']
        )
        self.assertEqual(data["registros_invalidos"], 2)
        self.assertEqual(data["entrada"], 100)

    def test_no_stats(self):
        with self.assertRaises(ValueError):
            read_usage(['{"type":"response_item","payload":{"text":"privado"}}'])

    def test_no_fallback(self):
        with patch.dict(os.environ, CODEX_THREAD_ID=""):
            with self.assertRaises(ValueError):
                current_session()

    def test_invalid_numeric_fields(self):
        items = [
            record(-1),
            record(True),
            record(1.5),
            record(2**63),
            record(10, cached_input_tokens=-1),
            record(10, reasoning_output_tokens="4"),
            record(10, cached_input_tokens=11),
            record(3).replace('"input_tokens": 3', '"input_tokens": 1, "input_tokens": 2'),
        ]
        data = read_usage([record(20), *items])
        self.assertEqual(data["registros_invalidos"], len(items))
        self.assertEqual(data["entrada"], 20)

    def test_jsonl_corruption(self):
        legacy = '{"type":"event_msg","payload":{"type":"token_count","info":%s}}\n'
        events = [
            b"\xff",
            "{}",
            '{"type":"token_u',
            legacy % "{}",
            legacy % "null",
            record(20).replace("token_usage", r"token_\u0075sage"),
        ]
        data = read_usage(events)
        self.assertEqual(data["registros_invalidos"], 4)
        self.assertEqual(data["entrada"], 20)

    def test_decline_does_not_invent_maximum(self):
        data = read_usage([record(100), record(101, True), record(9), record(9)])
        self.assertEqual(data["entrada"], 9)
        self.assertEqual(data["quedas_acumulado"], 1)

    def test_mixed_sessions(self):
        first = json.loads(record(50))
        first["payload"]["thread_id"] = "thread-A"
        second = json.loads(record(40))
        second["payload"]["thread_id"] = "thread-B"
        with self.assertRaisesRegex(ValueError, "incompatíveis"):
            read_usage([json.dumps(first), json.dumps(second)])
        meta = {"type": "session_meta", "payload": {"id": "thread-A", "session_id": "thread-B"}}
        with self.assertRaisesRegex(ValueError, "incompatíveis"):
            read_usage([json.dumps(meta), record(100)])

    def test_cli_private_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "privado.jsonl"

            def run():
                return subprocess.run(
                    [sys.executable, "-I", str(SCRIPT), "uso", "--json", str(path)],
                    capture_output=True,
                    text=True,
                )

            for source in (None, "privado", record(55) + '{"payload":"privado"'):
                if source is not None:
                    path.write_text(source, encoding="utf-8")
                result = run()
                self.assertNotIn("privado", result.stdout + result.stderr)
                self.assertNotIn(directory, result.stdout + result.stderr)
                if source and source.startswith("{"):
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(json.loads(result.stdout)["entrada"], 55)
                else:
                    self.assertEqual(result.returncode, 2)
                    self.assertFalse(result.stdout)

    def test_current_session_cli(self):
        with tempfile.TemporaryDirectory() as d:
            thread = "01234567-1234-5678-9012-3456789abcde"
            root = Path(d) / "sessions/2026/01/02"
            root.mkdir(parents=True)
            path = root / f"rollout-2026-01-02-{thread}.jsonl"
            env = dict(os.environ, CODEX_HOME=d, CODEX_THREAD_ID=thread)

            def run():
                return subprocess.run(
                    [sys.executable, "-I", str(SCRIPT), "uso", "--json"],
                    capture_output=True,
                    env=env,
                    text=True,
                )

            meta = {"type": "session_meta", "payload": {"id": "outra-sessao"}}
            path.write_text(json.dumps(meta) + "\n" + record(13), encoding="utf-8")
            result = run()
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("outra-sessao", result.stderr)
            self.assertNotIn(thread, result.stderr)
            meta["payload"]["id"] = thread
            path.write_text(json.dumps(meta) + "\n" + record(15), encoding="utf-8")
            self.assertEqual(json.loads(run().stdout)["entrada"], 15)
            (root / f"rollout-copia-{thread}.jsonl").touch()
            self.assertEqual(run().returncode, 2)

    def test_current_session_invalid_id(self):
        with patch.dict(os.environ, CODEX_THREAD_ID="-" * 32):
            with self.assertRaisesRegex(ValueError, "ID válido"):
                current_session()


if __name__ == "__main__":
    unittest.main()
