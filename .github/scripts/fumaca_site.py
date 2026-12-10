#!/usr/bin/env python3
"""Teste de FUMAÇA do site: abre cada página da raiz num navegador de verdade e
falha se a página quebrar.

Por que existe: o Pages publica direto do `master`, sem etapa de build. Um
`<script src>` com o nome errado, um JSON que mudou de lugar ou um erro de
sintaxe num `-app.js` só apareciam quando alguém abria o painel — as suítes
Python não carregam HTML.

O que reprova uma página:
  1. exceção de JavaScript não tratada (`pageerror`);
  2. arquivo LOCAL (do próprio site) pedido pela página que responde 4xx/5xx
     ou não chega;
  3. `console.error` escrito pelo código do site.
Falha de recurso EXTERNO (CDN, fontes, APIs públicas) vira só aviso: o teste
roda num runner sem garantia de rede para terceiros, e os painéis já tratam
biblioteca fora do ar.

Serve a raiz do repositório por um `http.server` numa porta livre (o service
worker fica bloqueado para não mascarar arquivo ausente com cache).

Uso:
    python .github/scripts/fumaca_site.py                 # todas as páginas
    python .github/scripts/fumaca_site.py despesas.html   # só as citadas
Variável FUMACA_CANAL=chrome usa o Chrome instalado na máquina (o runner do
GitHub já traz um) em vez do Chromium baixado pelo Playwright.
"""

import functools
import glob
import http.server
import os
import sys
import threading

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import sync_playwright

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ESPERA_REDE_MS = 20_000   # teto para a página parar de pedir arquivos
ASSENTAR_MS = 800         # folga para o desenho depois do último pedido


class _Silencioso(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # o log do http.server só polui a saída
        pass


def servir():
    manipulador = functools.partial(_Silencioso, directory=RAIZ)
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), manipulador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor, f"http://127.0.0.1:{servidor.server_address[1]}"


def examinar(contexto, base, pagina):
    """Abre `pagina` e devolve (problemas, avisos) — listas de textos."""
    problemas, avisos = [], []
    aba = contexto.new_page()

    def local(url):
        return url.startswith(base)

    def ao_responder(r):
        if r.status >= 400:
            (problemas if local(r.url) else avisos).append(f"HTTP {r.status}: {r.url}")

    def ao_falhar(req):
        motivo = req.failure or ""
        if "ERR_ABORTED" in motivo:  # pedido cancelado pela própria página
            return
        (problemas if local(req.url) else avisos).append(f"não chegou ({motivo}): {req.url}")

    def ao_console(msg):
        if msg.type != "error":
            return
        origem = (msg.location or {}).get("url") or ""
        texto = msg.text
        # "Failed to load resource" já entrou por ao_responder/ao_falhar
        if texto.startswith("Failed to load resource"):
            return
        (problemas if (not origem or local(origem)) else avisos).append(f"console.error: {texto[:300]}")

    aba.on("pageerror", lambda e: problemas.append(f"exceção: {str(e)[:300]}"))
    aba.on("response", ao_responder)
    aba.on("requestfailed", ao_falhar)
    aba.on("console", ao_console)
    try:
        aba.goto(f"{base}/{pagina}", wait_until="load", timeout=60_000)
        try:
            aba.wait_for_load_state("networkidle", timeout=ESPERA_REDE_MS)
        except ErroPlaywright:
            avisos.append(f"a rede não aquietou em {ESPERA_REDE_MS // 1000} s")
        aba.wait_for_timeout(ASSENTAR_MS)
    except ErroPlaywright as e:
        problemas.append(f"não abriu: {str(e).splitlines()[0][:300]}")
    finally:
        aba.close()
    return problemas, avisos


def main() -> int:
    paginas = sys.argv[1:] or sorted(os.path.basename(p) for p in glob.glob(os.path.join(RAIZ, "*.html")))
    if not paginas:
        print("Nenhuma página .html na raiz.", file=sys.stderr)
        return 1
    servidor, base = servir()
    canal = os.environ.get("FUMACA_CANAL") or None
    reprovadas = 0
    try:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(channel=canal)
            print(f"Navegador: {navegador.browser_type.name} {navegador.version}"
                  f"{' (canal ' + canal + ')' if canal else ''} · {len(paginas)} página(s)")
            for pagina in paginas:
                contexto = navegador.new_context(service_workers="block", locale="pt-BR")
                try:
                    problemas, avisos = examinar(contexto, base, pagina)
                finally:
                    contexto.close()
                print(f"{'FALHOU' if problemas else 'ok    '} {pagina}"
                      f"{f' · {len(avisos)} aviso(s)' if avisos else ''}")
                for p in problemas:
                    print(f"         ✗ {p.replace(base, '')}")
                for a in avisos:
                    print(f"         · {a}")
                reprovadas += bool(problemas)
            navegador.close()
    finally:
        servidor.shutdown()
    if reprovadas:
        print(f"\n{reprovadas} de {len(paginas)} página(s) com problema.", file=sys.stderr)
        return 1
    print(f"\n{len(paginas)} página(s) abriram sem erro.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
