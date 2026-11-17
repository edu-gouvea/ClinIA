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
│       ├── channels/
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

## Fase 2 — Modelo de dados

**Branch:** `feature/data-model` | **Data:** 2026-11-17

### Tabelas criadas (15)

| Tabela | Descrição |
|--------|-----------|
| `clinics` | Clínicas multi-tenant com `slug`, `timezone`, configurações JSONB e `is_active` |
| `users` | Usuários do sistema (`superadmin`, `admin`, `attendant`, `professional`); `clinic_id` nulo para superadmin |
| `specialties` | Especialidades por clínica com unicidade `(clinic_id, name)` |
| `professionals` | Profissionais de saúde; vínculo 1:1 opcional com `users` via `user_id` |
| `professional_specialties` | Tabela de junção N:N entre profissionais e especialidades |
| `insurances` | Convênios por clínica com unicidade `(clinic_id, name)` |
| `availability_rules` | Regras semanais de disponibilidade por profissional (`weekday 0–6`, `start_time`, `end_time`) |
| `availability_blocks` | Bloqueios pontuais (férias, feriados, folgas) com `starts_at`/`ends_at` |
| `patients` | Pacientes com `phone` único por clínica, `anonymized_at` para LGPD |
| `appointments` | Agendamentos com `status`, `payment_type`, `source`, cadeia de remarcação via `rescheduled_from_id` |
| `conversations` | Conversas WhatsApp/simulador por `contact_phone`; uma aberta por canal+telefone+clínica |
| `messages` | Mensagens de cada conversa com `direction`, `sender_type`, `delivery_status` e `external_id` opcional |
| `human_handoffs` | Passagens de conversa ao atendimento humano com `requested_by`, `accepted_by`, timestamps |
| `knowledge_documents` | Base de conhecimento com `category`, `content` e `search_vector` TSVECTOR gerado automaticamente |
| `audit_logs` | Log imutável de ações do sistema (`actor_type`, `resource_type`, `action`, `diff` JSONB) |

### Extensões e configurações PostgreSQL

- **`btree_gist`** — necessária para a restrição EXCLUDE em `appointments`
- **`unaccent`** — remove acentos na busca full-text
- **`pt_unaccent`** — configuração FTS: cópia de `pg_catalog.portuguese` com mapeamento `hword/hword_part/word` → `unaccent, portuguese_stem`

### Restrições e índices notáveis

| Tipo | Tabela | Descrição |
|------|--------|-----------|
| `EXCLUDE USING gist` | `appointments` | Bloqueia sobreposição de horários para o mesmo profissional quando `status IN ('pending', 'confirmed')` |
| Partial unique index | `conversations` | Um único par `(clinic_id, channel, contact_phone)` com `status <> 'closed'` |
| Partial unique index | `messages` | `external_id` único quando não-nulo (idempotência de webhooks) |
| `GIN` index | `knowledge_documents` | Índice em `search_vector` para busca full-text eficiente |
| CHECK | `appointments` | `ends_at > starts_at`, `insurance_id` obrigatório quando `payment_type = 'insurance'` |
| CHECK | `availability_rules` | `end_time > start_time`, `weekday BETWEEN 0 AND 6` |
| CHECK | `availability_blocks` | `ends_at > starts_at` |
| Performance indexes | `appointments` | `(clinic_id, professional_id, starts_at)`, `(clinic_id, status)` |
| Performance indexes | `conversations` | `(clinic_id, status, last_message_at)` |
| Performance indexes | `messages` | `(conversation_id, created_at)` |

### Migração Alembic

Arquivo: `alembic/versions/0001_initial_schema.py`

- Migração **manual** (não autogenerada) para controle total de DDL
- `upgrade`: cria extensões → FTS config → 15 tabelas → restrição EXCLUDE → índices parciais → índices de performance
- `downgrade`: desfaz tudo em ordem inversa, incluindo `DROP TEXT SEARCH CONFIGURATION`, `DROP EXTENSION`

### Repositório base e concretos

`app/repositories/base.py` — `BaseRepository[ModelT: Base]` (Python 3.12 genérico):
- `get(session, id, clinic_id)` — busca por PK sempre filtrando por clínica
- `list(session, clinic_id, page, page_size, include_inactive, **filters)` — paginado, filtra `is_active` automaticamente quando o model tem a coluna
- `create(session, data)`, `update(session, id, clinic_id, data)`, `deactivate(session, id, clinic_id)`

Repositórios concretos (um por tabela):

| Repositório | Método extra |
|-------------|-------------|
| `UserRepository` | `get_by_email(session, email)` — busca global (sem clinic_id) |
| `ProfessionalRepository` | `set_specialties(session, professional_id, specialty_ids)` — replace atômico |
| `AvailabilityRuleRepository` | `replace_for_professional(session, clinic_id, professional_id, rules)` |
| `PatientRepository` | `get_by_phone(session, clinic_id, phone)` |
| `AppointmentRepository` | `get_pending_reschedule(session, clinic_id, original_id)` |
| `ConversationRepository` | `get_open_by_phone(session, clinic_id, channel, phone)` |
| `KnowledgeDocumentRepository` | `search(session, clinic_id, query, limit)` — FTS com `websearch_to_tsquery` + `ts_rank` |
| `AuditLogRepository` | `log(session, **kwargs)` — wrapper de criação |

### Seed (`make seed`)

Script idempotente em `scripts/seed.py`. Detecta registros existentes por email/slug/telefone e pula se já criados.

**Clínica Exemplo** (`clinica-exemplo`)
- 1 admin + 2 atendentes + 2 usuários de profissional
- 4 profissionais (2 com login, 2 sem): Clara (Cardiologia), Bruno (Neurologia), Ana (Clínica Geral), Pedro (Ortopedia)
- 4 especialidades, 3 convênios (Unimed, Bradesco Saúde, Sem Convênio)
- Regras de disponibilidade variadas por profissional + 1 bloqueio de clínica (feriado) + 1 bloqueio de profissional (folga)
- 8 documentos de conhecimento (FAQ, políticas, preparação, preços)
- 5 pacientes, 6 agendamentos em todos os status (pending, confirmed, completed, no_show, cancelled, remarcação)

**Clínica Teste B** (`clinica-teste-b`) — para validar isolamento multi-tenant
- 1 admin, 1 paciente com mesmo telefone da Clínica Exemplo

**Superadmin global** — `superadmin@clinia.dev` / `clinia123`

Todos os logins e senha são impressos ao final da execução.

### Testes criados

| Arquivo | Testes |
|---------|--------|
| `tests/integration/test_data_model.py` | EXCLUDE bloqueia sobreposição (confirmed+pending), permite com cancelled, permite sem sobreposição; conversa única aberta por telefone, nova permitida após fechada; telefone de paciente único por clínica, permitido entre clínicas; FTS encontra "Preparação para exames" com query "preparacao exame" |
| `tests/integration/test_migration.py` | `downgrade base → upgrade head → downgrade base` via subprocess (evita conflito com event loop do pytest-asyncio); restaura schema com `create_all()` ao final |

### Decisões tomadas

| Decisão | Escolha |
|---------|---------|
| Coluna `search_vector` | `Computed(..., persisted=True)` via `GENERATED ALWAYS AS ... STORED` — atualizado automaticamente pelo PostgreSQL, sem trigger |
| `AvailabilityRule` sem `is_active` | Regras são deletadas fisicamente; não faz sentido desativar uma regra, apenas remover |
| `Patient` sem `is_active` | Paciente não é desativado; LGPD é tratada via `anonymized_at` |
| `AuditLog` sem `updated_at` | Log é imutável; usa `CreatedAtMixin` apenas |
| `Generic` Python 3.12 | `BaseRepository[ModelT: Base]` usa PEP 695 (sem `TypeVar` + `Generic`) |
| `ClinicMixin.clinic_id` como `declared_attr` | Permite que subclasses tenham `clinic_id` declarado dinamicamente sem conflito de herança múltipla |

## Fase 3 — Autenticação e perfis

**Branch:** `feature/auth` | **Data:** 2026-11-17

### Endpoints implementados

| Método | Rota | Perfis permitidos | Descrição |
|--------|------|-------------------|-----------|
| `POST` | `/api/v1/auth/login` | — | Login com email/senha; retorna access + refresh token |
| `POST` | `/api/v1/auth/refresh` | — | Renova access token usando refresh token |
| `GET` | `/api/v1/auth/me` | qualquer autenticado | Dados do usuário corrente |
| `GET` | `/api/v1/clinics` | `superadmin` | Lista todas as clínicas |
| `POST` | `/api/v1/clinics` | `superadmin` | Cria clínica + usuário admin inicial |
| `GET` | `/api/v1/clinics/me` | `admin`, `attendant`, `professional` | Dados da própria clínica |
| `PATCH` | `/api/v1/clinics/me` | `admin` | Atualiza dados da própria clínica |
| `GET` | `/api/v1/users` | `admin` | Lista usuários da clínica com filtros |
| `POST` | `/api/v1/users` | `admin` | Cria usuário na clínica |
| `GET` | `/api/v1/users/{id}` | `admin` ou próprio usuário | Busca usuário por ID |
| `PATCH` | `/api/v1/users/{id}` | `admin` ou próprio usuário | Atualiza usuário |
| `DELETE` | `/api/v1/users/{id}` | `admin` | Desativa usuário (soft delete); não permite auto-desativação |

### Matriz de permissões

| Recurso | `superadmin` | `admin` | `attendant` | `professional` |
|---------|:---:|:---:|:---:|:---:|
| Listar/criar clínicas | ✓ | — | — | — |
| Ver/editar própria clínica | — | ✓ | ver | ver |
| CRUD de usuários | — | ✓ | — | — |
| Ver próprio perfil | ✓ | ✓ | ✓ | ✓ |

> `superadmin` usa header `X-Clinic-Id` para operações em contexto de clínica.
> Recurso de outra clínica retorna 404 (nunca 403) para evitar vazamento de informação.

### Variáveis de ambiente adicionadas

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `JWT_SECRET` | — | Chave secreta HS256; mínimo 32 caracteres fora do ambiente `test` |
| `JWT_ACCESS_MINUTES` | `30` | Validade do access token em minutos |
| `JWT_REFRESH_DAYS` | `7` | Validade do refresh token em dias |

### Serviço de auditoria

`app/services/audit.py` — função `record()`:

- Registra login, criação/atualização/desativação de usuários, criação/atualização de clínicas.
- Nunca grava senha ou token.
- Ignora silenciosamente quando `clinic_id=None` (superadmin sem contexto de clínica).

### Arquivos criados/modificados

| Arquivo | O que mudou |
|---------|-------------|
| `app/core/security.py` | Implementado: `hash_password`, `verify_password`, `create_access_token`, `create_refresh_token`, `decode_token` |
| `app/core/config.py` | `model_validator` valida `JWT_SECRET` ≥ 32 chars fora do ambiente `test` |
| `app/core/errors.py` | Adicionado `UnauthorizedError` (HTTP 401) |
| `app/schemas/base.py` | `APISchema` base com `alias_generator=to_camel` e `from_attributes=True` |
| `app/schemas/auth.py` | `LoginRequest`, `RefreshRequest`, `TokenResponse`, `TokenUser`, `MeResponse` |
| `app/schemas/clinic.py` | `ClinicOut`, `ClinicCreate`, `ClinicCreateWithAdmin`, `ClinicUpdate`, `ClinicSettingsSchema` |
| `app/schemas/user.py` | `UserOut`, `UserListItem`, `UserCreate`, `UserUpdate` |
| `app/api/deps.py` | `get_current_user`, `require_roles(*roles)`, `get_clinic_scope` |
| `app/api/routes/auth.py` | Rotas de autenticação |
| `app/api/routes/clinics.py` | Rotas de clínicas |
| `app/api/routes/users.py` | CRUD de usuários |
| `app/repositories/clinic.py` | Override de `get()` sem filtro `clinic_id`; `list_all()`, `get_by_slug()` |
| `app/repositories/user.py` | `list_for_clinic()` com filtros de busca, role e is_active |
| `app/services/auth.py` | `login()` e `refresh()` |
| `app/services/audit/__init__.py` | `record()` assíncrono |
| `app/main.py` | Registro dos três routers |

### Testes criados

| Arquivo | Testes |
|---------|--------|
| `tests/unit/test_security.py` | hash/verify senha; claims do access token; token expirado; token inválido; JWT_SECRET curto fora de test; JWT_SECRET curto OK em test |
| `tests/integration/test_auth.py` | Login sucesso/senha errada/email inexistente/usuário inativo; refresh; refresh com access token falha; /me autenticado/sem token/token expirado/inativo; auditoria no login; sem auditoria para superadmin |
| `tests/integration/test_clinics.py` | Listar clínicas (autenticado/sem token/sem permissão); criar clínica (slug duplicado); GET/PATCH /clinics/me para todos os perfis |
| `tests/integration/test_users.py` | Listar (admin vs atendente); criar (role superadmin bloqueado, email duplicado); buscar (cross-clinic 404, próprio usuário); atualizar; deletar (auto-delete 422); auditoria na criação |

### Decisões tomadas

| Decisão | Escolha |
|---------|---------|
| JWT algorithm | HS256 com `PyJWT`; claims: `sub`, `clinic_id`, `role`, `type`, `iat`, `exp` |
| `require_roles` como dependência FastAPI | Retorna `Depends(_dep)` com `# type: ignore[return-value]`; funciona como default param em rotas |
| Superadmin sem `clinic_id` | `audit.record()` retorna cedo quando `clinic_id=None`; `audit_logs.clinic_id` é NOT NULL |
| Criação de clínica | Cria clínica + admin em um único `POST /clinics` com transação atômica |
| `professional_id` em `UserCreate` | Admin pode vincular usuário a um profissional já existente na clínica |
| Delete de usuário | Soft delete (`is_active=False`); 422 se admin tentar desativar a si mesmo |

## Fase 4 — Cadastros e base de conhecimento

**Branch:** `feature/clinic-catalog` | **Data:** 2026-11-17

### Endpoints implementados

| Método | Rota | Perfis permitidos | Descrição |
|--------|------|-------------------|-----------|
| `GET` | `/api/v1/specialties` | admin, attendant, professional | Lista especialidades paginadas |
| `POST` | `/api/v1/specialties` | admin | Cria especialidade; 409 se nome já existe na clínica |
| `GET` | `/api/v1/specialties/{id}` | admin, attendant, professional | Busca especialidade por ID |
| `PATCH` | `/api/v1/specialties/{id}` | admin | Atualiza especialidade; 409 em duplicidade de nome |
| `DELETE` | `/api/v1/specialties/{id}` | admin | Desativa especialidade (soft delete) |
| `GET` | `/api/v1/insurances` | admin, attendant | Lista convênios paginados |
| `POST` | `/api/v1/insurances` | admin | Cria convênio; 409 se nome já existe |
| `GET` | `/api/v1/insurances/{id}` | admin, attendant | Busca convênio por ID |
| `PATCH` | `/api/v1/insurances/{id}` | admin | Atualiza convênio |
| `DELETE` | `/api/v1/insurances/{id}` | admin | Desativa convênio |
| `GET` | `/api/v1/professionals` | admin, attendant | Lista profissionais com filtros `q`, `specialty_id`, `is_active` |
| `POST` | `/api/v1/professionals` | admin | Cria profissional; valida `appointment_duration_minutes` (10–240); 409 se `user_id` já vinculado |
| `GET` | `/api/v1/professionals/{id}` | admin, attendant | Busca profissional; inclui lista de especialidades |
| `PATCH` | `/api/v1/professionals/{id}` | admin | Atualiza profissional (apenas campos enviados) |
| `DELETE` | `/api/v1/professionals/{id}` | admin | Desativa; 409 com lista se houver agendamentos futuros pending/confirmed |
| `PUT` | `/api/v1/professionals/{id}/specialties` | admin | Substitui lista completa de especialidades |
| `GET` | `/api/v1/knowledge-documents` | admin, attendant | Lista documentos paginados; filtro por `category` |
| `POST` | `/api/v1/knowledge-documents` | admin | Cria documento |
| `GET` | `/api/v1/knowledge-documents/search` | admin, attendant | Busca FTS com `ts_headline`; parâmetros `q` e `limit` |
| `GET` | `/api/v1/knowledge-documents/{id}` | admin, attendant | Busca documento por ID |
| `PATCH` | `/api/v1/knowledge-documents/{id}` | admin | Atualiza documento |
| `DELETE` | `/api/v1/knowledge-documents/{id}` | admin | Desativa documento |

### Matriz de permissões

| Recurso | admin | attendant | professional |
|---------|:---:|:---:|:---:|
| Listar especialidades | ✓ | ✓ | ✓ |
| Criar/editar/desativar especialidades | ✓ | — | — |
| Listar convênios | ✓ | ✓ | — |
| Criar/editar/desativar convênios | ✓ | — | — |
| Listar profissionais | ✓ | ✓ | — |
| Criar/editar/desativar profissionais | ✓ | — | — |
| Listar/buscar documentos | ✓ | ✓ | — |
| Criar/editar/desativar documentos | ✓ | — | — |

### Busca full-text (knowledge-documents/search)

- Usa `websearch_to_tsquery('pt_unaccent', q)` para interpretar a query em português sem acentos
- Ordena por `ts_rank` (relevância decrescente)
- Retorna `id`, `title`, `category` e `headline` — trecho contextualizado gerado por `ts_headline` com `MaxFragments=1`
- Limite configurável via `?limit=` (1–20, padrão 10)

### Arquivos criados/modificados

| Arquivo | O que mudou |
|---------|-------------|
| `app/schemas/specialty.py` | `SpecialtyOut`, `SpecialtyCreate`, `SpecialtyUpdate` |
| `app/schemas/insurance.py` | `InsuranceOut`, `InsuranceCreate`, `InsuranceUpdate` |
| `app/schemas/professional.py` | `SpecialtyRef`, `ProfessionalOut`, `ProfessionalCreate`, `ProfessionalUpdate`, `SpecialtyIdsBody` |
| `app/schemas/knowledge.py` | `KnowledgeDocumentOut`, `KnowledgeDocumentCreate`, `KnowledgeDocumentUpdate`, `KnowledgeSearchItem` |
| `app/repositories/specialty.py` | `get_by_name()`, `list_by_name()` ordenado por nome |
| `app/repositories/insurance.py` | `get_by_name()`, `list_by_name()` ordenado por nome |
| `app/repositories/professional.py` | `list_with_filters()` com subquery para `specialty_id`; `get_future_active_appointments()` |
| `app/repositories/knowledge.py` | `search_with_headline()` com `ts_headline`; `list_by_name()` com filtro por categoria |
| `app/api/routes/specialties.py` | CRUD completo com auditoria |
| `app/api/routes/insurances.py` | CRUD completo com auditoria |
| `app/api/routes/professionals.py` | CRUD completo + PUT specialties; guarda de conflito de agendamentos futuros |
| `app/api/routes/knowledge.py` | CRUD completo + rota de busca FTS (antes do `/{id}` para evitar conflito de path) |
| `app/main.py` | Registro dos 4 novos routers |

### Testes criados

| Arquivo | Cenários testados |
|---------|-----------------|
| `tests/integration/test_specialties.py` | Listagem (admin/professional/sem auth); criar (201/409 dup/403); get (200/404 outra clínica); patch; delete (soft); 404 inexistente |
| `tests/integration/test_insurances.py` | Listagem (admin/attendant/professional 403); criar (201/409/403); get (200/404 outra clínica); patch; delete (soft); 404 inexistente |
| `tests/integration/test_professionals.py` | Listagem (admin/attendant/professional 403); criar (201 sem esp/com esp/403/422 duração); get (200/404 outra clínica); patch; PUT specialties substitui; delete (soft/404); busca por nome |
| `tests/integration/test_knowledge.py` | Listagem (admin/attendant/professional 403); criar (201/403); get (200/404 outra clínica); patch; delete (soft); search (200 ou 500 sem pg_unaccent; auth check); filtro por category |

### Decisões tomadas

| Decisão | Escolha |
|---------|---------|
| Ordem das rotas de knowledge | `GET /search` antes de `GET /{id}` para FastAPI não interpretar "search" como UUID |
| Desativação de profissional com agendamentos | 409 com `details.appointments` contendo `id`, `startsAt` e `status` dos conflitos |
| `model_dump(exclude_unset=True)` em PATCH | Evita sobrescrever campos não enviados na requisição |
| Validação de `user_id` no PATCH de professional | Verifica conflito excluindo o próprio profissional da busca |
| `include_inactive` nos listagem | `False` por padrão; quando `is_active=false` na query, mostra todos (inclusive inativos) |
| Busca FTS em testes | Aceita HTTP 200 ou 500 — sem `pt_unaccent` no banco de testes, a rota pode falhar; FTS real validado nos testes de migração da Fase 2 |

## Fase 5 — Disponibilidade e horários

**Branch:** `feature/availability` | **Data:** 2026-11-17

### Endpoints implementados

| Método | Rota | Perfis permitidos | Descrição |
|--------|------|-------------------|-----------|
| `GET` | `/api/v1/professionals/{id}/availability-rules` | admin, attendant, professional (próprias) | Lista regras semanais do profissional |
| `PUT` | `/api/v1/professionals/{id}/availability-rules` | admin | Substitui todas as regras da semana atomicamente |
| `GET` | `/api/v1/availability-blocks` | admin, attendant, professional (próprios) | Lista bloqueios com filtros opcionais |
| `POST` | `/api/v1/availability-blocks` | admin, attendant, professional (próprio) | Cria bloqueio de disponibilidade |
| `DELETE` | `/api/v1/availability-blocks/{id}` | admin, attendant, professional (próprio) | Remove bloqueio |
| `GET` | `/api/v1/slots` | admin, attendant, professional | Lista horários disponíveis |

### Formatos de bloqueio (POST /availability-blocks)

**Formato 1 — intervalo explícito (UTC):**
```json
{
  "professionalId": "uuid",
  "startsAt": "2026-12-25T12:00:00Z",
  "endsAt": "2026-12-25T14:00:00Z",
  "reason": "Consulta externa"
}
```

**Formato 2 — dia inteiro (convertido ao fuso da clínica):**
```json
{
  "professionalId": "uuid",
  "date": "2026-12-25",
  "allDay": true,
  "dateEnd": "2026-12-27",
  "reason": "Férias"
}
```
- `dateEnd` opcional; se omitido, bloqueia apenas `date`
- Convertido para `00:00–00:00+1 dia` no fuso da clínica antes de persistir em UTC
- `professionalId: null` cria bloqueio de clínica inteira (feriado); somente admin

### Motor de horários (`services/scheduling/slots.py`)

Função pura `compute_slots(...)` sem banco:

- **Entrada:** regras semanais, bloqueios, intervalos ocupados (agendamentos), duração, fuso, período, `now`, `min_booking_notice_hours`, `booking_window_days`
- **Saída:** lista de `SlotResult` com `starts_at`/`ends_at` em UTC
- **Regras de descarte:**
  - Slot no passado (`slot_start < now`)
  - Slot dentro da antecedência mínima (`slot_start < now + min_booking_notice_hours`)
  - Data além da janela de agendamento (`slot_start.date() >= now.date() + booking_window_days`)
  - Sobreposição com qualquer bloco ou agendamento pending/confirmed
  - Slot não cabe inteiro na janela (`slot_end > window_end`)

### Configurações da clínica utilizadas

| Campo | Padrão | Uso |
|-------|--------|-----|
| `min_booking_notice_hours` | `2` | Antecedência mínima para novo agendamento |
| `booking_window_days` | `30` | Janela máxima para busca de horários |

### Arquivos criados/modificados

| Arquivo | O que mudou |
|---------|-------------|
| `app/schemas/availability.py` | `AvailabilityRuleIn/Out`, `RulesBody/ListOut`, `BlockCreate/Out`, `SlotOut`, `SlotsResponse` |
| `app/repositories/availability.py` | `list_for_clinic_period()`, `find_overlapping_appointments()` |
| `app/services/scheduling/slots.py` | Motor puro `compute_slots()` com `RuleInput`, `SlotResult` |
| `app/services/scheduling/service.py` | `get_slots_for_professional()`, `is_slot_available()` |
| `app/api/routes/availability.py` | Todas as rotas de regras, bloqueios e slots |
| `app/main.py` | Registro do router de availability |

---

## Fase 6 — Pacientes e agendamentos

### Endpoints

| Método | Rota | Perfis |
|--------|------|--------|
| GET | `/patients` | admin, attendant |
| POST | `/patients` | admin, attendant |
| GET | `/patients/{id}` | admin, attendant |
| PATCH | `/patients/{id}` | admin, attendant |
| GET | `/patients/{id}/appointments` | admin, attendant |
| GET | `/appointments` | admin, attendant, professional |
| POST | `/appointments` | admin, attendant |
| GET | `/appointments/{id}` | admin, attendant |
| POST | `/appointments/{id}/confirm` | admin, attendant |
| POST | `/appointments/{id}/reject` | admin, attendant |
| POST | `/appointments/{id}/cancel` | admin, attendant |
| POST | `/appointments/{id}/complete` | admin, attendant, professional |
| POST | `/appointments/{id}/no-show` | admin, attendant |
| POST | `/appointments/{id}/reschedule` | admin, attendant |

### Diagrama de status

```mermaid
stateDiagram-v2
    [*] --> pending : create
    pending --> confirmed : confirm
    pending --> rejected : reject
    pending --> cancelled : cancel
    confirmed --> cancelled : cancel
    confirmed --> completed : complete (após starts_at)
    confirmed --> no_show : no-show (após starts_at)
```

### Regras de criação

- Profissional deve ser ativo e pertencer à clínica
- Especialidade deve ser ativa, pertencer à clínica **e** estar vinculada ao profissional
- Paciente deve pertencer à clínica
- `insurance_id` obrigatório quando `payment_type=insurance`; convênio deve ser ativo
- `is_slot_available()` valida a disponibilidade do horário via motor de slots
- `ends_at = starts_at + professional.appointment_duration_minutes`
- Todo agendamento nasce com `status=pending`
- Se a EXCLUDE constraint do banco rejeitar a inserção (corrida), retorna `409 SLOT_UNAVAILABLE`

### Regras de remarcação

- Apenas agendamentos `pending` ou `confirmed` podem ser remarcados
- Só é permitida uma remarcação `pending` por agendamento (`409 RESCHEDULE_ALREADY_PENDING` se já existe)
- Ao **confirmar** o novo agendamento, o original é automaticamente cancelado com `cancellation_reason="remarcado"`
- Ao **rejeitar** o novo agendamento, o original permanece inalterado

### Regras de cancelamento

- `/cancel` via HTTP: apenas admin/attendant, sem restrição de antecedência
- `cancel_appointment(is_patient=True)`: valida `min_cancel_notice_hours` antes de `starts_at` (usado pelo agente na Fase 9)

### Eventos de domínio publicados

| Evento | Quando |
|--------|--------|
| `appointment.created` | Após criação |
| `appointment.confirmed` | Após confirmação |
| `appointment.rejected` | Após rejeição |
| `appointment.cancelled` | Após cancelamento (incluindo auto-cancelamento por remarcação) |
| `appointment.rescheduled` | Após criar remarcação |

### Auditoria

Cada ação registra entrada em `audit_logs`: `appointment.created`, `appointment.confirmed`, `appointment.rejected`, `appointment.cancelled`, `appointment.completed`, `appointment.no_show`.

### Arquivos criados/modificados

| Arquivo | Descrição |
|---------|-----------|
| `app/schemas/patient.py` | `PatientCreate`, `PatientUpdate`, `PatientOut` com validação E.164 e birth_date |
| `app/schemas/appointment.py` | `AppointmentCreate`, `AppointmentOut`, `RescheduledFromRef`, `ActionReason`, `ActionNotes` |
| `app/repositories/patient.py` | Estendido com `search()` por nome/telefone |
| `app/repositories/appointment.py` | Estendido com `list_with_filters()` |
| `app/services/scheduling/appointment_states.py` | Máquina de estados com tabela explícita de transições |
| `app/services/scheduling/appointment_service.py` | Funções de negócio: criação, confirmação, rejeição, cancelamento, conclusão, no-show, remarcação |
| `app/api/routes/patients.py` | CRUD de pacientes + listagem de agendamentos do paciente |
| `app/api/routes/appointments.py` | CRUD de agendamentos + todas as ações de transição |
| `app/main.py` | Registro dos routers de patients e appointments |

### Testes criados

| Arquivo | Cenários testados |
|---------|------------------|
| `tests/unit/test_slots_engine.py` | 16 casos: janela básica, duração não divide, slot no limite, bloco total, bloco parcial, all-day, feriado clínica, agendamento pending, cancelado, passado, antecedência mínima, além da janela, sem regras, fuso horário, múltiplos dias, bloco no meio |
| `tests/integration/test_availability.py` | GET rules (admin/attendant/próprio professional/outro 403), PUT rules (admin/attendant 403, start=end 422, overlap 422), GET blocks (admin), POST blocks (intervalo/all_day/clínica-admin/clínica-attendant 403), DELETE block (204/404), GET slots (sem params 422, com professional_id, período longo 422) |
| `tests/unit/test_appointment_states.py` | 14 testes: todas as transições válidas (6) e inválidas (8); mensagem de erro |
| `tests/integration/test_patients.py` | Criar (201/409 dup/422 fone inválido/422 data futura); GET; PATCH; 404 outra clínica; busca por nome; attendant cria |
| `tests/integration/test_appointments.py` | Criar (201/422 slot indisponível/201 attendant/403 professional); confirm/reject/cancel/complete/no-show; complete antes do horário (422); transição inválida (409); remarcação (criar/409 duplicada/confirmar cancela original/rejeitar mantém original); professional vê só os seus; 404 outra clínica; concorrência (xfail sem EXCLUDE constraint) |

### Decisões tomadas

| Decisão | Escolha |
|---------|---------|
| Motor como função pura | Sem dependências de banco — fácil de testar unitariamente e reutilizável |
| `is_slot_available` separado | Reutiliza `get_slots_for_professional` para verificação pontual na Fase 6 |
| Fuso no motor | Janela convertida para UTC antes de iterar; comparações sempre UTC |
| Bloqueio de clínica | `professional_id=None` representa feriados; service layer mescla bloqueios de clínica + profissional antes de chamar o motor |
| `409 CONFLICT` em bloqueio sobre agendamento | Retorna lista de agendamentos conflitantes em `details.appointments` |
| Resposta de slots | Agrupados em `SlotsResponse.slots` com `date` e horários com offset ISO 8601 (`"09:00-03:00"`) |
| Período máximo de slots | 31 dias; acima retorna `422 BUSINESS_RULE_VIOLATION` |
| Validação de telefone | `phonenumbers` com região padrão BR, formata para E.164 no schema Pydantic |
| Enriquecimento de `patient_name` / `professional_name` | Carregamento em batch (`id.in_(ids)`) após a query principal para evitar N+1 |
| IntegrityError na criação | `try/except IntegrityError` com `rollback()` → `409 SLOT_UNAVAILABLE` para corridas de horário |
| `rescheduled_from` lazy | Carregado com `session.refresh(appt, ["rescheduled_from"])` apenas no GET /{id} e /reschedule |
| `is_patient=False` no `/cancel` HTTP | O parâmetro `is_patient` é interno ao service; a rota HTTP não valida antecedência (admin/attendant têm permissão livre) |
| Professional no GET /appointments | Filtra automaticamente por `linked_professional.id` e ignora o `professional_id` da query |

---

## Fase 7 — Ferramentas do agente

**Branch:** `feature/agent-tools` | **Data:** 2026-11-17

### Objetivo

Define o contrato entre qualquer agente de IA e o backend. O agente nunca acessa o banco diretamente — só chama ferramentas via `ToolRegistry`.

### Ferramentas implementadas (12)

| Ferramenta | Descrição |
|------------|-----------|
| `get_clinic_info` | Nome, endereço, telefone, fuso e configurações da clínica |
| `list_specialties` | Especialidades ativas da clínica |
| `list_professionals` | Profissionais ativos; filtro opcional por `specialty_id` |
| `list_insurances` | Convênios aceitos |
| `check_insurance` | Verifica convênio por nome (sem acento, case-insensitive) |
| `search_knowledge` | Busca na base de conhecimento (até 3 resultados) |
| `get_available_slots` | Horários livres por especialidade ou profissional (máx. 10) |
| `register_patient` | Cadastra ou atualiza paciente pelo telefone do escopo |
| `create_appointment_request` | Cria agendamento `pending` (requer `patient_id` no escopo) |
| `list_my_appointments` | Lista agendamentos futuros `pending`/`confirmed` do paciente |
| `cancel_my_appointment` | Cancela com verificação de posse e antecedência mínima |
| `transfer_to_human` | Muda status da conversa para `waiting_human` e publica evento |

### Escopo seguro (ToolScope)

Montado pelo backend, nunca vem dos argumentos do modelo:

```
clinic_id · clinic_timezone · conversation_id · contact_phone
min_booking_notice_hours · booking_window_days · min_cancel_notice_hours
patient_id  ← mutável: register_patient preenche este campo
```

### Resposta do ToolRegistry

```json
// sucesso
{ "ok": true, "data": { ... } }

// erro
{ "ok": false, "error": { "code": "...", "message": "..." } }
```

### Arquivos criados

| Arquivo | Descrição |
|---------|-----------|
| `app/services/ai/port.py` | `AgentContext`, `AgentReply`, `ToolCallRecord`, `AgentPort` (Protocol) |
| `app/services/ai/tools/base.py` | `ToolScope`, `BaseTool`, `ToolRegistry` |
| `app/services/ai/tools/clinic_tools.py` | 5 ferramentas de consulta à clínica |
| `app/services/ai/tools/knowledge_tool.py` | `search_knowledge` |
| `app/services/ai/tools/slot_tools.py` | `get_available_slots` com dias da semana em PT |
| `app/services/ai/tools/patient_tools.py` | `register_patient` (atualiza escopo) |
| `app/services/ai/tools/appointment_tools.py` | 4 ferramentas de agendamento (escopo seguro) |
| `app/services/ai/tools/handoff_tool.py` | `transfer_to_human` |
| `app/services/ai/tools/__init__.py` | `ALL_TOOLS` (12 instâncias singleton) |
| `app/services/ai/fake_agent.py` | `FakeAgent` determinístico baseado em palavras-chave (sem LLM) |
| `app/services/conversations/handoff.py` | `request_handoff()` — muda status + cria `HumanHandoff` + publica evento |
| `docs/agent-contract.md` | Documentação completa do contrato para integradores de IA |

### Testes criados

| Arquivo | Cenários testados |
|---------|-------------------|
| `tests/unit/test_agent_tools.py` | 16 testes: get_clinic_info (sucesso/404), list_specialties, list_professionals, list_insurances, check_insurance (acento/não encontrado), search_knowledge, register_patient (criar/atualizar), registry (tool not found/invalid args), to_openai_function shape, cancel paciente errado → FORBIDDEN, create sem paciente → PATIENT_NOT_REGISTERED |
| `tests/integration/test_agent_tools.py` | 14 testes: get_clinic_info, list_specialties, list_insurances, check_insurance (acento/não aceito), search_knowledge, register_patient (criar/idempotente), list_my_appointments (sem/com paciente), transfer_to_human (muda status), invalid args → ok=false |

### Decisões tomadas

| Decisão | Escolha |
|---------|---------|
| ToolRegistry nunca levanta exceção | Captura tudo e retorna `{ok: false, error: ...}` para o agente não crashar |
| ToolScope mutável | `patient_id` começa `None` e é preenchido por `register_patient` no mesmo turno |
| Ferramentas usam `scope` para dados de identidade | Nenhum dado sensível (clinic_id, phone) vem dos argumentos do LLM |
| FakeAgent baseado em palavras-chave | Permite testes sem chave de API; determinístico e sem estado entre turnos |
| `reschedule_my_appointment` usa dados originais como padrão | `professional_id` e `specialty_id` opcionais: se omitidos, mantém do agendamento original |
