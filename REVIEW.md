# Instruções de revisão

Lidas pelo `/code-review` (a partir do ramo padrão). O contexto do projeto está no
`CLAUDE.md` e em `.claude/rules/`; aqui fica só o que a revisão deve cobrar.

## O que é "Importante" neste repositório

Reserve **Importante** para o que:

- publica número errado, incompleto ou quebrado num painel (o Pages serve direto do
  `master`, sem etapa de build: o que entra no ramo já está no ar);
- deixa um cron **verde sem atualizar a base** (guarda que aborta com `exit 0`, falha
  parcial que não termina vermelha, erro engolido por `|| true`);
- publica dado que não é público (campo fora da lista branca do export, coluna interna
  da planilha, e-mail, conteúdo de `REQUERIMENTOS/` ou do perfil político);
- faz dois workflows escreverem o mesmo arquivo, ou grava índice sem a escrita atômica
  de `comum/escrita.py`;
- insere texto vindo de crawler ou de JSON na página por `innerHTML` sem escapar;
- afirma como fato, em texto de painel, alerta ou briefing, o que é inferência (sem
  dado concreto o texto diz "não sei" ou marca `[Verificar]`).

Estilo, nomes e sugestões de refatoração são no máximo **Nit**.

## Sempre conferir

- **Frontend sem build**: nada de npm, bundler ou `import` de pacote. Biblioteca nova só
  por CDN, com versão exata e integridade (`integrity`) quando o arquivo existe no pacote.
- **`?v=`**: todo `.js`/`.css` local alterado tem a versão incrementada em **todas** as
  páginas que o carregam.
- **Gráfico novo** passa por `Comum.grafico` com o bloco `acessivel` (descrição + tabela);
  número na tela usa os formatadores da casa (`Comum.brl`, `compacto`, `pct`), não
  `toFixed` nem o padrão da biblioteca.
- **Workflows**: ação externa fixada por SHA com a versão em comentário; `inputs` e
  `secrets` entram por `env:`, nunca por `${{ }}` dentro de `run:`; quem não faz push usa
  `persist-credentials: false`; nada pode depender da hora real em que o cron roda.
- **Python**: dependência nova fixada com `==` no `requirements.txt` do módulo; sem
  virtualenv; GET a fonte externa por `comum/http.py`, com o User-Agent do próprio módulo.
- **Mudança cirúrgica**: o diff toca só o que o pedido exige. Código, comentários,
  variáveis e textos de tela em português brasileiro.
- **Rule em dia**: mudança de comportamento num módulo vem com a linha correspondente em
  `.claude/rules/<módulo>.md`.

## Não reportar

- O que o CI já cobra: suítes de teste, zizmor, coerência de `?v=`, lista branca dos
  campos públicos, teste de fumaça das páginas.
- Arquivos de dados gerados pelos workflows: `*-index.json`, `despesas/dados/**`,
  `favorecidos/**`, `precos/espelho/**`, `precos/dados/**`, `bases-atualizacao.json`,
  `novidades.json` e semelhantes.
- Pedidos de abstração, tipagem ou reorganização em código de uso único, e "melhorias"
  em trechos que o diff não tocou.

## Limite

No máximo cinco **Nits** por revisão.
