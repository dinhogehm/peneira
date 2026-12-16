"""Totais por projeto. Só os comprimentos e a identificação curta vão para o SQLite.

Opcional: preparar o cache uma vez, com rede, no mesmo ambiente Python:
    python3 -m pip install tiktoken
    python3 -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
O leitor abaixo nunca chama get_encoding: um cache incompleto não dispara download.
"""

import base64
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import tempfile
from contextlib import closing
from functools import lru_cache
from pathlib import Path

# Cache oficial de o200k_base, indexado pelo SHA-1 da URL do vocabulário.
_CACHE_KEY = "fb374d419588a4632f3f557e76b4b70aebbca790"
_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
# Só testar a partir do início da sequência, sem varreduras quadráticas.
_LONG_RUN = re.compile(r"(?<!\S)\S{16385}|(?<!\s)\s{16385}")


def _project():
    root = Path.cwd()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=3,
        )
        common = Path(os.fsdecode(result.stdout.rstrip(b"\r\n"))).resolve()
        root = common.parent if common.name == ".git" else common
    except (OSError, subprocess.SubprocessError):
        pass  # Fora do Git ou sem o binário: a pasta atual é o projeto.
    label = "".join(c if c.isprintable() else "?" for c in root.name)[:80] or "raiz"
    return hashlib.sha256(os.fsencode(root)).hexdigest()[:12], label


def _cache_path():
    for name in ("TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR"):
        if name in os.environ:
            directory = os.environ[name]
            return Path(directory) / _CACHE_KEY if directory else None
    return Path(tempfile.gettempdir()) / "data-gym-cache" / _CACHE_KEY


@lru_cache(maxsize=1)
def _offline_encoding(path):
    """Constrói o200k_base apenas com bytes já verificados, sem o carregador de rede."""
    import tiktoken

    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != _SHA256:
        raise ValueError("Vocabulário inválido.")
    ranks = {}
    for line in raw.splitlines():
        encoded, rank = line.split()
        ranks[base64.b64decode(encoded)] = int(rank)
    # Segmentação de texto normal de o200k_base (tiktoken_ext.openai_public).
    upper = r"[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]"
    lower = r"[\p{Ll}\p{Lm}\p{Lo}\p{M}]"
    prefix = r"[^\r\n\p{L}\p{N}]?"
    suffix = r"(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
    pattern = "|".join(
        [
            f"{prefix}{upper}*{lower}+{suffix}",
            f"{prefix}{upper}+{lower}*{suffix}",
            r"\p{N}{1,3}",
            r" ?[^\s\p{L}\p{N}]+[\r\n/]*",
            r"\s*[\r\n]+",
            r"\s+(?!\S)",
            r"\s+",
        ]
    )
    return tiktoken.Encoding(
        name="o200k_base", pat_str=pattern, mergeable_ranks=ranks, special_tokens={}
    )


def _tokens(before, after):
    try:
        path = _cache_path()
        if not path or not path.is_file() or path.stat().st_size != 3613922:
            return None
        if b"\x00" in before or b"\x00" in after:
            return None
        original, summary = before.decode("utf-8"), after.decode("utf-8")
        # O BPE de blocos gigantes e sem separadores pode travar o terminal.
        # Registrar somente bytes evita aproximar pela tokenização em fatias.
        if _LONG_RUN.search(original) or _LONG_RUN.search(summary):
            return None
        encoder = _offline_encoding(path)
        return len(encoder.encode_ordinary(original)), len(encoder.encode_ordinary(summary))
    except (ImportError, AttributeError, OSError, ValueError, RuntimeError):
        return None


def _private(info):
    return os.name != "posix" or (info.st_uid == os.getuid() and not info.st_mode & 0o077)


def _database():
    directory = Path(os.environ.get("PENEIRA_HOME") or Path.home() / ".local/state/peneira")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or not _private(info):
        raise ValueError("Use uma pasta privada para PENEIRA_HOME (permissão 700).")
    path = directory / "metricas.sqlite3"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    handle = os.open(path, flags, 0o600)
    try:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not _private(info):
            raise ValueError("O banco de métricas precisa ser um arquivo privado (permissão 600).")
    finally:
        os.close(handle)
    return sqlite3.connect(path, timeout=10)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS projetos (
    id TEXT PRIMARY KEY, projeto TEXT NOT NULL,
    comandos INTEGER NOT NULL, bytes_antes INTEGER NOT NULL, bytes_depois INTEGER NOT NULL,
    comandos_com_tokens INTEGER NOT NULL, tokens_antes INTEGER NOT NULL, tokens_depois INTEGER NOT NULL
)
"""
_UPSERT = """
INSERT INTO projetos VALUES (?, ?, 1, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    comandos = comandos + 1,
    bytes_antes = bytes_antes + excluded.bytes_antes,
    bytes_depois = bytes_depois + excluded.bytes_depois,
    comandos_com_tokens = comandos_com_tokens + excluded.comandos_com_tokens,
    tokens_antes = tokens_antes + excluded.tokens_antes,
    tokens_depois = tokens_depois + excluded.tokens_depois
"""


def record(before: bytes, after: bytes):
    """Conta uma execução, inclusive se o resumo tiver aumentado a saída."""
    try:
        identity, label = _project()
        tokens = _tokens(before, after)
        values = (
            identity,
            label,
            len(before),
            len(after),
            int(tokens is not None),
            *(tokens or (0, 0)),
        )
        with closing(_database()) as db, db:
            db.execute(_SCHEMA)
            db.execute(_UPSERT, values)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        raise ValueError("Não foi possível gravar as métricas locais.") from exc


def _stats(row):
    data = dict(row)
    for unit in ("bytes", "tokens"):
        before, after = f"{unit}_antes", f"{unit}_depois"
        if unit == "tokens" and not data["comandos_com_tokens"]:
            data[before] = data[after] = None
        saved = data[before] - data[after] if data[before] is not None else None
        data[f"{unit}_economizados"] = saved
        data[f"{unit}_reducao_pct"] = round(100 * saved / data[before], 2) if data[before] else None
    return data


def _format(data):
    def change(unit):
        percent = data[f"{unit}_reducao_pct"]
        suffix = f" ({percent:g}%)" if percent is not None else ""
        return (
            f"{data[unit + '_antes']} → {data[unit + '_depois']}"
            f" | economia {data[unit + '_economizados']}{suffix}"
        )

    count, measured = data["comandos"], data["comandos_com_tokens"]
    tokens = change("tokens") if measured else "sem medição"
    return (
        f"{data['projeto']} [{data['id']}] | comandos {count}\n"
        f"  Bytes {change('bytes')}\n"
        f"  Tokens o200k_base ({measured}/{count}) {tokens}"
    )


def report(all_projects=False, as_json=False) -> str:
    """Mostra o delta do texto filtrado, sem converter bytes em custo ou em tokens."""
    try:
        with closing(_database()) as db:
            db.row_factory = sqlite3.Row
            db.execute(_SCHEMA)
            if all_projects:
                rows = db.execute("SELECT * FROM projetos ORDER BY projeto, id")
            else:
                rows = db.execute("SELECT * FROM projetos WHERE id = ?", (_project()[0],))
            projects = [_stats(row) for row in rows]
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        raise ValueError("Não foi possível ler as métricas locais.") from exc
    if as_json:
        return json.dumps({"projetos": projects}, ensure_ascii=False)
    if not projects:
        return "Sem execuções registradas."
    return "\n\n".join(map(_format, projects))
