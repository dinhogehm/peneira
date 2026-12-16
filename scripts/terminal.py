"""Executa um comando uma vez e filtra a saída combinada sem gravar o log."""

import io
import re
import signal
import subprocess
import sys
from contextlib import contextmanager
from typing import Callable, Iterable, Optional

MAX_CAPTURE = 8 * 1024 * 1024
CHUNK = 64 * 1024
# Permite tabulações, quebras de linha e os controles comuns de terminais.
BINARY = re.compile(rb"[\x00-\x06\x0e-\x1a\x1c-\x1f]")


def _warn(message: str) -> None:
    try:
        print(f"Peneira — {message}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # O diagnóstico do filtro nunca substitui o status do processo.


@contextmanager
def _forward_signals(process):
    # O filho herda stdin e o grupo de primeiro plano. Encaminhe também sinais
    # dirigidos ao PID do executor, por exemplo, cancelamentos por automação.
    def forward(signum, _frame):
        process.send_signal(signum)

    previous = {}
    try:
        for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT"):
            signum = getattr(signal, name, None)
            if signum is not None and signal.getsignal(signum) != signal.SIG_IGN:
                previous[signum] = signal.signal(signum, forward)
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _capture(stream) -> Optional[bytes]:
    """Após 8 MiB, repassa a saída inteira e não entrega uma amostra ao contador."""
    buffer = io.BytesIO()
    while True:
        block = stream.read1(CHUNK)
        if not block:
            return buffer.getvalue()
        if buffer.tell() + len(block) > MAX_CAPTURE:
            _warn("Saída acima de 8 MiB. Repassando sem filtro nem medição.")
            output = sys.stdout.buffer
            output.write(buffer.getvalue())
            buffer.close()
            while block:
                output.write(block)
                output.flush()
                block = stream.read1(CHUNK)
            return None
        buffer.write(block)


def _filter(raw: bytes, budget: int, summarize: Callable[[Iterable[str], int], str]) -> bytes:
    if BINARY.search(raw):
        _warn("Saída binária. Repassando o conteúdo original.")
        return raw
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _warn("UTF-8 inválido. Repassando o conteúdo original.")
        return raw
    if len(text) <= budget:
        return raw
    try:
        with io.StringIO(text, newline=None) as stream:
            result = summarize(stream, budget).encode("utf-8")
        if result and len(result) < len(raw):
            return result
    except Exception:
        _warn("Falha no filtro. Repassando o conteúdo original.")
    return raw


def run(
    command: list[str],
    budget: int,
    summarize: Callable[[Iterable[str], int], str],
    record: Callable[[bytes, bytes], None],
) -> int:
    """Recebe argv pronto. Uma execução, uma saída e no máximo uma medição."""
    if not command or not command[0]:
        raise ValueError("Informe um comando.")
    if not 800 <= budget <= 32000:
        raise ValueError("Use um limite entre 800 e 32000.")
    try:
        child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except FileNotFoundError:
        _warn("Comando não encontrado.")
        return 127
    except OSError:
        _warn("Não foi possível iniciar o comando.")
        return 126

    with _forward_signals(child), child:
        raw = _capture(child.stdout)
        status = child.wait()

    if raw is not None:
        result = _filter(raw, budget, summarize)
        sys.stdout.buffer.write(result)
        sys.stdout.buffer.flush()
        try:
            record(raw, result)
        except Exception:
            _warn("Falha ao registrar a medição.")
    return 128 - status if status < 0 else status
