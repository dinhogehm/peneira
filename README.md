# Peneira

Ferramenta local para enviar menos texto ao Codex e conferir o consumo de uma sessão. O filtro funciona com Python 3.9 ou mais recente, sem pacotes adicionais. Não instala hooks, não envia dados pela rede e não grava os logs.

## Usar agora

Abra o terminal na pasta `peneira`. Para resumir um log existente, rode o comando abaixo, substituindo o caminho pelo arquivo desejado.

```sh
python3 scripts/peneira.py log /caminho/build.log --limite 4000
```

Para testar com a própria suíte em Bash ou Zsh, use o exemplo abaixo. O limite é em caracteres. O filtro lê toda a saída antes de responder. Com `pipefail`, o terminal sinaliza uma falha dos testes mesmo se o filtro terminar normalmente.

```sh
(
  set -o pipefail
  python3 -B -m unittest discover -s tests -v 2>&1 | python3 scripts/peneira.py log --limite 800
)
```

O filtro precisa rodar **antes de o texto entrar na conversa**. Se o agente já recebeu o log inteiro, resumi-lo depois não recupera os tokens gastos. Para tarefas de diagnóstico, prefira resumir um log existente quando precisar consultar o original. O filtro não salva uma cópia da entrada do pipeline.

## No Codex

Para experimentar só em uma conversa, indique o caminho da pasta e peça ao Codex para seguir o arquivo `SKILL.md` da Peneira. Para disponibilizar a skill em novas sessões no Mac, execute a partir da pasta `peneira` o bloco opcional abaixo. Ele cria uma pasta nova e para se o destino já existir.

```sh
(
  set -e
  destino="$HOME/.agents/skills/peneira"
  mkdir -p "$HOME/.agents/skills"
  mkdir "$destino"
  cp -R SKILL.md scripts "$destino/"
)
```

Em uma nova conversa, peça “Use $peneira para investigar a falha dos testes e conferir o consumo da sessão”. Para desativar, mova a pasta instalada para fora de `~/.agents/skills`. A skill orienta o agente. Ela não intercepta comandos automaticamente.

## Conferir o uso

```sh
python3 scripts/peneira.py uso
python3 scripts/peneira.py uso /caminho/rollout-sessao.jsonl --json
```

Sem arquivo, o comando usa `CODEX_THREAD_ID` para localizar o JSONL da sessão atual em `$CODEX_HOME/sessions` ou `~/.codex/sessions`. No terminal comum, informe o arquivo. Ele lê a sessão em fluxo e imprime apenas métricas. Evite compartilhar o JSONL, que pode conter informações pessoais.

O relatório usa o último contador acumulado válido de `thread_token_usage` ou `total_token_usage`. Não soma eventos repetidos nem adiciona novamente raciocínio à saída. Entrada sem cache é entrada total menos entrada em cache. O último turno ainda pode estar em andamento. Esses contadores não separam todas as ferramentas, não indicam saldo do plano e não medem a economia causada pela Peneira.

## Limites do resumo

- O filtro remove cores ANSI comuns e normaliza fins de linha. Até o limite, mantém o texto. Acima do limite, numera linhas, prioriza sinais de falha, inclui início, fim, alertas e contexto conforme o espaço. Aceita limites de 800 a 32.000 caracteres.
- A identificação usa palavras e padrões. Pode omitir causas, interpretar uma mensagem de sucesso como erro ou deixar de reconhecer um problema. “0 com indício” não comprova sucesso. Confira o status do comando e consulte o log original por número de linha.
- Para inspecionar, por exemplo, as linhas 235 a 250 do arquivo original, use `sed -n '235,250p' /caminho/build.log`.
- Não use o resumo como prova de deploy, revisão completa, verificação de segurança ou entrada de outro programa. Não filtra segredos. Nunca envie material sensível ao modelo.
- Prefira a saída curta nativa do comando quando ela já atende à tarefa. Em logs pequenos a própria instrução extra pode consumir mais tokens do que o filtro poupa.

## Medição reproduzível

Contagem com `o200k_base`, limite de 4.000 caracteres. Compara o texto bruto com o texto devolvido pelo filtro. A saída de pytest varia com máquina, caminhos e versões.

| Caso | Original | Resumo | Redução |
| --- | ---: | ---: | ---: |
| unittest, 16 testes reais | 294 | 294 | 0% |
| pytest detalhado, mesmos testes | 1.908 | 230 | 87,9% |
| Build simulado | 9.534 | 255 | 97,3% |
| Suíte simulada com uma falha | 1.555 | 147 | 90,5% |
| 300 erros diferentes simulados | 2.400 | 1.148 | 52,2% |

No último caso, só 112 das 300 linhas de erro apareceram. No build simulado, o resumo manteve o código TS2322, o arquivo, a posição e o status de falha. A skill inteira mede 185 tokens nessa codificação. O teste não inclui o custo do prompt, do cache ou de eventuais consultas ao original. Não houve comparação direta de sessões com o Troglodita.

Os testes funcionais usam apenas Python. A medição opcional instala pytest e tiktoken em ambiente temporário e precisa de internet na primeira execução para as dependências e o vocabulário.

```sh
python3 -B -m unittest discover -s tests -v
ambiente="$(mktemp -d)"
python3 -m venv "$ambiente"
"$ambiente/bin/python" -m pip install tiktoken==0.14.0 pytest==9.2.0
"$ambiente/bin/python" -B tests/medir.py
```
