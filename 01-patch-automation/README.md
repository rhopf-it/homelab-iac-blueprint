# 01 – Ansible Patch-Automation & Snapshot-Gate

Zentrales Patch-Management auf dem dedizierten **Ansible Control Node** (`ansible-control`, `192.0.2.40`) für gestaffelte OS-Updates, idempotente Native-App-Builds und ein geführtes Paperless-ngx-Upgrade mit Snapshot-Gate sowie SHA256-Verifikation.

## Dateien & Aufgaben

| Datei | Zielpfad auf `ansible-control` | Zweck |
|---|---|---|
| `ansible.cfg` | `/opt/homelab-ansible/ansible.cfg` | SSH-Multiplexing (`ControlMaster`), Pipelining & `StrictHostKeyChecking=accept-new` |
| `inventory.example.ini` | `/opt/homelab-ansible/hosts.ini` | Gruppiertes Inventory mit Trennung von Standard- und `[kritisch]`-Hosts |
| `ansible-updates.cron` | `/etc/cron.d/ansible-updates` | Zeitgesteuerte Update-Wellen mit `flock`-Synchronisation und `syslog`-Logging |
| `update_system.yml` | `/opt/homelab-ansible/update_system.yml` | Rolling OS-Updates (`serial: 2`, `apt upgrade: safe`) inkl. automatischem Reboot-Check |
| `update_native_apps.yml` | `/opt/homelab-ansible/update_native_apps.yml` | Idempotentes Update von `n8n` (npm-Registry-Check) & `Homepage` (GitHub-API + Config-Backup + `pnpm build`) |
| `update_paperless.yml` | `/opt/homelab-ansible/update_paperless.yml` | Geführtes Upgrade mit interaktivem **Snapshot-Gate**, SHA256-Download-Verifikation & `document_exporter` |

## Sicherheits- & Betriebsdesign

- **Gestaffelte Update-Wellen:** Standard-Hosts laufen getrennt (`--limit 'all:!kritisch'`) von kritischer Netzwerkinfrastruktur (`--limit kritisch`: Pi-hole & Caddy) in einem separaten Wartungsfenster.
- **Rolling Execution (`serial: 2`):** Verhindert gleichzeitige Reboots aller Container und nutzt `upgrade: safe`, damit unbeaufsichtigte Läufe keine Pakete unerwartet entfernen.
- **Gemeinsames Locking (`flock`):** Cronjobs und der MQTT-Trigger-Listener ([02-homeassistant-mqtt-bridge](../02-homeassistant-mqtt-bridge/README.md)) teilen sich `/run/lock/homelab-ansible.lock`, sodass geplante und manuelle Läufe niemals kollidieren.
- **Fail-Closed bei Paperless-ngx:** Das Upgrade bricht ab, falls weder der manuelle Proxmox-Snapshot bestätigt wird noch eine SHA256-Prüfsumme für das Release-Archiv verifiziert werden kann. Temporäre Artefakte werden über einen `always:`-Block garantiert bereinigt.

## Ausführung & Syntax-Prüfung

```bash
# Erreichbarkeit aller Inventory-Hosts prüfen
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible all -m ping

# Syntax-Check & Trockenlauf
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --syntax-check
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --check --limit monitoring

# Manuelles Ausführen einzelner Playbooks
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --limit 'all:!kritisch'
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_paperless.yml
```

## Known Limitations & Design-Entscheidungen

- **SSH-Host-Keys (`accept-new`):** Erstverbindungen zu neuen LXCs werden nach dem TOFU-Prinzip akzeptiert; bestehende Einträge in `known_hosts` werden strikt geprüft (Schutz vor Key-Änderungen/MITM).
- **Minimal-LXCs ohne `sudo`:** Das Inventory sieht standardmäßig einen dedizierten `ansible`-Benutzer mit `become: true` vor. Auf besonders schlanken LXC-Templates ohne `sudo` kann `ansible_user=root` pro Host überschrieben werden.
- **Kein automatisches `dist-upgrade`:** Major-Release- oder Kernel-Übergänge mit Paketentfernungen erfolgen bewusst manuell statt über den wöchentlichen Cronjob.
