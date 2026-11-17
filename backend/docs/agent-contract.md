# Contrato do Agente de IA — ClinIA

Este documento descreve como qualquer agente de IA deve integrar-se ao backend ClinIA.
O agente nunca acessa o banco diretamente: toda interação ocorre via ferramentas.

---

## Visão geral

```
Usuário → Agente → ToolRegistry → Ferramentas → Banco de dados
```

O agente recebe um `AgentContext` e um `ToolRegistry`, responde com `AgentReply`.

---

## AgentContext

Montado pelo backend antes de cada turno:

```python
@dataclass
class MessageContext:
    role: str    # "user" | "assistant"
    content: str

@dataclass
class AgentContext:
    clinic_name: str
    clinic_address: str | None
    clinic_phone: str | None
    clinic_timezone: str           # ex: "America/Sao_Paulo"
    now_local: datetime            # datetime com tzinfo no fuso da clínica
    conversation_id: uuid.UUID
    contact_phone: str             # E.164
    contact_name: str | None
    patient_summary: str | None    # resumo textual ou None se não cadastrado
    last_messages: list[MessageContext]  # últimas 20 mensagens
```

---

## AgentReply

```python
@dataclass
class AgentReply:
    text: str                       # resposta em texto para o paciente
    handoff_requested: bool = False # True quando transfer_to_human foi chamado
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
```

---

## ToolScope (escopo seguro)

O escopo é montado pelo backend e **nunca** vem dos argumentos do modelo.
Ele é mutável: `register_patient` atualiza `patient_id` para as ferramentas seguintes.

| Campo | Tipo | Descrição |
|-------|------|-----------|
| `clinic_id` | UUID | Clínica atual |
| `clinic_timezone` | str | Fuso horário da clínica |
| `conversation_id` | UUID | Conversa ativa |
| `contact_phone` | str | Telefone E.164 do paciente |
| `min_booking_notice_hours` | int | Antecedência mínima para agendamento |
| `booking_window_days` | int | Janela máxima de agendamento |
| `min_cancel_notice_hours` | int | Antecedência mínima para cancelamento |
| `patient_id` | UUID \| None | Preenchido após `register_patient` |

---

## ToolRegistry

```python
registry.to_openai_functions()   # → list[dict] no formato function-calling da OpenAI
await registry.execute(name, raw_args)  # → {ok: True, data: ...} ou {ok: False, error: ...}
```

Erros retornados pelo registry (nunca levanta exceção):

| Código | Causa |
|--------|-------|
| `TOOL_NOT_FOUND` | Nome de ferramenta inexistente |
| `INVALID_ARGS` | Validação Pydantic falhou |
| `TOOL_ERROR` | Exceção interna da ferramenta |

---

## Ferramentas disponíveis (12)

### 1. `get_clinic_info`
Retorna nome, endereço, telefone, fuso e configurações da clínica.
**Args:** nenhum

---

### 2. `list_specialties`
Lista as especialidades ativas da clínica.
**Args:** nenhum

---

### 3. `list_professionals`
Lista os profissionais ativos. Filtro opcional por especialidade.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `specialty_id` | string (UUID) | não |

---

### 4. `list_insurances`
Lista os convênios aceitos pela clínica.
**Args:** nenhum

---

### 5. `check_insurance`
Verifica se um convênio específico é aceito. Comparação sem acento e case-insensitive.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `name` | string | sim |

**Retorno:**
```json
{ "accepted": true, "matches": [{ "id": "...", "name": "Unimed Nacional" }] }
```

---

### 6. `search_knowledge`
Busca na base de conhecimento da clínica. Retorna até 3 resultados.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `query` | string (1-200 chars) | sim |

**Retorno:**
```json
{ "results": [{ "title": "...", "category": "...", "content": "..." }] }
```

---

### 7. `get_available_slots`
Consulta horários disponíveis para agendamento. Retorna no máximo 10 slots.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `specialty_id` | string (UUID) | um dos dois |
| `professional_id` | string (UUID) | um dos dois |
| `date_from` | date (YYYY-MM-DD) | sim |
| `date_to` | date (YYYY-MM-DD) | sim |

**Retorno:**
```json
{
  "slots": [{
    "professional_id": "...",
    "professional_name": "Dr. Ana",
    "starts_at": "2026-11-20T09:00:00+00:00",
    "ends_at": "2026-11-20T09:30:00+00:00",
    "weekday": "Quinta-feira",
    "time_local": "06:00",
    "date_local": "2026-11-20"
  }]
}
```

---

### 8. `register_patient`
Cadastra ou atualiza o paciente com base no telefone da conversa (do escopo).
Após sucesso, `scope.patient_id` fica disponível para as ferramentas seguintes.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `name` | string | sim |
| `birth_date` | date (YYYY-MM-DD) | não |
| `email` | email | não |

---

### 9. `create_appointment_request`
Cria um agendamento com `status=pending`. Requer paciente cadastrado.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `professional_id` | string (UUID) | sim |
| `specialty_id` | string (UUID) | sim |
| `starts_at` | datetime ISO 8601 | sim |
| `payment_type` | `"private"` \| `"insurance"` | não (padrão: `"private"`) |
| `insurance_id` | string (UUID) | se `payment_type=insurance` |

**Erro possível:** `PATIENT_NOT_REGISTERED` — chame `register_patient` antes.

---

### 10. `list_my_appointments`
Lista os agendamentos futuros (`pending` / `confirmed`) do paciente da conversa.
**Args:** nenhum

---

### 11. `cancel_my_appointment`
Cancela um agendamento do paciente. Verifica posse e antecedência mínima.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `appointment_id` | string (UUID) | sim |
| `reason` | string | não |

**Erros possíveis:**
- `FORBIDDEN` — agendamento pertence a outro paciente
- `TOOL_ERROR` com mensagem contendo `CANCEL_TOO_LATE` — fora da janela de cancelamento

---

### 12. `transfer_to_human`
Transfere a conversa para um atendente humano. Muda status para `waiting_human`
e publica evento `handoff.requested`.

| Arg | Tipo | Obrigatório |
|-----|------|-------------|
| `reason` | string (1-500 chars) | sim |

---

## Fluxo típico de agendamento

```
1. list_specialties          → quais especialidades existem
2. get_available_slots       → horários disponíveis
3. register_patient          → garante que scope.patient_id está preenchido
4. create_appointment_request → cria o agendamento (pending)
```

---

## AgentPort (interface a implementar)

```python
class AgentPort(Protocol):
    async def respond(self, context: AgentContext, tools: ToolRegistry) -> AgentReply: ...
```

Implementação de referência para testes: `services/ai/fake_agent.py` (`FakeAgent`).
O `FakeAgent` usa palavras-chave para detectar intenção, sem LLM.

---

## Eventos publicados

| Evento | Ferramenta | Payload |
|--------|-----------|---------|
| `handoff.requested` | `transfer_to_human` | `{ handoff_id, conversation_id, clinic_id, reason }` |

---

## Segurança

- O agente **não deve** passar `clinic_id`, `patient_id` nem `contact_phone` como argumentos de ferramenta — esses valores vêm do escopo injetado pelo backend.
- Qualquer tentativa de usar UUID de paciente diferente do escopo é rejeitada com `FORBIDDEN`.
- Ferramentas de outra clínica retornam 404 (multi-tenant).
