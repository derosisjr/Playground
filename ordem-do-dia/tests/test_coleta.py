# -*- coding: utf-8 -*-
"""Coleta: campos da pauta lidos com o charset do cabeçalho HTTP (sem rede)."""
import requests

import coleta
from pauta_md import pauta_para_md

# Item no formato da listagem da Ordem do Dia. Como no site, não há <meta charset>:
# a codificação vem só no cabeçalho HTTP (ISO-8859-1).
PAGINA = """<html><head><title>Ordem do Dia</title></head><body>
<div class="documento">
 <div class="titulo_documento"><a href="#">1. Projeto de Lei Complementar nº 40/2026</a></div>
 <div class="titulo_documento_processo"><a href="#">Processo nº 8249/2026</a></div>
 <div class="documento_corpo_esquerdo"><span>Redação Final</span><span>Maioria Absoluta</span></div>
 <div class="documento_corpo_direito"><table>
  <tr><th>Autor:</th><td>Benedito Furtado de Andrade</td></tr>
  <tr><th>Ementa:</th><td>Altera a lei complementar nº 1.187.</td></tr>
  <tr><th>Nova Ementa:</th><td>Acrescenta e altera dispositivos das Leis Complementares nº 1.187 e nº 1.314.</td></tr>
  <tr><th>Histórico:</th><td>Aprovados os arts. 1º ao 8º na 74ª S.O.</td></tr>
  <tr><th>Discussão:</th><td>PARECERES ÀS EMENDAS: C.C.J., FAVORÁVEL À EMENDA Nº 01</td></tr>
 </table></div>
</div></body></html>"""


def _resposta(corpo: bytes, content_type: str = "text/html; charset=ISO-8859-1"):
    r = requests.Response()
    r.status_code = 200
    r._content = corpo
    r.headers["Content-Type"] = content_type
    r.encoding = requests.utils.get_encoding_from_headers(r.headers)  # como o requests faz
    return r


def _servir(monkeypatch, corpo: bytes):
    monkeypatch.setattr(coleta.requests, "get", lambda url, headers=None, timeout=None: _resposta(corpo))


def test_campos_com_acento_e_nova_ementa(monkeypatch):
    # sem o charset do cabeçalho, o BeautifulSoup adivinhava a codificação: na pauta de
    # 15/12/2026 escolheu cp1258 ("Discussăo") e o campo Discussão sumia em silêncio
    _servir(monkeypatch, PAGINA.encode("latin-1"))
    [doc] = coleta.get_documentos("1329")
    assert doc["tipoDiscussao"] == "Redação Final"
    assert doc["historico"] == "Aprovados os arts. 1º ao 8º na 74ª S.O."
    assert doc["discussao"] == "PARECERES ÀS EMENDAS: C.C.J., FAVORÁVEL À EMENDA Nº 01"
    assert doc["ementa"] == "Altera a lei complementar nº 1.187."
    assert doc["novaEmenta"] == "Acrescenta e altera dispositivos das Leis Complementares nº 1.187 e nº 1.314."


def test_iso_8859_1_lido_como_windows_1252(monkeypatch):
    # como nos navegadores: aspas e travessão (0x93, 0x94, 0x96) não viram caractere de controle
    _servir(monkeypatch, "<p>“Nova redação” – CDUHS</p>".encode("cp1252"))
    assert coleta.fetch_html("https://exemplo") == "<p>“Nova redação” – CDUHS</p>"


def test_pauta_md_traz_a_nova_ementa():
    doc = {"titulo": "1. Projeto de Lei Complementar nº 40/2026", "ementa": "Altera a LC 1.187.",
           "novaEmenta": "Acrescenta e altera dispositivos.", "discussao": "PARECERES ÀS EMENDAS"}
    md = pauta_para_md({"nome": "77ª Sessão Ordinária", "id": "1329"}, [doc])
    assert "**Ementa:** Altera a LC 1.187.\n**Nova ementa:** Acrescenta e altera dispositivos." in md
    assert "**Discussão:** PARECERES ÀS EMENDAS" in md
