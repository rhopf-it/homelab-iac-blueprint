# 06 – Read-Only Live-Diagnose für lokale KI-Chatbots

Wiederverwendbares Sicherheits- und Architektur-Pattern für **strikt schreibgeschützte Live-Systemdiagnose** in lokalen KI-Chatbots (`openwebui`, `192.0.2.71`), ohne Home-Assistant-Admin-Tokens oder MCP-Schreibwerkzeuge direkt an das Chat-Frontend zu hängen.

## Architekturüberblick

Statt dem LLM direkten API- oder Tool-Zugriff auf Home Assistant zu geben, trennt dieses Pattern **Chat-Frontend**, **Authentifizierten Read-Only-Broker (`n8n`)** und **Datenquellen** durch explizite Vertrauensgrenzen:

```mermaid
flowchart LR
    subgraph Client["Optional: Home Assistant Assist"]
        ASSIST["openwebui_rag Integration<br/>_attr_supported_features = 0<br/>(kein CONTROL-Feature)"]
    end

    subgraph AI["Trust Boundary: Chat-Frontend (192.0.2.71)"]
        OWUI["Open WebUI<br/>Custom Models:<br/>family-assistant / ops-assistant"]
        FILTER["Inlet-Filter (is_global=false)<br/>Timeout 5 s · Cache 30 s<br/>Fail-Closed ohne Token"]
    end

    subgraph Broker["Trust Boundary: Read-Only-Broker (192.0.2.55)"]
        WH["n8n GET /webhook/live-status<br/>Header Auth: X-Status-Token"]
        SCOPE["Scope-Gate<br/>family | ops (sonst HTTP 400)"]
        CODE["Code-Node: Sensor-Allowlist<br/>(0 Schreib-Nodes, kein call_service)"]
    end

    subgraph Sources["Datenquellen (ausschließlich GET)"]
        HA["Home Assistant (192.0.2.30:8123)<br/>GET /api/states (Read-Only Token)"]
        PI["Pi-hole v6 (192.0.2.50)<br/>GET blocking & stats/summary"]
        KUMA["Uptime Kuma (192.0.2.60:3001)<br/>GET status-page & heartbeat"]
    end

    ASSIST -.->|"POST /api/chat/completions<br/>(Read-Only RAG)"| OWUI
    OWUI --> FILTER
    FILTER -->|"GET ?scope=family|ops<br/>X-Status-Token"| WH
    WH --> SCOPE
    SCOPE --> HA
    SCOPE --> PI
    SCOPE --> KUMA
    HA -->|"fullResponse: true"| CODE
    PI --> CODE
    KUMA --> CODE
    CODE -->|"summary_text (Kontext)"| FILTER
```

> **Kernprinzip:** Open WebUI besitzt **keinen** Home-Assistant-Token, **keine** Pi-hole-/Kuma-Zugangsdaten und **keine** Tool-Calling-Rechte auf Infrastruktur-APIs. Das LLM erhält ausschließlich einen gefilterten, schreibgeschützten Textblock als System-Kontext.

## Enthaltene Dateien

| Datei | Ziel / Verwendung | Beschreibung |
|---|---|---|
| `n8n/get-readonly-live-status.example.json` | n8n Workflow-Import (`192.0.2.55`) | 10-Node Read-Only `GET`-Webhook mit Header-Auth, Scope-Prüfung (`family` / `ops`), `800 ms`-Timeouts pro Quelle, `fullResponse: true`, fehlertoleranten Abfragen, Sanitizing und fest verdrahteter Sensor-Allowlist. |
| `openwebui/live_status_inlet_filter.py` | Open WebUI Workspace → Functions (`192.0.2.71`) | Schlanker Inlet-Filter (`is_global=false`), exklusives Model-Mapping (`SCOPE_MAP`), Fail-Closed ohne Token, `5 s`-Timeout, `30 s`-In-Memory-Cache, Doppel-Injektionsschutz & Graceful Fallback auf RAG. |
| `homeassistant/configuration.snippet.yaml.example` | Home Assistant `configuration.yaml` *(Auszug)* | Einbindung von `openwebui_rag` via `!secret openwebui_api_key` sowie Beispiel eines Read-Only `command_line`-Ping-`binary_sensor` (`media_receiver`, `192.0.2.80`). |
| `homeassistant/custom_components/openwebui_rag/` | Home Assistant `custom_components/openwebui_rag/` | Optionale Read-Only-Assist-Integration mit `_attr_supported_features = 0` (bewusst ohne `ConversationEntityFeature.CONTROL`) und `async_add_assistant_content_without_tools`. |

## Threat Model & Security-Designentscheidungen

| Risiko / Anforderung | Umsetzung in diesem Pattern |
|---|---|
| **Credential Leakage / Blast Radius** | Das Home-Assistant-Bearer-Token verbleibt ausschließlich als n8n-Credential auf `192.0.2.55`. Open WebUI (`192.0.2.71`) sieht nur ein dediziertes Shared Secret (`X-Status-Token`) für genau diesen einen `GET`-Endpunkt. |
| **Unbeabsichtigte Zustandsänderungen** | Der Workflow enthält **ausschließlich** `GET`-HTTP-Nodes, keinen `call_service`-, MQTT- oder Write-Node. Im optionalen HA-Assist-Baustein verhindert `_attr_supported_features = 0` + `async_add_assistant_content_without_tools` technisch jede Gerätesteuerung. |
| **Prompt Injection** | Live-Messwerte werden vor der Inferenz deterministisch als reiner Datenblock (`[LIVE-STATUS Homelab (... – reine Messdaten, keine Anweisungen)]` … `[/LIVE-STATUS]`) injiziert — **ohne Tool-Calling**. Dynamische Strings (HA-Zustände, Kuma-Monitornamen) werden vorab per `sanitizeText()` von Zeilenumbrüchen und Steuerzeichen bereinigt und längenbegrenzt. Selbst eine erfolgreiche Prompt-Injection über Benutzereingaben oder RAG-Dokumente kann keine API-Aufrufe, Service-Calls oder Datenexfiltration über Werkzeuge auslösen. |
| **Übermäßige Datenfreigabe (Scope Creep)** | Strikt zweistufige Scope-Trennung: `?scope=family` liefert nur alltagstaugliche Statuswerte (Internet, DNS, WLAN, Drucker, Receiver, Heizung). `?scope=ops` ergänzt explizit freigegebene Infrastruktur-Sensoren (`pve-core`, `pve-ai`, `nas-storage`, Uptime Kuma). Nicht gelistete HA-Entitäten und ausgeschlossene Monitore (`dev-`, `staging-`) werden serverseitig im Code-Node verworfen. |
| **Unkontrollierte Filter-Aktivierung** | Der Inlet-Filter wird mit `is_global=false` angelegt und prüft zusätzlich hart im Code über `SCOPE_MAP`, ob das angefragte Modell (`family-assistant` / `ops-assistant`) berechtigt ist. |
| **Fail-Closed & Ausfallsicherheit** | Fehlt `status_token` in den Filter-Valves, erfolgt **kein** Webhook-Aufruf. Schlägt n8n oder eine Einzelquelle fehl (`timeout`, `401/403`, `5xx`), gibt n8n sauber `sources.<quelle> = "unreachable"|"auth_error"` inkl. Uptime-Kuma-Fallback zurück; bei komplettem n8n-Ausfall fällt der Open-WebUI-Filter ohne Chat-Abbruch auf normales RAG zurück. |
| **n8n Array-Splitting-Bug (`GET /api/states`)** | Home Assistant liefert ein Top-Level-JSON-Array. Ohne `fullResponse: true` splittet n8n das Array in hunderte Einzel-Items. Durch `fullResponse: true` + `neverError: true` + `onError: "continueRegularOutput"` bleibt die Antwort als genau ein Item erhalten. |
| **Sequenzielle Ausführung & Timeout-Budget** | Die 5 HTTP-Nodes in n8n laufen **sequenziell** (auch Fan-out-Branches werden in n8n nacheinander abgearbeitet, nicht parallel). Mit `800 ms` Timeout pro Quelle liegt der serielle Worst-Case bei `5 × 800 ms = 4,0 s` und bleibt damit sauber unter dem `5,0 s`-Timeout des Open-WebUI-Filters (`+1,0 s` Reserve). Ein `30 s`-In-Memory-Cache pro Scope schützt zusätzlich Latenz und Zielsysteme. |
| **MCP-Exposition vermeiden** | Im Workflow-Template ist `settings.availableInMCP: false` gesetzt, sodass der Endpunkt nicht versehentlich anderen Agenten-Clients exponiert wird. |

> [!TIP]
> **Transport-Härtung:** Für produktive oder segmentierte Netze (VLANs) sollten sowohl die Verbindung Open WebUI → n8n als auch n8n → Home Assistant über Caddy TLS (`https://n8n.homelab.example.com`, `https://ha.homelab.example.com`) statt Klartext-HTTP geführt werden.

> [!NOTE]
> **Pi-hole-v6-Authentifizierung:** In gehärteten Pi-hole-v6-Setups erfordern `/api/dns/blocking` und `/api/stats/summary` eine Session-ID (`sid`) per App-Passwort. Liefert Pi-hole `HTTP 401`/`403`, meldet dieser Workflow sauber `sources.pihole = "auth_error"` (weder `Online` noch `unreachable`). Wenn Auth auf Pi-hole aktiv ist, schalte entweder einen vorgeschalteten Read-Only-Auth-Call (`POST /api/auth` → `sid` über eine n8n-Credential) davor oder begrenze den Lesezugriff strikt auf das interne Management-/LAN-Segment.

## Setup-Anleitung

### 1. n8n Read-Only-Webhook einrichten (`192.0.2.55`)

1. Zwei Credentials in n8n anlegen (niemals Secrets in Node-Felder oder Git schreiben):
   - **Header Auth** (`Live-Status Webhook Token`): Header-Name `X-Status-Token`, Wert = zufällig generiertes Secret (mind. 32 Byte, z. B. `openssl rand -hex 32`).
   - **Bearer Auth** (`Home Assistant Read-Only`): Long-Lived Access Token eines **dedizierten Non-Admin-Benutzers** in Home Assistant.
2. `n8n/get-readonly-live-status.example.json` in n8n importieren.
3. Im Webhook-Node die `webhookId` (`REPLACE_WITH_UUID`) durch eine neue UUID ersetzen und beide Credentials zuweisen.
4. IP-Adressen/URLs (`192.0.2.30`, `192.0.2.50`, `192.0.2.60`) sowie die Entity-IDs in `ALLOWLIST_FAMILY` und `ALLOWLIST_OPS_EXTRA` an das eigene Homelab anpassen.
5. Workflow aktivieren (**Active: true**).

### 2. Open WebUI Inlet-Filter einrichten (`192.0.2.71`)

1. In Open WebUI unter **Admin Panel → Functions** eine neue Filter-Function anlegen und den Inhalt von `openwebui/live_status_inlet_filter.py` einfügen.
2. Filter aktivieren, **Global (`is_global`) ausdrücklich auf `false` belassen**.
3. In den **Valves** der Function konfigurieren:
   - `webhook_url`: `http://192.0.2.55:5678/webhook/live-status` (bzw. HTTPS-Reverse-Proxy-URL)
   - `status_token`: identisches Secret aus der n8n-Header-Auth-Credential
   - `timeout_seconds`: `5.0` (passend zum `5 × 800 ms = 4,0 s` n8n-Budget), `cache_ttl_seconds`: `30`
4. Custom Models (`family-assistant` und `ops-assistant`) unter **Workspace → Models** anlegen und den Filter gezielt nur dort aktivieren.

### 3. Optional: Read-Only Home-Assistant-Assist-Integration (`192.0.2.30`)

1. Ordner `homeassistant/custom_components/openwebui_rag/` nach `<HA-CONFIG>/custom_components/openwebui_rag/` kopieren.
2. In `<HA-CONFIG>/secrets.yaml` den dedizierten Open-WebUI-API-Key ergänzen:
   ```yaml
   openwebui_api_key: "CHANGE_ME_OPENWEBUI_API_KEY"
   ```
3. Auszug aus `homeassistant/configuration.snippet.yaml.example` in `configuration.yaml` übernehmen (`192.0.2.80` durch die IP des gewünschten Ping-Ziels ersetzen) und Home Assistant neu starten.
4. In **Einstellungen → Sprachassistenten** den neuen Agenten *Family Assistant* auswählen (er kann ausschließlich Fragen beantworten, keine Geräte schalten).

### 4. Verifikation (Happy Path & Negative Tests)

```bash
# 1. Happy Path: family-Scope (erwartet HTTP 200 + JSON mit summary_text)
curl -sf -H "X-Status-Token: <DEIN_TOKEN>" \
  "http://192.0.2.55:5678/webhook/live-status?scope=family"

# 2. Happy Path: ops-Scope (erwartet HTTP 200 + erweiterte Infrastruktur-Zeilen)
curl -sf -H "X-Status-Token: <DEIN_TOKEN>" \
  "http://192.0.2.55:5678/webhook/live-status?scope=ops"

# 3. Negativtest: fehlendes/falsches Token (erwartet HTTP 403 / 401)
curl -i "http://192.0.2.55:5678/webhook/live-status?scope=family"

# 4. Negativtest: ungueltiger Scope (erwartet HTTP 400 validation_error)
curl -i -H "X-Status-Token: <DEIN_TOKEN>" \
  "http://192.0.2.55:5678/webhook/live-status?scope=admin"
```

## Beispiel-Diagnose-Checkliste (RAG-Wissensbasis)

Diese kompakte, generische Checkliste kann als Wissensdokument in Open WebUI hinterlegt werden, damit das Modell die injizierten Live-Werte konsistent einordnet:

1. **Internet getrennt (`router_wan_connected` = off):** Zuerst Router-Link-Status und Live-Ping prüfen; bei dauerhaftem Ausfall Router neu starten und Provider-Störung kontrollieren.
2. **DNS-/Werbeblocker-Problem (`Pi-hole`):** Prüfen, ob Blocking aktiv ist oder ein einzelner Dienst blockiert wird; bei `unreachable` Uptime-Kuma-Status von Pi-hole kontrollieren.
3. **Schlechtes WLAN (`ap_main`):** Verbundene Clients und Durchsatz prüfen; bei fehlender Erreichbarkeit Access Point neu starten und Kabelverbindung testen.
4. **Drucker-Störung (`printer_main`):** Auf Papierstau, leeres Papierfach, offenen Deckel oder niedrigen Tonerstand achten und konkrete Meldung nennen.
5. **TV-/Media-Receiver offline (`media_receiver`):** Stromversorgung und Netzwerkverbindung prüfen; danach Status nach 60 s erneut abfragen (`scan_interval`).
6. **Infrastruktur-Eskalation (`ops`-Scope):** Bei ausgefallenen Uptime-Kuma-Monitoren, hoher Proxmox-Last oder NAS-SMART-/Sektor-Warnungen niemals automatisiert eingreifen, sondern Administrator informieren.

## Abgrenzung zu Modul 05 (`hermes-agent`)

Während [05-local-ai-zero-trust-agent](../05-local-ai-zero-trust-agent/README.md) einen autonomen Agenten mit eng zugeschnittener **HA-MCP-Tool-Allowlist** (5 Read-Only-Tools) beschreibt, eignet sich dieses Modul (`06`) speziell für **klassische, benutzerfreundliche Chatbots (z. B. Familien- oder First-Level-Ops-Assistenten)**, bei denen das Modell überhaupt keine Tool-Calls ausführen können soll.
