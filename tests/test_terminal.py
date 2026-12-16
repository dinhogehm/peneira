"""Testa em processos separados o mesmo fluxo de bytes entregue pelo terminal."""

import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

# O observador escreve somente os hashes dos dois argumentos em stderr.
DRIVER = """
import hashlib, os, sys
from terminal import run
from peneira import summarize

def observe(before, after):
    assert isinstance(before, bytes) and isinstance(after, bytes)
    print("observado", hashlib.sha256(before).hexdigest(),
          hashlib.sha256(after).hexdigest(), file=sys.stderr)
    if mode == "record_error":
        raise OSError("texto privado do contador")

def fail_filter(*args):
    raise RuntimeError("texto privado do filtro")

mode = sys.argv[1]
code = run(sys.argv[2:], 800, fail_filter if mode == "filter_error" else summarize, observe)
sys.exit(code)
"""


def execute(*argv, mode="normal", data=b""):
    return subprocess.run(
        [sys.executable, "-B", "-c", DRIVER, mode, *argv],
        cwd=SCRIPTS,
        input=data,
        capture_output=True,
        timeout=15,
    )


def python(source, *args, **kwargs):
    return execute(sys.executable, "-B", "-c", source, *args, **kwargs)


class TerminalTests(unittest.TestCase):
    def check_measurement(self, run, before):
        digest = hashlib.sha256
        expected = f"observado {digest(before).hexdigest()} {digest(run.stdout).hexdigest()}"
        observed = [
            line for line in run.stderr.decode().splitlines() if line.startswith("observado")
        ]
        self.assertEqual(observed, [expected])
        self.assertNotIn(b"Traceback", run.stderr)

    def test_raw_short_stdin_argv_stderr_exit(self):
        literal = "a b; $(echo teste) '*$HOME' | >"
        data = b"\x1b[31mfalha\x1b[0m\r\n"
        run = python(
            "import os,sys; os.write(1,sys.stdin.buffer.read()); "
            "os.write(2,sys.argv[1].encode()); sys.exit(23)",
            literal,
            data=data,
        )
        self.assertEqual(run.returncode, 23)
        self.assertEqual(run.stdout, data + literal.encode())
        self.check_measurement(run, run.stdout)

    def test_empty(self):
        run = python("pass")
        self.assertEqual((run.stdout, run.returncode), (b"", 0))
        self.check_measurement(run, b"")

    def test_multibyte_budget(self):
        data = ("ç" * 798 + "\r\n").encode()
        run = python("import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())", data=data)
        self.assertEqual(run.stdout, data)
        self.check_measurement(run, data)

    def test_large_log_includes_stderr_and_status(self):
        original = b"ok\n" * 1000 + b"ERROR: falhou\n" + b"ok\n" * 1000
        run = python(
            r'import os,sys; os.write(1,b"ok\n"*1000); os.write(2,b"ERROR: falhou\n"); '
            r'os.write(1,b"ok\n"*1000); sys.exit(2)'
        )
        self.assertEqual(run.returncode, 2)
        self.assertLessEqual(len(run.stdout.decode()), 800)
        self.assertIn(b"1001 | ERROR: falhou", run.stdout)
        self.check_measurement(run, original)

    def test_raw_fallback(self):
        for sample, warning in ((b"\x00", "binária"), (b"\xff", "UTF-8")):
            with self.subTest(sample=sample):
                raw = b"ok\n" * 1000 + sample
                run = python(
                    "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())", data=raw
                )
                self.assertEqual(run.stdout, raw)
                self.assertEqual(run.returncode, 0)
                self.assertIn(warning, run.stderr.decode())
                self.check_measurement(run, raw)

    def test_overflow_complete_no_partial_observation(self):
        count = 8 * 1024 * 1024
        run = python(f"import sys; sys.stdout.buffer.write(b'x'*{count} + b'fim'); sys.exit(11)")
        self.assertEqual(run.returncode, 11)
        self.assertEqual(run.stdout, b"x" * count + b"fim")
        self.assertIn(b"8 MiB", run.stderr)
        self.assertNotIn(b"observado", run.stderr)

    def test_callback_failure_does_not_lose_output_or_rerun(self):
        run = python("print('uma vez'); raise SystemExit(29)", mode="record_error")
        self.assertEqual((run.stdout, run.returncode), (b"uma vez\n", 29))
        self.assertNotIn(b"privado", run.stderr)
        self.check_measurement(run, b"uma vez\n")

    def test_filter_failure_does_not_lose_output(self):
        run = python("print('x'*900); raise SystemExit(33)", mode="filter_error")
        self.assertEqual((run.stdout, run.returncode), (b"x" * 900 + b"\n", 33))
        self.assertNotIn(b"privado", run.stderr)
        self.check_measurement(run, run.stdout)

    def test_spawn_failure(self):
        for name, status in ((str(SCRIPTS / "missing-command"), 127), (str(SCRIPTS), 126)):
            with self.subTest(name=name):
                run = execute(name)
                self.assertEqual(run.returncode, status)
                self.assertNotIn(b"observado", run.stderr)
                self.assertNotIn(b"Traceback", run.stderr)

    @unittest.skipUnless(os.name == "posix", "Sem sinais POSIX")
    def test_child_terminated_by_signal(self):
        run = python("import os,signal; os.write(1,b'antes'); os.kill(os.getpid(),signal.SIGTERM)")
        self.assertEqual((run.stdout, run.returncode), (b"antes", 143))
        self.check_measurement(run, b"antes")

    @unittest.skipUnless(os.name == "posix", "Sem sinais POSIX")
    def test_cancel_wrapper_forwards_to_child(self):
        run = python(
            "import os,signal,sys,time; "
            "signal.signal(signal.SIGTERM, lambda *_: sys.exit(42)); "
            "os.kill(os.getppid(),signal.SIGTERM); time.sleep(3); sys.exit(10)"
        )
        self.assertEqual(run.returncode, 42)
        self.check_measurement(run, b"")


if __name__ == "__main__":
    unittest.main()
