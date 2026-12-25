# 02 – Home Assistant MQTT Discovery & Update-Trigger-Bridge

Bidirektionale Bridge zwischen **Ansible** (`ansible-control`, `192.0.2.40`) und **Home Assistant** (`ha-mqtt`, `192.0.2.30:1883`). Sie meldet ausstehende APT-Paket- und App-Stände als native Home-Assistant-`update`-Entitäten und erlaubt gezielte Updates direkt per Dashboard-Klick.

## Architektur & Datenfluss

```mermaid
sequenceDiagram
    participant HA as Home Assistant (192.0.2.30)
    participant LST as ha-mqtt-listener.sh (systemd)
    participant ANS as Ansible + flock (192.0.2.40)
    participant PUB as ha-mqtt-updates.py (paho-mqtt)

    PUB->>ANS: ansible all -m shell (JSON Callback)
    PUB->>HA: Publish Discovery & State (retained, QoS 1)
    HA->>LST: Trigger Payload (homelab/update/trigger)
    LST->>ANS: Regex-Check + flock -> ansible-playbook
    LST->>PUB: Sofortiger Status-Refresh nach Abschluss
    PUB->>HA: Aktualisierter Paketstand (retained)
```

## Dateien & Zielpfade

| Datei | Zielpfad auf `ansible-control` | Zweck |
|---|---|---|
| `ha-mqtt-updates.py` | `/usr/local/bin/ha-mqtt-updates.py` | Liest Paket-/App-Stände per Ansible JSON-Callback & PVE-SSH aus und publiziert sie via `paho-mqtt` |
| `ha-mqtt-listener.sh` | `/usr/local/bin/ha-mqtt-listener.sh` | Abonniert `homelab/update/trigger`, validiert Payloads (`^[A-Za-z0-9_-]+$`), serialisiert per `flock` |
| `ha-mqtt-listener.service` | `/etc/systemd/system/ha-mqtt-listener.service` | Gehärtete `systemd`-Unit (`User=ansible`, `EnvironmentFile=`, `RuntimeDirectoryMode=0700`) |
| `ha-mqtt-updates.example` | `/etc/default/ha-mqtt-updates` | Vorlage für Broker-Zugangsdaten (`chmod 600`, `chown ansible:ansible`) |

## MQTT-Topics & Trigger-Allowlist

- **Discovery (retained):** `homeassistant/update/homelab_<uid>/config` (`default_entity_id: update.homelab_<uid>`)
- **State (retained):** `homelab/update/<uid>/state` (`installed_version`, `latest_version`, `release_summary` bis 255 Zeichen)
- **Trigger (`homelab/update/trigger`):**
  - `system:<inventory_host>` → `update_system.yml --limit <target>`
  - `native` → `update_native_apps.yml`
  - `none` → Nur Anzeige (Proxmox-Hypervisor `pve-core`, `pve-ai`)

## Security- & Zuverlässigkeits-Highlights

- **Keine Credentials in der Prozessliste:** `ha-mqtt-updates.py` nutzt `paho-mqtt` statt CLI-Subprozessen; `ha-mqtt-listener.sh` schreibt eine private `umask 077`-Options-Datei in das `systemd`-`RuntimeDirectory` (`$XDG_CONFIG_HOME/mosquitto_sub`) statt `-P <passwort>` an `mosquitto_sub` zu übergeben.
- **Race-Condition-Schutz:** Ein gemeinsames `flock`-Lock (`/run/lock/homelab-ansible.lock`) verhindert parallele Ansible-Läufe bei schnellen Mehrfach-Triggern oder laufenden Cronjobs.
- **Strukturierte Auswertung:** Nutzt `ANSIBLE_STDOUT_CALLBACK=json` statt zerbrechlicher Regexes über Text-Ausgaben.

## Abhängigkeiten & Betrieb

```bash
# Python-Abhängigkeit (Debian/Ubuntu)
apt install -y python3-paho-mqtt mosquitto-clients

# Service aktivieren & Logs verfolgen
systemctl enable --now ha-mqtt-listener.service
journalctl -u ha-mqtt-listener -f
```
