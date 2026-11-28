"""
Servidor local da apresentacao: abre os slides no navegador e liga as
demonstracoes ao framework real.

Uso (na raiz do projeto, com emuladores e rede Fabric no ar):

  ./ccf status          # tudo [OK]?
  ./ccf apresentacao    # abra http://localhost:8765 no navegador (o Chrome do Windows alcanca a WSL)

Ao iniciar, o servidor prepara o ambiente em segundo plano (aquecimento):
grava as evidencias sinteticas do C4 nos emuladores, registra a evidencia
da demonstracao de integridade e roda o caso multimodal uma vez para
carregar os modelos. A tecla S nos slides mostra o andamento.

Cada passo executado (chamada Python e comando do peer, com a saida) e
transmitido por /api/eventos (Server-Sent Events) e aparece no terminal ao
lado do resultado. Se algo falhar, os slides continuam no modo simulado.

So escuta em 127.0.0.1 por padrao. Usa apenas a biblioteca padrao.
"""
import argparse
import json
import os
import platform
import queue
import re
import socket
import threading
import traceback
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from modulo_apresentacao.framework import SAIDA, FrameworkIndisponivel, PonteFramework, json_evento

WEB = Path(__file__).parent / "web"
_RE_LAUDO = re.compile(r"^/laudo/([A-Za-z0-9_\-]+\.pdf)$")
_RE_FIGURA = re.compile(r"^/figuras/([A-Za-z0-9_\-]+\.(png|jpg|jpeg|svg))$")
_TIPOS_FIGURA = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "svg": "image/svg+xml"}
_ESCOLHAS_AQUECIMENTO = ("na_base", "suspeita", "anomalos")


class CanalEventos:
    """Distribui os passos executados para os slides conectados (SSE)."""

    def __init__(self, historico: int = 300):
        self._assinantes: list[queue.Queue] = []
        self._historico = deque(maxlen=historico)
        self._lock = threading.Lock()

    def emitir(self, evento: dict) -> None:
        evento = {"ts": datetime.now().strftime("%H:%M:%S.%f")[:-3], **evento}
        with self._lock:
            if evento.get("t") == "inicio":
                self._historico.clear()
            self._historico.append(evento)
            for q in list(self._assinantes):
                q.put(evento)

    def assinar(self) -> tuple[queue.Queue, list]:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._assinantes.append(q)
            return q, list(self._historico)

    def cancelar(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._assinantes:
                self._assinantes.remove(q)


def info_processo() -> dict:
    return {"host": socket.gethostname(), "pid": os.getpid(), "python": platform.python_version(),
            "cwd": os.getcwd(), "sistema": platform.platform(terse=True)}


class Estado:
    """Estado compartilhado do servidor: ponte, canal de eventos e aquecimento."""

    def __init__(self, ponte: PonteFramework, canal: CanalEventos | None = None, preparar_emuladores=None):
        self.ponte = ponte
        self.canal = canal or CanalEventos()
        self.preparar_emuladores = preparar_emuladores
        self.aquecimento = {"emuladores": "pendente", "integridade": "pendente", "caso C4": "pendente"}

    def aquecer(self) -> None:
        passos = [
            ("emuladores", self.preparar_emuladores),
            ("integridade", self.ponte.preparar_m1),
            ("caso C4", lambda: self.ponte.caso_m3(*_ESCOLHAS_AQUECIMENTO)),
        ]
        for nome, fn in passos:
            if fn is None:
                self.aquecimento[nome] = "pulado"
                continue
            self.aquecimento[nome] = "em andamento"
            try:
                fn()
                self.aquecimento[nome] = "pronto"
            except Exception as e:  # o aquecimento nunca derruba o servidor
                self.aquecimento[nome] = f"falhou: {e}"
                print(f"[apresentacao] aquecimento '{nome}' falhou: {e}", flush=True)


def criar_handler(estado: Estado):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CCF-apresentacao"

        def log_message(self, fmt, *args):
            if "/api/eventos" not in self.path:
                print(f"[apresentacao] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

        # ---------------------------------------------------- respostas
        def _json(self, codigo: int, corpo: dict) -> None:
            dados = json.dumps(corpo, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def _arquivo(self, caminho: Path, tipo: str) -> None:
            if not caminho.is_file():
                self._json(404, {"erro": "nao encontrado"})
                return
            dados = caminho.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def _corpo(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

        def _executar(self, fn) -> None:
            try:
                self._json(200, fn())
            except FrameworkIndisponivel as e:
                self._json(503, {"erro": str(e), "indisponivel": True})
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                self._json(400, {"erro": str(e)})
            except Exception as e:
                traceback.print_exc()
                self._json(500, {"erro": f"{type(e).__name__}: {e}"})

        def _eventos(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q, historico = estado.canal.assinar()
            try:
                for ev in historico:
                    self.wfile.write(f"data: {json_evento(ev)}\n\n".encode("utf-8"))
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        self.wfile.write(f"data: {json_evento(ev)}\n\n".encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                estado.canal.cancelar(q)

        # ---------------------------------------------------- rotas
        def do_GET(self):
            rota = urlparse(self.path).path
            p = estado.ponte
            if rota in ("/", "/index.html"):
                self._arquivo(WEB / "index.html", "text/html; charset=utf-8")
            elif rota == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            elif rota == "/api/eventos":
                self._eventos()
            elif rota == "/api/saude":
                self._executar(lambda: {**p.saude(), "aquecimento": dict(estado.aquecimento),
                                        "processo": info_processo()})
            elif rota == "/api/m1/estado":
                self._executar(p.estado_m1)
            elif (m := _RE_LAUDO.match(rota)):
                self._arquivo(SAIDA / m.group(1), "application/pdf")
            elif (m := _RE_FIGURA.match(rota)):
                self._arquivo(WEB / "figuras" / m.group(1), _TIPOS_FIGURA[m.group(2)])
            else:
                self._json(404, {"erro": "rota desconhecida"})

        def do_POST(self):
            rota = urlparse(self.path).path
            p = estado.ponte
            if rota == "/api/m1/preparar":
                self._executar(p.preparar_m1)
            elif rota == "/api/m1/verificar":
                self._executar(lambda: p.verificar_m1(self._corpo().get("byte")))
            elif rota == "/api/m1/transferir":
                def transferir():
                    c = self._corpo()
                    return p.transferir_m1(int(c["org"]), str(c["para"]))
                self._executar(transferir)
            elif rota == "/api/m3/caso":
                def caso():
                    c = self._corpo()
                    return p.caso_m3(str(c["imagem"]), str(c["conversa"]), str(c["logs"]))
                self._executar(caso)
            else:
                self._json(404, {"erro": "rota desconhecida"})

    return Handler


def criar_servidor(estado: Estado, porta: int = 8765, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((host, porta), criar_handler(estado))
    srv.daemon_threads = True  # conexoes de eventos nao seguram o encerramento
    return srv


def main(argv=None) -> None:  # pragma: no cover
    parser = argparse.ArgumentParser(description="Slides da defesa ligados ao framework CCF real.")
    parser.add_argument("--porta", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1",
                        help="use 0.0.0.0 so se o navegador do Windows nao alcancar a WSL por localhost")
    parser.add_argument("--sem-aquecimento", action="store_true",
                        help="nao prepara nada ao iniciar (as demonstracoes ficam indisponiveis ate a preparacao)")
    args = parser.parse_args(argv)

    from modulo_apresentacao.framework import dependencias_reais
    from modulo_integracao.cenarios_simulacao import preparar_ambiente_c4

    canal = CanalEventos()
    ponte = PonteFramework(**dependencias_reais(canal.emitir), emitir=canal.emitir)
    estado = Estado(ponte, canal, preparar_emuladores=preparar_ambiente_c4.main)
    servidor = criar_servidor(estado, args.porta, args.host)
    print(f"\n[apresentacao] slides em http://localhost:{args.porta}  (Ctrl+C encerra)\n", flush=True)
    if not args.sem_aquecimento:
        threading.Thread(target=estado.aquecer, daemon=True).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\n[apresentacao] encerrado.")


if __name__ == "__main__":
    main()
