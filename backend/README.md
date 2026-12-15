

---

## Ajustes do primeiro teste com o Gemini real

- Dia da semana informado pelo servidor: campo `weekday` nos horários e consultas das ferramentas e
  calendário dos próximos 14 dias no prompt. O modelo errava o dia ao calcular sozinho.
- `GeminiProvider` espera e repete em 429/500/503 (até 2 vezes, respeitando `retryDelay`, teto de 15 s).
- `JWT_SECRET` é `SecretStr` e não aparece no `repr` da configuração.

---

## Frente 8 — Execução local sem Docker e preparação para publicar

- Guia único de execução local sem Docker no `README.md` da raiz; Docker segue opcional (`make up`).
- `backend/railway.json` e `railway.json` (raiz): build, migrations antes do deploy, start em `$PORT`
  e healthcheck. Roteiro completo em `docs/DEPLOY.md` (Supabase + Railway).
- `DATABASE_URL` aceita `postgresql://` e `postgres://` e converte `sslmode=` para `ssl=`.
- Em `APP_ENV=production` a API não sobe com o `JWT_SECRET` padrão ou com menos de 32 caracteres.

---

## Frente 7 — Testes de ponta a ponta e CI

- `tests/e2e-api/` (raiz): Playwright com o front em modo API, esta API, PostgreSQL com migrations e
  seed, e um Gemini roteirizado. A API roda com `AGENT_PROVIDER=gemini` e `GEMINI_API_BASE_URL`
  apontando para o roteiro, então o provedor real, o laço do agente e as ferramentas são exercitados.
- `npm run test:e2e:api` na raiz; o banco `clinia_e2e` é recriado a cada execução
  (`tests/e2e-api/start-backend.sh`).
- CI: `.github/workflows/fullstack.yml` roda esses testes; `backend.yml` e `frontend.yml` seguem
  com lint, testes do backend (migrations reais) e testes do front no modo demonstração.

---

## Frente 6 — Front ligado à API

O front (raiz do repositório) passou a usar esta API por padrão; o modo demonstração fica atrás de
`NEXT_PUBLIC_DATA_SOURCE=demo`. Detalhes no `README.md` da raiz e em `docs/INTEGRACAO.md`.

- Login, renovação de token e saída; "Ver como" e ferramentas da demonstração só no modo demo.
- Cada comando das telas chama a sua rota e recarrega `GET /snapshot`.
- `WS /ws/events` atualiza Conversas, Agenda e Início sem recarregar a página.
- Assistente global e da conversa chamam `POST /assistant`; propostas só valem após confirmação.
- Página `/simulador` usa `POST` e `GET /simulator/messages`.
- Correção no backend: os ids externos do simulador agora são únicos entre execuções
  (`sim-<execução>-<n>`); antes, reiniciar a API fazia a gravação da resposta falhar.

---

## Frente 5 — Canal ligado às conversas

O WhatsApp e o simulador deixaram de responder com eco: passam pelas conversas reais e pelo agente de IA.

| Onde | O quê |
|---|---|
| `app/services/conversations/channel.py` | `ChannelBridge` (handler real do canal) e `SqlChannelMessageStore` |
| `app/repositories/channel.py` | `channel_messages` (idempotência, janela de 24h) e roteamento da clínica |
| `app/main.py` | `create_app` monta o canal com a ponte; `build_whatsapp_module(settings)` sozinho continua com o eco (testes do módulo) |

**Mensagem recebida** (webhook `POST /api/v1/webhooks/whatsapp` ou `POST /api/v1/simulator/messages`)

1. Idempotência pelo id externo, gravada no banco (sobrevive a reinício).
2. Clínica: a que tem `clinics.whatsapp_phone_number_id` igual a `WHATSAPP_PHONE_NUMBER_ID`; sem isso, a mais antiga.
3. Paciente pelo telefone. Contato desconhecido vira paciente com `registration_pending` ("Novo contato"),
   que a IA conclui pedindo nome e convênio. Telefone compartilhado: quem já conversa por aquele número; senão,
   o cadastro mais antigo.
4. A mensagem é gravada e confirmada (commit) antes da IA — nada se perde se o modelo falhar.
5. Conversa com a IA → `reply_to_patient` → resposta enviada pelo mesmo canal. Conversa com a recepção → só o
   aviso de tempo real. Conversa encerrada → reabre em nova sessão, com a IA.
6. Áudio, imagem etc.: fica um marcador sem conteúdo e a IA pede texto, sem chamar o modelo.
7. Qualquer erro no agente → aviso ao paciente e fila da recepção.

Mensagens do mesmo contato são processadas uma por vez.

**Mensagem do atendente** (`POST /conversations/{id}/messages`) — gravada como `pendente`, enviada pelo canal
da conversa logo depois do commit e atualizada para `enviada` ou `falha`; o CRM recebe a mudança pelo
WebSocket. Reenviar com o mesmo `messageId` só tenta de novo se tinha falhado. Fora da janela de 24h do
WhatsApp o envio falha (`window_closed`) — modelos de mensagem (templates) não fazem parte do escopo.

**Status de entrega** — `statuses[]` do webhook: `failed` marca a mensagem como `falha`.

**Testes** — `tests/integration/test_channel.py`: contato novo pelo simulador até a resposta da IA, paciente
conhecido, duplicatas, encaminhamento e resposta do atendente pelo canal, falha de envio, falha tardia,
mensagem sem texto e erro inesperado do agente. O envio à API da Meta continua coberto por
`tests/whatsapp` com HTTP falso; ainda não foi exercitado contra a Meta de verdade.
