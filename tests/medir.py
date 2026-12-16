"""Medição opcional. Precisa de tiktoken e pytest. Usa apenas a suíte local."""
import io
from pathlib import Path
import subprocess
import sys

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from peneira import summarize

enc = tiktoken.get_encoding("o200k_base")
suite = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
                       cwd=ROOT, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True).stdout
verbose = subprocess.run(
    [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-vv", "--setup-show",
     "--durations=0", "--color=no", "tests"], cwd=ROOT, check=True,
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
build = [f"[{i}/500] compilando src/modulo-{i}/index.ts em {i % 9 + 1} ms\n"
         for i in range(1, 501)]
build.insert(240, "src/form.ts(81,7): error TS2322: Type 'string' is not assignable to type 'number'.\n")
build.append("Process finished with exit code 1\n")
cases = [
    ("unittest", suite, ["OK", "Ran 16 tests"]),
    ("pytest detalhado", verbose, ["16 passed"]),
    ("Build simulado", "".join(build), ["TS2322", "src/form.ts(81,7)", "exit code 1"]),
    ("Testes simulados", "".join(f"PASS tests/caso-{i}.test.ts\n" for i in range(60))
     + "FAIL tests/queue.test.ts\nExpected 200, received 500\n"
     + "".join(f"PASS tests/outro-{i}.test.ts\n" for i in range(110))
     + "Tests: 1 failed, 170 passed\n", ["FAIL tests/queue", "Expected 200", "1 failed"]),
    ("Falhas distintas", "".join(f"ERROR evento {i} indisponível\n" for i in range(300)),
     ["ERROR evento 0 ", "ERROR evento 299 "]),
]


def count(s):
    return len(enc.encode_ordinary(s))


print("o200k_base | limite padrão de 4000 caracteres")
for label, source, clues in cases:
    result = summarize(io.StringIO(source))
    if any(s not in result for s in clues):
        raise RuntimeError("Indício ausente em " + label)
    a, b = count(source), count(result)
    print(f"{label:20s} {a:6d} → {b:5d}   {100*(1-b/a):5.1f}%")
    if label == "Falhas distintas":
        print("Linhas de erro no resumo:", result.count("ERROR evento"), "de 300")
print("SKILL.md completo:", count((ROOT / "SKILL.md").read_text(encoding="utf-8")), "tokens")
