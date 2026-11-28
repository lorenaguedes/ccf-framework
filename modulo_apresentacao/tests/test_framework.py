"""Testes da ponte slides -> framework, com dubles (sem Docker, Fabric ou modelos).

O contrato falso reproduz as regras do chaincode v2 e devolve as rejeicoes
no formato do peer CLI; o caso multimodal usa o orquestrador REAL do C4 e as
regras REAIS (avaliacao_caso), com coletores e estagios falsos.
"""
import hashlib

import pytest

from modulo_apresentacao.framework import (
    FrameworkIndisponivel,
    criar_runner,
    resumir_comando,
    resumir_saida,
    PonteFramework,
    gerar_evidencia_sintetica,
    mensagem_do_contrato,
    resumir_caso,
)
from modulo_integracao.cenarios_simulacao.cenario_c4 import executar_cenario_c4
from modulo_integracao.cenarios_simulacao.executar_adulteracao_real import adulterar_um_byte

ERRO_PEER = ('Falha ao transferir a custodia: Error: endorsement failure during invoke. '
             'response: status:500 message:"{}"')


class Mundo:
    """LocalStack e ledger em memoria."""

    def __init__(self):
        self.s3, self.ledger = {}, {}

    def gravar(self, key, conteudo):
        self.s3[key] = bytes(conteudo)

    def ler(self, key):
        return self.s3[key]

    def coletar(self, key):
        c = self.s3[key]
        return {"cloud_provider": "aws", "key": key, "collected_at": "2026-12-01T13:00:00+00:00",
                "hashes": {"sha256": hashlib.sha256(c).hexdigest()}}

    def registrar(self, eid, h, ts):
        acao = "ja_registrada" if eid in self.ledger else "registrada"
        self.ledger.setdefault(eid, {"id": eid, "hash_sha256": h, "agente_coletor_msp": "Org1MSP",
                                     "custodiante_atual": "Org1MSP", "historico_transferencias": []})
        return {"status": "success", "evidence_id": eid, "acao": acao}

    def consultar(self, eid):
        return self.ledger.get(eid)

    def verificar(self, eid, h):
        ev = self.ledger[eid]
        return {"hash_original": ev["hash_sha256"], "hash_recalculado": h,
                "integridade_valida": ev["hash_sha256"] == h,
                "historico_transferencias": ev["historico_transferencias"]}

    def transferir(self, eid, para, motivo, org):
        ev, chamador = self.ledger[eid], f"Org{org}MSP"
        if chamador != ev["custodiante_atual"]:
            raise RuntimeError(ERRO_PEER.format(
                f"transferência não autorizada: o custodiante atual é '{ev['custodiante_atual']}' "
                f"e o chamador é '{chamador}'"))
        if para == ev["custodiante_atual"]:
            raise RuntimeError(ERRO_PEER.format(f"o cessionário '{para}' já é o custodiante atual"))
        ev["historico_transferencias"].append({"msp_cedente": chamador, "msp_cessionario": para,
                                               "motivacao": motivo, "timestamp": "2026-12-01T13:00:02Z"})
        ev["custodiante_atual"] = para
        return {"status": "success", "custodiante_atual": para,
                "n_transferencias": len(ev["historico_transferencias"]), "latencia_confirmacao_s": 2.1}


def executor_caso_falso(mundo: Mundo):
    """Orquestrador real do C4 com coletores e estagios falsos.

    A variante 'controle' de cada modalidade nao gera indicio, como nos
    insumos reais (imagem fora da base, conversa normal, logs normais).
    """
    def coleta(prov, nome):
        return {"cloud_provider": prov, "key": nome, "collected_at": "2026-12-01T13:00:00+00:00",
                "hashes": {"sha256": hashlib.sha256(nome.encode()).hexdigest()}}

    def executar(ci, ct, cl):
        reg_fn = lambda eid, h, md: mundo.registrar(f"evid-banca-{md['cloud_provider']}-{h[:12]}", h,  # noqa: E731
                                                     md["collected_at"])
        resultado = executar_cenario_c4(
            coletar_imagem=lambda: (coleta("aws", f"img-{ci}"), "imagem"),
            coletar_texto=lambda: (coleta("azure", f"txt-{ct}"), ["oi"]),
            coletar_logs=lambda: (coleta("gcp", f"log-{cl}"), "registros"),
            triagem_fn=lambda _: {"flag": "NOMATCH" if ci else "MATCH",
                                  "score_similaridade": 0.5078 if ci else 0.9922, "base_referencia_simulada": True},
            explicito_fn=lambda _: {"flag": "SFW", "probabilidade_nsfw": 0.00013},
            idade_fn=lambda _: pytest.fail("E3 nao deve rodar sem E2 NSFW"),
            grooming_fn=lambda _: {"flag": "NORMAL" if ct else "SUSPEITO",
                                   "score_grooming": 0.0504 if ct else 0.8687, "trechos_relevantes": ["a", "b"]},
            anomalias_fn=lambda _: {"flag": "NORMAL" if cl else "ANOMALO", "n_registros": 8,
                                    "n_anomalos": 0 if cl else 2},
            custody_register_fn=reg_fn,
        )
        for ev in resultado["evidencias"]:
            if ev["registro_custodia"]:
                ev["registro_custodia"]["verificacao_integridade"] = {"integridade_valida": True}
        return resultado, 0.3997, "/laudo/laudo_apresentacao.pdf"

    return executar


@pytest.fixture
def mundo():
    return Mundo()


@pytest.fixture
def ponte(mundo):
    return PonteFramework(gravar=mundo.gravar, ler=mundo.ler, coletar=mundo.coletar,
                          registrar=mundo.registrar, consultar=mundo.consultar, verificar=mundo.verificar,
                          transferir=mundo.transferir, adulterar=adulterar_um_byte,
                          executar_caso=executor_caso_falso(mundo), relogio=lambda: 0.0)


# ---------------------------------------------------------------- evidencia
def test_evidencia_sintetica_deterministica_com_byte_706_igual_a_69():
    a, b = gerar_evidencia_sintetica(), gerar_evidencia_sintetica()
    assert a == b and len(a) == 1024 and a[706] == 69


# ---------------------------------------------------------------- momento 1
def test_preparar_registra_evidencia_nova_com_custodiante_org1(ponte, mundo):
    est = ponte.preparar_m1()
    assert est["evidence_id"].startswith("evid-banca-aws-")
    assert est["custodiante_atual"] == "Org1MSP" and est["historico"] == []
    assert est["hash_ledger"] == hashlib.sha256(bytes(est["bytes"])).hexdigest()
    assert len(mundo.ledger) == 1


def test_verificar_sem_adulteracao_e_valida(ponte):
    ponte.preparar_m1()
    v = ponte.verificar_m1(None)
    assert v["integridade_valida"] is True and v["adulteracao"] is None


def test_verificar_com_um_bit_alterado_e_invalida_e_nao_toca_no_original(ponte, mundo):
    est = ponte.preparar_m1()
    original = mundo.s3["evidencia-apresentacao.bin"]
    v = ponte.verificar_m1(706)
    assert v["integridade_valida"] is False
    assert v["adulteracao"] == {"deslocamento": 706, "byte_antes": 69, "byte_depois": 68}
    assert v["hash_original"] == est["hash_ledger"] != v["hash_recalculado"]
    assert mundo.s3["evidencia-apresentacao.bin"] == original
    assert ponte.estado_m1()["integridade"] is False


def test_verificar_byte_fora_da_evidencia_e_erro_de_entrada(ponte):
    ponte.preparar_m1()
    with pytest.raises(ValueError):
        ponte.verificar_m1(5000)


def test_sequencia_v2_a_v5_com_mensagens_do_contrato(ponte):
    ponte.preparar_m1()
    r = ponte.transferir_m1(1, "Org2MSP")
    assert r["aceita"] and r["custodiante_atual"] == "Org2MSP"
    r = ponte.transferir_m1(1, "Org1MSP")
    assert not r["aceita"] and r["mensagem"].startswith("transferência não autorizada")
    r = ponte.transferir_m1(2, "Org2MSP")
    assert not r["aceita"] and "já é o custodiante atual" in r["mensagem"]
    r = ponte.transferir_m1(2, "Org1MSP")
    assert r["aceita"] and r["custodiante_atual"] == "Org1MSP" and len(r["historico"]) == 2


def test_rede_fora_do_ar_nao_vira_rejeicao_do_contrato(ponte, mundo):
    ponte.preparar_m1()

    def fora(*a):
        raise RuntimeError("Falha ao transferir a custodia: rede Hyperledger Fabric inacessivel (peer em "
                           "localhost:7051). Detalhe: connection refused")
    ponte._transferir = fora
    with pytest.raises(FrameworkIndisponivel):
        ponte.transferir_m1(1, "Org2MSP")


def test_momento1_sem_preparo_fica_indisponivel(ponte):
    with pytest.raises(FrameworkIndisponivel):
        ponte.verificar_m1(None)


def test_preparar_de_novo_reinicia_a_custodia(ponte):
    ponte.preparar_m1()
    ponte.transferir_m1(1, "Org2MSP")
    est = ponte.preparar_m1()
    assert est["custodiante_atual"] == "Org1MSP" and est["historico"] == []


def test_coleta_falhando_vira_indisponivel(ponte):
    def falha(*a):
        raise ConnectionError("localhost:4566 recusou")
    ponte._gravar = falha
    with pytest.raises(FrameworkIndisponivel):
        ponte.preparar_m1()


@pytest.mark.parametrize("erro,esperado", [
    (ERRO_PEER.format("o cessionário 'Org2MSP' já é o custodiante atual"),
     "o cessionário 'Org2MSP' já é o custodiante atual"),
    ("Falha: rede Hyperledger Fabric inacessivel ... connection refused", None),
    ("erro qualquer sem mensagem do contrato", None),
])
def test_mensagem_do_contrato(erro, esperado):
    assert mensagem_do_contrato(erro) == esperado


# ---------------------------------------------------------------- momento 3
def test_caso_suspeito_reproduz_c4_r1_alta_com_tres_registros(ponte):
    r = ponte.caso_m3("na_base", "suspeita", "anomalos")
    assert (r["regra"], r["prioridade"]) == ("R1", "ALTA")
    assert {c["modalidade"] for c in r["custodia"]} == {"imagem", "texto", "logs"}
    assert r["estagios"]["E3"]["executado"] is False
    assert r["estagios"]["E4"]["n_trechos"] == 2 and r["limiar_e4"] == 0.3997


def test_controle_reproduz_c4_r4_baixa_sem_registro(ponte):
    r = ponte.caso_m3("fora_da_base", "normal", "normais")
    assert (r["regra"], r["prioridade"]) == ("R4", "BAIXA") and r["custodia"] == []


def test_sem_match_conversa_suspeita_e_logs_anomalos_cai_na_r2(ponte):
    r = ponte.caso_m3("fora_da_base", "suspeita", "anomalos")
    assert (r["regra"], r["prioridade"]) == ("R2", "ALTA")


def test_so_conversa_suspeita_e_r3_media(ponte):
    r = ponte.caso_m3("fora_da_base", "suspeita", "normais")
    assert (r["regra"], r["prioridade"]) == ("R3", "MEDIA")


def test_segunda_execucao_e_idempotente_no_ledger(ponte):
    ponte.caso_m3("na_base", "suspeita", "anomalos")
    r = ponte.caso_m3("na_base", "suspeita", "anomalos")
    assert {c["acao"] for c in r["custodia"]} == {"ja_registrada"}


def test_escolha_invalida_e_erro_de_entrada(ponte):
    with pytest.raises(ValueError):
        ponte.caso_m3("talvez", "suspeita", "anomalos")


def test_resumo_converte_escalares_numpy():
    np = pytest.importorskip("numpy")
    resultado = {"evidencias": [{"modalidade": "texto", "coleta": {"cloud_provider": "azure"},
                                 "estagios": {"E4": {"executado": True, "flag": "SUSPEITO",
                                                     "score_grooming": np.float32(0.87)}},
                                 "registro_custodia": None}],
                 "avaliacao_caso": {"prioridade": "MEDIA", "regra_aplicada": "R3", "indicios": []}}
    r = resumir_caso(resultado, 0.4, None)
    assert type(r["estagios"]["E4"]["score_grooming"]) is float


def test_saude_ignora_itens_de_log():
    ponte = PonteFramework(gravar=None, ler=None, coletar=None, registrar=None, consultar=None,
                           verificar=None, transferir=None, adulterar=None,
                           status=lambda: [("emulador localstack", True, "ok"), ("log c4.json", False, "ausente")])
    s = ponte.saude()
    assert s["ok"] is True and [i["rotulo"] for i in s["itens"]] == ["emulador localstack"]


# ---------------------------------------------------------------- terminal ao vivo
def test_verificacao_emite_cada_passo_em_ordem(mundo):
    eventos = []
    ponte = PonteFramework(gravar=mundo.gravar, ler=mundo.ler, coletar=mundo.coletar,
                           registrar=mundo.registrar, consultar=mundo.consultar, verificar=mundo.verificar,
                           transferir=mundo.transferir, adulterar=adulterar_um_byte, emitir=eventos.append)
    ponte.preparar_m1()
    eventos.clear()
    ponte.verificar_m1(706)
    tipos = [e["t"] for e in eventos]
    assert tipos[0] == "inicio" and tipos[-1] == "fim"
    chamadas = [e["txt"] for e in eventos if e["t"] == "py"]
    assert chamadas[1] == "adulterado, d = adulterar_um_byte(conteudo, 706)"
    assert chamadas[-1].startswith("verificar_integridade('evid-banca-aws-")
    assert any(e["txt"] == "integridade_valida = False" for e in eventos)


def test_recusa_do_contrato_aparece_como_erro_no_terminal(mundo):
    eventos = []
    ponte = PonteFramework(gravar=mundo.gravar, ler=mundo.ler, coletar=mundo.coletar,
                           registrar=mundo.registrar, consultar=mundo.consultar, verificar=mundo.verificar,
                           transferir=mundo.transferir, adulterar=adulterar_um_byte, emitir=eventos.append)
    ponte.preparar_m1()
    ponte.transferir_m1(2, "Org1MSP")
    assert any(e["t"] == "err" and "não autorizada" in e["txt"] for e in eventos)
    assert eventos[-1] == {"t": "fim", "txt": "transacao recusada pelo contrato", "ok": False}


def test_terminal_com_defeito_nao_derruba_a_demonstracao(ponte):
    def quebrado(e):
        raise OSError("cliente desconectou")
    ponte._emitir = quebrado
    assert ponte.preparar_m1()["custodiante_atual"] == "Org1MSP"


def test_resumir_comando_tira_certificados_e_abrevia_hash():
    h = "a" * 64
    cmd = ["peer", "chaincode", "invoke", "-o", "localhost:7050", "--ordererTLSHostnameOverride",
           "orderer.example.com", "--tls", "--cafile", "/home/l/fabric/tlsca.pem", "-C", "ccfchannel",
           "-n", "custody", "--peerAddresses", "localhost:7051", "--tlsRootCertFiles", "/x/ca.crt",
           "-c", '{"function": "VerificarIntegridade", "Args": ["evid-1", "%s"]}' % h]
    txt = resumir_comando(cmd)
    assert "/home/l" not in txt and "--cafile" not in txt and "--tls " not in txt
    assert "-C ccfchannel -n custody --peerAddresses localhost:7051" in txt
    assert "aaaaaaaaaaaa…" in txt and h not in txt


def test_resumir_saida_tira_prefixo_de_log():
    bruto = ("2026-12-01 10:00:00.000 -03 0001 INFO [chaincodeCmd] chaincodeInvokeOrInitialize -> "
             "Chaincode invoke successful. result: status:200")
    assert resumir_saida(bruto) == "Chaincode invoke successful. result: status:200"
    assert resumir_saida("") == "(sem saida)"


def test_runner_mostra_quem_assina_o_comando_e_a_saida():
    from types import SimpleNamespace
    eventos = []
    runner = criar_runner(eventos.append, executar=lambda cmd, **kw: SimpleNamespace(
        returncode=0, stdout='{"integridade_valida":true}', stderr=""))
    runner(["peer", "chaincode", "query", "-C", "ccfchannel"], env={"CORE_PEER_LOCALMSPID": "Org2MSP"})
    assert eventos[0] == {"t": "sh", "txt": "[Org2MSP] $ peer chaincode query -C ccfchannel"}
    assert eventos[1]["t"] == "out" and eventos[1]["txt"].startswith('{"integridade_valida":true}')
