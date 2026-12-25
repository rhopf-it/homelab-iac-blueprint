#!/usr/bin/env bash
set -euo pipefail

# Erwartet MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS aus systemd EnvironmentFile=.
: "${MQTT_HOST:?MQTT_HOST muss gesetzt sein}"
: "${MQTT_PORT:?MQTT_PORT muss gesetzt sein}"
: "${MQTT_USER:?MQTT_USER muss gesetzt sein}"
: "${MQTT_PASS:?MQTT_PASS muss gesetzt sein}"

ANSIBLE_DIR="/opt/homelab-ansible"
LOCK_FILE="/run/lock/homelab-ansible.lock"
export ANSIBLE_CONFIG="${ANSIBLE_DIR}/ansible.cfg"

log() {
  printf '%s [ha-mqtt-listener] %s\n' "$(date --iso-8601=seconds)" "$*"
}

# Zugangsdaten in temporaere Options-Datei (Mode 0600) statt als CLI-Flags schreiben,
# damit MQTT_PASS nicht in der Prozessliste (ps aux / /proc/*/cmdline) auftaucht.
RUNTIME_DIR="${RUNTIME_DIRECTORY:-$(mktemp -d)}"
MOSQ_CFG="${RUNTIME_DIR}/mosquitto_sub"
trap 'rm -f "$MOSQ_CFG"' EXIT

(
  umask 077
  cat > "$MOSQ_CFG" <<EOF
-h ${MQTT_HOST}
-p ${MQTT_PORT}
-u ${MQTT_USER}
-P ${MQTT_PASS}
EOF
)
export XDG_CONFIG_HOME="$RUNTIME_DIR"

run_locked() {
  local label="$1"
  shift
  log "Starte Job '${label}' (warte ggf. auf Lock ${LOCK_FILE})..."
  if flock -w 600 "$LOCK_FILE" "$@"; then
    log "Job '${label}' erfolgreich abgeschlossen."
  else
    log "WARNUNG: Job '${label}' mit Exit-Code $? beendet."
  fi
}

log "Abonniere Topic homelab/update/trigger auf ${MQTT_HOST}:${MQTT_PORT}"
mosquitto_sub -t "homelab/update/trigger" | while IFS= read -r PAYLOAD; do
  PAYLOAD="${PAYLOAD%$'\r'}"
  case "$PAYLOAD" in
    system:*)
      TARGET="${PAYLOAD#system:}"
      if [[ "$TARGET" =~ ^[A-Za-z0-9_-]+$ ]]; then
        run_locked "system:${TARGET}" \
          ansible-playbook "${ANSIBLE_DIR}/update_system.yml" --limit "$TARGET" </dev/null
      else
        log "WARNUNG: Ungueltiges Ziel verworfen: ${TARGET}"
        continue
      fi
      ;;
    native)
      run_locked "native" \
        ansible-playbook "${ANSIBLE_DIR}/update_native_apps.yml" </dev/null
      ;;
    *)
      log "Unbekannter Trigger ignoriert: ${PAYLOAD}"
      continue
      ;;
  esac
  run_locked "mqtt-refresh" /usr/local/bin/ha-mqtt-updates.py </dev/null
done
