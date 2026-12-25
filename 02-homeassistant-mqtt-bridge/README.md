# 02 – Home Assistant MQTT Discovery & Update-Trigger-Bridge

Bidirektionale Bridge zwischen **Ansible** (`ansible-control`, `192.0.2.40`) und **Home Assistant** (`ha-mqtt`, `192.0.2.30:8883` mit TLS). Sie meldet ausstehende APT-Paket- und App-Stände als native Home-Assistant-`update`-Entitäten und erlaubt gezielte Updates einzelner Hosts direkt per Dashboard-Klick.

## Architektur & Datenfluss

```mermaid
sequenceDiagram
    participant HA as Home Assistant (192.0.2.30)
    participant LST as ha-mqtt-listener.sh (systemd)
    participant ANS as Ansible + flock (192.0.2.40)
    participant PUB as ha-mqtt-updates.py (paho-mqtt)

    PUB->>ANS: ansible all -m shell (JSON Callback + Timeout)
    PUB->>HA: Publish Discovery & State (TLS, retained, QoS 1)
    HA->>LST: Trigger Payload (homelab/update/trigger)
    LST->>ANS: Einzel-Host-Allowlist + Cooldown + flock
    LST->>PUB: Status-Refresh nach Abschluss (kein Lock-Timeout)
    PUB->>HA: Aktualisierter Paketstand (retained)
```

## Dateien & Zielpfade

| Datei | Zielpfad auf `ansible-control` | Zweck |
|---|---|---|
| `ha-mqtt-updates.py` | `/usr/local/bin/ha-mqtt-updates.py` (`0755`) | Liest Paket-/App-Stände per Ansible JSON-Callback (`ANSIBLE_LOAD_CALLBACK_PLUGINS=1`) & PVE-SSH (mit Timeouts) aus und publiziert via `paho-mqtt` (TLS-fähig) |
| `ha-mqtt-listener.sh` | `/usr/local/bin/ha-mqtt-listener.sh` (`0755`) | Abonniert `homelab/update/trigger` (`-R`), validiert Einzel-Hosts gegen das Inventory, dedupliziert Doppel-Klicks und serialisiert per `flock` |
| `ha-mqtt-listener.service` | `/etc/systemd/system/ha-mqtt-listener.service` | Gehärtete `systemd`-Unit (`User=ansible`, `ProtectSystem=strict`, `ProtectHome=read-only`, umgeleitete Ansible-/SSH-Runtime-Pfade) |
| `ha-mqtt-updates.example` | `/etc/default/ha-mqtt-updates` | Vorlage für Broker-Zugangsdaten & TLS (`chmod 600`, `chown ansible:ansible`) |

## MQTT-Topics & Trigger-Allowlist

- **Discovery (retained):** `homeassistant/update/homelab_<uid>/config` (`default_entity_id: update.homelab_<uid>`)
- **State (retained):** `homelab/update/<uid>/state` (`installed_version`, `latest_version`, `release_summary` bis 255 Zeichen)
- **Trigger (`homelab/update/trigger`, abonniert mit `-R` gegen Retained-Replay):**
  - `system:<inventory_host>` → `update_system.yml --limit=<target>` (nur echte Einzel-Hosts aus `_meta.hostvars`; Gruppen wie `all`, `kritisch` oder `netzwerk` sowie führende `-` werden verworfen). Hosts der Gruppe `[kritisch]` bleiben ohne `MQTT_ALLOW_KRITISCH="true"` gesperrt.
  - `native` → `update_native_apps.yml`
  - Proxmox-Hypervisor (`pve-core`, `pve-ai`) → **Read-Only-Entity** (kein `command_topic` / `payload_install` im Discovery-Payload, daher kein funktionsloser Install-Button in Home Assistant).

## Security- & Zuverlässigkeits-Highlights

- **Keine Credentials in der Prozessliste:** `ha-mqtt-updates.py` nutzt `paho-mqtt` mit `CONNACK`-Prüfung; `ha-mqtt-listener.sh` schreibt eine private `umask 077`-Options-Datei in `$RUNTIME_DIRECTORY/mosquitto_sub`.
- **Gemeinsames, geschütztes Locking:** `/run/homelab-ansible/ansible.lock` (Mode `0700`, angelegt über [homelab-ansible.tmpfiles.conf](../01-patch-automation/homelab-ansible.tmpfiles.conf)) schützt vor Race Conditions und `/run/lock`-DoS.
- **Burst-Schutz & Timeouts:** Cooldown (`MQTT_COOLDOWN_SECONDS=30`) ignoriert Doppel-Klicks; `subprocess`-Timeouts (180 s Ansible, 60 s PVE-SSH) verhindern dauerhaft blockierte Locks.
- **Read-Only-Home im Service:** Durch `ProtectSystem=strict` und `ProtectHome=read-only` liegen `ANSIBLE_LOCAL_TEMP` und `ANSIBLE_SSH_CONTROL_PATH_DIR` unter `%t/ha-mqtt-listener/`. Vor dem ersten Start muss `/home/ansible/.ssh/known_hosts` einmalig vorbefüllt werden.

## Zero-Downtime MQTT-TLS-Migration (`1883` → `8883`)

Die Bridge unterstützt sowohl Klartext-MQTT (`MQTT_TLS="false"`, Default bei fehlender Variable) als auch TLS (`MQTT_TLS="true"` + optionales `MQTT_CA_CERT`). Damit lässt sich das laufende Heimnetz unterbrechungsfrei umstellen:

1. **TLS parallel aktivieren:** Am MQTT-Broker (`192.0.2.30`) einen zweiten Listener auf Port `8883` mit Zertifikat/CA aktivieren, während Port `1883` vorerst geöffnet bleibt.
2. **CA ausrollen & Bridge umschalten:** CA-Zertifikat nach `/etc/ssl/certs/homelab-mqtt-ca.pem` kopieren, in `/etc/default/ha-mqtt-updates` `MQTT_PORT="8883"`, `MQTT_TLS="true"` und `MQTT_CA_CERT="/etc/ssl/certs/homelab-mqtt-ca.pem"` setzen, danach `systemctl restart ha-mqtt-listener`.
3. **Verifizieren & übrige Clients migrieren:** `/usr/local/bin/ha-mqtt-updates.py` testen und einen Einzel-Host-Status prüfen. Danach Home Assistant und weitere Clients schrittweise auf `8883` umstellen.
4. **Klartext schließen:** Erst wenn keine aktiven Verbindungen mehr auf Port `1883` bestehen, den unverschlüsselten Listener deaktivieren.

## Empfohlene Mosquitto Broker-ACL

Trenne den Trigger-Account strikt von Smart-Home-/IoT-Clients (z. B. Zigbee2MQTT, ESPHome), sodass ein kompromittiertes IoT-Gerät niemals `homelab/update/trigger` auslösen kann:

```text
# /etc/mosquitto/aclfile
user homeassistant
topic read  homeassistant/update/homelab_+/config
topic read  homelab/update/+/state
topic write homelab/update/trigger

user mqttuser
topic readwrite homeassistant/update/homelab_+/config
topic readwrite homelab/update/+/state
topic read      homelab/update/trigger

user iot-devices
topic readwrite zigbee2mqtt/#
topic readwrite esphome/#
# Kein Zugriff auf homelab/update/#
```

## Hypervisor-Härtung für PVE-APT-Abfragen (`pve-core` & `pve-ai`)

Da `ansible-control` MQTT-Trigger verarbeitet, darf der SSH-Schlüssel auf den Proxmox-Hypervisoren **keine** interaktive Shell oder allgemeine `sudo`-Rechte besitzen:

```text
# /home/ansible/.ssh/authorized_keys auf pve-core & pve-ai
from="192.0.2.40",restrict,command="/usr/local/bin/pve-apt-check" ssh-ed25519 AAAA... ansible-mqtt-check
```

```text
# /etc/sudoers.d/ansible-apt-check (chmod 0440, via visudo prüfen)
ansible ALL=(root) NOPASSWD: /usr/bin/apt-get update -qq
```

`/usr/local/bin/pve-apt-check` führt ausschließlich `sudo -n /usr/bin/apt-get update -qq` sowie `apt-get -s upgrade` aus und liefert das erwartete `COUNT|PKGS`-Format.

## Abhängigkeiten & Betrieb

```bash
# Abhängigkeiten (Debian/Ubuntu)
apt install -y python3-paho-mqtt mosquitto-clients

# Private Lock-Directory anlegen & known_hosts vorbefüllen
systemd-tmpfiles --create /etc/tmpfiles.d/homelab-ansible.conf
sudo -u ansible ssh-keyscan -H 192.0.2.10 192.0.2.11 >> /home/ansible/.ssh/known_hosts

# Service aktivieren & Logs verfolgen
systemctl daemon-reload
systemctl enable --now ha-mqtt-listener.service
journalctl -u ha-mqtt-listener -f
```
