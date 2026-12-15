# Publicação — Railway e Supabase

Roteiro para subir o ClinIA com o banco no Supabase e a API e o front no Railway, sem Docker. O código já está preparado; os passos abaixo ainda não foram executados em uma conta real.

## Visão geral

| Peça | Onde | Configuração no repositório |
|---|---|---|
| PostgreSQL | Supabase | migrations em `backend/alembic/` |
| API (FastAPI) | Railway, serviço com raiz `backend/` | `backend/railway.json` |
| Front (Next.js) | Railway, serviço com raiz `/` | `railway.json` |

## 1. Banco no Supabase

1. Crie o projeto e copie a string de conexão em **Connect**.
2. Use a **conexão direta** ou o **session pooler**, ambos na porta **5432**. O transaction pooler (porta 6543) não funciona com o driver da API.
3. A URL pode ser colada como `postgresql://...`; a API converte para `postgresql+asyncpg://` e troca `sslmode=` por `ssl=`.

As migrations criam a extensão `btree_gist`, o papel restrito `clinia_app` e as políticas de RLS. O usuário `postgres` do Supabase tem as permissões necessárias (revisão `0004`).

## 2. API no Railway

Crie um serviço a partir do repositório com **Root Directory** = `backend`. O `backend/railway.json` define:

- antes de cada deploy: `alembic upgrade head`;
- start: `uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT`;
- healthcheck: `/api/v1/health`.

Variáveis do serviço:

| Variável | Valor |
|---|---|
| `APP_ENV` | `production` |
| `DATABASE_URL` | string do Supabase (porta 5432) |
| `JWT_SECRET` | segredo próprio de 32+ caracteres (`openssl rand -hex 32`). Sem isso a API não sobe em produção. |
| `CORS_ORIGINS` | URL pública do front, sem barra no final |
| `AGENT_PROVIDER` | `gemini` |
| `GEMINI_API_KEY` | chave do Google AI Studio |
| `WHATSAPP_MODE` | `simulator` até ter a conta Meta; depois `cloud` |
| `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_GRAPH_VERSION` | obrigatórias com `WHATSAPP_MODE=cloud` |
| `SIMULATOR_ENABLED` | `true` para manter a página Simulador também no modo `cloud` (útil na apresentação) |

Primeira carga de dados (uma vez, com a `DATABASE_URL` de produção):

```bash
cd backend
SEED_PASSWORD='uma-senha-forte' .venv/bin/python scripts/seed.py
```

O seed cria a Clínica Florescer com três usuários; a senha deles é a de `SEED_PASSWORD`. Rodar de novo não duplica.

Webhook do WhatsApp (painel da Meta): `https://<api>/api/v1/webhooks/whatsapp`, com o mesmo `WHATSAPP_VERIFY_TOKEN`.

## 3. Front no Railway

Crie um segundo serviço a partir do mesmo repositório, com **Root Directory** = `/`. O `railway.json` da raiz define o build (`npm ci && npm run build`) e o start (`npm run start`, que usa a porta `$PORT`).

Variáveis do serviço (lidas **no build**; depois de alterar, refaça o deploy):

| Variável | Valor |
|---|---|
| `NEXT_PUBLIC_API_URL` | `https://<api>/api/v1` |
| `NEXT_PUBLIC_DATA_SOURCE` | vazio (modo real). `demo` publica a demonstração sem backend. |

O WebSocket usa o mesmo endereço da API (`wss://<api>/api/v1/ws/events`); o Railway aceita WebSocket sem configuração extra.

## 4. Conferência depois do deploy

1. `https://<api>/api/v1/health` responde `{"status":"ok"}`.
2. O front abre a tela de login e entra com um usuário do seed.
3. Em **Simulador**, uma mensagem de paciente recebe resposta da IA e aparece em **Conversas** sem recarregar.
4. Se o login falhar com erro de rede, confira `CORS_ORIGINS` na API e `NEXT_PUBLIC_API_URL` no front.

## Limites conhecidos

- Chave gratuita do Gemini: 15 pedidos por minuto por modelo. Cada mensagem de paciente usa de 2 a 4 pedidos. Ao bater o limite, a API espera e tenta de novo (até 2 vezes, 15 s cada); se ainda falhar, o paciente é encaminhado à recepção. Para uso real, ative o faturamento no projeto do Google.

- Uma instância da API: os avisos em tempo real e a fila do simulador ficam em memória. Com mais de uma réplica, seria preciso um barramento compartilhado.
- Fora da janela de 24h do WhatsApp, a mensagem do atendente falha; modelos de mensagem da Meta não foram implementados.
