"""Histórico dos empenhos (2026-12): a API não traz o campo; ele vem do CSV da consulta web
(`empenhos_portal.py`) e o export o casa com os documentos da base. Sem rede: o CSV e a
página são amostras no formato real, colhidas em 2026-12-02."""
import json
import random
from datetime import date

import pytest

import empenhos_portal as ep
import export
from test_export import add, db

UG = "PREFEITURA MUNICIPAL DE SANTOS"
CSV = """PORTAL DA TRANSPARÊNCIA
PREFEITURA MUNICIPAL DE SANTOS
Empenhos e Favorecidos
Relatório gerado em 02/12/2026 09:33
Filtros utilizados:
Entidade: Prefeitura Municipal de Santos
Data Inicial: 01/10/2026
Data Final: 31/10/2026

Data;Processo;Empenho;Histórico;Favorecido;CPF/CNPJ;Valor;Valor Anulado;Categoria Econômica;Grupo Natureza da Despesa;Elemento da Despesa;Detalhe - Função;Detalhe - Subfunção;Detalhe - Fonte de Recursos;Detalhe - Procedimento Licitatório;Detalhe - Unidade Orçamentária
29/10/2026;018226-81/2024;00017479/2026;"14/ARP Nº 776625/2025 - SEDUC // FORNECIMENTO DE HORTIFRUTIGRANJEIROS;  PREG. ELETR. 14022/2024
AQUISIÇÃO PARCELADA";ACME LTDA;12.345.678/0001-90;R$ 380.000,00;;;33000000000 - OUTRAS DESPESAS CORRENTES;33903007000 - GÊNEROS;12 - EDUCAÇÃO;306 - ALIMENTAÇÃO;01-1100000 - GERAL;Pregão Eletrônico;14 - SECRETARIA DE EDUCAÇÃO
29/10/2026;018226-81/2024;00017479/2026;REFORÇO DO SALDO EMPENHO, POR VALOR ERRONEAMENTE EMPENHADO A MENOR ;ACME LTDA;12.345.678/0001-90;R$ 40.000,00;;;33000000000 - OUTRAS DESPESAS CORRENTES;33903007000 - GÊNEROS;12 - EDUCAÇÃO;306 - ALIMENTAÇÃO;01-1100000 - GERAL;Pregão Eletrônico;14 - SECRETARIA DE EDUCAÇÃO
29/10/2026;032339-15/2024;00017201/2026;cancelamento para correção de saldo, à pedido da SECOMED-SMS;FARMA SA;98.765.432/0001-10;;-R$ 6.400,00;;33000000000 - OUTRAS DESPESAS CORRENTES;33903009000 - MEDICAMENTOS;10 - SAÚDE;303 - SUPORTE;01-1100000 - GERAL;Pregão Eletrônico;15 - SECRETARIA DE SAÚDE
28/10/2026;032339-15/2024;00017201/2026;FUROSEMIDA 40MG - ARP 723124/2026;FARMA SA;98.765.432/0001-10;R$ 6.400,00;;;33000000000 - OUTRAS DESPESAS CORRENTES;33903009000 - MEDICAMENTOS;10 - SAÚDE;303 - SUPORTE;01-1100000 - GERAL;Pregão Eletrônico;15 - SECRETARIA DE SAÚDE
"""
ENT = "Prefeitura Municipal de Santos"


def test_csv_vira_linhas_por_documento():
    linhas = ep.ler_csv(CSV, ENT, 2026, 10)
    assert [dict(zip(ep.CAMPOS, l)) for l in linhas][0] == {
        "data": "2026-10-28", "empenho": "0017201/2026", "valor": 6400.0,   # nº na largura da base
        "historico": "FUROSEMIDA 40MG - ARP 723124/2026", "processo": "032339-15/2024",
        "procedimento": "Pregão Eletrônico", "unidade_orcamentaria": "15 - SECRETARIA DE SAÚDE"}
    assert [(l[1], l[2]) for l in linhas] == [("0017201/2026", 6400.0), ("0017201/2026", -6400.0),
                                              ("0017479/2026", 40000.0), ("0017479/2026", 380000.0)]
    # campo entre aspas com quebra de linha e ";" dentro: um documento só, espaços normalizados
    assert linhas[3][3] == ("14/ARP Nº 776625/2025 - SEDUC // FORNECIMENTO DE HORTIFRUTIGRANJEIROS; "
                            "PREG. ELETR. 14022/2024 AQUISIÇÃO PARCELADA")
    assert linhas[1][3].startswith("cancelamento para correção")   # a anulação tem o seu texto


def test_csv_de_outro_periodo_ou_entidade_e_recusado():
    with pytest.raises(ep.RespostaInesperada, match="Data Inicial"):
        ep.ler_csv(CSV, ENT, 2026, 9)          # a página devolveu um mês que não foi o pedido
    with pytest.raises(ep.RespostaInesperada, match="Entidade"):
        ep.ler_csv(CSV, "Fundação Pro Esporte de Santos", 2026, 10)
    with pytest.raises(ep.RespostaInesperada, match="colunas"):
        ep.ler_csv(CSV.replace(";Histórico;", ";Descrição;"), ENT, 2026, 10)
    with pytest.raises(ep.RespostaInesperada, match="colunas"):
        ep.ler_csv(CSV + "linha;quebrada\n", ENT, 2026, 10)


def test_mes_sem_documento_e_vazio_e_nao_erro():
    vazio = CSV.split("\nData;")[0] + ("\nMensagem\nInformamos que, no período consultado, não houve "
                                       "informações disponibilizadas pelo Município.\n")
    assert ep.ler_csv(vazio, ENT, 2026, 10) == []
    with pytest.raises(ep.RespostaInesperada):
        ep.ler_csv(CSV.split("\nData;")[0] + "\n<html>erro</html>", ENT, 2026, 10)


def test_valor_e_entidade():
    assert ep.valor_br("R$ 8.000,00") == 8000.0 and ep.valor_br("-R$ 6.400,00") == -6400.0
    assert ep.valor_br("") is None
    # todas as entidades da página têm a unidade gestora da API; grafia diferente não é adivinhada
    for nome in ("Prefeitura Municipal de Santos", "Fundação Arquivo e Memória de Santos",
                 "Fundação Parque Tecnológico de Santos", "Fundação Pro Esporte de Santos",
                 "Caixa de Assistência ao Servidor Público Municipal de Santos",
                 "Instituto de Previdencia Social dos Servidores Publicos Municipais de Santos"):
        assert ep.chave_entidade(nome) in ep.ENTIDADES
    assert ep.chave_entidade("Câmara Municipal de Santos") not in ep.ENTIDADES


def test_leitura_da_pagina():
    pagina = ('<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="abc&#43;=" />'
              '<input type="hidden" name="__EVENTVALIDATION" id="__EVENTVALIDATION" value="xyz" />'
              '<input type="hidden" name="ctl00_x_VI" value="1" />'
              "ASPx.createControl(dx.BootstrapClientComboBox,'ctl00_containerCorpo_cbxEntidades','',"
              "{'itemsInfo':[{'value':'f39','text':'Prefeitura Municipal de Santos'},"
              "{'value':'TODOS','text':'Todas as Entidades'}]});"
              "{'uniqueID':'ctl00$containerCorpo$grdData','stateObject':{'focusedRow':'',"
              "'keys':['161','162'],'callbackState':'BwkH+/='},'x':{'itemCount':2100}}")
    assert ep.campos_ocultos(pagina) == {"__VIEWSTATE": "abc+=", "__EVENTVALIDATION": "xyz"}
    assert ep.entidades_da_pagina(pagina) == [("f39", "Prefeitura Municipal de Santos"),
                                              ("TODOS", "Todas as Entidades")]
    assert ep.estado_grade(pagina) == (["161", "162"], "BwkH+/=", 2100)
    with pytest.raises(ep.RespostaInesperada):
        ep.campos_ocultos("<html>504</html>")


def test_meses_alvo_faltantes_mais_recentes(tmp_path):
    hoje = date(2025, 6, 15)
    assert ep.meses_alvo(str(tmp_path), False, hoje) == [(2025, m) for m in range(1, 7)]
    for m in range(1, 6):
        (tmp_path / f"2025-{m:02d}.json").write_text("{}", encoding="utf-8")
    assert ep.meses_alvo(str(tmp_path), False, hoje) == [(2025, 3), (2025, 4), (2025, 5), (2025, 6)]
    assert len(ep.meses_alvo(str(tmp_path), True, hoje)) == 6


# ── Export: o histórico chega às duas visões ──────────────────────────────────
def _espelho(pasta, linhas, ug=UG, mes="2026-10"):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / f"{mes}.json").write_text(json.dumps(
        {"versao": 1, "campos": ep.CAMPOS, "entidades": {ug: linhas}}, ensure_ascii=False), encoding="utf-8")
    return str(pasta)


def _cenario(ordem=None):
    linhas = [
        ("empenhos", 2026, 10, 380_000.0, {"data": "2026-10-29", "empenho": "0017479/2026"}),
        ("empenhos", 2026, 10, 40_000.0, {"data": "2026-10-29", "empenho": "0017479/2026", "especie": "Reforço"}),
        ("empenhos", 2026, 10, 6_400.0, {"data": "2026-10-28", "empenho": "0017201/2026"}),
        ("empenhos", 2026, 10, -6_400.0, {"data": "2026-10-29", "empenho": "0017201/2026", "especie": "Anulação"}),
        ("liquidacoes", 2026, 11, 100_000.0, {"data": "2026-11-05", "empenho": "0017479/2026", "liquidacao": "L1"}),
        ("pagamentos", 2026, 11, 100_000.0, {"data": "2026-11-09", "empenho": "0017479/2026", "liquidacao": "L1",
                                             "pagamento": "P1"}),
        # sem nº de empenho (extra-orçamentário) e empenho que o espelho não tem
        ("pagamentos", 2026, 10, 50.0, {"data": "2026-10-05", "empenho": "", "tipo_pagamento": "Extra Orçamentário"}),
        ("empenhos", 2026, 10, 10.0, {"data": "2026-10-07", "empenho": "0000777/2026"}),
    ]
    conn = db()
    for tab, ano, mes, valor, kw in (ordem(linhas) if ordem else linhas):
        add(conn, tab, ano, mes, valor, **kw)
    return conn


def test_historico_por_documento_na_movimentacao_e_do_original_na_execucao(tmp_path):
    conn = _cenario()
    hist = export.historicos_portal(conn, _espelho(tmp_path / "e", ep.ler_csv(CSV, ENT, 2026, 10)))
    mov = {(r["fase"], r["empenho"], r["especie"]): r["historico"] for r in export.montar_movimento(conn, hist)}
    assert mov[("E", "0017479/2026", "Original")].startswith("14/ARP Nº 776625/2025")
    assert mov[("E", "0017479/2026", "Reforço")].startswith("REFORÇO DO SALDO")
    assert mov[("E", "0017201/2026", "Anulação")].startswith("cancelamento para correção")
    # liquidação e pagamento: o histórico do empenho (o do original, não o do reforço)
    assert mov[("L", "0017479/2026", "Original")] == mov[("P", "0017479/2026", "Original")] \
        == mov[("E", "0017479/2026", "Original")]
    assert mov[("P", "", "Original")] is None and mov[("E", "0000777/2026", "Original")] is None
    exe = {r["empenho"]: r["historico"] for r in export.montar_execucao(conn, hist)}
    assert exe["0017479/2026"].startswith("14/ARP Nº 776625/2025")
    assert exe["0017201/2026"] == "FUROSEMIDA 40MG - ARP 723124/2026"
    assert exe["0000777/2026"] is None and exe[""] is None
    assert export.CAMPOS_DETALHE[-1] == export.CAMPOS_MOV[-1] == "historico"
    assert "historico" in export.MOV_DICIONARIO      # o texto repetido em E/L/P vai uma vez por arquivo


def test_sem_espelho_a_coluna_fica_vazia(tmp_path):
    conn = _cenario()
    assert export.historicos_portal(conn, str(tmp_path / "nada")) == {"doc": {}, "empenho": {}}
    assert {r["historico"] for r in export.montar_movimento(conn)} == {None}
    assert {r["historico"] for r in export.montar_execucao(conn)} == {None}


def test_outra_unidade_gestora_com_o_mesmo_numero_nao_recebe_o_historico(tmp_path):
    conn = _cenario()
    pasta = _espelho(tmp_path / "e", ep.ler_csv(CSV, ENT, 2026, 10), ug="FUNDACAO PRO-ESPORTE DE SANTOS")
    hist = export.historicos_portal(conn, pasta)
    assert {r["historico"] for r in export.montar_movimento(conn, hist)} == {None}


def test_empenho_sem_original_na_base_usa_o_documento_mais_antigo_do_espelho(tmp_path):
    conn = db()   # a base só tem o pagamento (original de mês incompleto na origem)
    add(conn, "pagamentos", 2026, 11, 100.0, data="2026-11-09", empenho="0017201/2026", pagamento="P9")
    hist = export.historicos_portal(conn, _espelho(tmp_path / "e", ep.ler_csv(CSV, ENT, 2026, 10)))
    assert [r["historico"] for r in export.montar_execucao(conn, hist)] == ["FUROSEMIDA 40MG - ARP 723124/2026"]


def test_mesmo_dado_em_outra_ordem_fisica_grava_os_mesmos_bytes_com_historico(tmp_path, monkeypatch):
    # dois documentos idênticos (mesmo nº, dia e valor) com textos diferentes: o caso do empate
    linhas = ep.ler_csv(CSV, ENT, 2026, 10) + [["2026-10-29", "0017479/2026", 40000.0, "2º REFORÇO", "", "", ""]]
    pasta = _espelho(tmp_path / "e", linhas)

    def artefatos(conn, raiz):
        for nome, sub in (("MOV_DIR", "mov"), ("DADOS_DIR", "exe")):
            (raiz / sub).mkdir(parents=True, exist_ok=True)
            monkeypatch.setattr(export, nome, str(raiz / sub))
        hist = export.historicos_portal(conn, pasta)
        export.exportar_movimento_mensal(export.montar_movimento(conn, hist))
        export.exportar_detalhe_mensal(export.montar_execucao(conn, hist))
        return {p.relative_to(raiz).as_posix(): p.read_bytes() for p in raiz.rglob("*.json")}

    extra = ("empenhos", 2026, 10, 40_000.0, {"data": "2026-10-29", "empenho": "0017479/2026", "especie": "Reforço"})
    a = artefatos(_cenario(lambda l: l + [extra]), tmp_path / "a")
    assert "2º REFORÇO".encode() in a["mov/2026-10.json"]
    for semente in (1, 2, 3):
        def embaralhar(l, s=semente):
            l = l + [extra]
            random.Random(s).shuffle(l)
            return l
        b = artefatos(_cenario(embaralhar), tmp_path / f"b{semente}")
        assert [k for k in a if a[k] != b[k]] == [] and a.keys() == b.keys()


def test_so_fica_no_espelho_o_documento_que_a_api_de_santos_tem():
    # a grade mistura a entidade-demonstração (Porto Velho) dentro da Prefeitura de Santos
    import collections
    linhas = ep.ler_csv(CSV, ENT, 2026, 10) + [
        ["2026-10-31", "0000185/2026", 17222762.0, "Empenho conforme opção do Município de Porto Velho", "", "", ""],
        ["2026-10-28", "0017201/2026", 6400.0, "MESMO Nº, DIA E VALOR — a API só tem um", "", "", ""]]
    api = collections.Counter({("0017201/2026", "2026-10-28", 6400.0): 1, ("0017201/2026", "2026-10-29", -6400.0): 1,
                               ("0017479/2026", "2026-10-29", 40000.0): 1, ("0017479/2026", "2026-10-29", 380000.0): 1})
    fica, fora = ep.so_da_api(linhas, api)
    assert fora == 2 and len(fica) == 4
    assert not [l for l in fica if "Porto Velho" in l[3]]
    assert ep.so_da_api(linhas, collections.Counter()) == ([], 6)
