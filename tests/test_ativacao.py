"""Exercita a ativação no Bash e no Zsh com um pseudoterminal real."""

import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class ActivationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "instalação com espaços"
        self.folder.mkdir()
        for filename in ("ativar.sh", "peneira.py", "terminal.py", "metricas.py"):
            shutil.copy(SCRIPTS / filename, self.folder)
        self.env = dict(
            os.environ,
            PATH=str(self.root) + os.pathsep + os.environ["PATH"],
            PENEIRA_PYTHON=sys.executable,
            PENEIRA_LIMITE="800",
            TIKTOKEN_CACHE_DIR="",
            PENEIRA_HOME=str(self.root / "estado"),
            PLUGIN=str(self.folder / "ativar.sh"),
            PENEIRA_ATIVA="1",
        )
        self.env.pop("BASH_ENV", None)
        self.env.pop("GIT_DIR", None)
        self.env.pop("GIT_WORK_TREE", None)
        npm = self.root / "npm"
        npm.write_text(
            "#!/bin/sh\n"
            "echo x >> contagem\n"
            "printf '%s\\n' \"$@\"\n"
            "i=0; while [ \"$i\" -lt 200 ]; do echo 'teste ok'; i=$((i+1)); done\n"
            "echo 'ERROR: erro de teste' >&2\nexit 23\n",
            encoding="utf-8",
        )
        npm.chmod(0o700)

    def report(self):
        result = subprocess.check_output(
            [
                sys.executable,
                "-I",
                str(self.folder / "peneira.py"),
                "metricas",
                "--todos",
                "--json",
            ],
            cwd=self.root,
            env=self.env,
        )
        return json.loads(result)["projetos"]

    def shell(self, shell, source):
        import pty

        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        args = ["bash", "--norc", "--noprofile"] if shell == "bash" else ["zsh", "-f"]
        output = bytearray()

        def collect():
            try:
                while True:
                    block = os.read(master, 4096)
                    if not block:
                        break
                    output.extend(block)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise

        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        try:
            result = subprocess.run(
                [*args, "-c", source],
                cwd=self.root,
                env=self.env,
                stdin=subprocess.DEVNULL,
                stdout=slave,
                stderr=slave,
                timeout=10,
            )
        finally:
            os.close(slave)
            reader.join(timeout=3)
        self.assertFalse(reader.is_alive())
        return result.returncode, output.decode().replace("\r\n", "\n")

    def exercise(self, shell):
        prefix = 'source "$PLUGIN" || exit 9; '
        if shell == "zsh":
            # Temas de terminal podem escrever o título da janela a cada mudança de pasta.
            prefix = "function chpwd { echo titulo; }; " + prefix
        code, text = self.shell(shell, prefix * 2 + "npm run build")
        self.assertEqual(code, 23, text)
        self.assertIn("Resumo parcial", text)
        self.assertIn("ERROR: erro de teste", text)
        self.assertEqual((self.root / "contagem").read_text(), "x\n")
        (row,) = self.report()
        self.assertEqual(row["bytes_depois"], len(text.encode()))
        self.assertGreater(row["bytes_economizados"], 0)
        self.assertIsNone(row["tokens_economizados"])

        for command in (
            "PENEIRA_LIMITE=abc npm run build",
            "PENEIRA_LIMITE=10 npm run build",
            "npm run build --json",
            "npm run build --watch",
            "npm run dev",
            "PENEIRA_ATIVA=0 npm run build",
            "peneira_desativar; npm run build",
            "npm run build >saida; rc=$?; cat saida; exit $rc",
            "npm run build 2>erro; rc=$?; cat erro; exit $rc",
            "set -o pipefail; npm run build | cat",
        ):
            code, text = self.shell(shell, prefix + command)
            self.assertEqual(code, 23, command)
            self.assertEqual(text.count("teste ok"), 200, command)
            self.assertNotIn("Resumo parcial", text)
        self.assertEqual(self.report(), [row])
        code, text = self.shell(
            shell,
            "function npm { echo original; }; "
            + prefix
            + "npm run build; peneira_desativar; npm run build",
        )
        self.assertEqual((code, text), (0, "original\noriginal\n"))

        code, text = self.shell(
            shell, prefix + "function npm { echo substituta; }; peneira_desativar; npm"
        )
        self.assertEqual((code, text), (0, "substituta\n"))

    @unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "Bash indisponível")
    def test_bash(self):
        self.exercise("bash")

    @unittest.skipUnless(os.name == "posix" and shutil.which("zsh"), "Zsh indisponível")
    def test_zsh(self):
        self.exercise("zsh")

    def test_explicit_command_and_two_projects(self):
        for label in ("api", "web"):
            project = self.root / label
            project.mkdir()
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(self.folder / "peneira.py"),
                    "executar",
                    "--limite",
                    "800",
                    "--",
                    "npm",
                    "run",
                    "build",
                ],
                cwd=project,
                env=self.env,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 23)
            self.assertIn(b"Resumo parcial", result.stdout)
        self.assertEqual([row["projeto"] for row in self.report()], ["api", "web"])
