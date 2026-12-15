"""Provedor de LLM com chamada de ferramentas, atrás de uma interface.

``GeminiProvider`` fala com a API REST do Gemini; ``ScriptedProvider`` devolve respostas
roteirizadas e não usa rede (testes e desenvolvimento sem chave). Nada aqui registra o texto
das mensagens em log.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import httpx

from app.core.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.core.config import Settings

logger = get_logger(__name__)


class LLMError(Exception):
    """Falha do provedor (rede, limite, resposta inválida). O agente encaminha à recepção."""


@dataclass
class Tool:
    name: str
    description: str
    #: JSON Schema (subconjunto OpenAPI aceito pelo Gemini) das propriedades.
    properties: dict[str, dict[str, Any]] = field(default_factory=dict)
    required: list[str] = field(default_factory=list)


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass
class Turn:
    """Um passo da conversa com o modelo.

    ``role``: ``user`` (texto), ``model`` (texto e/ou chamadas) ou ``tool`` (resultados).
    ``raw`` guarda as partes devolvidas pelo provedor, reenviadas sem alteração (o Gemini exige
    as assinaturas de raciocínio junto das chamadas de função).
    """

    role: str
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    results: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    raw: list[dict[str, Any]] | None = None


@dataclass
class LLMResponse:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    raw: list[dict[str, Any]] | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMProvider(Protocol):
    name: str
    model: str

    async def generate(self, system: str, turns: list[Turn], tools: list[Tool]) -> LLMResponse: ...


# ── Gemini ───────────────────────────────────────────────────────────────────


def _parts(turn: Turn) -> list[dict[str, Any]]:
    if turn.raw is not None:
        return turn.raw
    if turn.role == "tool":
        return [{"functionResponse": {"name": name, "response": result}} for name, result in turn.results]
    parts: list[dict[str, Any]] = [{"text": turn.text}] if turn.text else []
    parts += [{"functionCall": {"name": call.name, "args": call.args}} for call in turn.calls]
    return parts


def gemini_payload(system: str, turns: list[Turn], tools: list[Tool]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "model" if turn.role == "model" else "user", "parts": _parts(turn)} for turn in turns],
        "generationConfig": {"temperature": 0.2},
    }
    if tools:
        payload["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        **(
                            {"parameters": {"type": "object", "properties": tool.properties, "required": tool.required}}
                            if tool.properties
                            else {}
                        ),
                    }
                    for tool in tools
                ]
            }
        ]
    return payload


def parse_gemini(body: dict[str, Any]) -> LLMResponse:
    candidates = body.get("candidates") or []
    if not candidates:
        raise LLMError("resposta sem candidatos")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    response = LLMResponse(raw=parts)
    for part in parts:
        if part.get("thought"):
            continue
        if "functionCall" in part:
            call = part["functionCall"]
            response.calls.append(ToolCall(str(call.get("name", "")), dict(call.get("args") or {})))
        elif part.get("text"):
            response.text += part["text"]
    usage = body.get("usageMetadata") or {}
    response.input_tokens = usage.get("promptTokenCount")
    response.output_tokens = usage.get("candidatesTokenCount")
    if not response.text.strip() and not response.calls:
        raise LLMError(f"resposta vazia ({candidates[0].get('finishReason', 'sem motivo')})")
    return response


RETRY_STATUS = {429, 500, 503}
RETRY_ATTEMPTS = 2
RETRY_MAX_WAIT_SECONDS = 15.0


def _retry_delay(response: httpx.Response) -> float | None:
    """Espera sugerida pelo Gemini (``RetryInfo.retryDelay``, ex.: "13s"), se houver."""
    try:
        details = response.json()["error"].get("details", [])
        delay = next(item["retryDelay"] for item in details if "retryDelay" in item)
        return float(str(delay).rstrip("s"))
    except (ValueError, KeyError, TypeError, StopIteration, AttributeError):
        return None


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout: float,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        if not api_key:
            raise LLMError("GEMINI_API_KEY não configurada")
        self.model = model
        self._key = api_key
        self._url = f"{base_url.rstrip('/')}/v1beta/models/{model}:generateContent"
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._sleep = sleep

    async def generate(self, system: str, turns: list[Turn], tools: list[Tool]) -> LLMResponse:
        payload = gemini_payload(system, turns, tools)
        for attempt in range(RETRY_ATTEMPTS + 1):
            try:
                response = await self._client.post(self._url, json=payload, headers={"x-goog-api-key": self._key})
            except httpx.HTTPError as exc:
                raise LLMError(f"falha de rede: {type(exc).__name__}") from exc
            if response.status_code == 200:
                break
            # O corpo do erro pode ecoar o pedido; só o status vai para o log.
            logger.warning("gemini_error", status=response.status_code, attempt=attempt + 1)
            if response.status_code not in RETRY_STATUS or attempt == RETRY_ATTEMPTS:
                raise LLMError(f"HTTP {response.status_code}")
            # Limite por minuto ou sobrecarga: espera o que o provedor pedir, com teto.
            await self._sleep(min(_retry_delay(response) or 2.0 * (attempt + 1), RETRY_MAX_WAIT_SECONDS))
        try:
            return parse_gemini(response.json())
        except ValueError as exc:
            raise LLMError("resposta não é JSON") from exc

    async def aclose(self) -> None:
        await self._client.aclose()


# ── roteirizado (sem rede) ───────────────────────────────────────────────────


class ScriptedProvider:
    """Devolve as respostas na ordem dada; registra o que recebeu para as asserções dos testes.

    Um item pode ser ``LLMResponse``, uma exceção (levantada) ou uma função
    ``(system, turns, tools) -> LLMResponse``. Sem roteiro, encaminha à recepção: é o
    comportamento de ``AGENT_PROVIDER=fake`` fora dos testes.
    """

    name = "fake"
    model = "scripted"

    def __init__(self, script: list[Any] | None = None) -> None:
        self.script = list(script or [])
        self.requests: list[tuple[str, list[Turn], list[Tool]]] = []

    async def generate(self, system: str, turns: list[Turn], tools: list[Tool]) -> LLMResponse:
        self.requests.append((system, list(turns), tools))
        if not self.script:
            raise LLMError("provedor de IA não configurado (AGENT_PROVIDER=fake)")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(system, turns, tools) if callable(step) else step


def build_provider(settings: Settings) -> LLMProvider:
    if settings.agent_provider == "gemini":
        return GeminiProvider(
            settings.gemini_api_key.get_secret_value(),
            settings.gemini_model,
            settings.gemini_api_base_url,
            settings.agent_timeout_seconds,
        )
    return ScriptedProvider()
