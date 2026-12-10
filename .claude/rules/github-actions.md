---
paths:
  - ".github/**"
---

# Secrets do GitHub Actions

| Secret | Descrição |
|---|---|
| `ANTHROPIC_API_KEY` | API do Claude (ordem-do-dia) |
| `GMAIL_USER` | Conta Gmail remetente (ordem-do-dia) |
| `GMAIL_APP_PASSWORD` | App Password de 16 dígitos (ordem-do-dia) |
| `GMAIL_TO` | Destinatário(s) do briefing (ordem-do-dia; fallback do briefing de despesas) |
| `DESPESAS_BRIEFING_TO` | Destinatário(s) do briefing semanal de despesas — assessores (opcional; cai em `GMAIL_TO`) |
| `GOOGLE_OAUTH_TOKEN` | JSON do token OAuth Drive+Sheets, gerado por `setup_oauth.py` (respostas-executivo) |
| `SHEET_ID` | ID da planilha de controle (respostas-executivo) |
| `DRIVE_FOLDER_ID` | ID da pasta-raiz no Drive (respostas-executivo) |
| `DOM_SHEET_ID` | ID da planilha dedicada do Monitor do Diário Oficial (reusa `GOOGLE_OAUTH_TOKEN`) |
| `DOM_BRIEFING_TO` | Destinatário(s) do e-mail diário do DOM — assessores (opcional; cai em `DESPESAS_BRIEFING_TO`) |
| `RESPOSTAS_EMAIL_TO` | Destinatário(s) do resumo de respostas do Executivo — assessores (fallback de `DOM_BRIEFING_TO`/`DESPESAS_BRIEFING_TO`; cai em `GMAIL_TO`) |
| `HEALTHCHECK_ALERTA_URL` | URL de ping de um check do healthchecks.io (período 1 dia, tolerância 36 h) — vigia externo do `alerta-falhas.yml`; **opcional**: sem ele o passo não faz nada |
| `CONSULTA_WORKER_URL` / `CONSULTA_ADMIN_TOKEN` | Worker Cloudflare da escuta pública (`consulta/apurar.py`) — **sem workflow ainda**; `CONSULTA_EMAIL_TO` opcional |

# Camada comum Python (`comum/`)

`comum/http.py` (GET com retry — cada crawler passa o SEU User-Agent em `headers`; não
unificar sem testar cada fonte), `comum/formato.py` (`sem_acento` com `forma`/`caixa`,
`brl`, `compacto`, `fator`), `comum/saida.py` (`configurar_stdio`) e `comum/escrita.py`
(gravação atômica). Scripts entram com `sys.path.append(<raiz>)` após `import sys`. Testes em
`comum/tests` rodam no `despesas.yml` e no `testes.yml`. Envio de e-mail (5 cópias SMTP) ficou fora da
consolidação de 2026-09: mudar exige testar envio real.

# Padrões dos workflows

Os workflows de base (`despesas`, `legis`, `proposituras`, `respostas-executivo`,
`indicadores`, `endividamento`, `benchmark-despesas`, `precos` — este com irmão
`precos-backfill` de disparo manual) commitam pela composite action
**`.github/actions/commitar`** (entradas `caminhos`, `mensagem`, `sem-mudancas`, `com-data`), que
faz `git add`/`commit` e, antes do `push`, **`git pull --rebase --autostash` com 3 tentativas**.
Usam `actions/checkout` (pinado por SHA, ver "Endurecimento") **sem `fetch-depth`** (histórico raso, 1 commit — o pull traz só o que
falta). Não há `concurrency:` geral: os workflows tocam arquivos distintos e o rebase resolve a
corrida; a exceção é o par `precos`/`precos-backfill`, que escreve o mesmo `precos/espelho` e por
isso divide o grupo `concurrency: precos-espelho`. Os únicos gatilhos `on: push` são de
verificação (`testes.yml`, `zizmor.yml`) e não commitam; os pushes de dados dos crons usam o
`GITHUB_TOKEN`, que não dispara workflow — ninguém precisa de `[skip ci]`.

**`testes.yml` (2026-10)** roda em PR e push no master que toquem código: as suítes em passos
separados (`despesas/tests`+`comum/tests`, `precos/tests`, `proposituras/tests`, `regimento/tests`
— dourado do Regimento e Lei Orgânica, desde 2026-10 — e o `unittest` de `respostas-executivo` — os
módulos `crawler`/`export` colidem num mesmo pytest) e
`.github/scripts/checar_versoes.py`, que falha se um `.js`/`.css` local carregado por HTML não
tiver `?v=` ou se a mesma URL aparecer com versões diferentes entre páginas, e
`.github/scripts/checar_publicos.py` (2026-10), que falha se um JSON publicado tiver campo fora da
lista branca do export da base (roda também no `bases-atualizacao.yml`, depois da guarda de
frescor). Suíte nova entra como passo novo lá. Job à parte **`fumaca`** (2026-12):
`.github/scripts/fumaca_site.py` serve a raiz por `http.server` e abre cada `*.html` no Chrome da
imagem do runner (`FUMACA_CANAL=chrome`; Playwright fixado em `.github/scripts/requirements-fumaca.txt`,
sem baixar navegador); reprova exceção de JavaScript, arquivo LOCAL com 4xx/5xx e `console.error` do
próprio site — recurso externo (CDN, API) fora do ar é só aviso. Localmente:
`python .github/scripts/fumaca_site.py [pagina.html]`. Página nova na raiz entra sozinha.

Consequências a respeitar ao mexer neles:
- **Nunca fazer dois workflows escreverem o mesmo arquivo** (fora do par serializado acima). Os
  crons se sobrepõem (segunda: legis 07:17, proposituras 07:37, despesas 07:41, respostas 08:31
  UTC; domingo: precos 10:07 por até 3 h, atravessando o `bases-atualizacao` das 12:00) e cada um
  leva dezenas de minutos. Até 2026-09 não havia rebase e o push perdedor era rejeitado ("fetch
  first"): num cron diário custava um dia; no semanal de Preços custou **4 semanas seguidas**
  (17/08–06/09, base congelada em 10/08). Com o rebase a corrida é inofensiva **porque os arquivos
  são distintos**; um arquivo compartilhado vira conflito de rebase e a action falha de propósito
  (nunca `--force`).
- **Todo índice é gravado de forma atômica** por `comum/escrita.py` (`gravar_json`/`gravar_bytes`:
  temporário `.tmp-*` na mesma pasta + `os.replace`; `.tmp-*` está no `.gitignore`). Motivo: o
  timeout de passo corta o processo no meio (Preços faz isso de propósito) e um `open(..., "w")`
  interrompido deixaria arquivo truncado que o `if: always()` commitaria. `gravar_json_se_mudou`
  ignora `atualizado_em` para os dossiês de favorecidos e a árvore não virarem diff diário sem
  dado novo (eram 290 arquivos/dia).
- **Quem precisa de `git log` precisa de `fetch-depth: 0` explícito.** É o caso de
  `bases-atualizacao.yml` (cron 12:00 UTC, fora do bloco 04:00–08:30), que gera
  `bases-atualizacao.json` com a data real de cada base — ver `.claude/rules/site-frontend.md`.
- O Pages publica **direto do branch `master`, raiz** (não há workflow de deploy), então qualquer
  arquivo commitado na raiz é servido assim que o commit chega.
- **Guarda que aborta o commit sai com `exit 1`, nunca `exit 0`.** Com `exit 0` o job fica verde e
  a base para em silêncio — foi assim que Proposituras ficou 2 meses congelada sem ninguém notar
  (ver `.claude/rules/proposituras.md`). Corrigido em despesas, endividamento, indicadores,
  proposituras e respostas-executivo em 2026-08; legis ganhou guarda de volume (≥ 3.000) e o
  crawler passou a sair 1 quando toda chamada falha, em 2026-09.
- **O horário do cron é o pedido, não o real.** Medido em set–dez/2026: o `schedule` começa com
  horas de atraso (Despesas, cron 07:41 UTC: mediana de 5,1 h em setembro, 8,6 h em novembro,
  pico de 21,3 h em dezembro) e a ordem entre os workflows não é garantida — os horários citados
  acima e o "bloco 04:00–08:30" são os agendados. Nada pode depender de "roda antes de X" nem de
  "roda no dia D em UTC": o briefing de segunda testa o dia em `America/Sao_Paulo` (2026-12) e
  ainda é pulado se o atraso passar de ~19 h.
- **Falha vira issue.** `alerta-falhas.yml` (diário, 21:30 UTC) abre ou comenta uma issue `[falha] <workflow>` para cada workflow que falhou nas últimas 72 h (`.github/scripts/alerta_falhas.py`, `--dry-run` local; eram 25 h até 2026-12, e o atraso do cron abria vãos maiores que isso — runs já citadas não se repetem). Feche a issue depois de corrigir; enquanto aberta, falhas novas entram como comentário. Antes disso nada avisava: o Briefing ficou 16 execuções vermelho (ago–out/2026).
- **Falha parcial não pode ficar verde.** O crawler de despesas (2026-09) sai **2** quando
  alguma partição (estágio × mês) não foi atualizada (resposta inválida/suspeita) e 1 quando
  nada funcionou; o `despesas.yml` publica o que ficou íntegro, escreve a lista no
  `GITHUB_STEP_SUMMARY` e termina vermelho num passo final. A guarda de publicação é o
  `despesas/verificar.py` (cobertura por partição, conservação, manifestos × arquivos, ranking ×
  dossiês), não mais só o "total > R$ 4 bi".
- **`.sqlite` em cache do Actions só é seguro se o crawl reconstruir o histórico sozinho.** O
  GitHub apaga cache sem acesso há 7 dias; cron semanal fica na corda bamba. Antes de mexer,
  conferir as duas propriedades juntas: *banco fora do git?* e *crawl limitado a um ano?* Se sim e
  sim, um despejo de cache congela a base para sempre. Hoje: despesas/endividamento/indicadores
  chamam o crawler sem `--ano` (autocuram), legis versiona o `.sqlite`, e proposituras ganhou um
  passo explícito de recarga quando o banco vem parcial.

# Endurecimento (2026-09)

- **Toda ação externa é pinada por SHA** com a versão em comentário
  (`uses: actions/checkout@3d3c42e… # v7.0.1`). As versões em uso são as dos próprios workflows —
  não listar aqui, que fica velho: o Dependabot propõe as novas uma vez por mês, num PR só (ver
  `.github/dependabot.yml` abaixo; o 1º foi o #71, em 2026-12). Para atualizar à mão:
  `gh api repos/<dono>/<ação>/git/ref/tags/<tag> --jq .object.sha` (se `type` for `tag`, resolver
  o objeto de tag para o commit) e trocar SHA + comentário juntos.
- **Travas do repositório (2026-12, nas configurações do GitHub, não em arquivo):** ruleset
  "master: sem force-push nem exclusão" (`non_fast_forward` + `deletion`, sem exceções — um
  `git push --force` no master é recusado; a `commitar` nunca usou force), exigência de SHA
  completo em toda ação externa (`sha_pinning_required`; o Pages legado continuou publicando),
  alertas e **atualizações de segurança do Dependabot** (PR automático só quando um pacote fixado
  tem falha conhecida) e **CodeQL na configuração padrão** (Python, JavaScript e workflows).
- **`.github/dependabot.yml` (2026-12):** atualização de versão só das ações, 1×/mês, num PR
  agrupado, com espera de 7 dias; troca SHA e comentário juntos. Não alcança os `version:` do uv e
  do zizmor (à mão). pip fica fora: os `requirements.txt` só mudam com motivo.
- **`UV_EXCLUDE_NEWER: "7 days"`** no `env` dos 12 workflows que instalam dependências (testado no
  uv 0.12.10: aceita duração relativa e os 12 `requirements.txt` resolvem): dependência indireta
  publicada há menos de 7 dias não entra. **Consequência:** um pin novo (`==`) em versão com menos
  de 7 dias **falha a instalação** — num PR de correção urgente, esperar ou tirar a variável naquele
  workflow, conscientemente.
- **Integridade de CDN:** ECharts (`comum.js`) e Chart.js (`precos.html`, do cdnjs desde 2026-12 —
  o `.min.js` do jsDelivr era gerado na hora, sem conteúdo fixo) carregam com `integrity`; o
  sqlite-wasm do Explorador confere por `fetch(…, { integrity })`. **PDF.js não tem**: entra por
  `import()`, que não aceita SRI (exigiria o mesmo truque de Blob para o módulo e o worker).
- **`zizmor.yml`** audita `.github/**` em PR, push no master, toda segunda e sob demanda
  (`min-confidence: medium`; config em `.github/zizmor.yml`). Um `uses:` que volte a tag móvel
  falha o job. Localmente: `pip install zizmor` e `zizmor --min-confidence medium .`.
  Os workflows que fazem push precisam do token persistido pelo checkout (achado `artipacked`
  de confiança baixa — por isso a mínima é `medium`); os dois que não fazem push
  (`diario-oficial`, `ordem-do-dia`) usam `persist-credentials: false`.
- **Dependências via uv** (`astral-sh/setup-uv` com versão fixa + `uv pip install --system`),
  cache pelo hash do `requirements.txt` do módulo. A convenção local "sem virtualenv" não muda:
  `--system` instala no Python do `setup-python`.
- **`PYTHONUTF8=1`** no nível do workflow (é o padrão do Python 3.15, out/2026). No runner Linux
  o locale já era UTF-8, então o efeito prático é blindar `open()` sem `encoding=` contra
  mudança de imagem; a migração para 3.15 continua pendente de teste com `3.15-dev`.

# Comandos úteis

```bash
# Disparar workflow no GitHub
gh workflow run "Briefing Ordem do Dia" --repo derosisjr/Playground
```
