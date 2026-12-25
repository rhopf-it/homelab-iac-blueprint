# 01 – Ansible Patch-Automation & Snapshot-Gate

Zentrales Patch-Management auf dem dedizierten **Ansible Control Node** (`ansible-control`, `192.0.2.40`) für gestaffelte OS-Updates, idempotente Native-App-Builds mit Rollback und ein geführtes Paperless-ngx-Upgrade mit Snapshot-Gate sowie strikter 64-Hex-SHA256-Verifikation.

## Dateien & Aufgaben

| Datei | Zielpfad auf `ansible-control` | Zweck |
|---|---|---|
| `ansible.cfg` | `/opt/homelab-ansible/ansible.cfg` | `default` + `callback_result_format = yaml`, `bin_ansible_callbacks = True`, `timeout = 30`, SSH-Multiplexing & `StrictHostKeyChecking=accept-new` |
| `inventory.example.ini` | `/opt/homelab-ansible/hosts.ini` | Gruppiertes Inventory mit Trennung von Standard- und `[kritisch]`-Hosts |
| `homelab-ansible.tmpfiles.conf` | `/etc/tmpfiles.d/homelab-ansible.conf` | Legt privates Lock-Verzeichnis `/run/homelab-ansible` (`0700 ansible:ansible`) an |
| `ansible-updates.cron` | `/etc/cron.d/ansible-updates` (`0644 root:root`) | Zeitgesteuerte Update-Wellen mit `flock -E 75`, `pipefail` und `syslog`-Logging |
| `update_system.yml` | `/opt/homelab-ansible/update_system.yml` | Rolling OS-Updates (`serial: "{{ update_serial | default(2) }}"`, `max_fail_percentage: 25`, `apt upgrade: safe`) inkl. `/run/reboot-required`-Check |
| `update_native_apps.yml` | `/opt/homelab-ansible/update_native_apps.yml` | Idempotentes Update von `n8n` (Semver-Assert + `argv:`) & `Homepage` (**Build-before-Swap** als unprivilegierter `homepage_user` + `--frozen-lockfile` + `rescue:`-Rollback) |
| `update_paperless.yml` | `/opt/homelab-ansible/update_paperless.yml` | Geführtes Upgrade mit **Snapshot-Gate**, `acl`-Check, 64-Hex-SHA256-Assert (`None`-safe), `tempfile` (`0700`), expliziter Service-Steuerung & `rescue:`-Rollback |

## Sicherheits- & Betriebsdesign

- **Gestaffelte Update-Wellen:** Standard-Hosts laufen getrennt (`--limit 'all:!kritisch'`, `18:00`) von Native Apps (`19:00`, 60 Min Abstand) und kritischer Netzwerkinfrastruktur (`--limit kritisch -e update_serial=1`: Pi-hole & Caddy strikt nacheinander im Wartungsfenster `03:30`).
- **Rolling Execution & Fehlerabbruch:** `max_fail_percentage: 25` stoppt das Rollout frühzeitig bei fehlerhaften Upstream-Paketen; `reboot_timeout: 300` gibt DB-Hosts ausreichend Zeit beim Neustart.
- **Geschütztes Locking & Exit-Codes:** Cronjobs und die MQTT-Bridge ([02-homeassistant-mqtt-bridge](../02-homeassistant-mqtt-bridge/README.md)) teilen sich `/run/homelab-ansible/ansible.lock` (`0700` statt world-writable `/run/lock`). `bash -o pipefail` und `flock -E 75` verhindern maskierte Fehler.
- **Dateirechte für Cron:** `/etc/cron.d/ansible-updates` muss `root:root` und `0644` besitzen (`chown root:root /etc/cron.d/ansible-updates && chmod 0644 /etc/cron.d/ansible-updates`), sonst ignoriert `cron` die Datei still.
- **Sichere Temp-Verzeichnisse (CWE-377):** `update_native_apps.yml` und `update_paperless.yml` nutzen `ansible.builtin.tempfile` (`0700`) statt vorhersagbarer `/tmp/*`-Pfade.
- **Fail-Closed bei Paperless-ngx:** Das Upgrade bricht ab, wenn der Proxmox-Snapshot nicht bestätigt wird oder keine gültige 64-Hex-SHA256-Prüfsumme vorliegt. Für unprivilegiertes `become_user` wird das Paket `acl` (`setfacl`) automatisch sichergestellt.

## Ausführung & Syntax-Prüfung

```bash
# Privates Lock-Verzeichnis initial anlegen (ohne Reboot)
systemd-tmpfiles --create /etc/tmpfiles.d/homelab-ansible.conf

# Erreichbarkeit aller Inventory-Hosts prüfen
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible all -m ping

# Syntax-Check & Trockenlauf (--check-kompatibel)
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --syntax-check
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --check --limit monitoring

# Manuelles Ausführen einzelner Playbooks
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_system.yml --limit 'all:!kritisch'
ANSIBLE_CONFIG=/opt/homelab-ansible/ansible.cfg ansible-playbook /opt/homelab-ansible/update_paperless.yml
```

## Known Limitations & Design-Entscheidungen

- **LXC-Reboot-Erkennung (`needrestart`):** Proxmox-LXCs teilen sich den Host-Kernel, weshalb `/run/reboot-required` dort selten gesetzt wird. Für aktualisierte Laufzeitbibliotheken (`libssl`, `glibc`) empfiehlt sich ergänzend `needrestart` zum gezielten Neustart betroffener Dienste.
- **SSH-Host-Keys (`accept-new`):** Erstverbindungen zu neuen LXCs werden nach dem TOFU-Prinzip akzeptiert; bestehende Einträge in `known_hosts` werden strikt geprüft.
- **Minimal-LXCs ohne `sudo`:** Auf schlanken LXC-Templates ohne `sudo` kann `ansible_user=root` pro Host überschrieben werden.
- **Kein automatisches `dist-upgrade`:** Major-Release- oder Kernel-Übergänge mit Paketentfernungen erfolgen bewusst manuell.
