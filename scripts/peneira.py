#!/usr/bin/env python3
"""Peneira — filtro local de logs e leitura de contadores do Codex."""

import argparse
import errno
import json
import os
import re
import sys
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Remove sequências CSI e OSC (inclusive links), preservando o texto visível.
ANSI = re.compile(
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|[\x01-\x08\x0b-\x1f\x7f-\x9f]"
)
CODES = "|".join(
    sorted(
        set(errno.errorcode.values())
        | {
            "ENOTFOUND",
            "EAI_AGAIN",
            "ECONNREFUSED",
            "ECONNRESET",
            "ENOENT",
            "EACCES",
            "ETIMEDOUT",
            "EADDRINUSE",
            "EPIPE",
            "ERR",
        }
    )
)
ERROR = re.compile(
    r"\b(?:errors?|erros?|fail(?:ed|ures?|s)?|falh(?:ou|as?)|fatal|panic|"
    r"traceback|exception|assertion|denied|timeout|timed out|killed|segfault|"
    r"caused by|not ok|não encontrado|denegado|rejected|blocked|"
    rf"\w+(?:Error|Exception)|(?-i:{CODES})|TS\d{{4,}}|exit (?:code|status) [1-9]\d*)\b|[✗✖❌]",
    re.IGNORECASE,
)
WARN = re.compile(r"\b(?:warn(?:ings?)?|avisos?|deprecated|skipped|flaky)\b|⚠", re.IGNORECASE)
ZERO = re.compile(
    r"\b(?:(?<![.:-])0\s+(?:errors|failed|failures|warnings|erros|falhas)"
    r"|(?:errors?|failed|failures?|warnings?|erros?|falhas?)\s*[:=]\s*0(?=\s*(?:$|[,;|)\]])))\b",
    re.IGNORECASE,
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
        f"[Resumo parcial | {total} linhas | {total - len(chosen)} omitidas | "
        f"{failures} com indício de falha ({shown_failures} exibidas) | … indica corte]\n"
    )
    return header + "".join(chosen[n] for n in sorted(chosen))


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Chaves JSON repetidas.")
    return result


def counters(usage):
    incoming, outgoing = usage["input_tokens"], usage["output_tokens"]
    cache = usage.get("cached_input_tokens")
    reasoning = usage.get("reasoning_output_tokens")
    values = [incoming, outgoing] + [x for x in (cache, reasoning) if x is not None]
    if any(type(x) is not int or not 0 <= x < 2**63 for x in values) or (cache or 0) > incoming:
        raise ValueError("Contador inválido.")
    return dict(
        entrada=incoming,
        cache=cache,
        entrada_sem_cache=None if cache is None else incoming - cache,
        saida=outgoing,
        raciocinio_informado=reasoning,
    )


def session_key(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Identificador de sessão inválido.")
    if SESSION_ID.fullmatch(value):
        return value.replace("-", "").lower()
    return value


def read_usage(source, expected=None):
    """Lê o último acumulado válido. Nunca soma esquemas nem mistura sessões."""
    last, invalid, drops = None, 0, 0
    identity = session_key(expected) if expected else None
    for line in source:
        if not line.strip():
            continue
        try:
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            event = json.loads(line.lstrip("\ufeff"), object_pairs_hook=unique_fields)
            kind = event["type"]
            if kind not in ("event_msg", "token_usage_record", "session_meta"):
                continue
            payload = event["payload"]
            if not isinstance(payload, dict):
                raise ValueError
            if kind == "event_msg" and payload.get("type") != "token_count":
                continue
        except (KeyError, TypeError, ValueError, RecursionError):
            invalid += 1
            continue

        # Recusar mistura mesmo quando os contadores da outra sessão estão quebrados.
        keys = (
            ("thread_id", "session_id", "id")
            if kind == "session_meta"
            else ("thread_id", "session_id")
        )
        for key in keys:
            if payload.get(key) is not None:
                identifier = session_key(payload[key])
                if identity is not None and identifier != identity:
                    raise ValueError(
                        "Identificadores de sessão incompatíveis. Use um único arquivo de sessão."
                    )
                identity = identifier
        if kind == "session_meta":
            continue
        try:
            if kind == "event_msg":
                if payload["info"] is None:
                    continue
                usage = payload["info"]["total_token_usage"]
            else:
                usage = payload["thread_token_usage"]
            current = counters(usage)
        except (KeyError, TypeError, ValueError, AttributeError):
            invalid += 1
            continue
        if last and any(current[k] < last[k] for k in ("entrada", "saida")):
            drops += 1
        last = current
    if last is None:
        raise ValueError("Nenhum contador acumulado compatível encontrado.")
    last["registros_invalidos"] = invalid
    last["quedas_acumulado"] = drops
    return last


SESSION_ID = re.compile(
    r"(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.IGNORECASE
)


def current_session():
    thread = os.environ.get("CODEX_THREAD_ID", "")
    if not SESSION_ID.fullmatch(thread):
        raise ValueError("Sem ID válido da sessão atual. Informe um arquivo JSONL.")
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    paths = list(root.glob(f"????/??/??/rollout-*-{thread}.jsonl"))
    if len(paths) != 1 or not paths[0].is_file() or paths[0].is_symlink():
        raise ValueError("Sessão atual não identificada de forma única. Informe um arquivo JSONL.")
    return paths[0]


def report(data):
    def fmt(number):
        return "indisponível" if number is None else f"{number:,}".replace(",", ".")

    cache = fmt(data["cache"])
    if data["entrada"] and data["cache"] is not None:
        cache += f" ({100 * data['cache'] / data['entrada']:.1f}%)".replace(".", ",")
    return (
        f"Entrada acumulada    {fmt(data['entrada'])}\n"
        f"  Com cache          {cache}\n"
        f"  Sem cache          {fmt(data['entrada_sem_cache'])}\n"
        f"Saída registrada     {fmt(data['saida'])}\n"
        f"Raciocínio informado {fmt(data['raciocinio_informado'])} (não somado à saída)\n"
        f"Registros inválidos  {data['registros_invalidos']}\n"
        f"Quedas no acumulado  {data['quedas_acumulado']}\n"
        "Último contador disponível. Não representa custo nem tamanho da janela."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="cmd", required=True)
    log = cmd.add_parser("log", help="Resume um log de texto ou a entrada padrão.")
    log.add_argument("arquivo", type=Path, nargs="?")
    log.add_argument("--limite", type=int, default=4000, help="Caracteres, de 800 a 32000.")
    audit = cmd.add_parser("uso", help="Lê somente uma sessão. Sem arquivo, usa a atual.")
    audit.add_argument("arquivo", type=Path, nargs="?")
    audit.add_argument("--json", action="store_true")
    execute = cmd.add_parser(
        "executar", help="Filtra um comando e registra a diferença por projeto."
    )
    execute.add_argument("--limite", type=int, default=4000, help="Limite do resumo em caracteres.")
    execute.add_argument("comando", nargs=argparse.REMAINDER, help="Use -- antes do comando.")
    metrics = cmd.add_parser("metricas", help="Mostra a redução observada na saída dos comandos.")
    metrics.add_argument("--todos", action="store_true", help="Inclui todos os projetos locais.")
    metrics.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.cmd in ("log", "executar") and not 800 <= args.limite <= 32000:
        parser.error("Use um limite entre 800 e 32000.")
    try:
        if args.cmd in ("executar", "metricas"):
            # Em modo isolado (-I), só importe os módulos da própria instalação.
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import metricas

            if args.cmd == "metricas":
                print(metricas.report(args.todos, args.json))
                return 0
            import terminal

            command = args.comando
            if command[:1] == ["--"]:
                command = command[1:]
            return terminal.run(command, args.limite, summarize, metricas.record)
        if args.cmd == "log":
            if args.arquivo:
                with args.arquivo.open(encoding="utf-8", errors="replace") as stream:
                    result = summarize(stream, args.limite)
            else:
                sys.stdin.reconfigure(encoding="utf-8", errors="replace", newline=None)
                result = summarize(sys.stdin, args.limite)
            sys.stdout.buffer.write(result.encode("utf-8"))
        else:
            path = args.arquivo or current_session()
            if not path.is_file():
                raise ValueError("Informe um arquivo JSONL regular e acessível.")
            expected = None if args.arquivo else os.environ["CODEX_THREAD_ID"]
            with path.open("rb") as stream:
                data = read_usage(stream, expected)
            print(json.dumps(data, ensure_ascii=False) if args.json else report(data))
        return 0
    except OSError:
        print(
            "Peneira — Falha de leitura ou escrita. Verifique o caminho e as permissões.",
            file=sys.stderr,
        )
        return 2
    except ValueError as exc:
        print(f"Peneira — {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
