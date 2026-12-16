"""Verifica isolamento dos projetos, cobertura de tokens e durabilidade dos totais."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import metricas


class MetricsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "estado"
        self.db = self.state / "metricas.sqlite3"
        self.original_cache = metricas._cache_path()
        env = patch.dict(os.environ, PENEIRA_HOME=str(self.state), TIKTOKEN_CACHE_DIR="")
        env.start()
        self.addCleanup(env.stop)

    def rows(self, all_projects=False):
        return json.loads(metricas.report(all_projects=all_projects, as_json=True))["projetos"]

    def test_bytes_and_no_fabricated_tokens(self):
        self.assertEqual(self.rows(), [])
        self.assertIn("Sem execuções", metricas.report())
        metricas.record("á😃".encode(), b"x")
        metricas.record(b"\xff", b"")
        (row,) = self.rows()
        self.assertEqual(row["comandos"], 2)
        self.assertEqual(row["bytes_antes"], 7)
        self.assertEqual(row["bytes_depois"], 1)
        self.assertEqual(row["bytes_economizados"], 6)
        self.assertEqual(row["bytes_reducao_pct"], 85.71)
        self.assertIsNone(row["tokens_economizados"])
        self.assertEqual(row["comandos_com_tokens"], 0)
        self.assertIn("sem medição", metricas.report())

    def test_expansion_and_zero_denominator(self):
        metricas.record(b"", b"x")
        (row,) = self.rows()
        self.assertEqual(row["bytes_economizados"], -1)
        self.assertIsNone(row["bytes_reducao_pct"])
        metricas.record(b"x", b"x")
        self.assertEqual(self.rows()[0]["bytes_reducao_pct"], -100)

    def test_partial_coverage(self):
        with patch.object(metricas, "_tokens", side_effect=[(50, 30), None, (0, 0)]):
            for _ in range(3):
                metricas.record(b"a", b"b")
        (row,) = self.rows()
        self.assertEqual(row["comandos_com_tokens"], 2)
        self.assertEqual(row["tokens_antes"], 50)
        self.assertEqual(row["tokens_depois"], 30)
        self.assertEqual(row["tokens_economizados"], 20)
        self.assertEqual(row["tokens_reducao_pct"], 40)
        self.assertIn("(2/3)", metricas.report())

    def test_project_identity_and_privacy(self):
        project = self.root / "pasta-sigilosa" / "app" / ".git"
        other = self.root / "outro" / "app" / ".git"

        def git(path):
            return patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, stdout=os.fsencode(path) + b"\n"),
            )

        with git(project):
            metricas.record(b"PRIVADO-ORIGINAL", b"PRIVADO-RESUMO")
            app = self.rows()[0]
        with git(other):
            metricas.record(b"outro", b"")
            (second,) = self.rows()
        both = self.rows(all_projects=True)
        self.assertEqual(len(both), 2)
        self.assertEqual(app["projeto"], second["projeto"])
        self.assertEqual(app["projeto"], "app")
        self.assertNotEqual(app["id"], second["id"])
        payload = metricas.report(all_projects=True).encode()
        payload += b"".join(path.read_bytes() for path in self.state.iterdir())
        for secret in (b"PRIVADO-", b"pasta-sigilosa", os.fsencode(self.root)):
            self.assertNotIn(secret, payload)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM projetos").fetchone(), (2,))

    def test_git_common_dir_takes_precedence_over_cwd(self):
        result = subprocess.CompletedProcess([], 0, stdout=os.fsencode(self.root / "base/.git\n"))
        with patch.object(subprocess, "run", return_value=result) as git:
            with patch.object(Path, "cwd", return_value=self.root / "checkout01"):
                first = metricas._project()
            with patch.object(Path, "cwd", return_value=self.root / "checkout02"):
                second = metricas._project()
            self.assertEqual(first, second)
            self.assertEqual(first[1], "base")
            self.assertEqual(git.call_args.args[0], ["git", "rev-parse", "--git-common-dir"])

    def test_fallback_uses_current_directory(self):
        with patch.object(subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(metricas._project()[1], Path.cwd().name)

    def test_concurrent_writers(self):
        with patch.object(metricas, "_project", return_value=("id", "mesmo")):
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = [pool.submit(metricas.record, b"abc", b"b") for _ in range(40)]
                for future in futures:
                    future.result()
            (row,) = self.rows()
            self.assertEqual(row["comandos"], 40)
            self.assertEqual(row["bytes_economizados"], 80)

    @unittest.skipUnless(os.name == "posix", "Permissões POSIX")
    def test_private_state_and_database(self):
        metricas.record(b"", b"")
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.db.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "600"):
            metricas.record(b"a", b"b")
        self.state.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "700"):
            metricas.report()

    @unittest.skipUnless(os.name == "posix", "Links POSIX")
    def test_reject_symlink(self):
        self.state.mkdir(mode=0o700)
        other = self.root / "arquivo"
        other.touch(mode=0o600)
        self.db.symlink_to(other)
        with self.assertRaises(ValueError):
            metricas.record(b"a", b"b")
        self.assertEqual(other.read_bytes(), b"")

    def test_no_bpe_for_binary_or_oversized_runs(self):
        examples = [
            (b"binary\x00", b""),
            (b"ok", b"\x00"),
            (b"x" * (8 * 1024 * 1024), b"fim"),
            (b"ok", b"\t" * 16385),
            (b"start " + b"x" * 16385 + b" end", b"end"),
        ]
        with (
            patch.dict(os.environ, TIKTOKEN_CACHE_DIR=str(self.root)),
            patch.object(metricas, "_offline_encoding") as load,
        ):
            with metricas._cache_path().open("wb") as target:
                target.truncate(3613922)
            for before, after in examples:
                metricas.record(before, after)
            load.assert_not_called()
            self.assertIsNotNone(metricas._tokens(b"x" * 16384, b"ok"))
            load.assert_called_once()
        (row,) = self.rows()
        self.assertEqual(row["comandos"], len(examples))
        self.assertEqual(row["bytes_antes"], sum(len(a) for a, _ in examples))
        self.assertIsNone(row["tokens_economizados"])

    def test_bad_cache_is_offline(self):
        with (
            patch.dict(os.environ, TIKTOKEN_CACHE_DIR=str(self.root)),
            patch(
                "socket.socket.connect",
                side_effect=AssertionError("Tentativa de conexão"),
            ),
        ):
            metricas.record(b"sem cache", b"")
            path = metricas._cache_path()
            path.write_bytes(b"invalid" + b"\x00" * (3613922 - 7))
            metricas.record(b"cache corrompido", b"")
            self.assertEqual(self.rows()[0]["comandos_com_tokens"], 0)

    def test_exact_offline_o200k(self):
        if not self.original_cache or not self.original_cache.is_file():
            self.skipTest("Vocabulário o200k_base opcional ausente")
        try:
            import tiktoken  # noqa: F401
        except ImportError:
            self.skipTest("tiktoken opcional ausente")
        with (
            patch.object(metricas, "_cache_path", return_value=self.original_cache),
            patch(
                "socket.socket.connect",
                side_effect=AssertionError("Tentativa de conexão"),
            ),
        ):
            a = "TEST ψ já 1002 bAo 👩🏽‍💻\r\n<|endoftext|>".encode()
            b = "日本語 こんにちは\n".encode()
            metricas.record(a, b)
            metricas.record(b"\xff", b"")
            (row,) = self.rows()
        self.assertEqual(row["comandos_com_tokens"], 1)
        self.assertEqual((row["tokens_antes"], row["tokens_depois"]), (23, 5))


if __name__ == "__main__":
    unittest.main()
