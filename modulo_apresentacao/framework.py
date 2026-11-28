"""
Ponte entre os slides da defesa e o framework CCF real.

Nas demonstracoes ao vivo, as escolhas feitas nos slides sao executadas
pelos MESMOS componentes dos cenarios do trabalho, e cada passo (chamada
Python e comando do peer da rede Fabric, com a saida) e transmitido aos
slides, que o mostram num terminal ao lado do resultado:

- Integridade e custodia: uma evidencia SINTETICA e gravada no LocalStack,
  coletada por collect_from_s3 (hash no momento da coleta) e registrada por
  registrar_e_verificar. Depois, VerificarIntegridade (com ou sem a
  adulteracao de 1 bit, aplicada por adulterar_um_byte numa COPIA) e
  transferencias entre organizacoes por transferir_custodia. As rejeicoes
  exibidas sao as mensagens do proprio contrato v2.
- Caso multimodal: as entradas do caso (imagem na base de referencia ou
  fora dela, conversa suspeita ou normal, logs com ou sem anomalias) vao
  para o orquestrador do C4: coleta nas tres nuvens emuladas, E1 a E5,
  regras R1 a R4, custodia, verificacao na recoleta e laudo em PDF.

A relacao entre prevalencia e precisao (eq. 5.1) e calculo e roda nos
proprios slides.

Mesma estrategia dos cenarios: dependencias injetaveis, testadas com
dubles (tests/). As dependencias reais so sao importadas em
dependencias_reais(). Todos os dados sao sinteticos.
"""
import json
import math
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

BUCKET = "ccf-evidence-bucket"
KEY_M1 = "evidencia-apresentacao.bin"
KEY_M1_ADULTERADA = "evidencia-apresentacao-adulterada.bin"
LADO = 32
CENARIO_M3 = "banca"
SAIDA = Path(__file__).parent / "saida"
LAUDO_M3 = "laudo_apresentacao.pdf"

# escolha nos slides -> flag 'controle' dos coletores do C4 (True = variante benigna)
ESCOLHAS_M3 = {
    "imagem": {"na_base": False, "fora_da_base": True},
    "conversa": {"suspeita": False, "normal": True},
    "logs": {"anomalos": False, "normais": True},
}
MSPS = ("Org1MSP", "Org2MSP")

_RE_MSG_CONTRATO = re.compile(r'message:"((?:[^"\\]|\\.)*)"')
_SINAIS_REDE_FORA = ("inacessivel", "connection refused", "failed to connect", "deadline exceeded")
_FLAGS_OCULTAS = {"--cafile", "--tlsRootCertFiles", "--ordererTLSHostnameOverride", "-o"}
_RE_PREFIXO_LOG = re.compile(r"^.*?->\s*")
_RE_HASH = re.compile(r"\b[0-9a-f]{64}\b")

Emitir = Callable[[dict], None]


class FrameworkIndisponivel(RuntimeError):
    """Infraestrutura (emulador, rede Fabric, modelo) fora do ar: os slides
    devem cair para o modo simulado, e nao mostrar isso como resultado."""


def gerar_evidencia_sintetica(lado: int = LADO, semente: int = 20261115) -> bytes:
    """Padrao abstrato deterministico de lado x lado bytes (o mesmo dos slides).

    O byte 706 vale 69, como no teste de adulteracao do trabalho (69 -> 68).
    """
    s = semente
    saida = bytearray(lado * lado)
    for i in range(lado * lado):
        x, y = i % lado, i // lado
        s = s * 16807 % 2147483647
        ruido = (s / 2147483647 - 0.5) * 22
        v = (128 + 55 * math.sin(x / 3.7 + y / 9) + 45 * math.cos(y / 4.9 - x / 7.3)
             + 18 * math.sin((x * y) / 40) + ruido)
        saida[i] = max(0, min(255, math.floor(v + 0.5)))
    if lado * lado > 706:
        saida[706] = 69
    return bytes(saida)


def mensagem_do_contrato(erro: str) -> str | None:
    """Extrai a mensagem devolvida pelo chaincode de um erro do peer CLI.

    Retorna None quando o erro nao veio do contrato (rede fora do ar etc.).
    """
    if any(s in erro.lower() for s in _SINAIS_REDE_FORA):
        return None
    achados = _RE_MSG_CONTRATO.findall(erro)
    return achados[-1].replace('\\"', '"') if achados else None


def _curto(h: str) -> str:
    return f"{h[:12]}…" if isinstance(h, str) and len(h) > 16 else str(h)


def resumir_comando(cmd: list) -> str:
    """Comando do peer CLI legivel no terminal dos slides: sem os caminhos de
    certificados TLS e com hashes abreviados (o comando executado e o completo)."""
    partes, pular = [], False
    for arg in map(str, cmd):
        if pular:
            pular = False
            continue
        if arg in _FLAGS_OCULTAS:
            pular = True
            continue
        if arg == "--tls":
            continue
        if arg.startswith("{"):
            arg = "'" + _RE_HASH.sub(lambda m: _curto(m.group(0)), arg) + "'"
        partes.append(arg)
    return " ".join(partes)


def resumir_saida(texto: str, limite: int = 240) -> str:
    """Ultima linha util da saida do peer, sem o prefixo de log, abreviada."""
    linhas = [ln.strip() for ln in (texto or "").splitlines() if ln.strip()]
    if not linhas:
        return "(sem saida)"
    ln = linhas[-1]
    if "->" in ln and ("INFO" in ln or "WARN" in ln):
        ln = _RE_PREFIXO_LOG.sub("", ln)
    ln = _RE_HASH.sub(lambda m: _curto(m.group(0)), ln)
    return ln if len(ln) <= limite else ln[:limite] + "…"


def _num(v):
    """Converte escalares numpy em tipos nativos (JSON)."""
    return v.item() if hasattr(v, "item") else v


def _fmt(v, casas: int = 4) -> str:
    try:
        return f"{float(v):.{casas}f}".rstrip("0").rstrip(".").replace(".", ",")
    except (TypeError, ValueError):
        return str(v)


def descrever_estagio(nome: str, d: dict) -> str:
    """Uma linha com a saida do estagio, para o terminal."""
    if d.get("executado") is False:
        return f"{nome}: nao executado ({d.get('motivo', '')})"
    detalhe = {
        "E1": f"similaridade {_fmt(d.get('score_similaridade'))}",
        "E2": f"probabilidade {_fmt(d.get('probabilidade_nsfw'), 5)}",
        "E3": f"idade estimada {_fmt(d.get('idade_estimada'), 1)}",
        "E4": f"escore {_fmt(d.get('score_grooming'))}",
        "E5": f"{d.get('n_anomalos')} de {d.get('n_registros')} registros anomalos",
    }.get(nome, "")
    return f"{nome}: {d.get('flag')} · {detalhe}"


_CAMPOS_ESTAGIO = ("executado", "flag", "score_similaridade", "probabilidade_nsfw", "idade_estimada",
                   "score_grooming", "n_anomalos", "n_registros", "motivo", "base_referencia_simulada")


def resumir_caso(resultado: dict, limiar_e4: float | None, laudo_url: str | None) -> dict:
    """Converte o retorno de executar_cenario_c4 no que os slides exibem."""
    estagios, custodia = {}, []
    for ev in resultado["evidencias"]:
        for nome, d in ev["estagios"].items():
            e = {k: _num(d[k]) for k in _CAMPOS_ESTAGIO if k in d}
            if "trechos_relevantes" in d:
                e["n_trechos"] = len(d["trechos_relevantes"] or [])
            estagios[nome] = e
        reg = ev.get("registro_custodia")
        if reg:
            custodia.append({
                "modalidade": ev["modalidade"],
                "provedor": ev["coleta"]["cloud_provider"],
                "evidence_id": reg.get("evidence_id"),
                "acao": reg.get("acao"),
                "status": reg.get("status"),
                "integridade_valida": (reg.get("verificacao_integridade") or {}).get("integridade_valida"),
            })
    av = resultado.get("avaliacao_caso") or {}
    return {
        "prioridade": av.get("prioridade"),
        "regra": av.get("regra_aplicada"),
        "justificativa": av.get("justificativa"),
        "indicios": [{"estagio": i["estagio"], "forca": i["forca"], "modalidade": i["modalidade"]}
                     for i in av.get("indicios", [])],
        "pendencias": av.get("pendencias", []),
        "ressalva": av.get("ressalva"),
        "estagios": estagios,
        "limiar_e4": limiar_e4,
        "custodia": custodia,
        "erros_custodia": resultado.get("erros_custodia", {}),
        "status_pipeline": resultado.get("status_pipeline"),
        "laudo": laudo_url,
    }


class PonteFramework:
    """Executa as demonstracoes no framework. Uma operacao por vez (lock),
    porque o peer CLI e os emuladores sao compartilhados."""

    def __init__(
        self,
        *,
        gravar: Callable[[str, bytes], None],
        ler: Callable[[str], bytes],
        coletar: Callable[[str], dict],
        registrar: Callable[[str, str, str], dict],
        consultar: Callable[[str], dict | None],
        verificar: Callable[[str, str], dict],
        transferir: Callable[[str, str, str, int], dict],
        adulterar: Callable[[bytes, int], tuple],
        executar_caso: Callable[[bool, bool, bool], tuple] | None = None,
        status: Callable[[], list] | None = None,
        emitir: Emitir | None = None,
        relogio: Callable[[], float] = time.monotonic,
    ):
        self._gravar, self._ler, self._coletar = gravar, ler, coletar
        self._registrar, self._consultar, self._verificar = registrar, consultar, verificar
        self._transferir, self._adulterar = transferir, adulterar
        self._executar_caso, self._status, self._relogio = executar_caso, status, relogio
        self._emitir = emitir or (lambda e: None)
        self._lock = threading.Lock()
        self.m1: dict | None = None
        self._preparos = 0
        self.ultima_verificacao: dict | None = None

    # ------------------------------------------------------------ terminal
    def _ev(self, tipo: str, txt: str = "", **extra) -> None:
        try:
            self._emitir({"t": tipo, "txt": txt, **extra})
        except Exception:  # o terminal nunca derruba a demonstracao
            pass

    def _py(self, txt: str) -> None:
        self._ev("py", txt)

    def _out(self, txt: str) -> None:
        self._ev("out", txt)

    # ------------------------------------------------------------ integridade e custodia
    def preparar_m1(self) -> dict:
        """Grava, coleta e registra uma evidencia nova (custodiante inicial Org1)."""
        with self._lock:
            t0 = self._relogio()
            self._ev("inicio", "Nova evidencia: coleta e registro no ledger")
            conteudo = gerar_evidencia_sintetica()
            try:
                self._py(f"s3.put_object(Bucket='{BUCKET}', Key='{KEY_M1}', Body=evidencia)  # {len(conteudo)} bytes sinteticos")
                self._gravar(KEY_M1, conteudo)
                self._py(f"coleta = collect_from_s3('{BUCKET}', '{KEY_M1}')")
                coleta = self._coletar(KEY_M1)
            except Exception as e:
                self._ev("err", f"coleta falhou: {e}")
                raise FrameworkIndisponivel(f"coleta no LocalStack falhou: {e}") from e
            h = coleta["hashes"]["sha256"]
            self._out(f"sha256 = {h}  (calculado no momento da coleta)")
            self._preparos += 1  # sufixo unico: a custodia sempre recomeca na Org1
            sufixo = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{self._preparos}"
            eid = f"evid-{CENARIO_M3}-{coleta['cloud_provider']}-{h[:12]}-{sufixo}"
            self._py(f"registrar_e_verificar('{eid}', sha256, coleta['collected_at'], 'aws', 'local', 'arquivo')")
            try:
                registro = self._registrar(eid, h, coleta["collected_at"])
            except Exception as e:
                self._ev("err", f"registro falhou: {e}")
                raise FrameworkIndisponivel(f"registro no ledger falhou: {e}") from e
            if registro.get("status") != "success":
                raise FrameworkIndisponivel(f"registro de custodia sem sucesso: {registro}")
            self._out(f"status = {registro.get('status')} · acao = {registro.get('acao')}")
            self.m1 = {"evidence_id": eid, "hash_coleta": h, "conteudo": conteudo,
                       "registro": registro, "latencia_registro_s": round(self._relogio() - t0, 3)}
            self.ultima_verificacao = None
            self._ev("fim", f"evidencia registrada em {_fmt(self.m1['latencia_registro_s'], 2)} s", ok=True)
            return self._estado_m1()

    def estado_m1(self) -> dict:
        with self._lock:
            return self._estado_m1()

    def _exigir_m1(self) -> dict:
        if self.m1 is None:
            raise FrameworkIndisponivel("evidencia ainda nao preparada")
        return self.m1

    def _estado_m1(self) -> dict:
        m1 = self._exigir_m1()
        try:
            ev = self._consultar(m1["evidence_id"]) or {}
        except Exception as e:
            raise FrameworkIndisponivel(f"consulta ao ledger falhou: {e}") from e
        return {
            "evidence_id": m1["evidence_id"],
            "hash_ledger": ev.get("hash_sha256"),
            "custodiante_atual": ev.get("custodiante_atual"),
            "agente_coletor": ev.get("agente_coletor_msp"),
            "historico": ev.get("historico_transferencias") or [],
            "registrado_em": ev.get("registrado_em"),
            "bytes": list(m1["conteudo"]),
            "lado": LADO,
            "latencia_registro_s": m1["latencia_registro_s"],
            "integridade": (self.ultima_verificacao or {}).get("integridade_valida"),
        }

    def verificar_m1(self, byte: int | None) -> dict:
        """Recoleta a evidencia (ou uma copia com 1 bit alterado) e verifica no ledger."""
        with self._lock:
            m1 = self._exigir_m1()
            t0 = self._relogio()
            self._ev("inicio", "VerificarIntegridade" + (f" com o byte {byte} alterado" if byte is not None else ""))
            detalhe = None
            try:
                if byte is None:
                    self._py(f"coleta = collect_from_s3('{BUCKET}', '{KEY_M1}')  # recoleta do original")
                    hash_recalc = self._coletar(KEY_M1)["hashes"]["sha256"]
                else:
                    self._py(f"conteudo = s3.get_object(Bucket='{BUCKET}', Key='{KEY_M1}')['Body'].read()")
                    conteudo = self._ler(KEY_M1)
                    if not 0 <= byte < len(conteudo):
                        raise ValueError(f"byte fora da evidencia: {byte}")
                    self._py(f"adulterado, d = adulterar_um_byte(conteudo, {byte})")
                    adulterado, detalhe = self._adulterar(conteudo, byte)
                    self._out(f"byte {detalhe['deslocamento']}: {detalhe['byte_antes']} -> {detalhe['byte_depois']}  (copia; o original nao muda)")
                    self._py(f"s3.put_object(Bucket='{BUCKET}', Key='{KEY_M1_ADULTERADA}', Body=adulterado)")
                    self._gravar(KEY_M1_ADULTERADA, adulterado)
                    self._py(f"coleta = collect_from_s3('{BUCKET}', '{KEY_M1_ADULTERADA}')")
                    hash_recalc = self._coletar(KEY_M1_ADULTERADA)["hashes"]["sha256"]
            except ValueError:
                raise
            except Exception as e:
                self._ev("err", f"recoleta falhou: {e}")
                raise FrameworkIndisponivel(f"recoleta falhou: {e}") from e
            self._out(f"sha256 = {hash_recalc}")
            self._py(f"verificar_integridade('{m1['evidence_id']}', coleta['hashes']['sha256'])")
            t1 = self._relogio()
            try:
                v = self._verificar(m1["evidence_id"], hash_recalc)
            except Exception as e:
                self._ev("err", f"VerificarIntegridade falhou: {e}")
                raise FrameworkIndisponivel(f"VerificarIntegridade falhou: {e}") from e
            self._out(f"integridade_valida = {v['integridade_valida']}")
            self.ultima_verificacao = {
                "evidence_id": m1["evidence_id"],
                "hash_original": v["hash_original"],
                "hash_recalculado": v["hash_recalculado"],
                "integridade_valida": v["integridade_valida"],
                "adulteracao": detalhe,
                "latencia_s": round(self._relogio() - t1, 3),
            }
            self._ev("fim", f"concluido em {_fmt(self._relogio() - t0, 2)} s", ok=True)
            return dict(self.ultima_verificacao)

    def transferir_m1(self, org: int, para: str) -> dict:
        """Envia TransferirCustodia assinada pela organizacao escolhida."""
        if org not in (1, 2) or para not in MSPS:
            raise ValueError("org deve ser 1 ou 2 e para, Org1MSP ou Org2MSP")
        with self._lock:
            m1 = self._exigir_m1()
            motivo = f"demonstracao na defesa: Org{org} transfere para {para}"
            t0 = self._relogio()
            self._ev("inicio", f"TransferirCustodia assinada pela Org{org}")
            self._py(f"transferir_custodia('{m1['evidence_id']}', '{para}', '{motivo}', org={org})")
            try:
                r = self._transferir(m1["evidence_id"], para, motivo, org)
                aceita, mensagem = True, None
                self._out(f"status = success · custodiante_atual = {r.get('custodiante_atual')} · "
                          f"confirmado no bloco em {_fmt(r.get('latencia_confirmacao_s'), 2)} s")
            except RuntimeError as e:
                msg = mensagem_do_contrato(str(e))
                if msg is None:
                    self._ev("err", f"a transacao nao chegou ao contrato: {e}")
                    raise FrameworkIndisponivel(f"transacao nao chegou ao contrato: {e}") from e
                aceita, mensagem = False, msg
                self._ev("err", f"RuntimeError: contrato recusou: {msg}")
            self._py(f"consultar_evidencia('{m1['evidence_id']}')")
            estado = self._estado_m1()
            self._out(f"custodiante_atual = {estado['custodiante_atual']} · "
                      f"{len(estado['historico'])} transferencia(s) no historico")
            self._ev("fim", "transacao aceita" if aceita else "transacao recusada pelo contrato", ok=aceita)
            return {"aceita": aceita, "mensagem": mensagem, "org": org, "para": para,
                    "latencia_s": round(self._relogio() - t0, 3),
                    "custodiante_atual": estado["custodiante_atual"], "historico": estado["historico"]}

    # ------------------------------------------------------------ caso multimodal
    def caso_m3(self, imagem: str, conversa: str, logs: str) -> dict:
        """Roda o caso multimodal com as entradas escolhidas."""
        try:
            flags = (ESCOLHAS_M3["imagem"][imagem], ESCOLHAS_M3["conversa"][conversa],
                     ESCOLHAS_M3["logs"][logs])
        except KeyError as e:
            raise ValueError(f"escolha invalida: {e}") from e
        if self._executar_caso is None:
            raise FrameworkIndisponivel("pipeline do caso multimodal nao configurado")
        with self._lock:
            t0 = self._relogio()
            self._ev("inicio", f"Caso multimodal (C4): imagem {imagem}, conversa {conversa}, logs {logs}")
            try:
                resultado, limiar, laudo_url = self._executar_caso(*flags)
            except Exception as e:
                self._ev("err", f"caso multimodal falhou: {e}")
                raise FrameworkIndisponivel(f"caso multimodal falhou: {e}") from e
            if resultado.get("avaliacao_caso") is None:
                raise FrameworkIndisponivel("nenhuma evidencia foi coletada no caso multimodal")
            resumo = resumir_caso(resultado, limiar, laudo_url)
            self._py("avaliar_caso(evidencias)  # regras R1 a R4, chamada pelo orquestrador do C4")
            self._out(f"{resumo['regra']}: {resumo['justificativa']} -> prioridade {resumo['prioridade']}")
            resumo["escolhas"] = {"imagem": imagem, "conversa": conversa, "logs": logs}
            resumo["latencia_s"] = round(self._relogio() - t0, 3)
            self._ev("fim", f"pipeline {resumo['status_pipeline']} em {_fmt(resumo['latencia_s'], 1)} s", ok=True)
            return resumo

    # ------------------------------------------------------------ saude
    def saude(self) -> dict:
        itens = []
        if self._status is not None:
            try:
                itens = [{"rotulo": r, "ok": bool(ok), "detalhe": d} for r, ok, d in self._status()
                         if not r.startswith("log ")]
            except Exception as e:
                itens = [{"rotulo": "status", "ok": False, "detalhe": str(e)}]
        return {"ok": all(i["ok"] for i in itens) if itens else False, "itens": itens,
                "m1_pronto": self.m1 is not None}


# ---------------------------------------------------------------- reais
def criar_runner(emitir: Emitir, executar: Callable = subprocess.run) -> Callable:
    """Runner do peer CLI que mostra no terminal dos slides cada comando
    executado (com a organizacao que assina) e a sua saida."""
    def runner(cmd, **kw):
        quem = (kw.get("env") or {}).get("CORE_PEER_LOCALMSPID", "")
        emitir({"t": "sh", "txt": f"[{quem}] $ {resumir_comando(cmd)}"})
        t0 = time.monotonic()
        r = executar(cmd, **kw)
        bruto = (r.stdout or "").strip() or (r.stderr or "").strip()
        try:
            from modulo_blockchain.registrar_custodia import _decodificar_octal
            bruto = _decodificar_octal(bruto)
        except Exception:
            pass
        emitir({"t": "out" if r.returncode == 0 else "err",
                "txt": f"{resumir_saida(bruto)}  ({(time.monotonic() - t0) * 1000:.0f} ms)"})
        return r
    return runner


def dependencias_reais(emitir: Emitir) -> dict:  # pragma: no cover
    """Componentes reais do framework (importados aqui, e nao no topo, para
    que os testes rodem sem boto3, Fabric ou modelos)."""
    from ccf_cli.cli import verificar_status
    from modulo_blockchain.registrar_custodia import (
        consultar_evidencia,
        registrar_e_verificar,
        transferir_custodia,
        verificar_integridade,
    )
    from modulo_coleta.aws_collector import collect_from_s3, get_s3_client
    from modulo_integracao.cenarios_simulacao.executar_adulteracao_real import adulterar_um_byte

    s3 = get_s3_client()
    runner = criar_runner(emitir)

    def gravar(key, conteudo):
        if BUCKET not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
            s3.create_bucket(Bucket=BUCKET)
        s3.put_object(Bucket=BUCKET, Key=key, Body=conteudo)

    return {
        "gravar": gravar,
        "ler": lambda key: s3.get_object(Bucket=BUCKET, Key=key)["Body"].read(),
        "coletar": lambda key: collect_from_s3(BUCKET, key),
        "registrar": lambda eid, h, ts: registrar_e_verificar(
            evidence_id=eid, hash_sha256=h, timestamp=ts, csp_origem="aws",
            regiao="local", tipo_artefato="arquivo", runner=runner),
        "consultar": lambda eid: consultar_evidencia(eid, runner=runner),
        "verificar": lambda eid, h: verificar_integridade(eid, h, runner=runner),
        "transferir": lambda eid, para, motivo, org: transferir_custodia(eid, para, motivo, org=org, runner=runner),
        "adulterar": adulterar_um_byte,
        "executar_caso": criar_executor_caso_real(emitir, runner),
        "status": verificar_status,
    }


def criar_executor_caso_real(emitir: Emitir, runner: Callable) -> Callable[[bool, bool, bool], tuple]:  # pragma: no cover
    """Executor do caso multimodal com os componentes do executar_c4_real,
    mostrando cada coleta, estagio, registro e o laudo no terminal dos slides.

    Os modelos sao carregados uma vez (na primeira chamada) e reaproveitados.
    """
    cache: dict[str, Any] = {}
    py = lambda txt: emitir({"t": "py", "txt": txt})  # noqa: E731
    out = lambda txt: emitir({"t": "out", "txt": txt})  # noqa: E731

    def executar(controle_imagem: bool, controle_texto: bool, controle_logs: bool):
        from modulo_blockchain.registrar_custodia import registrar_e_verificar, verificar_integridade
        from modulo_integracao.cenarios_simulacao import executar_c4_real as c4
        from modulo_integracao.cenarios_simulacao.cenario_c4 import executar_cenario_c4
        from modulo_integracao.cenarios_simulacao.custodia_real import id_evidencia, tipo_artefato
        from modulo_integracao.cenarios_simulacao.preparar_ambiente_c1_c3 import (
            BUCKET_GCS, BUCKET_S3, CONTAINER_AZURE)
        from modulo_integracao.cenarios_simulacao.preparar_ambiente_c4 import BLOB_LOGS, BLOB_TEXTO, KEY_IMAGEM
        from modulo_integracao.laudo_pericial import gerar_pdf_laudo_caso, montar_conteudo_laudo_caso

        if "estagios" not in cache:
            py("triagem, explicito, idade, grooming, anomalias, limiar = _estagios()  # carrega os modelos")
            cache["estagios"] = c4._estagios()
        triagem, explicito, idade, grooming, anomalias, limiar = cache["estagios"]

        def coletor(fn, chamada):
            def coletar():
                py(chamada)
                coleta, conteudo = fn()
                out(f"sha256 = {coleta['hashes']['sha256']} · {coleta.get('size_bytes', '?')} bytes")
                return coleta, conteudo
            return coletar

        def estagio(nome, fn, chamada):
            def rodar(entrada):
                py(chamada)
                r = fn(entrada)
                out(descrever_estagio(nome, r))
                return r
            return rodar

        coletores = {
            "imagem": coletor(c4._coletor_imagem(controle_imagem),
                              f"collect_from_s3('{BUCKET_S3}', '{KEY_IMAGEM[controle_imagem]}')"),
            "texto": coletor(c4._coletor_texto(controle_texto),
                             f"collect_from_blob('{CONTAINER_AZURE}', '{BLOB_TEXTO[controle_texto]}')"),
            "logs": coletor(c4._coletor_logs(controle_logs),
                            f"collect_from_gcs('{BUCKET_GCS}', '{BLOB_LOGS[controle_logs]}')"),
        }

        def registrar(_eid, h, md):
            eid = id_evidencia(CENARIO_M3, md, h)
            py(f"registrar_e_verificar('{eid}', sha256, ...)  # {md['modalidade']} com indicio")
            r = registrar_e_verificar(evidence_id=eid, hash_sha256=h, timestamp=md["collected_at"],
                                      csp_origem=md["cloud_provider"], regiao="local",
                                      tipo_artefato=tipo_artefato(md), runner=runner)
            out(f"status = {r['status']} · acao = {r['acao']}")
            return r

        resultado = executar_cenario_c4(
            coletar_imagem=coletores["imagem"], coletar_texto=coletores["texto"],
            coletar_logs=coletores["logs"],
            triagem_fn=estagio("E1", triagem, "triage(imagem, base_referencia_simulada)  # E1 PDQ"),
            explicito_fn=estagio("E2", explicito, "classify_explicit_content(imagem, opennsfw2)  # E2"),
            idade_fn=estagio("E3", idade, "classify_age(imagem, mivolo)  # E3"),
            grooming_fn=estagio("E4", grooming, f"classificar_conversa(mensagens, e4, threshold={limiar:.4f})  # E4"),
            anomalias_fn=estagio("E5", anomalias, "detect_anomalies(registros, isolation_forest)  # E5"),
            custody_register_fn=registrar,
        )
        # como no executar_c4_real: recoleta e confere cada evidencia registrada
        for ev in resultado["evidencias"]:
            reg = ev["registro_custodia"]
            if not reg or reg.get("status") != "success":
                continue
            recoleta, _ = coletores[ev["modalidade"]]()
            eid = id_evidencia(CENARIO_M3, ev["coleta"], ev["coleta"]["hashes"]["sha256"])
            py(f"verificar_integridade('{eid}', recoleta['hashes']['sha256'])")
            v = verificar_integridade(eid, recoleta["hashes"]["sha256"], runner=runner)
            out(f"integridade_valida = {v['integridade_valida']}")
            reg["verificacao_integridade"] = {
                "hash_original": v["hash_original"], "hash_recalculado": v["hash_recalculado"],
                "integridade_valida": v["integridade_valida"]}

        laudo_url = None
        if resultado["avaliacao_caso"] is not None:
            SAIDA.mkdir(exist_ok=True)
            destino = SAIDA / LAUDO_M3
            py(f"gerar_pdf_laudo_caso(montar_conteudo_laudo_caso(resultado, ...), '{destino.relative_to(Path.cwd()) if destino.is_relative_to(Path.cwd()) else destino}')")
            conteudo = montar_conteudo_laudo_caso(resultado, limiar_e4=limiar,
                                                  declaracoes=c4._declaracoes(resultado))
            gerar_pdf_laudo_caso(conteudo, str(destino))
            out(f"laudo gravado: {destino.stat().st_size:,} bytes".replace(",", "."))
            laudo_url = f"/laudo/{LAUDO_M3}?t={int(time.time())}"
        return resultado, limiar, laudo_url

    return executar


def json_evento(evento: dict) -> str:
    return json.dumps(evento, ensure_ascii=False, default=str)
