#!/usr/bin/env python3
"""Publiziert LXC-, App- und Proxmox-Update-Stände per Home Assistant MQTT Discovery.

Nutzt paho-mqtt (keine Passwörter in CLI-Argumenten/Prozessliste), optionale
TLS-Verschlüsselung sowie den strukturierten Ansible-JSON-Callback statt
fragiler Stdout-Regexes.
"""

import json
import os
import re
import ssl
import subprocess
import sys
import threading

import paho.mqtt.client as mqtt

ANSIBLE_DIR = "/opt/homelab-ansible"
ENV_FILE = "/etc/default/ha-mqtt-updates"

HOST_LABELS = {
    "monitoring": "Monitoring",
    "hermes-agent": "Hermes Agent",
    "hermes_agent": "Hermes Agent",
    "hermes-sandbox": "Hermes Sandbox",
    "hermes_sandbox": "Hermes Sandbox",
    "pihole": "Pi-hole",
}

PVE_NODES = [
    ("pve-core", "192.0.2.10"),
    ("pve-ai", "192.0.2.11"),
]


def load_config():
    cfg = {}
    if os.path.isfile(ENV_FILE):
        with open(ENV_FILE, encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    val = v.strip()
                    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                        val = val[1:-1]
                    cfg[k.strip()] = val
    env_keys = (
        "MQTT_HOST",
        "MQTT_PORT",
        "MQTT_USER",
        "MQTT_PASS",
        "MQTT_TLS",
        "MQTT_CA_CERT",
        "PVE_SSH_USER",
    )
    for key in env_keys:
        if os.environ.get(key):
            cfg[key] = os.environ[key]
    cfg.setdefault("MQTT_TLS", "false")
    for req in ("MQTT_HOST", "MQTT_PORT", "MQTT_USER", "MQTT_PASS"):
        if not cfg.get(req):
            raise RuntimeError(f"Pflichtvariable fehlt: {req}")
    return cfg


def create_mqtt_client(cfg):
    connected = threading.Event()
    connect_error = []

    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

        def on_connect(_client, _userdata, _flags, reason_code, _properties):
            is_failure = (
                reason_code.is_failure
                if hasattr(reason_code, "is_failure")
                else reason_code != 0
            )
            if is_failure:
                connect_error.append(str(reason_code))
            connected.set()
    else:
        client = mqtt.Client()

        def on_connect(_client, _userdata, _flags, rc):
            if rc != 0:
                connect_error.append(f"rc={rc}")
            connected.set()

    client.on_connect = on_connect
    client.username_pw_set(cfg["MQTT_USER"], cfg["MQTT_PASS"])

    if cfg.get("MQTT_TLS", "false").lower() in ("1", "true", "yes"):
        ca_cert = cfg.get("MQTT_CA_CERT", "").strip()
        if ca_cert:
            client.tls_set(ca_certs=ca_cert, tls_version=ssl.PROTOCOL_TLS_CLIENT)
        else:
            client.tls_set(tls_version=ssl.PROTOCOL_TLS_CLIENT)

    client.connect(cfg["MQTT_HOST"], int(cfg["MQTT_PORT"]), keepalive=30)
    client.loop_start()
    if not connected.wait(timeout=10):
        client.loop_stop()
        client.disconnect()
        raise RuntimeError("MQTT CONNACK Timeout nach 10s.")
    if connect_error:
        client.loop_stop()
        client.disconnect()
        raise RuntimeError(f"MQTT Verbindung/Auth fehlgeschlagen: {connect_error[0]}")
    return client


def pub(client, topic, payload):
    info = client.publish(topic, json.dumps(payload), qos=1, retain=True)
    info.wait_for_publish(timeout=10)
    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(f"MQTT Publish fehlgeschlagen fuer {topic} (rc={info.rc})")


def format_pkg_summary(raw_pkgs, total_cnt):
    if total_cnt == 0 or not raw_pkgs.strip():
        return "Alle APT-Pakete sind aktuell."
    lines = []
    for entry in raw_pkgs.split(";"):
        entry = entry.strip()
        m = re.match(r"^Inst\s+(\S+)\s+\[([^\]]+)\]\s+\((\S+)", entry)
        if m:
            lines.append(f"- **{m.group(1)}**: {m.group(2)} -> {m.group(3)}")
        else:
            m2 = re.match(r"^Inst\s+(\S+)\s+\((\S+)", entry)
            if m2:
                lines.append(f"- **{m2.group(1)}**: neu ({m2.group(2)})")
    if not lines:
        return f"{total_cnt} Pakete zum Update bereit."
    out, length = [], 0
    for item in lines:
        add = len(item) + (1 if out else 0)
        if length + add > 215:
            break
        out.append(item)
        length += add
    rest = total_cnt - len(out)
    if rest > 0:
        out.append(f"... und {rest} weitere")
    return "\n".join(out)[:255]


def apt_label(cnt):
    if cnt == 0:
        return "Aktuell"
    return "1 Paket" if cnt == 1 else f"{cnt} Pakete"


def collect_ansible_hosts():
    cmd = (
        "HOST=$(hostname); "
        "LC_ALL=C apt-get update -qq >/dev/null 2>/dev/null || true; "
        'APT=$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep -c "^Inst " || true); '
        "PKGS=$(LC_ALL=C apt-get -s upgrade 2>/dev/null "
        '| grep "^Inst " | head -n 15 | tr -d "|" | paste -sd ";" - || true); '
        "HP=$(cat /opt/homepage/.version 2>/dev/null || true); "
        "N8N=$(n8n --version 2>/dev/null || true); "
        'PIHOLE=$(pihole -v -c 2>/dev/null | tr -s " " | cut -d" " -f4 | tr -d "()" || true); '
        "GRAF=$(grafana-server -v 2>/dev/null "
        '| grep -oE "[0-9]+\\.[0-9]+\\.[0-9]+" | head -n1 || true); '
        'echo "RESULT|$HOST|$APT|$HP|$N8N|$PIHOLE|$GRAF|$PKGS"'
    )

    env = os.environ.copy()
    env["ANSIBLE_CONFIG"] = f"{ANSIBLE_DIR}/ansible.cfg"
    env["ANSIBLE_LOAD_CALLBACK_PLUGINS"] = "1"
    env["ANSIBLE_STDOUT_CALLBACK"] = "json"
    try:
        res = subprocess.run(
            ["ansible", "all", "-i", f"{ANSIBLE_DIR}/hosts.ini", "-b", "-m", "shell", "-a", cmd],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        print("FEHLER: Ansible-Statusabfrage nach 180s abgebrochen (Timeout).", file=sys.stderr)
        return []

    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        print(f"FEHLER: Ansible JSON-Output nicht lesbar: {exc}", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return []

    entries = []
    hosts_results = {}
    for play in data.get("plays", []):
        for task in play.get("tasks", []):
            hosts_results.update(task.get("hosts", {}))

    app_note = "Installierte App-Version (kein externer Release-Vergleich)."
    for inv_host, result in sorted(hosts_results.items()):
        if result.get("unreachable") or result.get("failed"):
            print(
                f"WARNUNG: Host '{inv_host}' nicht erreichbar oder fehlgeschlagen.",
                file=sys.stderr,
            )
            continue
        stdout = result.get("stdout", "")
        result_line = next(
            (line for line in stdout.splitlines() if line.startswith("RESULT|")),
            "",
        )
        if not result_line:
            continue
        parts = result_line.split("|", 7)
        if len(parts) < 7:
            continue
        _, host, apt, hp, n8n, pihole, graf = parts[:7]
        raw_pkgs = parts[7] if len(parts) > 7 else ""
        safe = re.sub(r"[^a-z0-9_]", "_", host.lower())
        clean_host = re.sub(r"^lxc[-_]", "", host, flags=re.IGNORECASE)
        label = HOST_LABELS.get(clean_host.lower(), clean_host)
        cnt = int(apt) if apt.isdigit() else 0
        host_trigger = f"system:{inv_host}"
        entries.append((
            f"lxc_{safe}",
            f"{label} (LXC)",
            apt_label(cnt),
            "Aktuell",
            host_trigger,
            format_pkg_summary(raw_pkgs, cnt),
        ))
        if hp:
            ver = hp.lstrip("vV")
            entries.append(("app_homepage", "Homepage (App)", ver, ver, "native", app_note))
        if n8n:
            entries.append(("app_n8n", "n8n (App)", n8n, n8n, "native", app_note))
        if pihole:
            ver = pihole.lstrip("vV")
            entries.append(("app_pihole", "Pi-hole (App)", ver, ver, host_trigger, app_note))
        if graf:
            entries.append(("app_grafana", "Grafana (App)", graf, graf, host_trigger, app_note))
    return entries


def collect_pve_nodes(ssh_user):
    entries = []
    remote_cmd = (
        "LC_ALL=C sudo -n apt-get update -qq >/dev/null 2>/dev/null || true; "
        'echo "$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep -c "^Inst " || true)|'
        '$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep "^Inst " | head -n 15 '
        '| tr -d "|" | paste -sd ";" - || true)"'
    )
    for pve_name, pve_ip in PVE_NODES:
        try:
            pve = subprocess.run(
                [
                    "ssh",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=5",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    f"{ssh_user}@{pve_ip}",
                    remote_cmd,
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            print(
                f"WARNUNG: SSH-Abfrage fuer PVE-Node '{pve_name}' nach 60s abgebrochen.",
                file=sys.stderr,
            )
            continue
        if pve.returncode != 0:
            print(
                f"WARNUNG: SSH-Abfrage fuer PVE-Node '{pve_name}' fehlgeschlagen "
                f"(rc={pve.returncode}).",
                file=sys.stderr,
            )
            continue
        safe_pve = re.sub(r"[^a-z0-9_]", "_", pve_name)
        p_parts = pve.stdout.strip().split("|", 1)
        pcnt = int(p_parts[0]) if p_parts and p_parts[0].strip().isdigit() else 0
        p_raw = p_parts[1] if len(p_parts) > 1 else ""
        entries.append((
            f"pve_{safe_pve}",
            f"{pve_name} (PVE)",
            apt_label(pcnt),
            "Aktuell",
            "none",
            format_pkg_summary(p_raw, pcnt),
        ))
    return entries


def main():
    cfg = load_config()
    entries = collect_ansible_hosts() + collect_pve_nodes(cfg.get("PVE_SSH_USER", "ansible"))
    if not entries:
        print("FEHLER: 0 erreichbare Hosts erkannt.", file=sys.stderr)
        sys.exit(1)

    client = create_mqtt_client(cfg)
    try:
        for uid, title, installed, latest, trigger_cmd, summary in entries:
            payload = {
                "name": title,
                "unique_id": f"homelab_{uid}",
                "default_entity_id": f"update.homelab_{uid}",
                "state_topic": f"homelab/update/{uid}/state",
                "value_template": "{{ value_json.installed_version }}",
                "latest_version_topic": f"homelab/update/{uid}/state",
                "latest_version_template": "{{ value_json.latest_version }}",
                "release_summary": summary,
            }
            if trigger_cmd != "none":
                payload["command_topic"] = "homelab/update/trigger"
                payload["payload_install"] = trigger_cmd
            pub(client, f"homeassistant/update/homelab_{uid}/config", payload)
            pub(client, f"homelab/update/{uid}/state", {
                "installed_version": installed,
                "latest_version": latest,
            })
            print(f"OK: {uid} -> {trigger_cmd}")
    finally:
        client.loop_stop()
        client.disconnect()

    print(f"Erfolgreich {len(entries)} Eintraege aktualisiert.")


if __name__ == "__main__":
    main()
