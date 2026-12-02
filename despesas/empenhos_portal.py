#!/usr/bin/env python3
"""
Histórico dos empenhos — espelho da consulta "Empenhos e Favorecidos" do portal
================================================================================

A API de dados abertos (`json_empenhos`, a fonte do crawler) NÃO traz o histórico
do empenho — o texto livre que diz o que foi contratado. Conferido em 2026-12-02:
os três endpoints da base devolvem só os campos que o crawler já guarda, e nenhuma
das outras operações de despesa do `transparencia.asmx` tem o campo. O histórico só
existe na grade da consulta web (`consultas/despesas/empenhos.aspx`), junto com
três colunas que a API também não tem: processo, procedimento licitatório e unidade
orçamentária (a secretaria).

Este script reproduz o que o navegador faz na página (ASP.NET WebForms + grade
DevExpress), só com `requests`: GET da página → POST "Aplicar" (entidade + datas) →
POST do botão de exportar `.csv`. Uma entidade e um mês por vez:
- o ano inteiro de uma vez estoura o tempo do portal (504 depois de 110 s);
- "Todas as Entidades" não traz a coluna da entidade, e o nº do empenho se repete
  entre elas.

Conferido em set e out/2026: a grade tem exatamente as linhas da API (2.360 e 2.129
na Prefeitura; todos os números de empenho batem). Cada DOCUMENTO tem o seu
histórico — o original, o reforço e a anulação ("cancelamento para correção de
saldo…") —, por isso o espelho guarda uma linha por documento, não por empenho.

**A grade mistura a entidade-demonstração da Portal TP dentro de "Prefeitura
Municipal de Santos"** (dados de Porto Velho/RO: 6.760 documentos de jan a out/2025,
R$ 77 mi só em abr/2025), sem coluna que os distinga — na API eles vêm rotulados
"PREFEITURA MUNICIPAL DEMONSTRAÇÃO" e o crawler os descarta. Por isso o espelho só
guarda a linha que tem par na API da mesma unidade gestora (nº, data e valor):
conferido em jan, abr e out/2025, o que sobra é exatamente a demonstração.

Saída: `despesas/empenhos-portal/AAAA-MM.json` (versionado, entrada do export, como
`despesas/contratos/`). Só regrava quando o conteúdo muda; entidade que falha mantém
o bloco anterior. Falha aqui não derruba o pipeline (o workflow trata como aviso).

Uso:
    python despesas/empenhos_portal.py              # meses sem arquivo + os 3 mais recentes
    python despesas/empenhos_portal.py --todos      # rebaixa todos os meses da base
    python despesas/empenhos_portal.py --ano 2026 --mes 10
    python despesas/empenhos_portal.py --dry-run    # mostra sem gravar
"""

import argparse
import calendar
import collections
import csv
import html
import io
import json
import os
import re
import sys
import time
from datetime import date, datetime, timezone

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # raiz do repo: comum/
from comum import http  # noqa: E402
from comum.escrita import gravar_json_se_mudou  # noqa: E402
from comum.formato import sem_acento  # noqa: E402
from comum.saida import configurar_stdio  # noqa: E402

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import crawler  # noqa: E402
from crawler import numero_documento  # noqa: E402

configurar_stdio()

PAGINA = "https://santos-sp.portaltp.com.br/consultas/despesas/empenhos.aspx"
HEADERS = {"User-Agent": "GabineteSantos/1.0 (+https://github.com/derosisjr/Playground)"}
AQUI = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(AQUI, "empenhos-portal")
ANO_INICIAL = 2025        # mesmo da base (crawler/export)
RECENTES = 3              # meses já baixados que são rebaixados a cada execução
PAUSA = 2.0               # cortesia entre exportações (s) — cada uma custa 5–60 s ao portal
VERSAO = 1
CAMPOS = ["data", "empenho", "valor", "historico", "processo", "procedimento", "unidade_orcamentaria"]

# Entidade como a caixa de seleção da página escreve (sem acento, maiúsculas, sem
# pontuação) → `unidade_gestora` como a API escreve (a chave do resto da base).
# Conferido por contagem de linhas, entidade a entidade, em set/2026. Entidade que
# aparecer na página e não estiver aqui é avisada e pulada — nunca adivinhada.
ENTIDADES = {
    "PREFEITURA MUNICIPAL DE SANTOS": "PREFEITURA MUNICIPAL DE SANTOS",
    "FUNDACAO ARQUIVO E MEMORIA DE SANTOS": "FUNDACAO ARQUIVO E MEMORIA DE SANTOS",
    "FUNDACAO PARQUE TECNOLOGICO DE SANTOS": "FUNDACAO PARQUE TECNOLOGICO DE SANTOS",
    "FUNDACAO PRO ESPORTE DE SANTOS": "FUNDACAO PRO-ESPORTE DE SANTOS",
    "CAIXA DE ASSISTENCIA AO SERVIDOR PUBLICO MUNICIPAL DE SANTOS":
        "CAIXA DE ASSIST. AO SERV.PÚBL. MUNIC. DE SANTOS",
    "INSTITUTO DE PREVIDENCIA SOCIAL DOS SERVIDORES PUBLICOS MUNICIPAIS DE SANTOS":
        "INSTITUTO DE PREVIDENCIA SOCIAL DOS SERVIDORES PUBLICOS MUNICIPAIS DE SANTOS",
}
IGNORAR = {"TODOS"}       # "Todas as Entidades": sem coluna de entidade no arquivo

# cabeçalho do CSV → campo do espelho (as demais colunas a API já entrega)
COLUNAS = {"Data": "data", "Empenho": "empenho", "Valor": "valor", "Valor Anulado": "anulado",
           "Histórico": "historico", "Processo": "processo",
           "Detalhe - Procedimento Licitatório": "procedimento",
           "Detalhe - Unidade Orçamentária": "unidade_orcamentaria"}
SEM_DADOS = "não houve informações"          # texto do arquivo quando o período é vazio
ITEM_CSV = "2i4"                             # posição do ".csv" no menu de exportação da grade


class RespostaInesperada(Exception):
    """A página ou o arquivo não vieram no formato conhecido — nada é gravado."""


# ── Leitura da página (WebForms) ──────────────────────────────────────────────
def chave_entidade(nome: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", sem_acento(nome or "").upper()).split())


def campos_ocultos(pagina: str) -> dict:
    """__VIEWSTATE, __EVENTVALIDATION etc. — obrigatórios em todo POST da página."""
    campos = {}
    for tag in re.findall(r"<input\b[^>]*>", pagina):
        if 'type="hidden"' not in tag:
            continue
        nome = re.search(r'\bname="([^"]*)"', tag)
        valor = re.search(r'\bvalue="([^"]*)"', tag)
        if nome and nome.group(1).startswith("__"):
            campos[nome.group(1)] = html.unescape(valor.group(1)) if valor else ""
    faltam = [c for c in ("__VIEWSTATE", "__EVENTVALIDATION") if c not in campos]
    if faltam:
        raise RespostaInesperada(f"página sem {faltam}")
    return campos


def entidades_da_pagina(pagina: str) -> list[tuple[str, str]]:
    """[(id, nome)] da caixa de seleção de entidades, na ordem da página."""
    m = re.search(r"cbxEntidades.{0,6000}?'itemsInfo':\[(.*?)\]", pagina, re.S)
    if not m:
        raise RespostaInesperada("caixa de entidades não encontrada na página")
    return [(v, html.unescape(t)) for v, t in
            re.findall(r"\{'value':'([^']*)','text':'([^']*)'\}", m.group(1))]


def estado_grade(pagina: str) -> tuple[list[str], str, int | None]:
    """(chaves, callbackState, nº de itens) da grade — o estado que o navegador devolve."""
    m = re.search(r"'uniqueID':'ctl00\$containerCorpo\$grdData','stateObject':\{'focusedRow':[^,]*,"
                  r"'keys':\[([^\]]*)\],'callbackState':'([^']*)'", pagina)
    if not m:
        raise RespostaInesperada("estado da grade não encontrado na página")
    itens = re.search(r"'itemCount':(\d+)", pagina)
    return re.findall(r"'([^']*)'", m.group(1)), m.group(2), int(itens.group(1)) if itens else None


def _estado_data(dia: date) -> str:
    ms = int(datetime(dia.year, dia.month, dia.day, tzinfo=timezone.utc).timestamp() * 1000)
    return json.dumps({"rawValue": str(ms), "useMinDateInsteadOfNull": False}, separators=(",", ":"))


def _formulario(pagina: str, entidade: tuple[str, str], ini: date, fim: date) -> dict:
    return {
        **campos_ocultos(pagina),
        "ctl00$containerCorpo$cbxEntidades": entidade[1],
        "ctl00$containerCorpo$cbxEntidades$L": entidade[0],
        "ctl00_containerCorpo_cbxEntidades_VI": entidade[0],
        "ctl00$containerCorpo$edtDataIni$State": _estado_data(ini),
        "ctl00$containerCorpo$edtDataIni": ini.strftime("%d/%m/%Y"),
        "ctl00$containerCorpo$edtDataFim$State": _estado_data(fim),
        "ctl00$containerCorpo$edtDataFim": fim.strftime("%d/%m/%Y"),
    }


# ── HTTP ──────────────────────────────────────────────────────────────────────
def _post(dados: dict, timeout: int, tentativas: int = 2):
    ultimo = None
    for i in range(tentativas):
        try:
            r = http.sessao().post(PAGINA, data=dados, headers=HEADERS, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001 — rede/5xx: tenta de novo, depois sobe
            ultimo = e
            if i < tentativas - 1:
                print(f"  Aviso: falha HTTP ({str(e)[:120]}); nova tentativa em 15 s...", file=sys.stderr)
                time.sleep(15)
    raise ultimo


def abrir_pagina() -> str:
    return http.get(PAGINA, tentativas=3, passo=10, timeout=120, headers=HEADERS).text


def baixar_csv(pagina: str, entidade: tuple[str, str], ano: int, mes: int) -> tuple[str, int | None, str]:
    """Aplica o filtro (entidade, mês) e exporta a grade em CSV.
    Devolve (texto do CSV, nº de itens que a grade anunciou, página depois do filtro)."""
    ini, fim = date(ano, mes, 1), date(ano, mes, calendar.monthrange(ano, mes)[1])
    r = _post({**_formulario(pagina, entidade, ini, fim), "__EVENTTARGET": "", "__EVENTARGUMENT": "",
               "ctl00$containerCorpo$btnAplicFiltro": "Aplicar"}, timeout=180)
    pagina = r.text
    chaves, callback, itens = estado_grade(pagina)
    estado = {"focusedRow": 0, "keys": chaves, "callbackState": callback, "groupLevelState": {},
              "lastMultiSelectIndex": -1, "selection": "",
              "toolbar": json.dumps({"clicked": [0, ITEM_CSV]}, separators=(",", ":"))}
    r = _post({**_formulario(pagina, entidade, ini, fim),
               "__EVENTTARGET": "ctl00$containerCorpo$grdData", "__EVENTARGUMENT": "7|TOOLBAR0|",
               "ctl00$containerCorpo$grdData": json.dumps(estado, separators=(",", ":"))}, timeout=420)
    if "csv" not in (r.headers.get("content-type") or "").lower():
        raise RespostaInesperada(f"exportação não devolveu CSV ({r.headers.get('content-type')})")
    return r.content.decode("utf-8-sig"), itens, pagina


# ── CSV → linhas do espelho ───────────────────────────────────────────────────
def valor_br(s: str) -> float | None:
    """'R$ 8.000,00' → 8000.0; '-R$ 6.400,00' → -6400.0; vazio → None."""
    s = (s or "").replace("R$", "").replace("\xa0", "").replace(" ", "")
    if not s:
        return None
    return round(float(s.replace(".", "").replace(",", ".")), 2)


def _texto(s: str) -> str:
    return " ".join((s or "").split())      # o histórico vem com quebras e espaços dobrados


def ler_csv(texto: str, entidade: str, ano: int, mes: int) -> list[list]:
    """Valida o cabeçalho do relatório (entidade e período pedidos) e devolve as linhas
    em `CAMPOS`, ordenadas pelo conteúdo. Anulação fica com o valor negativo."""
    ini = date(ano, mes, 1).strftime("%d/%m/%Y")
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1]).strftime("%d/%m/%Y")
    cabecalho = texto[:2000]
    for rotulo, esperado in (("Entidade", entidade), ("Data Inicial", ini), ("Data Final", fim)):
        m = re.search(rf"^{rotulo}: (.*)$", cabecalho, re.M)
        if not m or m.group(1).strip() != esperado:
            raise RespostaInesperada(f"relatório com {rotulo} = {m.group(1).strip() if m else None!r}; "
                                     f"pedido {esperado!r}")
    m = re.search(r"^Data;.*$", texto, re.M)
    if not m:
        if SEM_DADOS in texto:
            return []
        raise RespostaInesperada("CSV sem a linha de cabeçalho das colunas")
    leitor = csv.reader(io.StringIO(texto[m.start():]), delimiter=";")
    colunas = next(leitor)
    faltam = [c for c in COLUNAS if c not in colunas]
    if faltam:
        raise RespostaInesperada(f"CSV sem as colunas {faltam}")
    pos = {campo: colunas.index(c) for c, campo in COLUNAS.items()}
    linhas = []
    for n, r in enumerate(leitor, 2):
        if not r or r == [""]:
            continue
        if len(r) != len(colunas):
            raise RespostaInesperada(f"linha {n} com {len(r)} colunas (esperado {len(colunas)})")
        try:
            dia = datetime.strptime(r[pos["data"]].strip(), "%d/%m/%Y").date().isoformat()
            valor = valor_br(r[pos["valor"]])
            if valor is None:
                valor = valor_br(r[pos["anulado"]])
        except ValueError as e:
            raise RespostaInesperada(f"linha {n}: {e}") from e
        linhas.append([dia, numero_documento(r[pos["empenho"]].strip()), valor if valor is not None else 0.0,
                       _texto(r[pos["historico"]]), _texto(r[pos["processo"]]),
                       _texto(r[pos["procedimento"]]), _texto(r[pos["unidade_orcamentaria"]])])
    linhas.sort(key=lambda x: (x[1], x[0], x[2], *x[3:]))
    return linhas


# ── Só o que a API de Santos tem (a grade mistura a entidade-demonstração) ────
def documentos_api(ano: int, mes: int) -> dict:
    """{unidade gestora: Counter((nº, data, valor))} dos empenhos do mês na API, já sem a
    entidade-demonstração (`crawler.normalizar` a descarta)."""
    itens, _ = crawler.normalizar("empenhos", ano, mes, crawler.baixar_bruto("empenhos", ano, mes))
    por_ug: dict = collections.defaultdict(collections.Counter)
    for i in itens:
        por_ug[i["unidade_gestora"]][(i["empenho"], i["data"], i["valor"])] += 1
    return por_ug


def so_da_api(linhas: list[list], api: collections.Counter) -> tuple[list[list], int]:
    """Mantém as linhas da grade que têm par na API (nº, data, valor), uma para cada
    documento da API. Devolve (linhas mantidas, quantas ficaram de fora)."""
    resto, fica = collections.Counter(api), []
    for l in linhas:
        k = (l[1], l[0], l[2])
        if resto[k] > 0:
            resto[k] -= 1
            fica.append(l)
    return fica, len(linhas) - len(fica)


# ── Espelho ───────────────────────────────────────────────────────────────────
def caminho_mes(ano: int, mes: int, diretorio: str = DIR) -> str:
    return os.path.join(diretorio, f"{ano}-{mes:02d}.json")


def ler_mes(ano: int, mes: int, diretorio: str = DIR) -> dict:
    try:
        with open(caminho_mes(ano, mes, diretorio), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("entidades"), dict) else {}
    except (OSError, ValueError):
        return {}


def meses_alvo(diretorio: str, todos: bool, hoje: date) -> list[tuple[int, int]]:
    """Do 1º mês da base ao corrente. Sem --todos: os que ainda não têm arquivo + os
    RECENTES mais novos (o histórico não muda, mas o mês recebe documentos novos)."""
    meses = [(a, m) for a in range(ANO_INICIAL, hoje.year + 1) for m in range(1, 13)
             if (a, m) <= (hoje.year, hoje.month)]
    if todos:
        return meses
    com = [k for k in meses if os.path.exists(caminho_mes(*k, diretorio))]
    sem = [k for k in meses if k not in com]
    return sorted(set(sem) | set(com[-RECENTES:]))


def coletar_mes(pagina: str, entidades: list[tuple[str, str]], ano: int, mes: int,
                anterior: dict) -> tuple[dict, str, list[str]]:
    """Baixa o mês em todas as entidades conhecidas. Devolve (documento do mês, página
    mais recente, mensagens). Entidade que falha mantém o bloco do arquivo anterior."""
    blocos, msgs = dict(anterior.get("entidades") or {}), []
    doc_anterior = {"versao": VERSAO, "ano": ano, "mes": mes, "campos": CAMPOS,
                    "entidades": dict(sorted(blocos.items()))}
    try:
        api = documentos_api(ano, mes)
    except Exception as e:  # noqa: BLE001 — sem a API não dá para separar a demonstração
        return doc_anterior, pagina, [f"falha na API do mês ({type(e).__name__}: {str(e)[:120]}) — mantido o anterior"]
    for ident, nome in entidades:
        if ident in IGNORAR:
            continue
        ug = ENTIDADES.get(chave_entidade(nome))
        if not ug:
            msgs.append(f"entidade desconhecida na página, pulada: {nome!r}")
            continue
        try:
            texto, itens, pagina = baixar_csv(pagina, (ident, nome), ano, mes)
            linhas = ler_csv(texto, nome, ano, mes)
            if itens is not None and itens != len(linhas):
                raise RespostaInesperada(f"a grade anunciou {itens} itens e o arquivo trouxe {len(linhas)}")
            linhas, fora = so_da_api(linhas, api.get(ug) or collections.Counter())
            if fora and not linhas and api.get(ug):
                raise RespostaInesperada(f"nenhum dos {fora} documentos da grade casa com a API")
            if fora:
                msgs.append(f"{ug}: {fora} documento(s) da grade sem par na API, fora do espelho "
                            f"(entidade-demonstração misturada pelo portal)")
        except Exception as e:  # noqa: BLE001 — portal instável não derruba as demais entidades
            msgs.append(f"{ug}: falha ({type(e).__name__}: {str(e)[:160]}) — mantido o anterior")
            continue
        finally:
            time.sleep(PAUSA)
        if linhas:
            blocos[ug] = linhas
        else:
            blocos.pop(ug, None)
    doc = {"versao": VERSAO, "ano": ano, "mes": mes, "campos": CAMPOS,
           "entidades": dict(sorted(blocos.items()))}
    return doc, pagina, msgs


def main():
    p = argparse.ArgumentParser(description="Espelho da consulta de empenhos do portal (histórico do empenho)")
    p.add_argument("--todos", action="store_true", help="Rebaixa todos os meses (padrão: faltantes + recentes).")
    p.add_argument("--ano", type=int, help="Só este ano (com --mes: só este mês).")
    p.add_argument("--mes", type=int, help="Só este mês (exige --ano).")
    p.add_argument("--dry-run", action="store_true", help="Baixa e mostra; não grava.")
    p.add_argument("--dir", default=DIR, help="Diretório do espelho (padrão: despesas/empenhos-portal).")
    args = p.parse_args()
    if args.mes and not args.ano:
        p.error("--mes exige --ano")
    hoje = date.today()
    alvo = meses_alvo(args.dir, args.todos or bool(args.ano), hoje)
    if args.ano:
        alvo = [(a, m) for a, m in alvo if a == args.ano and (not args.mes or m == args.mes)]
    print(f"Empenhos do portal: {len(alvo)} mês(es) a baixar "
          f"({', '.join(f'{a}-{m:02d}' for a, m in alvo)})", file=sys.stderr)
    if not alvo:
        return
    pagina = abrir_pagina()
    entidades = entidades_da_pagina(pagina)
    falhas = gravados = 0
    for ano, mes in alvo:
        doc, pagina, msgs = coletar_mes(pagina, entidades, ano, mes, ler_mes(ano, mes, args.dir))
        n = sum(len(v) for v in doc["entidades"].values())
        falhas += sum(1 for m in msgs if "falha" in m)
        situacao = "dry-run"
        if not args.dry_run:
            if not doc["entidades"] and not os.path.exists(caminho_mes(ano, mes, args.dir)):
                situacao = "vazio, não gravado"      # mês sem documento ou tudo falhou: tenta de novo amanhã
            elif gravar_json_se_mudou(caminho_mes(ano, mes, args.dir), doc, ignorar=(), separators=(",", ":")):
                situacao, gravados = "gravado", gravados + 1
            else:
                situacao = "sem mudança"
        print(f"  {ano}-{mes:02d}: {n} documentos em {len(doc['entidades'])} entidades ({situacao})",
              file=sys.stderr)
        for m in msgs:
            print("    " + m, file=sys.stderr)
    print(f"Espelho: {gravados} arquivo(s) gravado(s), {falhas} falha(s).", file=sys.stderr)
    if falhas:
        sys.exit(2)


if __name__ == "__main__":
    main()
