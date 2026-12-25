#!/usr/bin/env python3
"""Publiziert LXC-, App- und Proxmox-Update-Stände per Home Assistant MQTT Discovery.

Nutzt paho-mqtt (keine Passwörter in CLI-Argumenten/Prozessliste) sowie den
strukturierten Ansible-JSON-Callback statt fragiler Stdout-Regexes.
"""

import json
import os
import re
import subprocess
import sys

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
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip().strip('"').strip("'")
    for key in ("MQTT_HOST", "MQTT_PORT", "MQTT_USER", "MQTT_PASS", "PVE_SSH_USER"):
        if os.environ.get(key):
            cfg[key] = os.environ[key]
    for req in ("MQTT_HOST", "MQTT_PORT", "MQTT_USER", "MQTT_PASS"):
        if not cfg.get(req):
            raise RuntimeError(f"Pflichtvariable fehlt: {req}")
    return cfg


def create_mqtt_client(cfg):
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    else:
        client = mqtt.Client()
    client.username_pw_set(cfg["MQTT_USER"], cfg["MQTT_PASS"])
    client.connect(cfg["MQTT_HOST"], int(cfg["MQTT_PORT"]), keepalive=30)
    client.loop_start()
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
        'HOST=$(hostname); '
        'LC_ALL=C apt-get update -qq >/dev/null 2>/dev/null || true; '
        'APT=$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep -c "^Inst " || true); '
        'PKGS=$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep "^Inst " | head -n 15 | tr -d "|" | paste -sd ";" - || true); '
        'HP=$(cat /opt/homepage/.version 2>/dev/null || true); '
        'N8N=$(n8n --version 2>/dev/null || true); '
        'PIHOLE=$(pihole -v -c 2>/dev/null | tr -s " " | cut -d" " -f4 | tr -d "()" || true); '
        'GRAF=$(grafana-server -v 2>/dev/null | grep -oE "[0-9]+\\.[0-9]+\\.[0-9]+" | head -n1 || true); '
        'echo "RESULT|$HOST|$APT|$HP|$N8N|$PIHOLE|$GRAF|$PKGS"'
    )

    env = os.environ.copy()
    env["ANSIBLE_CONFIG"] = f"{ANSIBLE_DIR}/ansible.cfg"
    env["ANSIBLE_STDOUT_CALLBACK"] = "json"
    res = subprocess.run(
        ["ansible", "all", "-i", f"{ANSIBLE_DIR}/hosts.ini", "-b", "-m", "shell", "-a", cmd],
        capture_output=True, text=True, check=False, env=env
    )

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
            continue
        stdout = result.get("stdout", "")
        result_line = next((l for l in stdout.splitlines() if l.startswith("RESULT|")), "")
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
            f"lxc_{safe}", f"{label} (LXC)", apt_label(cnt), "Aktuell",
            host_trigger, format_pkg_summary(raw_pkgs, cnt)
        ))
        if hp:
            v = hp.lstrip("vV")
            entries.append(("app_homepage", "Homepage (App)", v, v, "native", app_note))
        if n8n:
            entries.append(("app_n8n", "n8n (App)", n8n, n8n, "native", app_note))
        if pihole:
            v = pihole.lstrip("vV")
            entries.append(("app_pihole", "Pi-hole (App)", v, v, host_trigger, app_note))
        if graf:
            entries.append(("app_grafana", "Grafana (App)", graf, graf, host_trigger, app_note))
    return entries


def collect_pve_nodes(ssh_user):
    entries = []
    remote_cmd = (
        'LC_ALL=C sudo -n apt-get update -qq >/dev/null 2>/dev/null || true; '
        'echo "$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep -c "^Inst " || true)|'
        '$(LC_ALL=C apt-get -s upgrade 2>/dev/null | grep "^Inst " | head -n 15 | tr -d "|" | paste -sd ";" - || true)"'
    )
    for pve_name, pve_ip in PVE_NODES:
        pve = subprocess.run(
            [
                "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                "-o", "StrictHostKeyChecking=accept-new",
                f"{ssh_user}@{pve_ip}", remote_cmd
            ],
            capture_output=True, text=True, check=False
        )
        if pve.returncode != 0:
            continue
        safe_pve = re.sub(r"[^a-z0-9_]", "_", pve_name)
        p_parts = pve.stdout.strip().split("|", 1)
        pcnt = int(p_parts[0]) if p_parts and p_parts[0].strip().isdigit() else 0
        p_raw = p_parts[1] if len(p_parts) > 1 else ""
        entries.append((
            f"pve_{safe_pve}", f"{pve_name} (PVE)", apt_label(pcnt), "Aktuell",
            "none", format_pkg_summary(p_raw, pcnt)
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
                "command_topic": "homelab/update/trigger",
                "payload_install": trigger_cmd,
                "release_summary": summary,
            }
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
