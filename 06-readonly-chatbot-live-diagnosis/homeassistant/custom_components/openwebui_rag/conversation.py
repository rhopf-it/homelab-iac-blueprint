"""Read-Only ConversationEntity gegen Open WebUIs OpenAI-kompatible RAG-API."""

from __future__ import annotations

import logging
from typing import Literal

import aiohttp
from homeassistant.components.conversation import (
    AssistantContent,
    ChatLog,
    ConversationEntity,
    ConversationInput,
    ConversationResult,
    UserContent,
    async_get_result_from_chat_log,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_API_KEY,
    CONF_BASE_URL,
    CONF_MODEL,
    CONF_NAME,
    DEFAULT_NAME,
    DEFAULT_TIMEOUT,
    MAX_HISTORY_MESSAGES,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Registriere die Read-Only Open-WebUI-Conversation-Entitaet."""
    async_add_entities([OpenWebUIRagConversationEntity(config_entry)])


class OpenWebUIRagConversationEntity(ConversationEntity):
    """Beantwortet Fragen ausschliesslich ueber Open WebUI RAG (OHNE CONTROL-Feature)."""

    _attr_has_entity_name = False
    _attr_should_poll = False
    # Bewusst KEIN ConversationEntityFeature.CONTROL -> keine Geraetesteuerung!
    _attr_supported_features = 0

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._base_url: str = entry.data[CONF_BASE_URL].rstrip("/")
        self._api_key: str = entry.data[CONF_API_KEY]
        self._model: str = entry.data[CONF_MODEL]
        self._attr_name = entry.data.get(CONF_NAME, DEFAULT_NAME)
        self._attr_unique_id = f"openwebui_rag_{entry.entry_id}"

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    def _build_messages(self, chat_log: ChatLog, user_text: str) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        for item in chat_log.content:
            if isinstance(item, UserContent) and item.content:
                messages.append({"role": "user", "content": item.content})
            elif isinstance(item, AssistantContent) and item.content:
                messages.append({"role": "assistant", "content": item.content})
        if not messages or messages[-1]["role"] != "user":
            messages.append({"role": "user", "content": user_text})
        return messages[-MAX_HISTORY_MESSAGES:]

    async def _async_handle_message(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        endpoint = f"{self._base_url}/chat/completions"
        payload = {
            "model": self._model,
            "messages": self._build_messages(chat_log, user_input.text),
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        session = async_get_clientsession(self.hass)
        try:
            async with session.post(
                endpoint,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning(
                        "Open WebUI RAG HTTP %s fuer Modell %s", resp.status, self._model
                    )
                    answer = (
                        "Entschuldigung, der Assistent ist gerade nicht erreichbar "
                        f"(HTTP {resp.status}). Bitte versuche es gleich noch einmal."
                    )
                else:
                    data = await resp.json()
                    choices = data.get("choices") or []
                    answer = (
                        (choices[0].get("message") or {}).get("content", "").strip()
                        if choices
                        else ""
                    )
                    if not answer:
                        answer = (
                            "Dazu liegen aktuell keine Informationen vor – "
                            "bitte frag beim Admin nach."
                        )
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.warning("Open WebUI RAG Verbindungsfehler: %s", type(err).__name__)
            answer = (
                "Entschuldigung, der Assistent hat gerade keine Verbindung zum "
                "KI-Server. Bitte versuche es in einem Moment noch einmal."
            )

        chat_log.async_add_assistant_content_without_tools(
            AssistantContent(agent_id=self.entity_id, content=answer)
        )
        return async_get_result_from_chat_log(user_input, chat_log)
