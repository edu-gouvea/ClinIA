

---

## Frente 4 — IA com Gemini

Dois agentes, os dois executando **os mesmos services das telas** (nenhuma regra é só da IA). Catálogo de
ferramentas alinhado a `src/lib/ai-tools.ts`.

| Onde | O quê |
|---|---|
| `app/services/ai/llm.py` | Interface `LLMProvider`; `GeminiProvider` (API REST, chamada de ferramentas) e `ScriptedProvider` (sem rede, para testes e para rodar sem chave) |
| `app/services/ai/tools.py` | Ferramentas e escopo de cada agente; registro do que foi chamado |
| `app/services/ai/agents.py` | Prompts, laço modelo ↔ ferramentas, `reply_to_patient` e `ask_assistant` |
| `POST /api/v1/assistant` | Assistente interno: `question`, `context?`, `period?`, `conversationId?` → `entry` (gravada no histórico do usuário) e `proposals` |

**Agente do paciente (WhatsApp)** — `reply_to_patient(ctx, provider, conversation_id)`

- Ferramentas: `buscar_horarios_livres`, `listar_minhas_consultas`, `consultar_base_de_conhecimento`,
  `agendar_consulta`, `remarcar_consulta`, `confirmar_consulta`, `cancelar_consulta`, `cadastrar_paciente`,
  `encaminhar_para_recepcao`.
- O paciente é sempre o da conversa (telefone do canal). Consulta de outro paciente é recusada (`FORBIDDEN`),
  mesmo que o modelo envie o id.
- **Paciente novo**: o contato nasce com `registration_pending`. A IA pede nome completo e convênio; a primeira
  chamada de `cadastrar_paciente` só valida e devolve os dados para conferência; o cadastro só é salvo quando a
  mesma chamada se repete **depois de uma nova mensagem do paciente** confirmando. O servidor verifica isso no
  histórico de execuções — não depende da palavra do modelo. Sem cadastro concluído não há agendamento.
- Recusa orientação clínica e encaminha à recepção com o motivo.
- Se o Gemini falhar, não responder ou entrar em laço (`AGENT_MAX_STEPS`), o paciente recebe um aviso e a
  conversa vai para a fila da recepção.
- Memória: as últimas `AGENT_HISTORY_MESSAGES` mensagens da sessão atual.

**Assistente interno** — somente leitura (`listar_consultas`, `resumir_operacao`, `buscar_horarios_livres`,
`consultar_base_de_conhecimento`, `ler_conversa`). `propor_remarcacao` e `rascunhar_resposta` não alteram
nada: devolvem `proposals` que o CRM executa pelas rotas normais quando a pessoa confirma.

**Auditoria** — cada execução grava uma linha em `ai_runs` (agente, modelo, ferramentas, desfecho, tokens,
latência). Texto de mensagens e argumentos de texto livre não são gravados nem logados.

**Configuração**

| Variável | Padrão | |
|---|---|---|
| `AGENT_PROVIDER` | `fake` | `gemini` em produção. Com `fake`, o paciente é encaminhado à recepção e o assistente responde 503 |
| `GEMINI_API_KEY` | — | obrigatória com `gemini` |
| `GEMINI_MODEL` | `gemini-2.5-flash` | |
| `AGENT_MAX_STEPS` / `AGENT_HISTORY_MESSAGES` / `AGENT_TIMEOUT_SECONDS` | 8 / 30 / 30 | |

**Testes** — `tests/integration/test_ai.py`: modelo roteirizado, ferramentas e banco reais (agendar, remarcar,
cancelar, consulta de outro paciente, cadastro em dois passos, encaminhamento, falhas do provedor, propostas
que não alteram nada) e o provedor Gemini contra um HTTP falso. A chamada ao Gemini de verdade só será
exercitada quando houver chave.

**Banco gerenciado (Supabase)** — a revisão `0004` torna o dono do banco membro de `clinia_app` (necessário
fora de superusuário) e cria `patients.registration_pending`. Use a conexão direta ou o *session pooler*
(porta 5432); o *transaction pooler* (porta 6543) não é compatível com as instruções preparadas do asyncpg.
