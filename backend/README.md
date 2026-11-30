# ClinIA — Backend

Monólito modular em **Python 3.12 + FastAPI + SQLAlchemy 2.0 + PostgreSQL**.

Alimenta o painel CRM (Next.js) e conecta o agente de IA aos canais de mensagem (WhatsApp). Escopo: **atendimento administrativo** — nunca prontuário.

---

## Pré-requisitos

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- Docker + Docker Compose (para banco de dados)

---

## Rodar com Docker

```bash
cd backend

# Subir banco e API
cp .env.example .env     # ajuste os valores; .env nunca é commitado
make up                  # sobe postgres + api com reload
```

Acesse: `http://localhost:8000/api/v1/health`

---

## Rodar localmente (sem Docker)

```bash
cd backend

uv venv --python 3.12
source .venv/bin/activate
uv pip install -e ".[dev]"

cp .env.example .env     # ajuste DATABASE_URL para apontar ao postgres local

make migrate             # aplica as migrações
make dev                 # inicia uvicorn com reload
```

---

## Variáveis de ambiente

Veja `.env.example` para a lista completa. Variáveis obrigatórias em produção:

| Variável | Descrição |
|----------|-----------|
| `DATABASE_URL` | URL asyncpg do PostgreSQL principal |
| `TEST_DATABASE_URL` | URL asyncpg do PostgreSQL de testes |
| `JWT_SECRET` | Segredo para assinar tokens JWT |
| `CORS_ORIGINS` | Origens permitidas (separadas por vírgula) |
| `CAMINHO_DO_CRM` | Caminho/URL do CRM externo |
| `AGENT_PROVIDER` | `fake` (testes) ou `gemini` |
| `WHATSAPP_MODE` | `simulator` (padrão) ou `cloud`; em `cloud` todas as `WHATSAPP_*` são obrigatórias |

---

## Comandos do Makefile

| Comando | O que faz |
|---------|-----------|
| `make up` | Sobe todos os serviços Docker |
| `make down` | Para os serviços Docker |
| `make dev` | Inicia a API com uvicorn --reload |
| `make migrate` | Aplica migrações Alembic (`upgrade head`) |
| `make revision m="..."` | Cria nova revisão Alembic com autogenerate |
| `make seed` | Executa script de seed |
| `make test` | Roda a suíte de testes |
| `make test-cov` | Testes com relatório de cobertura |
| `make lint` | Verifica código com ruff |
| `make format` | Formata código com ruff |

---

## Rodar os testes

Testes unitários (sem banco):

```bash
make test
# ou apenas unitários:
.venv/bin/pytest tests/unit -v
```

Testes de integração (requerem `db_test` do Docker):

```bash
make up
make test
```

---

## Estrutura do projeto

```
backend/
├── app/
│   ├── main.py                   # create_app() — fábrica da aplicação
│   ├── api/
│   │   ├── deps.py               # dependências compartilhadas (get_db, auth)
│   │   └── routes/               # um arquivo por área de negócio
│   ├── core/
│   │   ├── config.py             # Settings (Pydantic Settings)
│   │   ├── database.py           # engine async, sessionmaker, get_db
│   │   ├── security.py           # JWT e hashing (Fase 1)
│   │   ├── logging.py            # structlog JSON + middleware request_id
│   │   ├── errors.py             # hierarquia de erros e handlers
│   │   └── events.py             # event bus em memória
│   ├── models/                   # SQLAlchemy 2.0 Mapped
│   ├── schemas/                  # Pydantic v2
│   ├── repositories/             # SQL — sempre filtrado por clinic_id
│   └── services/
│       ├── scheduling/
│       ├── conversations/
│       ├── whatsapp/             # webhook Cloud API, envio, simulador (docs/integracao-whatsapp.md)
│       ├── ai/
│       ├── realtime/
│       └── audit/
├── alembic/                      # migrações
├── tests/
│   ├── conftest.py               # fixtures: banco isolado por transação
│   ├── unit/
│   ├── integration/
│   └── e2e/
├── scripts/                      # seed e utilitários
├── docs/                         # contratos de API e decisões
├── Dockerfile                    # multi-stage com uv, usuário não-root
├── docker-compose.yml            # db, db_test, api
├── Makefile
├── pyproject.toml
├── alembic.ini
└── CLAUDE.md                     # convenções para todas as fases
```

---

## Fases de implementação

### Fase 0 — Fundação do repositório

**Branch:** `feature/setup` | **Data:** 2026-11-17

#### O que foi implementado

**Configuração do projeto**
- `pyproject.toml` com Python 3.12, dependências de produção (`fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `pyjwt`, `pwdlib[argon2]`, `email-validator`, `phonenumbers`, `httpx`, `structlog`) e de desenvolvimento (`pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`, `respx`).
- `uv` como gerenciador de pacotes e ambientes virtuais.

**Módulos core**
- `core/config.py` — `Settings` com Pydantic Settings: `APP_ENV`, `DATABASE_URL`, `TEST_DATABASE_URL`, `JWT_SECRET`, `JWT_ACCESS_MINUTES`, `JWT_REFRESH_DAYS`, `CORS_ORIGINS`, `LOG_LEVEL`, `CAMINHO_DO_CRM`, `SIMULATOR_ENABLED`, `AGENT_PROVIDER`. Validadores para parsear lista CORS e garantir driver asyncpg.
- `core/database.py` — engine assíncrono com `asyncpg`, `async_sessionmaker`, `get_db` (uma sessão por requisição), `Base` com naming convention de constraints.
- `core/logging.py` — logs JSON com `structlog`, `RequestIDMiddleware` que gera `request_id`, injeta no contexto e devolve no header `X-Request-ID`.
- `core/errors.py` — `AppError` base + `NotFoundError` (404), `ConflictError` (409), `ForbiddenError` (403), `BusinessRuleError` (422). Handlers globais para `AppError`, `RequestValidationError` e exceções não tratadas; formato sempre `{"error": {"code", "message", "details"}}`, sem vazar stack trace.
- `core/events.py` — `EventBus` com `subscribe`/`publish` assíncronos; erros de handlers logados, sem propagar.
- `core/security.py` — placeholder (implementado na Fase 1).

**API**
- `main.py` — `create_app()` com prefixo `/api/v1`, CORS de `CORS_ORIGINS`, middleware de log, handlers de erro e `GET /api/v1/health` (testa banco com `SELECT 1`).
- `api/deps.py` — re-exporta `get_db`; auth virá na Fase 1.

**Alembic**
- `alembic.ini` configurado.
- `alembic/env.py` — async com asyncpg, lê `DATABASE_URL` do `Settings`, naming convention no metadata.
- `alembic/script.py.mako` — template de revisão.

**Docker**
- `Dockerfile` — multi-stage com `uv`, imagem final com usuário não-root (`app`).
- `docker-compose.yml` — serviços: `db` (postgres:16, volume persistente, porta 5432), `db_test` (postgres:16, sem volume, porta 5433), `api` (com reload).

**Makefile**
- Comandos: `up`, `down`, `dev`, `migrate`, `revision m=...`, `seed`, `test`, `test-cov`, `lint`, `format`.

**Testes**
- `tests/conftest.py` — `test_settings` (session), `db_engine` cria/destrói schema uma vez por sessão, `db_session` isola cada teste em transação revertida, `client` sobrescreve `get_db`.
- `tests/unit/test_errors.py` — 4 testes na hierarquia de erros (sem banco).
- `tests/unit/test_events.py` — 3 testes no EventBus (sem banco).
- `tests/integration/test_health.py` — 3 testes no endpoint `/api/v1/health` (status 200, header `X-Request-ID`, propagação de ID personalizado).

**CI**
- `.github/workflows/backend.yml` — dispara em push/PR para `develop` e `main` em arquivos `backend/**`; jobs: `ruff check` e `pytest` com serviço `postgres:16`.

**Convenções**
- `CLAUDE.md` — convenções de camadas, multi-clínica, datas, LGPD, API, testes e commits para todas as fases.
- `.env.example` — todas as variáveis comentadas com descrição.
- `.gitignore` — `.env`, caches Python, artefatos de build.

#### Decisões tomadas

- **uv** em vez de pip/poetry: instalação reproduzível e mais rápida.
- **`create_app()` como fábrica**: evita leitura de `.env` no import, facilita testes com `Settings` personalizados.
- **Isolamento por transação** nos testes: `db_engine` escopo session (roda migrações uma vez), `db_session` escopo function (rollback automático).
- **`CAMINHO_DO_CRM` como variável de ambiente**: nunca hardcoded; preenchida pelo responsável.
- **Naming convention de constraints** no `Base.metadata`: compatível com autogenerate do Alembic em fases futuras.

---

## Fase 1 — Contrato da API

**Branch:** `feature/api-contract` | **Escopo:** somente documentação — nenhum código de aplicação foi alterado.

### Documentos criados

| Arquivo | Conteúdo |
|---------|----------|
| [`docs/data-model.md`](docs/data-model.md) | Modelo de dados completo (13 tabelas), diagrama ER em Mermaid, ajustes identificados no CRM e 9 perguntas em aberto (D1–D9) |
| [`docs/api-contract.md`](docs/api-contract.md) | Contrato completo de todos os endpoints REST + eventos WebSocket, com exemplos JSON e mapeamento de status |
| [`docs/crm-mapping.md`](docs/crm-mapping.md) | Mapeamento tela→endpoint→evento WebSocket para as 7 telas do CRM |

### Convenção de nomes escolhida

- **camelCase** em todas as respostas e corpos de requisição, pois o CRM (Next.js/TypeScript) usa camelCase nativamente em todos os seus tipos (`src/lib/types.ts`).
- Implementação via Pydantic v2: `model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)`.
- Datas: sempre UTC em ISO 8601 (`2025-01-15T14:30:00Z`). Fuso da clínica fica em `settings.timezone`.

### Telas do CRM mapeadas

| # | Tela | Rota | Eventos WebSocket |
|---|------|------|-------------------|
| 1 | Início | `/inicio` | `appointment.*`, `conversation.updated`, `handoff.requested` |
| 2 | Conversas | `/conversas` | `message.created`, `conversation.*`, `handoff.requested` |
| 3 | Agenda | `/gestao/agenda` | `appointment.*` |
| 4 | Pacientes | `/gestao/pacientes` | `appointment.updated` |
| 5 | Equipe | `/gestao/equipe` | — |
| 6 | Configurações | `/gestao/configuracoes` | — |
| 7 | Visão Gerencial | `/gestao/visao-gerencial` | — |

### Ajustes propostos ao modelo (CRM → backend)

- `professionals.color VARCHAR(7)` — cor do profissional para a grade da agenda
- `patients.notes TEXT` — anotações administrativas visíveis na ficha do paciente
- `appointments.specialty_name VARCHAR(100)` — nome desnormalizado para evitar JOIN em listagens
- `clinics.settings JSONB` inclui `clinicHours: WeekSlot[]` — grade de horários de funcionamento da clínica
- Semanas: convenção **0 = Segunda … 6 = Domingo** (igual ao CRM; diferente do JavaScript padrão)
- Mapeamento de status: `agendada→pending`, `confirmada→confirmed`, `realizada→completed`, `falta→no_show`, `ia→bot`, `aguardando→waiting_human`, `humano→human`, `encerrada→closed`

### Decisões arquiteturais tomadas (D1–D9)

Ver detalhes completos em [`docs/data-model.md § Decisões arquiteturais`](docs/data-model.md).

| # | Decisão |
|---|---------|
| D1 | Fuso fixo `America/Sao_Paulo` (Brasília) no MVP |
| D2 | `is_active BOOLEAN` sem soft-delete; `patients` usa `anonymized_at` (LGPD) |
| D3 | Profissionais e usuários separados; vínculo 1:1 opcional via `professionals.user_id` |
| D4 | Duração por profissional (`appointment_duration_minutes INT DEFAULT 30`) |
| D5 | Remarcação por cadeia `rescheduled_from_id`; 409 se já existe uma pending |
| D6 | Full-text search PostgreSQL (`pt_unaccent`); sem embeddings no MVP |
| D7 | Limites da Meta — sem rate-limiter próprio no MVP |
| D8 | Auditoria de acesso, admin, agendamentos, conversas e LGPD (actor_type = user\|agent\|system) |
| D9 | Simulador usa número fictício E.164; `channel = simulator` |

Restam 5 perguntas do lado do CRM (CQ1–CQ5) detalhadas em `docs/data-model.md`.

---

## Frente 2 — Banco de dados

O esquema oficial é o `database/schema.sql` (integrante 5). A partir daqui **só o Alembic** evolui o banco; não aplique o `schema.sql` e o Alembic na mesma base.

### Migrações

| Revisão | Conteúdo |
|---------|----------|
| `0001` | Baseline: cópia fiel do `database/schema.sql` (16 tabelas, views `appointments`/`calendar_blocks`, exclusões GiST contra sobreposição, RLS por clínica, auditoria imutável). |
| `0002` | Integração: papel `clinia_app` e seus privilégios; `clinics.slug` e `clinics.whatsapp_phone_number_id`; `users.job_title` e `users.last_login_at`; `messages.attempts`; `conversations.channel` e `conversations.contact_phone`; tabelas `channel_messages` (idempotência do webhook), `assistant_entries` (histórico do assistente interno) e `ai_runs` (auditoria das execuções da IA, sem texto de mensagem). |

O DDL fica em SQL puro em `alembic/versions/sql/`, executado por `app/core/sql_migrations.py`. Os modelos (`app/models/tables.py`) só mapeiam colunas, por isso não se usa `--autogenerate`: uma nova revisão é um novo arquivo `.sql` mais o modelo correspondente. O teste `test_models_match_database_columns` acusa qualquer diferença entre modelos e banco.

### Isolamento por clínica (RLS)

`app.core.database.enter_clinic(session, clinic_id)` deve abrir toda transação que toca dados de clínica. Ela faz `SET LOCAL ROLE clinia_app` (sem DELETE em dados de negócio, sem UPDATE na auditoria, sem BYPASSRLS) e define `clinia.clinic_id`. Ambos valem só até o fim da transação, então não vazam pelo pool de conexões. Sem contexto de clínica, o RLS não devolve nenhuma linha.

A conexão do proprietário (a de `DATABASE_URL`) só é usada onde a clínica ainda não é conhecida: login, roteamento do webhook, migrações e seed.

### Seed de demonstração

```bash
make up && make migrate && make seed
```

Cria a Clínica Florescer do CRM (`src/lib/demo-data.ts`): 3 usuários, 24 pacientes, 4 profissionais, 65 dias de histórico de agenda e 12 futuros, 8 conversas e a base de conhecimento. Datas relativas ao dia em que o seed roda; IDs determinísticos; rodar de novo não duplica.

Usuários: `marina@florescer.example` (admin), `rafael@florescer.example` e `beatriz@florescer.example` (atendentes). A senha vem de `SEED_PASSWORD` (padrão de desenvolvimento em `app/seed.py`); defina outra fora do ambiente local.

### Testes

Os testes de integração aplicam as migrações reais no banco de teste (`make up`), então RLS, exclusões e triggers são exercitados de verdade: `tests/integration/test_database.py`.

---

## Frente 3 — Domínio e API

O servidor passa a aplicar as regras que antes só existiam no navegador (`src/lib/services.ts`,
`scheduling.ts`, `booking.ts`, `metrics.ts`, `permissions.ts`). Contrato completo em
[`docs/api-contract.md`](docs/api-contract.md#api-implementada-frente-3).

**Camadas**

| Onde | O quê |
|---|---|
| `app/api/routes/auth.py`, `crm.py`, `realtime.py` | Rotas finas: login/refresh/me, `GET /snapshot`, `GET /availability`, um comando por recurso e o WebSocket |
| `app/api/deps.py` → `get_context` | Uma transação por requisição, restrita à clínica do token (papel `clinia_app` + RLS). Confirma ao final, publica no tempo real e roda efeitos pós-commit |
| `app/services/context.py` | `ClinicContext`: clínica, usuário, relógio, permissões, auditoria e conversão hora de parede ↔ UTC |
| `app/services/scheduling/` | Disponibilidade (clínica ∩ profissional − bloqueios), horários livres, agendar, remarcar, situações, bloqueios |
| `app/services/registry.py` | Pacientes (telefone compartilhado), profissionais, clínica (fuso fixo), base de conhecimento |
| `app/services/conversations/service.py` | Assumir, devolver, encerrar, enviar (idempotente), relatórios de entrega, mensagem recebida (nova sessão após encerramento) e resposta da IA com encaminhamento |
| `app/services/snapshot.py` | Monta o `DemoState` que o CRM consome |
| `app/services/realtime/hub.py` | Avisos por clínica para o WebSocket |
| `app/repositories/` | Todo o SQL, sempre com `clinic_id` |

**Garantias**

- **Auditoria** gravada na mesma transação de cada alteração; nunca recebe texto de mensagem.
- **Concorrência**: dois atendentes assumindo a mesma conversa — um vence, o outro recebe 403. Dois
  agendamentos simultâneos no mesmo horário — um vence, os outros recebem 409 (trava de sobreposição do banco).
- **Isolamento**: recurso de outra clínica responde 404 e não aparece no snapshot.
- **Erros do PostgreSQL** viram o contrato de erro (`from_database_error` em `core/errors.py`).
- **Capacidade histórica**: a revisão `0003` cria `availability_snapshots`; a disponibilidade de cada dia
  encerrado é congelada para que mudanças de escala não alterem indicadores passados.

**Requisito de implantação:** o usuário de `DATABASE_URL` precisa ser dono das tabelas com `BYPASSRLS` (ou
superusuário, como no Docker Compose). Ele é usado só onde a clínica ainda não é conhecida (login, webhook,
seed); toda requisição autenticada troca para `clinia_app`.

**Fica para as próximas frentes:** envio das mensagens do atendente pelo WhatsApp e ligação do webhook ao
service de conversas (Frente 5), agente e assistente com Gemini (Frente 4), `HttpDataSource` no CRM (Frente 6).

**Testes:** `tests/integration/test_api.py` (API ponta a ponta), `tests/integration/test_domain.py`
(canal, tempo real, concorrência em conexões reais) e `tests/unit/test_domain_helpers.py`.
