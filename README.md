# homelab-iac-blueprint

Fokussierter, gehärteter Infrastructure-as-Code-(IaC)-Blueprint für ein mehrstufiges Homelab auf Basis von **Proxmox VE**, **Ansible**, **Home Assistant MQTT Discovery**, **Caddy / Pi-hole**, **Prometheus** sowie einem **lokalen KI- und Zero-Trust-Agenten-Stack**.

Dieses Portfolio-Repository verzichtet bewusst auf unveränderte Upstream-Standarddateien und konzentriert sich auf **8 kuratierte Kernkomponenten** mit realem Engineering-, Automatisierungs- und Security-Mehrwert. Alle internen Konfigurationen sind vollständig anonymisiert und nutzen konsistent das RFC-5737-Dokumentationssubnetz (`192.0.2.0/24`) sowie die interne Beispiel-Domain `homelab.example.com`. **`litellm.example.com`** bezeichnet ausdrücklich einen **externen**, OpenAI-kompatiblen LiteLLM-/API-Proxy (kein interner Homelab-Host).

## Architekturüberblick

```mermaid
flowchart LR
    subgraph Ingress["03 · Ingress & Split-DNS"]
        PI["Pi-hole v6 DNS<br/>192.0.2.50"]
        CADDY["Caddy Reverse Proxy<br/>192.0.2.51 · DNS-01"]
    end

    subgraph Core["Proxmox Node 1 (pve-core · 192.0.2.10)"]
        PVE1["Hypervisor pve-core<br/>PVE-API · Node Exporter"]
        APPS["Core-Apps (Kontext)<br/>Vault (.52) · Paperless (.53)<br/>Homepage (.54) · n8n (.55)"]
        MON["04 · Observability<br/>Prometheus · PVE/SNMP Exporter<br/>192.0.2.60"]
        ANS["01 & 02 · Ansible + MQTT-Bridge<br/>Playbooks · flock · paho-mqtt<br/>192.0.2.40"]
    end

    subgraph AI["Proxmox Node 2 (pve-ai · 192.0.2.11)"]
        PVE2["Hypervisor pve-ai<br/>Node Exporter"]
        LLM["05 · Ollama (ROCm GPU)<br/>192.0.2.70 · firewall=1"]
        OPENWEBUI["06 · Open WebUI<br/>192.0.2.71 · Inlet-Filter"]
        HERMES["05 · Hermes Agent Gateway<br/>192.0.2.72"]
        SANDBOX["Hermes SSH-Sandbox<br/>192.0.2.73 · firewall=1"]
    end

    subgraph Support["Storage & Smart-Home-Steuerung"]
        NAS["NAS Storage (nas-storage)<br/>192.0.2.20 · NFS & SNMPv3"]
        HA["Home Assistant / MQTT (ha-mqtt)<br/>192.0.2.30 · TLS 8883"]
    end

    LITELLM["Externer API-Proxy<br/>litellm.example.com · HTTPS"]

    PI -->|"Split-DNS (vault, paperless, grafana)"| CADDY
    CADDY -->|"HTTPS → HTTP"| APPS
    CADDY -->|"HTTPS → Grafana"| MON
    HERMES -->|"Primär (HTTPS)"| LITELLM
    HERMES -->|"SSH-Backend-Isolation"| SANDBOX
    HERMES -->|"Lokaler LLM-Fallback"| LLM
    HERMES -->|"MCP Read-Only (5 Tools)"| HA
    OPENWEBUI -->|"Chat / Inferenz"| LLM
    OPENWEBUI -->|"Read-Only GET /live-status"| APPS
    HA -.->|"Assist Read-Only (ohne CONTROL)"| OPENWEBUI
    MON -->|"Node & PVE API (CA-Pinning)"| PVE1
    MON -->|"Node Exporter"| PVE2
    MON -->|"SNMPv3 authPriv"| NAS
    ANS -->|"SSH / Rolling Playbooks"| PI
    ANS -->|"SSH / Rolling Playbooks"| CADDY
    ANS -->|"SSH / Rolling Playbooks"| APPS
    ANS -->|"SSH / Rolling Playbooks"| MON
    ANS -->|"SSH / Rolling Playbooks"| LLM
    ANS -->|"SSH / Rolling Playbooks"| HERMES
    ANS -->|"SSH / Rolling Playbooks"| SANDBOX
    ANS -.->|"Read-Only APT-Check (ForceCommand)"| PVE1
    ANS -.->|"Read-Only APT-Check (ForceCommand)"| PVE2
    ANS <-->|"MQTT Discovery & Trigger (TLS)"| HA
    PVE1 -.->|"NFS & Backups"| NAS
    PVE2 -.->|"NFS & Backups"| NAS
```

> **Hinweis zum Inventory:** `ansible-control` (`192.0.2.40`) steuert alle oben verbundenen LXCs/Hosts über `hosts.ini` und steht selbst bewusst nicht im Inventory. Die beiden Hypervisor (`pve-core`, `pve-ai`) werden ausschließlich read-only per restriktiver `ForceCommand`-Abfrage auf APT-Updates geprüft.

## Die 8 Kernkomponenten (in 6 Modulen)

| Modul | Kernkomponenten | Engineering-Highlights |
|---|---|---|
| **[01-patch-automation/](01-patch-automation/README.md)** | **1. Gestaffeltes Ansible Patch-Management** | Rolling OS-Updates (`update_serial`, `max_fail_percentage: 25`, `safe`), Homepage **Build-before-Swap** als Service-User mit Rollback, Paperless **Snapshot-Gate** + 64-Hex-SHA256-Assert (`None`-safe), `tempfile` (`0700`), privates Lockdir `/run/homelab-ansible` & `pipefail`-Cronjobs. |
| **[02-homeassistant-mqtt-bridge/](02-homeassistant-mqtt-bridge/README.md)** | **2. Custom Python/Bash MQTT-Bridge** | `ANSIBLE_LOAD_CALLBACK_PLUGINS=1` + JSON-Callback, `paho-mqtt` mit `CONNACK`-Check & optionalem **MQTT-TLS (`8883`)**, Zero-Downtime-Migrationspfad, `-R` gegen Retained-Replay, Einzel-Host-Allowlist (ohne `kritisch`/Gruppen), Cooldown, Timeouts, Broker-ACL & PVE-`ForceCommand`. |
| **[03-ingress-split-dns/](03-ingress-split-dns/README.md)** | **3. Caddy DNS-01** & **4. Pi-hole Split-DNS** | Let's-Encrypt-TLS per Cloudflare DNS-01 ohne Port-Forwarding, `admin localhost:2019`, `(security_headers)`-Snippet, Vaultwarden `/admin`-Block, `systemd`-Drop-in für Secrets und Pi-hole-v6-Split-DNS mit Conditional-Forwarding-Loop-Warnung. |
| **[04-observability/](04-observability/README.md)** | **5. Multi-Target Prometheus-Monitoring** | Relabeling für `pve_exporter` (`PVEAuditor` + `privsep=1`-Token-ACLs + Proxmox-CA-Pinning), `snmp_exporter` (SNMPv3 `authPriv`), `node_exporter` mit `nodename`-Labels sowie `alerts.yml.example` inkl. `Watchdog`. |
| **[05-local-ai-zero-trust-agent/](05-local-ai-zero-trust-agent/README.md)** | **6. Ollama ROCm GPU-Passthrough** & **7. Hermes Zero-Trust-Agent** | Proxmox-VE-8.1+ `dev0:`/`dev1:`-Passthrough (`unprivileged: 1`), `OLLAMA_ORIGINS=""` & `ollama.fw.example`, SSH-Sandbox (`hermes-sandbox.fw.example`), Telegram-`allowed_users`, gepinntes `ha-mcp`, gehärtete `systemd`-Unit & **Read-Only HA-MCP-Allowlist (5 Tools)**. |
| **[06-readonly-chatbot-live-diagnosis/](06-readonly-chatbot-live-diagnosis/README.md)** | **8. Read-Only Live-Diagnose für lokale KI-Chatbots** | Gekapselter **n8n Read-Only `GET`-Webhook** (`X-Status-Token`, Scope-Gate `family`/`ops`, `fullResponse: true`, Sensor-Allowlist), schlanker **Open-WebUI Inlet-Filter** (`is_global=false`, Fail-Closed, `30 s`-Cache, kein HA-Token) & optionale **`openwebui_rag` HA-Assist-Integration** ohne `CONTROL`-Feature. |

## Generisches Netzwerk- & IP-Schema (`192.0.2.0/24`)

| Beispiel-IP | Hostname | Rolle |
|---|---|---|
| `192.0.2.1` | `gateway` | Router / Standard-Gateway & DHCP |
| `192.0.2.10` | `pve-core` | Proxmox VE Node 1 (Core-Dienste, Ingress, Monitoring, Ansible) |
| `192.0.2.11` | `pve-ai` | Proxmox VE Node 2 (Ollama GPU, Hermes Agent & Sandbox) |
| `192.0.2.20` | `nas-storage` | Zentrales NAS (NFS-Shares, Backups & SNMPv3-Ziel) |
| `192.0.2.30` | `ha-mqtt` | Home Assistant & MQTT-Broker (`8883`/TLS) |
| `192.0.2.40` | `ansible-control` | Ansible Control Node & MQTT-Update-Bridge |
| `192.0.2.50` | `pihole` | Pi-hole v6 DNS-Resolver (Split-DNS) |
| `192.0.2.51` | `caddy` | Caddy Reverse Proxy (Let's Encrypt DNS-01) |
| `192.0.2.52` | `vault` | Vaultwarden / App-Backend-Beispiel |
| `192.0.2.53` | `paperless` | Paperless-ngx (DMS & OCR) |
| `192.0.2.54` | `homepage` | Homepage Dashboard |
| `192.0.2.55` | `n8n` | n8n Workflow-Automatisierung |
| `192.0.2.60` | `monitoring` | Prometheus, Grafana, Exporter & Uptime Kuma (`:3001`) |
| `192.0.2.70` | `ollama` | Ollama LLM-Inferenz-Host (ROCm GPU) |
| `192.0.2.71` | `openwebui` | Open WebUI Chat-Frontend & Read-Only Live-Diagnose-Inlet-Filter |
| `192.0.2.72` | `hermes-agent` | Hermes Agent Gateway |
| `192.0.2.73` | `hermes-sandbox` | Isoliertes SSH-Ausführungsziel für Hermes |

## Vorlagen-Mapping (Alle `*.example`-Dateien & System-Templates)

| Vorlage im Repository | Zielpfad auf dem Zielhost | Rechte / Besitzer |
|---|---|---|
| `01-patch-automation/inventory.example.ini` | `/opt/homelab-ansible/hosts.ini` | `0640 ansible:ansible` |
| `01-patch-automation/homelab-ansible.tmpfiles.conf` | `/etc/tmpfiles.d/homelab-ansible.conf` | `0644 root:root` |
| `02-homeassistant-mqtt-bridge/ha-mqtt-updates.example` | `/etc/default/ha-mqtt-updates` | `0600 ansible:ansible` |
| `03-ingress-split-dns/caddy/cloudflare.env.example` | `/etc/caddy/cloudflare.env` | `0440 root:caddy` |
| `03-ingress-split-dns/pihole/pihole-split-dns.toml.example` | `/etc/pihole/pihole.toml` *(Auszug)* | `0640 pihole:pihole` |
| `04-observability/pve.yml.example` | `/etc/prometheus/pve.yml` | `0640 root:prometheus` |
| `04-observability/snmp.yml.example` | `/etc/prometheus/snmp.yml` | `0640 root:prometheus` |
| `04-observability/alerts.yml.example` | `/etc/prometheus/alerts.yml` | `0644 root:prometheus` |
| `05-local-ai-zero-trust-agent/hermes-agent/.env.example` | `/home/hermes/.hermes/.env` | `0600 hermes:hermes` |
| `05-local-ai-zero-trust-agent/hermes-agent/config.yaml.example` | `/home/hermes/.hermes/config.yaml` | `0600 hermes:hermes` |
| `05-local-ai-zero-trust-agent/hermes-agent/hermes-sandbox.fw.example` | `/etc/pve/firewall/<ctid>.fw` *(`pve-ai`)* | `0640 root:www-data` |
| `05-local-ai-zero-trust-agent/ollama/ollama.fw.example` | `/etc/pve/firewall/<ctid>.fw` *(`pve-ai`)* | `0640 root:www-data` |
| `06-readonly-chatbot-live-diagnosis/n8n/get-readonly-live-status.example.json` | n8n Workflow-Import (`192.0.2.55`) | n8n UI / API |
| `06-readonly-chatbot-live-diagnosis/openwebui/live_status_inlet_filter.py` | Open WebUI → Admin Panel → Functions (`192.0.2.71`) | `is_global=false` |
| `06-readonly-chatbot-live-diagnosis/homeassistant/configuration.snippet.yaml.example` | `<HA-CONFIG>/configuration.yaml` *(Auszug)* | `0640 homeassistant` |

## Architektur-Ausbaustufen (Zielbild)

> [!NOTE]
> Das aktive Blueprint nutzt bewusst das flache, leicht nachvollziehbare `192.0.2.0/24`-Schema. Die folgenden Abschnitte beschreiben **abgegrenzte Ausbaustufen**, die separat geplant werden — ohne das laufende Heimnetz ad-hoc umzubauen.

### 1. VLAN-Zielbild & Firewall-Matrix (RFC-5737-Beispielnetze)

| VLAN | Name | Beispiel-Subnetz (RFC 5737) | Enthaltene Hosts | Default Policy |
|---|---|---|---|---|
| `10` | `MGMT` | `192.0.2.0/26` | `pve-core`, `pve-ai`, `nas-storage`, `ansible-control`, `monitoring` | Restriktiv (nur Admin/Monitoring/SSH) |
| `20` | `CORE/APPS` | `192.0.2.64/26` | `pihole`, `caddy`, `vault`, `paperless`, `homepage`, `n8n` | Nur Ingress & DNS erlaubt |
| `30` | `IOT/HA` | `192.0.2.128/26` | `ha-mqtt`, Zigbee/ESPHome-Clients | Kein Initiativ-Zugriff nach `MGMT` |
| `40` | `AI-INFERENCE` | `198.51.100.0/24` | `ollama`, `openwebui`, `hermes-agent` | Nur definierte API-/MCP-Pfade |
| `50` | `AI-SANDBOX` | `203.0.113.0/24` | `hermes-sandbox` | Strict Egress-DROP auf alle internen VLANs |

**Vereinfachte Inter-VLAN-Firewall-Matrix (Stateful, Default DROP):**

| Quelle → Ziel | `MGMT` (10) | `CORE/APPS` (20) | `IOT/HA` (30) | `AI-INFERENCE` (40) | `AI-SANDBOX` (50) | Internet |
|---|---|---|---|---|---|---|
| `MGMT` (10) | Intern | SSH/Scrape | MQTT/Scrape | SSH/Scrape | SSH | Updates |
| `CORE/APPS` (20) | NFS (`nas`)* / Kuma (`3001`) | Proxy→App | HA-API `8123` (n8n RO) | — | — | HTTPS/DNS-01 |
| `IOT/HA` (30) | — | DNS (`53`) | Intern | Optional: Open WebUI (`8080`/TLS) | — | Optional |
| `AI-INFERENCE` (40) | — | DNS (`53`) / Caddy-TLS / n8n RO | `8123`/TLS (`hermes`) | Intern (`11434`) | SSH (`22`) | HTTPS (`litellm.example.com`) |
| `AI-SANDBOX` (50) | **DROP** | nur DNS (`53`) | **DROP** | **DROP** | — | Optional `443`/`80` |

*\*Nur gezielter NFS-Zugriff für Hosts mit gemountetem Storage (z. B. Paperless/Backups), kein Hypervisor-API-Zugriff.*

### 2. Monitoring- & 3-2-1-/PBS-Backup-Entkopplung

- **Monitoring-SPOF beseitigen:** Da `monitoring` (`192.0.2.60`) im Basis-Blueprint auf `pve-core` läuft, sollte der `Watchdog`-Alert aus [04-observability/alerts.yml.example](04-observability/alerts.yml.example) an einen externen Dead-Man's-Switch (z. B. Healthchecks) gekoppelt oder Prometheus/Alertmanager perspektivisch auf eine unabhängige Hardware ausgelagert werden.
- **Backup-Entkopplung (3-2-1-1-0 mit PBS):** Ergänzend zu NFS-Backups auf `nas-storage` empfiehlt sich ein dedizierter **Proxmox Backup Server (PBS)** mit:
  1. **Append-Only / Immutable Datastore-Namespaces** (keine `Datastore.Modify`-/`Prune`-Rechte für die Proxmox-Nodes selbst → Ransomware-Schutz),
  2. **Client-seitiger Verschlüsselung** (Key separat offline verwahrt),
  3. **Offsite-Sync-Job** auf eine räumlich getrennte PBS-Instanz oder verschlüsselten Cloud-Speicher sowie
  4. **regelmäßigen Verify- und Restore-Tests** (`0` ungetestete Backups).

## Known Limitations & Bewusste Abgrenzungen

- **Kein vollständiges Cluster-Provisioning:** Ziel ist die deklarative Betriebs-, Automatisierungs- und Sicherheitskonfiguration laufender Dienste (Configuration Management & Ops), nicht Terraform/Packer-VM-Provisioning.
- **Interne TLS-Terminierung:** End-to-End-TLS zwischen Caddy und lokalen Backends wird in [03-ingress-split-dns/README.md](03-ingress-split-dns/README.md) als Ausbaustufe dokumentiert; standardmäßig terminiert Caddy intern auf vertrauenswürdigem LAN-/Bridge-Traffic (mit empfohlener Firewall-Bindung auf `192.0.2.51`).
- **Unbeaufsichtigte Updates:** `update_system.yml` nutzt bewusst `upgrade: safe` statt `dist` in Kombination mit `max_fail_percentage: 25` und `update_serial=1` für `[kritisch]`, sodass Paket-Entfernungen oder Major-Upgrades manuell geprüft werden.

## Anpassen für das eigene Lab

1. **Repository klonen:**
   ```bash
   git clone https://github.com/rhopf-it/homelab-iac-blueprint.git
   cd homelab-iac-blueprint
   ```
2. **Subnetz & Domains ersetzen:**
   - Ersetze `192.0.2.` konsistent durch dein eigenes privates LAN-Subnetz.
   - Ersetze `homelab.example.com` durch deine eigene Domain.
   - Ersetze `litellm.example.com` durch deinen eigenen externen OpenAI-kompatiblen API-Proxy (oder deaktiviere den Provider, falls ausschließlich lokales Ollama genutzt wird).
3. **Secrets & Produktivdateien aus Vorlagen erzeugen:**
   - Übernimm alle Vorlagen aus der **Vorlagen-Mapping-Tabelle** oben, ersetze sämtliche `CHANGE_ME`-Platzhalter lokal und setze die angegebenen Dateirechte.
4. **Playbooks & CI-Checks prüfen:**
   ```bash
   ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible all -m ping
   ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --check
   ```

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).
