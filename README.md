# CSAM-CloudForensics (CCF)

Framework de perícia digital multimodal para apoiar investigações de exploração sexual infantil online (CSAM) em ambientes de nuvem. Integra coleta forense com hash no momento da aquisição, triagem por inteligência artificial com taxas de erro declaradas, explicabilidade das classificações e cadeia de custódia em Hyperledger Fabric, com laudo pericial em PDF.

Repositório do Trabalho de Conclusão de Curso *Perícia digital multimodal em ambientes de nuvem para combate à exploração sexual infantil online (CSAM): um framework investigativo baseado em inteligência artificial explicável e blockchain*.

- **Autora:** Lorena de Oliveira Guedes
- **Orientador:** Prof. Antônio Marcos Selmini
- **Instituição:** ESPM, Sistemas de Informação, 2026

> **Aviso ético.** Nenhum material ilícito foi obtido, armazenado ou processado em qualquer etapa deste trabalho. Todos os dados são sintéticos ou proxy públicos (UTKFace, PAN 2012), e os provedores de nuvem são emuladores locais. O framework produz **indícios para revisão pericial humana**, nunca uma conclusão sobre a prática de crime.

## Visão geral

```
Coleta (AWS, Azure, GCP emulados e Docker) ── SHA-256 no momento da coleta
   │
   ▼
Análise por IA
   E1  triagem por hash perceptual (PDQ)
   E2  conteúdo explícito (OpenNSFW2)
   E3  estimativa de idade (MiVOLO)
   E4  aliciamento em conversas (embeddings multilíngues + regressão logística)
   E5  anomalias em logs de acesso (Isolation Forest)
   E6  explicabilidade: LIME (imagens) e oclusão por mensagem (texto)
   │
   ▼
Avaliação do caso (regras R1 a R4) ──► Cadeia de custódia (Hyperledger Fabric, contrato v2)
   │
   ▼
Laudo pericial em PDF (hashes, metadados, classificações, explicações e histórico de custódia)
```

## Principais resultados

Resultados obtidos em laboratório, com provedores emulados e dados sintéticos e proxy. Não representam desempenho em investigações reais. A discussão completa está no Capítulo 5 do TCC.

| Componente | Resultado |
|---|---|
| Coleta e integridade | 1.000 de 1.000 coletas íntegras (IC de 95%: 99,62% a 100%); hash idêntico ao do `sha256sum` |
| E1 – hash perceptual | Precisão 1,00 e nenhum falso positivo em 2.000 negativos; revocação 0,69 no limiar operacional de 10 bits (0,76 em 31 bits), limitada por recorte e marca-d'água |
| E2 – conteúdo explícito | Não medido, por restrição ética (exigiria imagens explícitas rotuladas) |
| E3 – idade | MiVOLO no UTKFace: precisão 98,21%, revocação 87,30% (110 de 126 menores), F1 0,924; possível sobreposição com o treinamento do modelo |
| E4 – aliciamento | AUC 0,870 nos negativos duros; revocação 0,844 com 28,7% de falsos positivos; uso restrito à triagem com revisão humana |
| E5 – anomalias | F1 0,947 para anomalias marcadas (severidade 1,0); 0,668 para anomalias sutis (severidade 0,10); dados sintéticos |
| Cadeia de custódia | Registro, transferência entre duas organizações com rejeição das tentativas indevidas, detecção da alteração de 1 bit e cadeia reconstituída do ledger; latência mediana de 2,16 s |
| Explicabilidade | Estabilidade do LIME (Jaccard) de 0,73, com o hash do mapa de importância registrado no laudo |

## Estrutura do repositório

```
ccf-framework/
├── ccf                         # atalho da interface de linha de comando
├── ccf_cli/                    # comandos ./ccf (status, ambiente, fabric, cenario, demo...)
├── modulo_coleta/              # coletores AWS S3, Azure Blob, GCS e Docker + hashing (SHA-256/MD5)
├── modulo_ia/                  # estágios E1 a E6, modelos e experimentos
├── modulo_blockchain/
│   ├── chaincode/custody/      # contrato de custódia em Go (v2)
│   └── registrar_custodia.py   # cliente Python (peer CLI)
├── modulo_integracao/
│   ├── cenarios_simulacao/     # cenários C1 a C4, adulteração, custódia completa, benchmark
│   ├── avaliacao_caso.py       # regras R1 a R4 do caso multimodal
│   ├── laudo_pericial.py       # geração do laudo em PDF
│   └── logs/                   # logs de execução e laudos dos cenários
├── docs/
│   ├── ADR/                    # registros de decisão arquitetural
│   ├── validacao/              # comparação com ferramentas, matriz de riscos, rastreabilidade normativa
│   └── tcc/                    # texto e figuras do Capítulo 5
├── docker-compose.yml          # emuladores LocalStack, Azurite e fake-gcs-server
├── pyproject.toml / poetry.lock
└── LICENSE
```

## Pré-requisitos

- Ubuntu 22.04 LTS (nativo ou WSL2 no Windows)
- Docker e Docker Compose
- Python 3.11 e Poetry 2.x
- Go 1.22 ou superior (chaincode)
- Hyperledger Fabric 2.5 (`fabric-samples`) em `~/fabric-dev/fabric-samples`
- Conta gratuita no LocalStack (token de autenticação)

## Instalação

```bash
git clone https://github.com/lorenaguedes/ccf-framework.git
cd ccf-framework
poetry env use python3.11
poetry install
```

Dependências instaladas fora do Poetry (limitação conhecida, ver ADR 006 e ADR 007):

```bash
poetry run pip install "setuptools<81"
poetry run pip install --no-build-isolation "git+https://github.com/WildChlamydia/MiVOLO.git"
poetry run pip install --force-reinstall "torchvision==0.28.0" --index-url https://download.pytorch.org/whl/cpu
```

Crie o arquivo `.env` com o token do LocalStack (ver ADR 002):

```
LOCALSTACK_AUTH_TOKEN=ls-seu-token-aqui
```

## Execução

```bash
./ccf ambiente          # sobe os emuladores (./ccf ambiente parar para encerrar)
./ccf fabric iniciar    # rede Fabric, canal ccfchannel e contrato v2
./ccf status            # confere emuladores, rede, versão do contrato e logs
./ccf preparar          # grava as evidências sintéticas nos emuladores
```

Se a rede Fabric já existir, `./ccf fabric deploy` atualiza o contrato e preserva o ledger. `./ccf fabric parar` **apaga o ledger**.

| Comando | O que faz |
|---|---|
| `./ccf cenario c1` a `c4` | Executa um cenário (`--controle` no C2 e no C4; `--forcado` no C1) |
| `./ccf cenario adulteracao` | Altera 1 byte de uma cópia e verifica a detecção |
| `./ccf cenario custodia` | Transferência Org1 → Org2, tentativas indevidas e cadeia reconstituída |
| `./ccf cenario todos` | Executa todos os cenários |
| `./ccf benchmark` | 1.000 coletas e 100 registros no ledger |
| `./ccf demo --pausar` | C4, controle e adulteração, com pausa entre os passos |
| `./ccf resumo` / `./ccf laudos` | Resume os logs / lista os laudos gerados |
| `./ccf testes --go` | Testes Python e do chaincode |

Os cenários também podem ser executados diretamente, por exemplo `poetry run python -m modulo_integracao.cenarios_simulacao.executar_c4_real`. Os laudos ficam em `modulo_integracao/logs/`.

**Problema conhecido:** se a instalação do chaincode falhar com `broken pipe`, desative "Use containerd for pulling and storing images" no Docker Desktop (ADR 001).

## Testes

| Módulo | Testes |
|---|---|
| Coleta | 24 |
| IA (E1 a E6) | 58 |
| Integração | 92 |
| Cliente de custódia (Python) | 21 |
| Interface de linha de comando | 14 |
| Chaincode (Go) | 19 |
| **Total** | **228** |

```bash
poetry run pytest
./ccf testes --go
```

## Apresentação da defesa

Os slides da defesa, com demonstrações ao vivo no framework, estão no branch [`apresentacao`](https://github.com/lorenaguedes/ccf-framework/tree/apresentacao), separado para não alterar o estado do repositório descrito no TCC. Nesse branch:

```bash
./ccf status
./ccf apresentacao      # http://localhost:8765
```

## Documentação

- `docs/ADR/`: 001 (Docker containerd e Fabric), 002 (licenciamento do LocalStack), 003 (testes do chaincode), 006 (setuptools e MiVOLO), 007 (torch e torchvision), 008 (generalização do classificador de aliciamento). Os números 004 e 005 não foram utilizados.
- `docs/validacao/`: comparação com ferramentas forenses (SHA-256, ExifTool, ImageHash), matriz de riscos, rastreabilidade normativa e teste de gradação do E2 com imagens legais de bancos de imagens.
- `docs/tcc/`: texto e figuras do Capítulo 5.

## Limitações

- Ambiente de laboratório: provedores emulados e dados sintéticos e proxy.
- E2 sem métricas de erro; E3 não executado nos cenários integrados.
- Rede Fabric de teste, com duas organizações numa única máquina e sem teste de carga.
- Horário da coleta informado pelo cliente e identidade registrada no nível da organização.
- Laudo sem assinatura digital e sem validação jurídica independente.

## Conformidade ética e legal

O desenvolvimento seguiu as Resoluções CNS nº 466/2012 e nº 510/2016, o Estatuto da Criança e do Adolescente e, como diretriz, os princípios de necessidade e minimização da LGPD: o ledger guarda apenas hashes e metadados, nunca o conteúdo das evidências.

## Como citar

GUEDES, Lorena de Oliveira. **Perícia digital multimodal em ambientes de nuvem para combate à exploração sexual infantil online (CSAM)**: um framework investigativo baseado em inteligência artificial explicável e blockchain. 2026. Trabalho de Conclusão de Curso (Bacharelado em Sistemas de Informação) – Escola Superior de Propaganda e Marketing, São Paulo, 2026.

## Licença

[MIT](LICENSE)
