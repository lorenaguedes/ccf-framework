
# CCF — Framework de Perícia Digital Multi-Modal para Combate ao CSAM

Framework de perícia digital multi-modal e distribuído que integra Inteligência
Artificial (visão computacional, PLN e detecção de anomalias), Inteligência
Artificial Explicável (XAI/LIME/SHAP) e Blockchain (Hyperledger Fabric) para
detecção, coleta e preservação de evidências de CSAM em ambientes de nuvem.

Trabalho de Conclusão de Curso.
Autora: Lorena Guedes.

## Status do Projeto

**Todas as fases técnicas do cronograma (F1–F6) concluídas e validadas.**

- ✅ Módulo de Coleta Multi-Nuvem (AWS, Azure, GCP, Docker)
- ✅ Módulo de Blockchain (Hyperledger Fabric — chaincode de custódia)
- ✅ Módulo de IA Multi-Modal (6 estágios: E1–E6)
- ✅ Módulo de Integração (cenários C1–C3 da Tabela 16 + C4 multimodal adicional, RF14; laudo pericial RF12)
- ✅ Fase 6 — Validação (comparação com ferramentas tradicionais, matriz de riscos)

## Arquitetura

```
ccf-framework/
├── docs/
│   ├── ADR/                  # 8 Architecture Decision Records
│   └── validacao/            # Comparação com ferramentas tradicionais, matriz de riscos, testes qualitativos
├── modulo_coleta/            # Conectores AWS, Azure, GCP, Docker + hashing forense
├── modulo_blockchain/
│   └── chaincode/custody/    # Chaincode Go: registro, transferência, verificação de custódia
├── modulo_ia/
│   ├── perceptual_hash.py       # E1 — Hash Perceptual (PDQ Hash)
│   ├── triagem.py               # E1 — Triagem contra base de hashes conhecidos
│   ├── visao_computacional.py   # E2 — Classificação de conteúdo (OpenNSFW2)
│   ├── estimativa_idade.py      # E3 — Estimativa de idade (MiVOLO)
│   ├── deteccao_grooming.py     # E4 — Detecção de grooming (embeddings, PAN12)
│   ├── deteccao_anomalias.py    # E5 — Detecção de anomalias (Isolation Forest)
│   ├── xai.py                   # E6 — Explicabilidade (LIME + score de concordância)
│   └── models/                  # Pesos de modelos fine-tuned (fora do Git, ver .gitignore)
├── modulo_integracao/
│   ├── cenarios_simulacao/      # Orquestradores C1, C2, C3 (RF14) + scripts de execução real
│   ├── laudo_pericial.py        # Gerador de laudo PDF (RF12)
│   └── logs/                    # Logs de execução e laudos gerados
├── docker-compose.yml         # Emuladores multi-cloud (LocalStack, Azurite, fake-gcs-server)
└── pyproject.toml
```

## Pré-requisitos

- SO: Ubuntu 22.04 LTS (nativo ou via WSL2 no Windows)
- Docker + Docker Compose
- Python 3.11
- Poetry 2.x
- Go 1.22+ (para compilar o chaincode)
- Git

## Instalação

### 1. Clonar o repositório

```
git clone https://github.com/lorenaguedes/ccf-framework.git
cd ccf-framework
```

### 2. Instalar dependências Python

```
poetry env use python3.11
poetry install
```

**Dependências instaladas fora do Poetry** (limitação conhecida, ver ADR 006/007):

```
poetry run pip install "setuptools<81"
poetry run pip install --no-build-isolation "git+https://github.com/WildChlamydia/MiVOLO.git"
poetry run pip install --force-reinstall "torchvision==0.28.0" --index-url https://download.pytorch.org/whl/cpu
```

### 3. Subir os emuladores multi-cloud (AWS/Azure/GCP)

```
docker compose up -d
docker compose ps
```

**Nota sobre o LocalStack:** exige conta gratuita e token de autenticação
(mudança de licenciamento em mar/2026 — ver ADR 002). Configure em `.env`:
```
LOCALSTACK_AUTH_TOKEN=ls-seu-token-aqui
```

### 4. Rodar os testes

```
poetry run pytest --cov --cov-report=term-missing
```

Resultado esperado: 70+ testes passando, ~98% de cobertura de código de produção.

### 5. Subir a rede Hyperledger Fabric e instalar o chaincode

```
cd ~/fabric-dev/fabric-samples/test-network
./network.sh up createChannel -c ccfchannel -ca
./network.sh deployCC -ccn custody -ccp ~/projetos/ccf-framework/modulo_blockchain/chaincode/custody -ccl go -c ccfchannel
```

**Atualizacao do chaincode (rede ja em execucao):** a versao 2.0 do contrato
valida o formato do hash e o timestamp, usa o MSP do certificado como agente
coletor e restringe a transferencia de custodia ao custodiante atual (a funcao
`RegistrarEvidencia` passou a ter 6 argumentos, sem o agente). Reimplante com
uma nova sequencia; os registros ja gravados sao preservados:

```
./network.sh deployCC -ccn custody -ccp ~/projetos/ccf-framework/modulo_blockchain/chaincode/custody -ccl go -c ccfchannel -ccv 2.0 -ccs 2
```

**Nota de compatibilidade:** se falhar com `broken pipe`, desabilite "Use
containerd for pulling and storing images" em Docker Desktop → Settings →
General (ver ADR 001).

### 6. Executar os cenários de simulação forense (RF14)

Os emuladores não persistem dados entre reinícios: semeie as evidências
sintéticas antes dos cenários. O registro na cadeia de custódia é feito
pelo próprio script (peer CLI via `modulo_blockchain.registrar_custodia`),
com conferência do hash gravado no ledger, e cada execução gera o laudo
em `modulo_integracao/logs/`.

```
poetry run python -m modulo_integracao.cenarios_simulacao.preparar_ambiente_c1_c3
poetry run python -m modulo_integracao.cenarios_simulacao.executar_c1_real
poetry run python -m modulo_integracao.cenarios_simulacao.executar_c1_real --validar-ramo-nsfw   # classificador forçado, declarado no laudo
poetry run python -m modulo_integracao.cenarios_simulacao.executar_c2_real
poetry run python -m modulo_integracao.cenarios_simulacao.executar_c3_real   # gera 3 laudos por provedor + laudo_c3_consolidado.pdf
poetry run python -m modulo_integracao.cenarios_simulacao.executar_adulteracao_real   # teste negativo: a adulteracao de 1 byte e detectada
poetry run python -m modulo_integracao.cenarios_simulacao.executar_custodia_completa_real   # H2: transferencia Org1->Org2, rejeicoes e cadeia reconstituida do ledger
```

**Cenário C4 (caso multimodal, adicional à Tabela 16).** Reúne imagem (AWS),
conversa (Azure) e logs de acesso (GCP) sintéticos em um único caso, aplica
E1/E2/E4/E5 (E3 somente se o E2 sinalizar NSFW), avalia o caso por regras
explícitas (R1–R4, ver `modulo_integracao/avaliacao_caso.py`: prioridade de
revisão, sem soma de escores) e emite o laudo do caso. O caso de controle
benigno deve resultar em prioridade BAIXA e nenhum registro de custódia.

```
poetry run python -m modulo_integracao.cenarios_simulacao.preparar_ambiente_c4
poetry run python -m modulo_integracao.cenarios_simulacao.executar_c4_real
poetry run python -m modulo_integracao.cenarios_simulacao.executar_c4_real --controle
```

## Interface de linha de comando (`./ccf`)

Atalho para não digitar módulos longos. Todas as execuções usam dados sintéticos.

```bash
./ccf status                 # emuladores, rede Fabric, versão do chaincode (esperada 2.0) e logs
./ccf ambiente               # sobe LocalStack, Azurite e fake-gcs-server   (./ccf ambiente parar)
./ccf fabric iniciar         # rede Fabric + canal + chaincode v2           (./ccf fabric deploy atualiza o chaincode, ledger preservado)
./ccf preparar               # evidências sintéticas nos emuladores e container do C2
./ccf cenario c4             # c1 | c2 | c3 | c4 | adulteracao | custodia | todos
./ccf cenario c4 --controle  # caso de controle benigno (também c2)
./ccf cenario c1 --forcado   # classificador forçado, declarado no laudo
./ccf benchmark              # 1.000 coletas (integridade SHA-256, latência) + 100 registros no ledger (latência de confirmação); log em modulo_integracao/logs/benchmark_framework.json
./ccf demo --pausar          # C4, controle e adulteração, com Enter entre os passos (--completo inclui C1–C3)
./ccf resumo                 # tabela dos logs        ./ccf laudos   # lista os PDFs
./ccf testes --go            # pytest + go test do chaincode
```

`./ccf status` aponta chaincode desatualizado antes de qualquer execução; `./ccf demo` aborta se a infraestrutura estiver incompleta. `./ccf --ajuda` lista os comandos.

## Apresentação da defesa (`./ccf apresentacao`)

Slides da defesa com demonstrações ao vivo no framework real. Nos slides de resultado, um terminal mostra cada passo no momento em que ele é executado: as chamadas Python e os comandos `peer` da rede Fabric, com a saída.

- **Integridade e custódia:** uma evidência sintética é gravada no LocalStack, coletada (SHA-256 na coleta) e registrada no ledger. Na demonstração, 1 bit de uma cópia é alterado e o framework chama `VerificarIntegridade`. Depois, transferências de custódia assinadas pela Org1 ou pela Org2 são aceitas ou recusadas pelo contrato v2.
- **Caso multimodal (C4):** escolhem-se as entradas do caso (imagem na base de referência ou fora dela, conversa suspeita ou normal, logs com ou sem anomalias), e o orquestrador do C4 roda coleta, E1 a E5, regras R1 a R4, custódia, verificação na recoleta e laudo em PDF.
- **Prevalência e precisão:** a eq. (5.1) calculada nos slides para a prevalência e o conjunto escolhidos.

```bash
./ccf status          # tudo [OK]?
./ccf apresentacao    # abre em http://localhost:8765 (o Chrome do Windows acessa a WSL por localhost)
```

Ao iniciar, o servidor prepara as evidências e carrega os modelos em segundo plano. Nos slides, **S** mostra o status, **N** as notas e **F** a tela cheia. Se o servidor não responder ou uma chamada falhar, os slides passam sozinhos para o modo simulado; o mesmo arquivo `modulo_apresentacao/web/index.html`, aberto direto no navegador, é o plano B offline. Para trocar a Figura 8, salve a nova versão em `modulo_apresentacao/web/figuras/figura8.png`. O código usa só a biblioteca padrão e é testado com dublês (`modulo_apresentacao/tests`). As evidências das demonstrações recebem o prefixo `evid-banca-`, e o laudo é gravado em `modulo_apresentacao/saida/`, separado dos logs dos cenários.

## Testes e Qualidade

| Módulo | Testes | Cobertura |
|---|---|---|
| Coleta Multi-Nuvem (AWS/Azure/GCP/Docker) | 27+ | ~100% |
| Blockchain (chaincode custody) | 19 (Go) + 21 (cliente Python) | — |
| IA Multi-Modal (E1–E6) | 54 | 97% (`modulo_ia`; E4: 96%) |
| Integração (C1/C2/C3 + Laudo Pericial + adulteração + C4 multimodal + custódia completa) | 74 | — |

## Estágios do Pipeline de IA (Tabela 12, PGT)

| Estágio | Técnica | Status | Resultado-Chave |
|---|---|---|---|
| E1 — Hash Perceptual | PDQ Hash | ✅ | 12 testes, MATCH/NOMATCH funcional |
| E2 — Visão Computacional | OpenNSFW2 (pré-treinado) | ✅ | Validado com conteúdo neutro e borderline |
| E3 — Estimativa de Idade | MiVOLO | ✅ | Recall MENOR: 86,51% (zero-shot, supera fine-tuning próprio) |
| E4 — Detecção de Grooming | Embeddings multilíngues + regressão logística (PAN12, rótulos por janela) | ✅ | AUC 0,870 nos negativos duros; triagem sujeita a revisão humana (ADR 008) |
| E5 — Detecção de Anomalias | Isolation Forest | ✅ | 7 testes, detecção de outliers sintéticos validada |
| E6 — XAI Transversal | LIME + score de concordância | ✅ | Divergência LIME/SHAP documentada como achado |

## Decisões Técnicas Documentadas (ADRs)

Ver `docs/ADR/` para o histórico completo:
1. Incompatibilidade Docker containerd/Fabric
2. Mudança de licenciamento do LocalStack
3. Migração shimtest → counterfeiter (testes de chaincode)
4–5. (reservado)
6. Compatibilidade setuptools/MiVOLO
7. Compatibilidade torch/torchvision
8. Limitação de generalização do classificador de grooming (atualizado após redesenho)

## Validação (Fase 6)

Ver `docs/validacao/` para:
- Comparação formal com ferramentas forenses tradicionais (SHA-256, ExifTool, ImageHash)
- Matriz de riscos técnicos, legais e éticos (21 riscos identificados, 15 mitigados)
- Testes qualitativos do pipeline E2/E3 com imagens reais consentidas

## Conformidade Ética e Legal

Este projeto opera exclusivamente com datasets proxy éticos e emuladores
locais, sem acesso a material ilícito real ou infraestrutura de produção de
terceiros, em conformidade com as Resoluções CNS nº 466/2012 e nº 510/2016,
o ECA (art. 241-B §2º) e a LGPD.

## Licença

MIT
