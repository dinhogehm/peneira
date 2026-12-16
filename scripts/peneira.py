#!/usr/bin/env python3
"""Peneira — filtro local de logs e leitura de contadores do Codex."""
import argparse
from collections import OrderedDict, deque
from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path
import re
import sys
from typing import Optional

# Remove sequências CSI e OSC (inclusive links), preservando o texto visível.
ANSI = re.compile(
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|[\x01-\x08\x0b-\x1f\x7f-\x9f]"
)
CODES = "|".join(sorted(set(errno.errorcode.values()) | {
    "ENOTFOUND", "EAI_AGAIN", "ECONNREFUSED", "ECONNRESET", "ENOENT",
    "EACCES", "ETIMEDOUT", "EADDRINUSE", "EPIPE", "ERR",
}))
ERROR = re.compile(
    r"\b(?:errors?|erros?|fail(?:ed|ures?|s)?|falh(?:ou|as?)|fatal|panic|"
    r"traceback|exception|assertion|denied|timeout|timed out|killed|segfault|"
    r"caused by|not ok|não encontrado|denegado|rejected|blocked|"
    rf"\w+(?:Error|Exception)|(?-i:{CODES})|TS\d{{4,}}|exit (?:code|status) [1-9]\d*)\b|[✗✖❌]",
    re.IGNORECASE,
)
WARN = re.compile(r"\b(?:warn(?:ings?)?|avisos?|deprecated|skipped|flaky)\b|⚠", re.I)
ZERO = re.compile(
    r"\b(?:(?<![.:-])0\s+(?:errors|failed|failures|warnings|erros|falhas)"
    r"|(?:errors?|failed|failures?|warnings?|erros?|falhas?)\s*[:=]\s*0(?=\s*(?:$|[,;|)\]])))\b", re.I
)


def clip(line, limit, focus=None):
    """Recorta intervalos disjuntos. Se houver indício, inclui seu entorno."""
    if len(line) <= limit:
        return line
    available = limit - 6
    edge = available // 5
    middle = available - 2 * edge
    start = min(max((focus or 0) - middle // 3, edge), len(line) - edge - middle)
    end = start + middle
    left = " … " if start > edge else ""
    right = " … " if end < len(line) - edge else ""
    return line[:edge] + left + line[start:end] + right + line[-edge:]


@dataclass
class Row:
    number: int
    text: str
    failure: bool
    before: Optional["Row"] = None
    after: Optional["Row"] = None


class Samples:
    """Reserva espaço para os primeiros e os últimos diagnósticos distintos."""

    def __init__(self, capacity):
        self.first = {}
        self.recent = OrderedDict()
        self.capacity = capacity

    def keep(self, row):
        key = row.text
        if key in self.first:
            return
        if len(self.first) < self.capacity:
            self.first[key] = row
            return
        if key not in self.recent and len(self.recent) >= self.capacity:
            self.recent.popitem(last=False)
        self.recent[key] = row
        self.recent.move_to_end(key)

    def ordered(self):
        if not self.first:
            return
        yield next(iter(self.first.values()))
        yield next(reversed((self.recent or self.first).values()))
        yield from self.first.values()
        yield from reversed(self.recent.values())


def summarize(lines, budget=4000):
    """Limita a saída em caracteres. Não conserva o histórico inteiro do log."""
    if not 800 <= budget <= 32000:
        raise ValueError("Use um limite entre 800 e 32000.")
    head, tail = [], deque(maxlen=6)
    errors, warnings = Samples(budget // 8), Samples(budget // 16)
    original, size, failures, total = [], 0, 0, 0
    previous = None
    for total, raw in enumerate(lines, 1):
        if "\x00" in raw:
            raise ValueError("Entrada binária. Use um log de texto.")
        line = ANSI.sub("", raw.rstrip("\r\n"))
        newline = "\n" if raw.endswith(("\n", "\r")) else ""
        size += len(line) + len(newline)
        if size <= budget:
            original.append(line + newline)
        clean = ZERO.sub(lambda m: " " * len(m[0]), line)
        error = ERROR.search(clean)
        warning = None if error else WARN.search(clean)
        signal = error or warning
        short = clip(line, min(500, budget // 5), signal.start() if signal else None)
        row = Row(total, short, bool(error))
        if previous and previous.failure and not error:
            previous.after = row
        if error:
            failures += 1
            if previous and not previous.failure:
                row.before = previous
            errors.keep(row)
        elif warning:
            warnings.keep(row)
        if line.strip():
            if len(head) < 2:
                head.append(row)
            tail.append(row)
        previous = row

    if size <= budget:
        return "".join(original)

    chosen = {}
    seen = set()
    remaining = budget - 160  # reserva o cabeçalho, inclusive as contagens
    shown_failures = 0

    def add(row):
        nonlocal remaining, shown_failures
        if not row or not row.text.strip() or row.text in seen:
            return
        rendered = f"{row.number} | {row.text}\n"
        if len(rendered) <= remaining:
            chosen[row.number] = rendered
            seen.add(row.text)
            remaining -= len(rendered)
            shown_failures += row.failure

    if tail:
        add(tail[-1])
    for row in errors.ordered():
        add(row)
    for row in errors.ordered():
        if row.number in chosen:
            add(row.after)
            add(row.before)
    for row in warnings.ordered():
        add(row)
    for row in list(reversed(tail))[:3] + head + list(tail):
        add(row)
    header = (
        f"[Resumo parcial | {total} linhas | {total-len(chosen)} omitidas | "
        f"{failures} com indício de falha ({shown_failures} exibidas) | … indica corte]\n"
    )
    return header + "".join(chosen[n] for n in sorted(chosen))


def read_usage(source):
    # Dois esquemas podem coexistir. Cada registro já é acumulado.
    last, invalid = None, 0
    for line in source:
        if '"token_usage_record"' not in line and '"token_count"' not in line:
            continue
        try:
            event = json.loads(line)
            p = event["payload"]
            if event["type"] == "token_usage_record":
                usage = p["thread_token_usage"]
            elif event["type"] == "event_msg" and p["type"] == "token_count":
                if not p.get("info"):
                    continue
                usage = p["info"]["total_token_usage"]
            else:
                continue
            incoming, outgoing = usage["input_tokens"], usage["output_tokens"]
            cached, reasoning = usage.get("cached_input_tokens"), usage.get("reasoning_output_tokens")
            values = [incoming, outgoing] + [x for x in (cached, reasoning) if x is not None]
            if any(type(x) is not int or x < 0 for x in values) or (cached or 0) > incoming:
                raise ValueError
            last = dict(entrada=incoming, cache=cached,
                        entrada_sem_cache=None if cached is None else incoming-cached,
                        saida=outgoing, raciocinio_informado=reasoning)
        except (KeyError, TypeError, ValueError, AttributeError):
            invalid += 1
    if last is None:
        raise ValueError("Nenhum contador acumulado compatível encontrado.")
    last["registros_invalidos"] = invalid
    return last


def current_session():
    thread = os.environ.get("CODEX_THREAD_ID", "")
    if not re.fullmatch(r"[a-fA-F0-9-]{32,36}", thread):
        raise ValueError("Sem ID da sessão atual. Informe um arquivo JSONL.")
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    paths = list(root.glob(f"????/??/??/rollout-*-{thread}.jsonl"))
    if len(paths) != 1:
        raise ValueError("Sessão atual não identificada de forma única. Informe um arquivo JSONL.")
    return paths[0]


def report(data):
    def fmt(number):
        return "indisponível" if number is None else f"{number:,}".replace(",", ".")
    cache = fmt(data["cache"])
    if data["entrada"] and data["cache"] is not None:
        cache += f' ({100 * data["cache"] / data["entrada"]:.1f}%)'.replace(".", ",")
    return (f'Entrada acumulada    {fmt(data["entrada"])}\n'
            f'  Com cache          {cache}\n'
            f'  Sem cache          {fmt(data["entrada_sem_cache"])}\n'
            f'Saída registrada     {fmt(data["saida"])}\n'
            f'Raciocínio informado {fmt(data["raciocinio_informado"])} (não somado à saída)\n'
            f'Registros inválidos  {data["registros_invalidos"]}\n'
            'Último contador disponível. Não representa custo nem tamanho da janela.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="cmd", required=True)
    log = cmd.add_parser("log", help="Resume um log de texto ou a entrada padrão.")
    log.add_argument("arquivo", type=Path, nargs="?")
    log.add_argument("--limite", type=int, default=4000, help="Caracteres, de 800 a 32000.")
    audit = cmd.add_parser("uso", help="Lê somente uma sessão. Sem arquivo, usa a atual.")
    audit.add_argument("arquivo", type=Path, nargs="?")
    audit.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.cmd == "log" and not 800 <= args.limite <= 32000:
        parser.error("Use um limite entre 800 e 32000.")
    try:
        if args.cmd == "log":
            if args.arquivo:
                with args.arquivo.open(encoding="utf-8", errors="replace") as stream:
                    result = summarize(stream, args.limite)
            else:
                sys.stdin.reconfigure(encoding="utf-8", errors="replace", newline=None)
                result = summarize(sys.stdin, args.limite)
            sys.stdout.buffer.write(result.encode("utf-8"))
        else:
            with (args.arquivo or current_session()).open(encoding="utf-8", errors="replace") as stream:
                data = read_usage(stream)
            print(json.dumps(data, ensure_ascii=False) if args.json else report(data))
        return 0
    except (OSError, ValueError) as exc:
        print(f"Peneira — {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
