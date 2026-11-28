"""Testes do servidor HTTP da apresentacao (servidor real em porta livre, ponte com dubles)."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from modulo_apresentacao.framework import PonteFramework
from modulo_apresentacao.servidor import CanalEventos, Estado, criar_servidor
from modulo_apresentacao.tests.test_framework import Mundo, executor_caso_falso
from modulo_integracao.cenarios_simulacao.executar_adulteracao_real import adulterar_um_byte


@pytest.fixture
def servidor():
    m = Mundo()
    ponte = PonteFramework(gravar=m.gravar, ler=m.ler, coletar=m.coletar, registrar=m.registrar,
                           consultar=m.consultar, verificar=m.verificar, transferir=m.transferir,
                           adulterar=adulterar_um_byte, executar_caso=executor_caso_falso(m),
                           status=lambda: [("rede Fabric (peer)", True, "em execucao")])
    canal = CanalEventos()
    ponte._emitir = canal.emitir
    estado = Estado(ponte, canal)
    srv = criar_servidor(estado, porta=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", estado
    srv.shutdown()


def chamar(base, rota, corpo=None):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(base + rota, data=dados, method="POST" if dados else "GET",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_serve_os_slides(servidor):
    base, _ = servidor
    with urllib.request.urlopen(base + "/", timeout=5) as r:
        html = r.read().decode("utf-8")
    assert r.status == 200 and "<!DOCTYPE html>" in html and "/api/saude" in html


def test_aquecimento_e_saude(servidor):
    base, estado = servidor
    estado.aquecer()
    status, s = chamar(base, "/api/saude")
    assert status == 200 and s["ok"] and s["m1_pronto"]
    assert s["aquecimento"] == {"emuladores": "pulado", "integridade": "pronto", "caso C4": "pronto"}
    assert s["processo"]["pid"] > 0


def test_momento1_antes_do_preparo_responde_503(servidor):
    base, _ = servidor
    status, corpo = chamar(base, "/api/m1/verificar", {"byte": None})
    assert status == 503 and corpo["indisponivel"]


def test_fluxo_do_momento1_pela_api(servidor):
    base, _ = servidor
    status, est = chamar(base, "/api/m1/preparar", {})
    assert status == 200 and len(est["bytes"]) == 1024
    _, v = chamar(base, "/api/m1/verificar", {"byte": 706})
    assert v["integridade_valida"] is False
    _, t = chamar(base, "/api/m1/transferir", {"org": 2, "para": "Org1MSP"})
    assert t["aceita"] is False and "não autorizada" in t["mensagem"]


def test_entrada_invalida_responde_400(servidor):
    base, _ = servidor
    chamar(base, "/api/m1/preparar", {})
    assert chamar(base, "/api/m1/transferir", {"org": 3, "para": "Org1MSP"})[0] == 400
    assert chamar(base, "/api/m3/caso", {"imagem": "x", "conversa": "normal", "logs": "normais"})[0] == 400


def test_caso_multimodal_pela_api(servidor):
    base, _ = servidor
    status, r = chamar(base, "/api/m3/caso", {"imagem": "na_base", "conversa": "suspeita", "logs": "anomalos"})
    assert status == 200 and r["prioridade"] == "ALTA" and r["regra"] == "R1"


def test_laudo_inexistente_e_rota_desconhecida(servidor):
    base, _ = servidor
    assert chamar(base, "/laudo/nao_existe.pdf")[0] == 404
    assert chamar(base, "/laudo/../../segredo.pdf")[0] == 404
    assert chamar(base, "/api/nada")[0] == 404


def test_eventos_transmitem_os_passos_executados(servidor):
    base, _ = servidor
    chamar(base, "/api/m1/preparar", {})
    chamar(base, "/api/m1/verificar", {"byte": 706})
    # o historico da ultima execucao chega a quem se conecta depois
    with urllib.request.urlopen(base + "/api/eventos", timeout=5) as r:
        assert r.headers["Content-Type"].startswith("text/event-stream")
        linhas = []
        while True:
            ln = r.readline().decode("utf-8").strip()
            if ln.startswith("data: "):
                ev = json.loads(ln[6:])
                linhas.append(ev)
                if ev["t"] == "fim":
                    break
    assert linhas[0]["t"] == "inicio" and "VerificarIntegridade" in linhas[0]["txt"]
    textos = " ".join(e["txt"] for e in linhas)
    assert "adulterar_um_byte(conteudo, 706)" in textos and "integridade_valida = False" in textos
    assert all("ts" in e for e in linhas)
