"""
title: Homelab Live-Status (Read-Only)
description: Injiziert schreibgeschuetzte Homelab-Live-Diagnosedaten ueber einen
  gekapselten n8n-Webhook (ohne Home-Assistant-Credentials in Open WebUI).
version: 1.0.0
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SCOPE_MAP = {
    "family-assistant": "family",
    "ops-assistant": "ops",
}

LIVE_MARKER = "[LIVE-STATUS"


class Filter:
    class Valves(BaseModel):
        priority: int = Field(default=0, description="Filter-Prioritaet")
        enabled: bool = Field(
            default=True, description="Live-Status-Injektion aktivieren"
        )
        webhook_url: str = Field(
            default="http://192.0.2.55:5678/webhook/live-status",
            description="Interner n8n Read-Only GET-Webhook",
        )
        status_token: str = Field(
            default="",
            description=(
                "Shared Secret fuer Header X-Status-Token "
                "(muss zur n8n Header-Auth-Credential passen)"
            ),
        )
        timeout_seconds: float = Field(
            default=5.0,
            description="HTTP-Timeout in Sekunden (ueber 5 x 800 ms n8n-Budget)",
        )
        cache_ttl_seconds: int = Field(
            default=30, description="In-Memory-Cache-Dauer pro Scope in Sekunden"
        )

    def __init__(self) -> None:
        self.valves = self.Valves()
        self._cache: dict[str, tuple[float, str]] = {}

    def _fetch_status(self, scope: str) -> str | None:
        base = self.valves.webhook_url.strip()
        if not base:
            return None
        sep = "&" if "?" in base else "?"
        url = f"{base}{sep}{urllib.parse.urlencode({'scope': scope})}"
        req = urllib.request.Request(
            url,
            method="GET",
            headers={
                "X-Status-Token": self.valves.status_token.strip(),
                "Accept": "application/json",
            },
        )
        timeout = max(0.5, min(float(self.valves.timeout_seconds), 10.0))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    log.warning(
                        "live_status_inlet: HTTP %s fuer scope=%s",
                        resp.status,
                        scope,
                    )
                    return None
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            log.warning(
                "live_status_inlet: HTTPError %s fuer scope=%s",
                err.code,
                scope,
            )
            return None
        except Exception as err:
            log.warning(
                "live_status_inlet: Abruf fehlgeschlagen fuer scope=%s (%s)",
                scope,
                type(err).__name__,
            )
            return None

        summary = payload.get("summary_text") if isinstance(payload, dict) else None
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
        return None

    async def _get_summary(self, scope: str) -> str | None:
        ttl = max(0, int(self.valves.cache_ttl_seconds))
        now = time.monotonic()
        cached = self._cache.get(scope)
        if cached and ttl > 0 and (now - cached[0]) < ttl:
            return cached[1]

        summary = await asyncio.to_thread(self._fetch_status, scope)
        if summary:
            self._cache[scope] = (now, summary)
            return summary
        return None

    async def inlet(
        self,
        body: dict,
        __user__: dict | None = None,
        __model__: dict | None = None,
    ) -> dict:
        if not self.valves.enabled:
            return body

        model_id = str(body.get("model") or (__model__ or {}).get("id") or "").strip()
        scope = SCOPE_MAP.get(model_id)
        if not scope:
            return body

        # Fail-closed / sauberer Fallback, solange kein Token konfiguriert ist
        if not self.valves.status_token.strip():
            return body

        messages = body.get("messages")
        if not isinstance(messages, list):
            return body

        # Doppelte Injektion vermeiden
        for msg in messages:
            if (
                isinstance(msg, dict)
                and msg.get("role") == "system"
                and isinstance(msg.get("content"), str)
                and LIVE_MARKER in msg["content"]
            ):
                return body

        summary = await self._get_summary(scope)
        if not summary:
            return body

        if (
            messages
            and isinstance(messages[0], dict)
            and messages[0].get("role") == "system"
            and isinstance(messages[0].get("content"), str)
        ):
            messages[0] = {
                **messages[0],
                "content": f"{messages[0]['content']}\n\n{summary}",
            }
        else:
            messages.insert(0, {"role": "system", "content": summary})

        body["messages"] = messages
        return body
