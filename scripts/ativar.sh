# Ativação opcional da Peneira para Bash e Zsh. Carregue com source.
# shellcheck shell=bash

if [ -n "${_PENEIRA_SCRIPT:-}" ]; then
    return 0
fi
if command -v peneira >/dev/null 2>&1 || command -v peneira_desativar >/dev/null 2>&1 ||
    command -v _peneira_elegivel >/dev/null 2>&1 || command -v _peneira_executar >/dev/null 2>&1; then
    printf '%s\n' 'Peneira já existe no shell. A ativação foi cancelada.' >&2
    return 1
fi

if [ -n "${ZSH_VERSION:-}" ]; then
    # Expansão nativa do Zsh. O Bash não executa este ramo.
    # shellcheck disable=SC2296
    _PENEIRA_ARQUIVO=${(%):-%x}
    # Resolva o caminho sem acionar chpwd ou capturar o título do terminal.
    _PENEIRA_SCRIPT="${_PENEIRA_ARQUIVO:A:h}/peneira.py"
    _PENEIRA_PYTHON=${PENEIRA_PYTHON:-$(whence -p python3)}
elif [ -n "${BASH_VERSION:-}" ]; then
    _PENEIRA_ARQUIVO=${BASH_SOURCE[0]}
    _PENEIRA_SCRIPT="$(CDPATH='' cd -P -- "$(dirname -- "$_PENEIRA_ARQUIVO")" >/dev/null && pwd)/peneira.py"
    _PENEIRA_PYTHON=${PENEIRA_PYTHON:-$(type -P python3)}
else
    printf '%s\n' 'Use Bash ou Zsh.' >&2
    return 1
fi
unset _PENEIRA_ARQUIVO
if [[ "$_PENEIRA_PYTHON" != /* || ! -x "$_PENEIRA_PYTHON" || ! -r "$_PENEIRA_SCRIPT" ||
      ! -r "${_PENEIRA_SCRIPT%/*}/terminal.py" || ! -r "${_PENEIRA_SCRIPT%/*}/metricas.py" ]] ||
    ! "$_PENEIRA_PYTHON" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    printf '%s\n' 'Peneira indisponível. Confira a instalação e o caminho absoluto do Python 3.9+.' >&2
    unset _PENEIRA_SCRIPT _PENEIRA_PYTHON
    return 1
fi

function peneira {
    "$_PENEIRA_PYTHON" -I -B "$_PENEIRA_SCRIPT" "$@"
}

function _peneira_elegivel {
    local programa="$1" opcao suite=""
    shift
    # Só a apresentação ao terminal. Nunca altere dados de pipelines ou arquivos.
    [[ -t 1 && -t 2 && "${PENEIRA_ATIVA:-1}" == 1 ]] || return 1
    local limite="${PENEIRA_LIMITE:-4000}"
    case "$limite" in ''|0*|*[!0-9]*|??????*) return 1 ;; esac
    (( limite >= 800 && limite <= 32000 )) || return 1
    [[ -r "${_PENEIRA_SCRIPT%/*}/terminal.py" && -r "${_PENEIRA_SCRIPT%/*}/metricas.py" ]] || return 1
    case "$programa" in
        python|python3)
            if [[ "${1:-}" == -B ]]; then shift; fi
            [[ "${1:-}" == -m && ( "${2:-}" == unittest || "${2:-}" == pytest ) ]] || return 1
            suite="$2"
            shift 2 ;;
        pytest) ;;
        npm|pnpm|yarn)
            if [[ "${1:-}" == run ]]; then shift; fi
            case "${1:-}" in
                build|lint) ;;
                test) [[ "${CI:-}" == true || "${CI:-}" == 1 ]] || return 1 ;;
                *) return 1 ;;
            esac
            shift ;;
        cargo) [[ "${1:-}" == test || "${1:-}" == build || "${1:-}" == check ]] || return 1
            shift ;;
        go) [[ "${1:-}" == test || "${1:-}" == build ]] || return 1
            shift ;;
        *) return 1 ;;
    esac
    if [[ "$programa" == pytest || "$suite" == pytest ]]; then
        [[ -z "${PYTEST_ADDOPTS:-}" ]] || return 1
    fi
    for opcao in "$@"; do
        case "$opcao" in
            -s) [[ "$suite" == unittest ]] || return 1 ;;
            -|--|-w|-i|--pdb*|--trace|--capture=no|--debug*|--interactive*|--watch*|--help|-h|--version|--collect-only|--list*|--junit*|--tap*|--xml*|*json*|--format*|--reporter*|--message-format*|--output*|-o|--cov-report*|--dry-run) return 1 ;;
            -*) case "$opcao" in
                -v|-vv|-vvv|-q|-qq|-x|-f|--verbose|--quiet|--failfast|--runInBand|--setup-show|--durations=[0-9]*|--color=no|--tb=short|-k|-m|-p|-t) ;;
                *) return 1 ;;
            esac ;;
        esac
    done
}

function _peneira_executar {
    if _peneira_elegivel "$@" && [[ -x "$_PENEIRA_PYTHON" && -r "$_PENEIRA_SCRIPT" ]]; then
        peneira executar --limite "${PENEIRA_LIMITE:-4000}" -- "$@"
    else
        command "$@"
    fi
}

# Não substitua aliases ou funções definidos pelo usuário.
_PENEIRA_NOMES=(peneira _peneira_elegivel _peneira_executar)
if command -v python3 >/dev/null 2>&1 && ! alias python3 >/dev/null 2>&1 && ! typeset -f python3 >/dev/null 2>&1; then
    function python3 { _peneira_executar python3 "$@"; }
    _PENEIRA_NOMES+=(python3)
fi
if command -v python >/dev/null 2>&1 && ! alias python >/dev/null 2>&1 && ! typeset -f python >/dev/null 2>&1; then
    function python { _peneira_executar python "$@"; }
    _PENEIRA_NOMES+=(python)
fi
if command -v pytest >/dev/null 2>&1 && ! alias pytest >/dev/null 2>&1 && ! typeset -f pytest >/dev/null 2>&1; then
    function pytest { _peneira_executar pytest "$@"; }
    _PENEIRA_NOMES+=(pytest)
fi
if command -v npm >/dev/null 2>&1 && ! alias npm >/dev/null 2>&1 && ! typeset -f npm >/dev/null 2>&1; then
    function npm { _peneira_executar npm "$@"; }
    _PENEIRA_NOMES+=(npm)
fi
if command -v pnpm >/dev/null 2>&1 && ! alias pnpm >/dev/null 2>&1 && ! typeset -f pnpm >/dev/null 2>&1; then
    function pnpm { _peneira_executar pnpm "$@"; }
    _PENEIRA_NOMES+=(pnpm)
fi
if command -v yarn >/dev/null 2>&1 && ! alias yarn >/dev/null 2>&1 && ! typeset -f yarn >/dev/null 2>&1; then
    function yarn { _peneira_executar yarn "$@"; }
    _PENEIRA_NOMES+=(yarn)
fi
if command -v cargo >/dev/null 2>&1 && ! alias cargo >/dev/null 2>&1 && ! typeset -f cargo >/dev/null 2>&1; then
    function cargo { _peneira_executar cargo "$@"; }
    _PENEIRA_NOMES+=(cargo)
fi
if command -v go >/dev/null 2>&1 && ! alias go >/dev/null 2>&1 && ! typeset -f go >/dev/null 2>&1; then
    function go { _peneira_executar go "$@"; }
    _PENEIRA_NOMES+=(go)
fi

function peneira_desativar {
    local nome
    set -- "${_PENEIRA_DEFINICOES[@]}"
    for nome in "${_PENEIRA_NOMES[@]}"; do
        if [[ "$(typeset -f "$nome" 2>/dev/null)" == "$1" ]]; then
            unset -f "$nome"
        fi
        shift
    done
    unset _PENEIRA_NOMES _PENEIRA_DEFINICOES _PENEIRA_SCRIPT _PENEIRA_PYTHON
    unset -f peneira_desativar
}

_PENEIRA_DEFINICOES=()
for _peneira_nome in "${_PENEIRA_NOMES[@]}"; do
    _PENEIRA_DEFINICOES+=("$(typeset -f "$_peneira_nome")")
done
unset _peneira_nome
