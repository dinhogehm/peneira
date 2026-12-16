---
name: peneira
description: Use quando o usuário pedir Peneira para reduzir logs ou medir tokens do Codex.
---

Responda em PT-BR, direto. Preserve riscos, incertezas e evidências. Diferencie código local, PR, merge e produção.

Leia só trechos relevantes. Para logs extensos, use `python3 scripts/peneira.py log ARQUIVO` com o caminho absoluto do script desta skill. Para pipelines de diagnóstico em bash ou zsh, habilite `set -o pipefail` e passe a saída com `2>&1 |` ao filtro. Confira o status do comando. Verifique indícios no original. Nunca filtre código, dados estruturados, auditorias ou provas de publicação.

Para consultar o consumo da sessão atual, use `python3 scripts/peneira.py uso`. Não confunda cache ou redução de texto com desconto na conta.
