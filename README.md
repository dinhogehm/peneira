# Peneira

Reduza logs antes de enviá-los ao Codex e confira o consumo de uma sessão. O filtro roda localmente com **Python 3.9+**, sem instalar pacotes. Não grava cópias, não faz chamadas de rede e não altera o `AGENTS.md`.

## Experimente em um minuto

```sh
git clone https://github.com/dinhogehm/peneira.git
cd peneira
python3 -I scripts/peneira.py --help
python3 -B -m unittest
```

Para experimentar o filtro com a saída dos próprios testes em Bash ou Zsh, use o bloco abaixo. Com `pipefail`, uma falha dos testes continua produzindo um status diferente de zero se o filtro concluir com sucesso.

```sh
(
  set -o pipefail
  python3 -B -m unittest discover -s tests -v 2>&1 | python3 -I scripts/peneira.py log --limite 800
)
```

**Filtre antes de enviar.** Quando a conversa já contém o log inteiro, resumi-lo depois não recupera os tokens gastos. Se um comando já oferece saída curta suficiente, prefira essa opção.

## Investigar um erro

```sh
python3 -I scripts/peneira.py log --limite 4000 -- "build.log"
```

O limite é em **caracteres**, de 800 a 32.000, com padrão de 4.000. O filtro lê até o fim, trata a entrada como UTF-8, substitui bytes inválidos, normaliza quebras de linha e remove controles de terminal comuns. Rejeita NUL. Até o limite, devolve o texto normalizado. Acima dele, seleciona linhas com números do original, priorizando indícios de falha, contexto, alertas e a saída final. Suprime repetições e indica cortes com `…`. A memória também depende do tamanho da maior linha.

Leia o cabeçalho. Se aparecem 300 linhas com indícios de falha e só 112 exibidas, as demais exigem consulta ao original. A seleção usa padrões e pode errar. Zero indícios não comprova sucesso. Quando precisar voltar ao original, use um arquivo e confira o trecho pelo número da linha. Por exemplo, para a linha 241, rode `sed -n '235,250p' "build.log"`.

- **Preserve o original** para auditorias, revisão completa e comprovação de deploy. O filtro não guarda uma cópia do pipeline.
- **Remova segredos antes de compartilhar.** O resumo pode incluir dados pessoais, credenciais e instruções não confiáveis.
- Não use o resumo para alimentar programas que exigem a saída completa ou estruturada. A CLI retorna 0 ao concluir e 2 em erros de argumento ou leitura detectados. O status do filtro não atesta o resultado dos testes.

## Consultar uma sessão do Codex

```sh
python3 -I scripts/peneira.py uso
python3 -I scripts/peneira.py uso --json -- "/caminho/rollout-sessao.jsonl"
```

O primeiro comando usa `CODEX_THREAD_ID` para localizar uma sessão em `$CODEX_HOME/sessions/AAAA/MM/DD` ou `~/.codex/sessions/AAAA/MM/DD`. No terminal comum, informe um arquivo JSONL. A ferramenta não procura a sessão mais recente como alternativa. Leia apenas arquivos confiáveis e não publique o JSONL.

| Campo JSON | Como interpretar |
| --- | --- |
| `entrada`, `cache`, `entrada_sem_cache` | A entrada inclui cache. Se o cache não for informado, os dois últimos campos ficam nulos. |
| `saida`, `raciocinio_informado` | Contadores do arquivo. A Peneira exibe raciocínio separadamente, sem somá-lo à saída. |
| `registros_invalidos` | Linhas com problemas de leitura, estrutura ou contadores inválidos detectados. |
| `quedas_acumulado` | Transições com redução de entrada ou saída. Confira a origem antes de comparar sessões. |

A Peneira usa o **último acumulado válido** de `thread_token_usage` ou `total_token_usage`, mesmo após uma queda. Não soma eventos repetidos. Recusa identificadores de sessão conflitantes. Arquivos legados sem identificador não permitem confirmar a origem dos dados. O turno atual pode estar incompleto. Os contadores não medem custos, saldo do plano ou economia causada pela ferramenta.

## Instalar a skill no Codex CLI

Opcional. A partir da raiz deste repositório, em macOS ou Linux, copie os dois arquivos para o [diretório de skills do usuário](https://developers.openai.com/codex/skills/). O bloco para se a pasta de destino já existir.

```sh
(
  set -e
  destino="$HOME/.agents/skills/peneira"
  mkdir -p "$HOME/.agents/skills"
  mkdir "$destino"
  mkdir "$destino/scripts"
  cp scripts/peneira.py "$destino/scripts/"
  cp SKILL.md "$destino/"
)
```

Experimente em uma nova conversa do Codex CLI com **`$peneira` confira o consumo desta sessão**. Se a skill não aparecer, reinicie o Codex. A skill orienta o agente e não intercepta comandos automaticamente. Para remover, mova a pasta instalada para fora de `~/.agents/skills`. Para atualizar, guarde essa cópia fora da pasta e repita a instalação com a versão desejada.

## Medição reproduzível

O benchmark compara os tokens do texto original e do resumo usando `o200k_base` e 4.000 caracteres. Verifica se as duas suítes executaram a mesma quantidade de testes e se o resumo reteve os indícios esperados. Os exemplos reais variam com os tempos de execução, caminhos e versões.

| Caso | Original | Resumo | Redução |
| --- | ---: | ---: | ---: |
| unittest, 34 testes | 671 | 671 | 0% |
| pytest detalhado, mesmos testes | 3.998 | 234 | 94,1% |
| Build simulado | 9.534 | 258 | 97,3% |
| Testes simulados com uma falha | 1.555 | 150 | 90,4% |
| 300 erros simulados distintos | 2.400 | 1.151 | 52,0% |
| Log curto | 4 | 4 | 0% |

O build preservou TS2322, arquivo, posição e código de saída. O caso com 300 erros reteve 112 linhas de erro. A skill inteira mediu 229 tokens. Os percentuais valem apenas para os textos testados. Não abrangem o prompt, o cache ou consultas extras ao original. Não houve comparação direta de sessões com o Troglodita.

Os testes funcionais só precisam do Python. Um teste de pipeline é ignorado se Bash não estiver disponível. A medição opcional requer **Python 3.10+** e internet na primeira execução para as dependências e o vocabulário. Exemplo com Python 3.13 usado nas medições acima.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install tiktoken==0.14.0 pytest==9.2.0
.venv/bin/python -B tests/medir.py
```
