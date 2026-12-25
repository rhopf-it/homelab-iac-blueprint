# Hermes Agent – Zero-Trust SSH-Sandbox & MCP-Tool-Allowlist (`192.0.2.72`)

Autonomer KI-Agenten-Gateway auf `pve-ai` (`192.0.2.11`), gehärtet durch konsequente Trennung von **Steuerungsebene** (`hermes-agent`, `192.0.2.72`) und **Ausführungsebene** (`hermes-sandbox`, `192.0.2.73`), unprivilegierten `systemd`-Betrieb sowie eine strikte MCP-Tool-Allowlist.

## Enthaltene Dateien

- `config.yaml.example` – Gateway-, SSH-Backend-, Provider- & MCP-Allowlist-Konfiguration (`/home/hermes/.hermes/config.yaml`)
- `hermes-gateway.service` – Gehärtete `systemd`-Unit (`User=hermes`, `ProtectSystem=strict`, `NoNewPrivileges=true`)
- `.env.example` – Reduzierte Secret-Vorlage ausschließlich für aktiv genutzte Variablen (`/home/hermes/.hermes/.env`, `chmod 600`)

## Sicherheitsarchitektur

1. **SSH-Sandbox-Isolation (`hermes-sandbox`, `192.0.2.73`):**
   - Sämtliche Terminal- und Dateisystem-Tools des Agenten laufen nicht auf dem Gateway-Host, sondern über `terminal.backend: ssh` in einem separaten, unprivilegierten Sandbox-Container (`cwd: /home/hermes/projects`).
   - Im Fall einer Prompt-Injection oder eines fehlerhaften Kommandos liegen weder API-Keys noch Bot-Tokens im Zugriffsbereich der Shell.
2. **Netzwerksegmentierung (`firewall=1`):**
   - Die Proxmox-Container-Firewall beschränkt ausgehende Verbindungen von `hermes-sandbox` auf explizit freigegebene Ziele und sperrt den Zugriff auf Core-Dienste und Hypervisor-Management-Interfaces.
3. **Least-Privilege `systemd`-Dienst:**
   - Der Gateway-Prozess läuft als unprivilegierter Service-User `hermes` mit `ProtectSystem=strict` und Schreibrechten ausschließlich auf `/home/hermes/.hermes` und `/home/hermes/.cache`.

## MCP-Tool-Allowlist (Token- & Rechte-Optimierung)

Die Home-Assistant-Integration (`ha-mcp` gegen `192.0.2.30:8123`) begrenzt die exponierten Werkzeuge explizit über `mcp_servers.home_assistant.tools.include` (und deaktiviert `resources` & `prompts`):

- **Freigegebene Tools (6):** `ha_get_overview`, `ha_search`, `ha_get_state`, `ha_call_service`, `ha_list_services`, `ha_get_history`
- **Effekt:** Reduziert die Tool-Schema-Last von über 70 Standard-Tools auf 6 gezielte Funktionen (~90 % weniger Prompt-Tokens pro Request) und verhindert unbeabsichtigte administrative Smart-Home-Eingriffe.

## Modell-Routing

- **Primär (`litellm`):** `https://litellm.example.com/v1` für komplexe, mehrstufige Tool-Calling-Workflows.
- **Lokaler Fallback (`ollama`):** `http://192.0.2.70:11434/v1` für Offline-Verfügbarkeit und lokale Tests.

## Betrieb

```bash
systemctl enable --now hermes-gateway.service
systemctl status hermes-gateway
journalctl -u hermes-gateway -n 50 --no-pager
```

> [!IMPORTANT]
> `/home/hermes/.hermes/.env`, `auth.json`, SSH-Private-Keys und `state.db` dürfen **niemals** in Git committet werden.
