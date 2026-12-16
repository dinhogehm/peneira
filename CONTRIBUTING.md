# Como contribuir

Execute `python3 -B -m unittest` na raiz. Os testes de manutenção usam Node.js 20 ou superior e rodam com `npm test`. O filtro em Python funciona sem Node.js.

## Integração de pull requests

Os mantenedores devem revisar o código e usar uma cópia confiável, limpa e atualizada do PR. Revise também mudanças no workflow, no package.json e no verificador antes de executá-los. É preciso ter Git, GitHub CLI autenticado e npm.

Use `npm run pr:merge -- --pr N` para verificar, sem alterar o GitHub. Substitua N pelo número do PR. Acrescente a opção de merge somente com autorização explícita para integrar o PR.

O verificador exige uma branch do próprio repositório atualizada com a main, PR aberto e pronto, revisões sem bloqueio, verificações verdes e os dois jobs do workflow de testes no mesmo commit e base. O GitHub recebe o SHA esperado. A integração preserva os commits e respeita as proteções da branch.
