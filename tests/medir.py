"""Medição opcional com tiktoken e pytest. Usa a suíte local e exemplos sintéticos."""

import io
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_suite(*args):
    env = os.environ.copy()
    for key in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH"):
        env.pop(key, None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(
        [sys.executable, "-B", "-m", *args],
        cwd=ROOT,
        check=False,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    if completed.returncode:
        raise RuntimeError(
            f"{args[0]} retornou {completed.returncode}. Verifique a suíte antes de medir."
        )
    return completed.stdout


def real_cases():
    suite = run_suite("unittest", "discover", "-s", "tests", "-v")
    verbose = run_suite(
        "pytest",
        "-p",
        "no:cacheprovider",
        "-vv",
        "--setup-show",
        "--durations=0",
        "--color=no",
        "tests",
    )
    normal = re.search(r"^Ran ([1-9]\d*) tests? in .+$", suite, re.M)
    status = re.search(r"^OK(?: \(skipped=(\d+)\))?$", suite, re.M)
    pytest = re.search(
        r"^=+ ([1-9]\d*) passed(?:, (\d+) skipped)?(?:, \d+ subtests? passed)? in .+ =+$",
        verbose,
        re.M,
    )
    if not (normal and status and pytest):
        raise RuntimeError("Não foi possível confirmar os resultados das duas suítes.")
    skipped = int(status[1] or 0)
    if skipped != int(pytest[2] or 0) or int(normal[1]) != int(pytest[1]) + skipped:
        raise RuntimeError("Os dois executores coletaram números diferentes de testes.")
    yield "unittest", suite, [normal[0], status[0]]
    yield "pytest detalhado", verbose, [pytest[0]]


def simulated_cases():
    build = [
        f"[{i}/500] compilando src/modulo-{i}/index.ts em {i % 9 + 1} ms\n" for i in range(1, 501)
    ]
    build.insert(
        240, "src/form.ts(81,7): error TS2322: Type 'string' is not assignable to type 'number'.\n"
    )
    build.append("Process finished with exit code 1\n")
    yield "Build simulado", "".join(build), ["TS2322", "src/form.ts(81,7)", "exit code 1"]
    tests = (
        "".join(f"PASS tests/caso-{i}.test.ts\n" for i in range(60))
        + "FAIL tests/queue.test.ts\nExpected 200, received 500\n"
        + "".join(f"PASS tests/outro-{i}.test.ts\n" for i in range(110))
        + "Tests: 1 failed, 170 passed\n"
    )
    yield "Testes simulados", tests, ["FAIL tests/queue", "Expected 200", "1 failed"]
    flood = "".join(f"ERROR evento {i} indisponível\n" for i in range(300))
    yield "Falhas distintas", flood, ["ERROR evento 0 ", "ERROR evento 299 "]
    yield "Log curto", "Build concluído\n", ["Build concluído"]


def main():
    import tiktoken

    sys.path.insert(0, str(ROOT / "scripts"))
    from peneira import summarize

    cases = [*real_cases(), *simulated_cases()]
    enc = tiktoken.get_encoding("o200k_base")

    def count(text):
        return len(enc.encode_ordinary(text))

    print("o200k_base | limite padrão de 4000 caracteres")
    for label, source, clues in cases:
        result = summarize(io.StringIO(source))
        if any(clue not in result for clue in clues):
            raise RuntimeError("Indício ausente em " + label)
        before, after = count(source), count(result)
        print(f"{label:20s} {before:6d} → {after:5d}   {100 * (1 - after / before):5.1f}%")
        if label == "Falhas distintas":
            print("Linhas de erro no resumo:", result.count("ERROR evento"), "de 300")
    print("SKILL.md completo:", count((ROOT / "SKILL.md").read_text(encoding="utf-8")), "tokens")


if __name__ == "__main__":
    main()
