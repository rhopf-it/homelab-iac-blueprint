# homelab-iac-blueprint

Fokussierter, gehärteter Infrastructure-as-Code-(IaC)-Blueprint für ein mehrstufiges Homelab auf Basis von **Proxmox VE**, **Ansible**, **Home Assistant MQTT Discovery**, **Caddy / Pi-hole**, **Prometheus** sowie einem **lokalen KI- und Zero-Trust-Agenten-Stack**.

Dieses Portfolio-Repository verzichtet bewusst auf unveränderte Upstream-Standarddateien und konzentriert sich auf **7 kuratierte Kernkomponenten** mit realem Engineering-, Automatisierungs- und Security-Mehrwert. Alle Konfigurationen sind vollständig anonymisiert und nutzen konsistent das RFC-5737-Dokumentationssubnetz (`192.0.2.0/24`) sowie die Beispiel-Domain `homelab.example.com`.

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
        LLM["05 · Ollama (ROCm GPU)<br/>192.0.2.70"]
        HERMES["05 · Hermes Agent Gateway<br/>192.0.2.72"]
        SANDBOX["Hermes SSH-Sandbox<br/>192.0.2.73 · firewall=1"]
    end

    subgraph Support["Storage & Smart-Home-Steuerung"]
        NAS["NAS Storage (nas-storage)<br/>192.0.2.20 · NFS & SNMP"]
        HA["Home Assistant / MQTT (ha-mqtt)<br/>192.0.2.30"]
    end

    PI -->|"Split-DNS (*.homelab.example.com)"| CADDY
    CADDY -->|"HTTPS → HTTP"| APPS
    CADDY -->|"HTTPS → Grafana"| MON
    HERMES -->|"SSH-Backend-Isolation"| SANDBOX
    HERMES -->|"Lokaler LLM-Fallback"| LLM
    HERMES -->|"MCP Allowlist (6 Tools)"| HA
    MON -->|"Node & PVE API"| PVE1
    MON -->|"Node Exporter"| PVE2
    MON -->|"SNMP"| NAS
    ANS -->|"SSH / Rolling Playbooks"| APPS
    ANS -->|"SSH / Rolling Playbooks"| HERMES
    ANS <-->|"MQTT Discovery & Trigger"| HA
    PVE1 -.->|"NFS & Backups"| NAS
    PVE2 -.->|"NFS & Backups"| NAS
```

## Die 7 Kernkomponenten (in 5 Modulen)

| Modul | Kernkomponenten | Engineering-Highlights |
|---|---|---|
| **[01-patch-automation/](01-patch-automation/README.md)** | **1. Gestaffeltes Ansible Patch-Management** | Rolling OS-Updates (`serial: 2`, `safe`), Trennung `all:!kritisch` vs. `kritisch`, `flock`-Synchronisation, idempotente App-Builds (`uri`/API statt `grep`/`sed`) sowie geführtes Paperless-Upgrade mit **Snapshot-Gate** & **SHA256-Prüfung**. |
| **[02-homeassistant-mqtt-bridge/](02-homeassistant-mqtt-bridge/README.md)** | **2. Custom Python/Bash MQTT-Bridge** | Strukturierte Abfrage über Ansible JSON-Callback (`ANSIBLE_STDOUT_CALLBACK=json`), `paho-mqtt` & `$XDG_CONFIG_HOME`-Options-Datei (keine Passwörter in `ps aux`), Regex-Allowlist, `flock`-Queueing & gehärtete `systemd`-Unit. |
| **[03-ingress-split-dns/](03-ingress-split-dns/README.md)** | **3. Caddy DNS-01** & **4. Pi-hole Split-DNS** | Öffentliches Let's-Encrypt-TLS per Cloudflare DNS-01 ohne Port-Forwarding und ohne eigene CA, DRY-Caddyfile-Snippet (`cloudflare_tls`), `systemd`-Drop-in für Secrets und fokussierter Pi-hole-v6-Split-DNS-Auszug. |
| **[04-observability/](04-observability/README.md)** | **5. Multi-Target Prometheus-Monitoring** | Relabeling-Patterns für `pve_exporter` (Read-Only `PVEAuditor`-Token), `snmp_exporter` (NAS) und `node_exporter` über beide Hypervisor-Nodes. |
| **[05-local-ai-zero-trust-agent/](05-local-ai-zero-trust-agent/README.md)** | **6. Ollama ROCm GPU-Passthrough** & **7. Hermes Zero-Trust-Agent** | Proxmox-LXC GPU-Passthrough (`/dev/dri`, `/dev/kfd`) mit Q4-KV-Cache/Flash-Attention, SSH-Sandbox-Isolation (`192.0.2.73`), unprivilegierte gehärtete `systemd`-Unit (`User=hermes`) & Home-Assistant-MCP-Allowlist (6 Tools, ~90 % weniger Schema-Tokens). |

## Generisches Netzwerk- & IP-Schema (`192.0.2.0/24`)

| Beispiel-IP | Hostname | Rolle |
|---|---|---|
| `192.0.2.1` | `gateway` | Router / Standard-Gateway & DHCP |
| `192.0.2.10` | `pve-core` | Proxmox VE Node 1 (Core-Dienste, Ingress, Monitoring, Ansible) |
| `192.0.2.11` | `pve-ai` | Proxmox VE Node 2 (Ollama GPU, Hermes Agent & Sandbox) |
| `192.0.2.20` | `nas-storage` | Zentrales NAS (NFS-Shares, Backups & SNMP-Ziel) |
| `192.0.2.30` | `ha-mqtt` | Home Assistant & MQTT-Broker |
| `192.0.2.40` | `ansible-control` | Ansible Control Node & MQTT-Update-Bridge |
| `192.0.2.50` | `pihole` | Pi-hole v6 DNS-Resolver (Split-DNS) |
| `192.0.2.51` | `caddy` | Caddy Reverse Proxy (Let's Encrypt DNS-01) |
| `192.0.2.52` | `vault` | Vaultwarden / App-Backend-Beispiel |
| `192.0.2.53` | `paperless` | Paperless-ngx (DMS & OCR) |
| `192.0.2.54` | `homepage` | Homepage Dashboard |
| `192.0.2.55` | `n8n` | n8n Workflow-Automatisierung |
| `192.0.2.60` | `monitoring` | Prometheus, Grafana & Exporter |
| `192.0.2.70` | `ollama` | Ollama LLM-Inferenz-Host (ROCm GPU) |
| `192.0.2.71` | `openwebui` | Open WebUI Chat-Frontend *(Kontext)* |
| `192.0.2.72` | `hermes-agent` | Hermes Agent Gateway |
| `192.0.2.73` | `hermes-sandbox` | Isoliertes SSH-Ausführungsziel für Hermes |

## Known Limitations & Bewusste Abgrenzungen

- **Kein vollständiges Cluster-Provisioning:** Ziel ist die deklarative Betriebs-, Automatisierungs- und Sicherheitskonfiguration laufender Dienste (Configuration Management & Ops), nicht Terraform/Packer-VM-Provisioning.
- **Interne TLS-Terminierung:** End-to-End-TLS zwischen Caddy und lokalen Backends bzw. `verify_ssl: true` für Proxmox (`pve.yml.example`) werden in den Modul-READMEs als Ausbaustufe dokumentiert; standardmäßig terminiert Caddy intern auf vertrauenswürdigem LAN/Bridge-Traffic.
- **Unbeaufsichtigte Updates:** `update_system.yml` nutzt bewusst `upgrade: safe` statt `dist` in Kombination mit `serial: 2`, sodass Paket-Entfernungen oder Major-Upgrades manuell geprüft werden.

## Anpassen für das eigene Lab

1. **Repository klonen:**
   ```bash
   git clone https://github.com/rhopf-it/homelab-iac-blueprint.git
   cd homelab-iac-blueprint
   ```
2. **Subnetz & Domain ersetzen:**
   - Ersetze `192.0.2.` konsistent durch dein eigenes LAN-Subnetz (z. B. `10.10.0.` oder `192.168.x.`).
   - Ersetze `homelab.example.com` (sowie `litellm.example.com`) durch deine eigene Domain.
3. **Secrets & Produktivdateien aus Vorlagen erzeugen:**
   - Kopiere jede `*.example`-Datei auf ihren Zielnamen (`inventory.example.ini` → `hosts.ini`, `ha-mqtt-updates.example` → `/etc/default/ha-mqtt-updates`, `cloudflare.env.example` → `/etc/caddy/cloudflare.env`, `pve.yml.example` → `/etc/prometheus/pve.yml`, `config.yaml.example` → `config.yaml`).
   - Ersetze alle `CHANGE_ME`-Platzhalter lokal und schütze Secret-Dateien restriktiv (`chmod 600` bzw. `chmod 440`).
4. **Playbooks prüfen:**
   ```bash
   ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible all -m ping
   ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --check
   ```

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).
