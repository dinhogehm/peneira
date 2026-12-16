#!/usr/bin/env python3
"""Peneira — filtro local de logs e leitura de contadores do Codex."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import sys

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
ERROR = re.compile(
    r"\b(?:errors?|erros?|fail(?:ed|ures?|s)?|falh(?:ou|as?)|fatal|panic|"
    r"traceback|exception|assertion|denied|timeout|timed out|killed|segfault|"
    r"caused by|not ok|não encontrado|denegado|rejected|blocked|"
    r"\w+(?:Error|Exception)|(?-i:E[A-Z]{3,})|TS\d{4,}|exit (?:code|status) [1-9]\d*)\b|[✗✖❌]",
    re.IGNORECASE,
)
WARN = re.compile(r"\b(?:warn(?:ings?)?|avisos?|deprecated|skipped|flaky)\b|⚠", re.I)
ZERO = re.compile(r"\b0 (?:errors?|failed|failures?|warnings?|erros?|falhas?)\b", re.I)


def clip(line, limit, focus=0):
    if len(line) <= limit:
        return line
    if focus > limit // 2:
        mid = max(0, min(focus - limit // 5, len(line) - limit // 2))
        return line[:limit // 5] + " … " + line[mid:mid + limit // 2] + " … " + line[-(limit // 5):]
    return line[:limit * 2 // 3] + " … " + line[-(limit // 4):]


def summarize(lines, budget=4000):
    """Guarda uma janela limitada de candidatos. A saída tem no máximo budget caracteres."""
    head, tail = [], deque(maxlen=6)
    front, back = {}, deque(maxlen=budget // 10)
    warnings, neighbors = {}, {}
    original, size, failures, total = [], 0, 0, 0
    previous = None
    after = False
    for total, raw in enumerate(lines, 1):
        if "\x00" in raw:
            raise ValueError("Entrada binária. Use um log de texto.")
        line = ANSI.sub("", raw.rstrip("\r\n"))
        size += len(line) + 1
        if size <= budget:
            original.append(line)
        clean = ZERO.sub(lambda m: " " * len(m[0]), line)
        match = ERROR.search(clean)
        short = clip(line, min(500, budget // 4), match.start() if match else 0)
        item = (total, short)
        if total <= 2:
            head.append(item)
        tail.append(item)
        if after and len(neighbors) < budget // 5:
            neighbors[total] = short
        if match:
            failures += 1
            if len(front) < budget // 10:
                front.setdefault(short, item)
            back.append(item)
            if previous and len(neighbors) < budget // 5:
                neighbors[previous[0]] = previous[1]
        elif WARN.search(clean) and len(warnings) < budget // 10:
            warnings.setdefault(short, item)
        after, previous = bool(match), item

    def render(values):
        return "".join(line + "\n" for line in values)

    if size <= budget:
        return render(original)
    chosen = {}
    remaining = budget - 160
    seen = set()

    def add(item, unique=False):
        nonlocal remaining
        n, s = item
        if n in chosen or (unique and s in seen):
            return
        row = f"{n} | {s}"
        if len(row) + 1 <= remaining:
            chosen[n] = row
            seen.add(s)
            remaining -= len(row) + 1

    if front:
        add(next(iter(front.values())))
    if back:
        add(back[-1], True)
    add(tail[-1])
    for item in front.values():
        add(item, True)
    for item in reversed(back):
        add(item, True)
    for item in list(reversed(tail))[:3] + head:
        add(item)
    for item in warnings.values():
        add(item, True)
    for item in neighbors.items():
        add(item)
    for item in tail:
        add(item)
    header = (f"[Resumo parcial | {total} linhas | {total-len(chosen)} omitidas | "
              f"{failures} com indício de falha no original | … indica corte]")
    return render([header] + [chosen[n] for n in sorted(chosen)])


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
                result = summarize(sys.stdin, args.limite)
            sys.stdout.write(result)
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
