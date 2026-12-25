# Hermes Agent – Zero-Trust SSH-Sandbox & MCP-Tool-Allowlist (`192.0.2.72`)

Autonomer KI-Agenten-Gateway auf `pve-ai` (`192.0.2.11`), gehärtet durch konsequente Trennung von **Steuerungsebene** (`hermes-agent`, `192.0.2.72`) und **Ausführungsebene** (`hermes-sandbox`, `192.0.2.73`), Telegram-Sender-Allowlist, unprivilegierten `systemd`-Betrieb sowie eine strikte **Read-Only MCP-Tool-Allowlist**.

## Enthaltene Dateien

- `config.yaml.example` – Gateway-, SSH-Backend-, Telegram-Allowlist-, Provider- & MCP-Allowlist-Konfiguration (`/home/hermes/.hermes/config.yaml`)
- `hermes-gateway.service` – Gehärtete `systemd`-Unit (`User=hermes`, `ProtectSystem=strict`, `NoNewPrivileges=true`, `CapabilityBoundingSet=`, `UMask=0077`)
- `hermes-sandbox.fw.example` – Proxmox-VE-Firewall-Vorlage (`/etc/pve/firewall/<ctid>.fw`) mit Default-DROP-Egress gegen interne Netze
- `.env.example` – Secret-Vorlage inkl. `TELEGRAM_ALLOWED_USER_ID` (`/home/hermes/.hermes/.env`, `chmod 600`)

## Sicherheitsarchitektur

1. **SSH-Sandbox-Isolation (`hermes-sandbox`, `192.0.2.73`):**
   - Sämtliche Terminal- und Dateisystem-Tools des Agenten laufen über `terminal.backend: ssh` in einem separaten, unprivilegierten Sandbox-Container (`cwd: /home/hermes/projects`).
   - Im Fall einer Prompt-Injection oder eines fehlerhaften Kommandos liegen weder API-Keys noch Bot-Tokens im Zugriffsbereich der Shell.
2. **Proxmox-Container-Firewall (`hermes-sandbox.fw.example`):**
   - Aktiviert `enable: 1`, `ipfilter: 1`, `macfilter: 1` und `policy_out: DROP` im flachen `192.0.2.0/24`-Netz.
   - Blockt ausgehenden Traffic gegen `192.0.2.0/24` sowie alle RFC-1918-Netze (insb. Hypervisor `:8006`, MQTT `:1883/:8883`, Ollama `:11434`, Vaultwarden `:8000`).
3. **SSH-Härtung auf `hermes-sandbox`:**
   - `/home/hermes/.ssh/authorized_keys`:
     ```text
     from="192.0.2.72",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-user-rc ssh-ed25519 AAAA... hermes-gateway
     ```
   - `/etc/ssh/sshd_config.d/99-hermes-sandbox.conf`:
     ```text
     AllowTcpForwarding no
     AllowAgentForwarding no
     PermitTunnel no
     PasswordAuthentication no
     ```
   - *Abgrenzung:* Ein starres Single-Command-`ForceCommand` bricht ein allgemeines Agenten-SSH-Backend, solange kein Logging-/Chroot-Wrapper eingesetzt wird.
4. **Telegram-Sender-Allowlist:**
   - `platforms.telegram.allowed_users` beschränkt die Steuerung strikt auf die hinterlegte numerische `TELEGRAM_ALLOWED_USER_ID`.
5. **Least-Privilege `systemd`-Dienst:**
   - Läuft als `hermes` mit `ProtectSystem=strict`, `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`, `RestrictNamespaces=true`, `CapabilityBoundingSet=` und Schreibrechten ausschließlich auf `/home/hermes/.hermes` und `/home/hermes/.cache`.

## MCP-Tool-Allowlist (Read-Only-Default & Cross-Module-Risiken)

Die Home-Assistant-Integration (`ha-mcp`, **exakt gepinnt** bzw. aus vorinstalliertem lokalem Venv) begrenzt die exponierten Werkzeuge explizit über `mcp_servers.home_assistant.tools.include` (mit `resources: false`, `prompts: false`):

- **Aktivierte Read-Only-Tools (5):** `ha_get_overview`, `ha_search`, `ha_get_state`, `ha_list_services`, `ha_get_history`
- **Effekt:** Reduziert die Tool-Schema-Last von über 70 Standard-Tools auf 5 Lese-Funktionen (~90 % weniger Prompt-Tokens pro Request).
- **Auskommentiert im Default (`ha_call_service`):** Mit einem zu breiten Home-Assistant-Token ermöglicht `ha_call_service` beliebige Service-Calls — insbesondere `mqtt.publish` (auf `homelab/update/trigger` → **Ansible `root`/`sudo` auf `ansible-control`**) und `update.install`. Aktiviere `ha_call_service` nur zusammen mit:
  1. einem Human-in-the-Loop Approval-Gate im Agenten,
  2. einem restriktiven Non-Admin-Benutzer in Home Assistant und
  3. strikten Mosquitto-Broker-ACLs (siehe [02-homeassistant-mqtt-bridge](../../02-homeassistant-mqtt-bridge/README.md)).
- **Transport-Härtung:** Standardmäßig spricht die Vorlage `http://192.0.2.30:8123`; für produktive Netze sollte `HOMEASSISTANT_URL` über Caddy TLS (`https://ha.homelab.example.com`) angebunden werden.

## Modell-Routing

- **Primär (`litellm` – externer API-Proxy):** `https://litellm.example.com/v1` ist ein **externer**, OpenAI-kompatibler LiteLLM-/API-Proxy (kein interner Homelab-Host im Subnetz `192.0.2.0/24`) für komplexe, mehrstufige Tool-Calling-Workflows.
- **Lokaler Fallback (`ollama`):** `http://192.0.2.70:11434/v1` für lokale Inferenz, Tests und Offline-Verfügbarkeit.

## Onboarding & Betrieb

Da `/home/hermes/.ssh` unter `ProtectSystem=strict` read-only bleibt, muss `known_hosts` vor dem ersten Start einmalig vorbefüllt und per Fingerprint verifiziert werden:

```bash
# SSH-Host-Key der Sandbox vorbefüllen & Fingerprint prüfen
sudo -u hermes mkdir -p -m 700 /home/hermes/.ssh
sudo -u hermes ssh-keyscan -t ed25519 192.0.2.73 | sudo -u hermes tee -a /home/hermes/.ssh/known_hosts
sudo -u hermes ssh-keygen -lf /home/hermes/.ssh/known_hosts

# Gateway starten & prüfen
systemctl daemon-reload
systemctl enable --now hermes-gateway.service
systemctl status hermes-gateway
journalctl -u hermes-gateway -n 50 --no-pager
```

> [!IMPORTANT]
> `/home/hermes/.hermes/.env`, `auth.json`, SSH-Private-Keys und `state.db` dürfen **niemals** in Git committet werden.
