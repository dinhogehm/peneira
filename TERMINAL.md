# Filtrar o terminal e medir por projeto

A partir da pasta da Peneira, rode `source scripts/ativar.sh` em Bash ou Zsh. A ativação vale para a sessão atual, inclusive ao mudar de projeto. Os comandos continuam com seus nomes habituais. Para sair use `peneira_desativar`.

## Quando o filtro entra em ação

| Programa | Comandos selecionados |
| --- | --- |
| Python | `pytest`, `python3 -m pytest`, `python3 -m unittest` e equivalentes com `python` ou `-B` |
| npm, pnpm, Yarn | `run build`, `run lint`, `test` com `CI=true` ou `CI=1` |
| Cargo | `build`, `test`, `check` |
| Go | `build`, `test` |

O modo automático exige saída padrão e de erro ligadas ao terminal. Ignora pipes, redirecionamentos para arquivos, opções desconhecidas, indicadores de JSON, depuração e modo contínuo. Também ignora pytest com `PYTEST_ADDOPTS`. Só envolve programas disponíveis na ativação e preserva aliases e funções existentes. Para agentes sem terminal interativo, use o [executor explícito](README.md). A skill e as funções do shell não modificam as permissões do Codex.

**Reserve o filtro para tarefas sem interação.** A saída e os erros se juntam e aparecem ao final. Um script que pede confirmação pode esperar uma resposta sem exibir a pergunta. Use `command npm run build` ou `PENEIRA_ATIVA=0 npm run build` para rodar uma vez sem filtro. Ajuste o limite com `PENEIRA_LIMITE=1200` (800 a 32.000 caracteres, padrão 4.000).

O status do comando é preservado. Saídas maiores que 8 MiB são repassadas na íntegra sem medição, com aviso. Conteúdo binário ou UTF-8 inválido também é repassado como veio. O filtro não remove segredos.

## Habilitar a contagem de tokens

Opcional, com acesso à internet apenas para a preparação. Se a integração já estiver ativa, rode `peneira_desativar` antes de recarregar. Na raiz do repositório, prepare um ambiente virtual e um cache persistente.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install tiktoken==0.14.0
export TIKTOKEN_CACHE_DIR="$PWD/.venv/vocabulario"
.venv/bin/python -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
export PENEIRA_PYTHON="$PWD/.venv/bin/python"
source scripts/ativar.sh
```

Para novas sessões, reutilize os dois `export` e o `source` a partir da raiz da instalação. O executor explícito usa o Python que o invoca, por exemplo, `"$PENEIRA_PYTHON" -I scripts/peneira.py executar -- python3 -m unittest -v`.

O filtro verifica o vocabulário no disco e não faz downloads. Ausência de pacote ou vocabulário válido, UTF-8 inválido, NUL e sequências de mais de 16.384 caracteres sem espaços ou só de espaços deixam a execução com medição apenas em bytes.

## Ler os resultados

```sh
peneira metricas
peneira metricas --todos
peneira metricas --todos --json
```

O relatório soma o tamanho da saída combinada capturada e o da saída entregue pelo filtro. A diferença pode ser negativa em tokens. O percentual usa a diferença dos totais dividida pelo volume original. A cobertura `2/3` indica que duas de três execuções tiveram contagem de tokens `o200k_base`. Sem cobertura, os campos de tokens no JSON são nulos. Saídas curtas também contam, com redução zero. As medições não incluem avisos do próprio filtro nem representam economia na fatura ou tokens necessariamente enviados ao modelo.

Worktrees que compartilham o mesmo diretório Git entram no mesmo projeto. Fora do Git, a pasta atual identifica o projeto. O SQLite guarda nome curto, hash do caminho e totais em `~/.local/state/peneira/metricas.sqlite3`. Para isolar o histórico, defina `PENEIRA_HOME` como caminho absoluto de uma pasta privada (modo 700). Use o mesmo caminho ao executar e consultar. Se a gravação falhar, a saída e o status do programa são mantidos.
