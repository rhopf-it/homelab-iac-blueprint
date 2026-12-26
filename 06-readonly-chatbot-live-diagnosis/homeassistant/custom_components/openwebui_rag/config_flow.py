"""Minimaler Config Flow (YAML-Import + optional UI) fuer openwebui_rag."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import (
    CONF_API_KEY,
    CONF_BASE_URL,
    CONF_MODEL,
    CONF_NAME,
    DEFAULT_NAME,
    DOMAIN,
)


class OpenWebUIRagConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config Flow fuer Open WebUI RAG."""

    VERSION = 1

    async def async_step_import(
        self, import_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Importiere oder aktualisiere einen Eintrag aus configuration.yaml."""
        unique_id = f"{import_data[CONF_BASE_URL].rstrip('/')}|{import_data[CONF_MODEL]}"
        await self.async_set_unique_id(unique_id)
        for entry in self._async_current_entries():
            if entry.unique_id == unique_id:
                self.hass.config_entries.async_update_entry(entry, data=import_data)
                return self.async_abort(reason="already_configured")
        return self.async_create_entry(
            title=import_data.get(CONF_NAME, DEFAULT_NAME),
            data=import_data,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optionaler UI-Dialog."""
        if user_input is not None:
            unique_id = f"{user_input[CONF_BASE_URL].rstrip('/')}|{user_input[CONF_MODEL]}"
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=user_input.get(CONF_NAME, DEFAULT_NAME),
                data=user_input,
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_BASE_URL, default="http://192.0.2.71:8080/api"): str,
                vol.Required(CONF_API_KEY): str,
                vol.Required(CONF_MODEL, default="family-assistant"): str,
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)
