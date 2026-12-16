import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "peneira.py"
sys.path.insert(0, str(SCRIPT.parent))
from peneira import current_session, read_usage, summarize

FILL = "ok ... tarefa concluída\n" * 1000


def compact(s, limit=1000):
    return summarize(io.StringIO(s), limit)


def record(n, legacy=False, **fields):
    counters = dict(input_tokens=n, output_tokens=10, **fields)
    if legacy:
        event = dict(type="event_msg", payload=dict(type="token_count",
                     info=dict(total_token_usage=counters)))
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
        out = compact(("execução concluída em 3s, 0 errors, 0 failed\n" * 100))
        self.assertIn("0 com indício", out)

    def test_budget_and_edges(self):
        original = "".join(f"ERROR linha {n} " + "á" * 200 + "\n" for n in range(1000))
        for n in [800, 1000, 2000, 32000]:
            out = compact(original, n)
            self.assertLessEqual(len(out), n)
            self.assertIn("ERROR linha 0 ", out)
            self.assertIn("ERROR linha 999 ", out)
            self.assertIn("omitidas", out)

    def test_pipeline(self):
        env = dict(os.environ, PY=sys.executable, SCRIPT=str(SCRIPT))
        result = subprocess.run(["bash", "-c",
            'set -o pipefail; (echo "falhou" >&2; exit 17) 2>&1 | "$PY" -B "$SCRIPT" log'],
            env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 17)
        self.assertEqual(result.stdout, "falhou\n")


class UsageTests(unittest.TestCase):
    def test_current_and_legacy(self):
        data = read_usage([record(100), record(200, True), record(200, cached_input_tokens=50,
                          reasoning_output_tokens=6)])
        self.assertEqual(data["entrada"], 200)
        self.assertEqual(data["entrada_sem_cache"], 150)
        self.assertEqual(data["saida"], 10)
        self.assertEqual(data["raciocinio_informado"], 6)

    def test_legacy_only(self):
        self.assertIsNone(read_usage([record(9, True)])["cache"])

    def test_broken_record(self):
        data = read_usage([record(100), record(7, cached_input_tokens=8), '{"type":"token_usage_record"'])
        self.assertEqual(data["registros_invalidos"], 2)
        self.assertEqual(data["entrada"], 100)

    def test_no_stats(self):
        with self.assertRaises(ValueError):
            read_usage(['{"type":"response_item","payload":{"text":"privado"}}'])

    def test_no_fallback(self):
        with patch.dict(os.environ, CODEX_THREAD_ID=""):
            with self.assertRaises(ValueError):
                current_session()


if __name__ == "__main__":
    unittest.main()
