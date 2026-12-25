#!/usr/bin/env bash
set -euo pipefail

# Erwartet MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS aus systemd EnvironmentFile=.
: "${MQTT_HOST:?MQTT_HOST muss gesetzt sein}"
: "${MQTT_PORT:?MQTT_PORT muss gesetzt sein}"
: "${MQTT_USER:?MQTT_USER muss gesetzt sein}"
: "${MQTT_PASS:?MQTT_PASS muss gesetzt sein}"

MQTT_TLS="${MQTT_TLS:-false}"
MQTT_CA_CERT="${MQTT_CA_CERT:-}"
COOLDOWN_SECONDS="${MQTT_COOLDOWN_SECONDS:-30}"
ALLOW_KRITISCH="${MQTT_ALLOW_KRITISCH:-false}"

ANSIBLE_DIR="/opt/homelab-ansible"
LOCK_FILE="/run/homelab-ansible/ansible.lock"
export ANSIBLE_CONFIG="${ANSIBLE_DIR}/ansible.cfg"

log() {
  printf '%s [ha-mqtt-listener] %s\n' "$(date --iso-8601=seconds)" "$*"
}

# Zugangsdaten in temporaere Options-Datei (Mode 0600) statt als CLI-Flags schreiben,
# damit MQTT_PASS nicht in der Prozessliste (ps aux / /proc/*/cmdline) auftaucht.
TMP_RUNTIME=""
if [[ -n "${RUNTIME_DIRECTORY:-}" ]]; then
  RUNTIME_DIR="${RUNTIME_DIRECTORY}"
else
  TMP_RUNTIME="$(mktemp -d)"
  RUNTIME_DIR="${TMP_RUNTIME}"
fi
MOSQ_CFG="${RUNTIME_DIR}/mosquitto_sub"

cleanup() {
  rm -f "$MOSQ_CFG"
  if [[ -n "$TMP_RUNTIME" ]]; then
    rm -rf "$TMP_RUNTIME"
  fi
}
trap cleanup EXIT

(
  umask 077
  {
    printf '%s\n' "-h ${MQTT_HOST}"
    printf '%s\n' "-p ${MQTT_PORT}"
    printf '%s\n' "-u ${MQTT_USER}"
    printf '%s\n' "-P ${MQTT_PASS}"
    if [[ "${MQTT_TLS,,}" =~ ^(true|1|yes)$ ]]; then
      if [[ -n "$MQTT_CA_CERT" ]]; then
        printf '%s\n' "--cafile ${MQTT_CA_CERT}"
      else
        printf '%s\n' "--capath /etc/ssl/certs"
      fi
    fi
  } > "$MOSQ_CFG"
)
export XDG_CONFIG_HOME="$RUNTIME_DIR"

# Erlaubt ausschließlich echte Einzel-Hosts aus dem Inventory (keine Gruppen wie all/kritisch).
# Hosts der Gruppe [kritisch] (inkl. Untergruppen) bleiben ohne explizite Freigabe gesperrt.
is_allowed_host() {
  local target="$1"
  local inv_json
  inv_json="$(ansible-inventory -i "${ANSIBLE_DIR}/hosts.ini" --list 2>/dev/null)" || return 1
  printf '%s' "$inv_json" | python3 -c '
import json, sys

target = sys.argv[1]
allow_kritisch = sys.argv[2].lower() in ("1", "true", "yes")
data = json.load(sys.stdin)
hostvars = data.get("_meta", {}).get("hostvars", {})
if target not in hostvars:
    sys.exit(1)

def collect_group_hosts(name, seen):
    if name in seen:
        return set()
    seen.add(name)
    grp = data.get(name, {})
    hosts = set(grp.get("hosts", []))
    for child in grp.get("children", []):
        hosts |= collect_group_hosts(child, seen)
    return hosts

if not allow_kritisch and target in collect_group_hosts("kritisch", set()):
    sys.exit(1)
sys.exit(0)
' "$target" "$ALLOW_KRITISCH"
}

run_locked() {
  local label="$1"
  shift
  local rc=0
  log "Starte Job '${label}' (warte ggf. auf Lock ${LOCK_FILE})..."
  flock -E 75 -w 600 "$LOCK_FILE" "$@" || rc=$?
  if (( rc == 0 )); then
    log "Job '${label}' erfolgreich abgeschlossen."
  elif (( rc == 75 )); then
    log "WARNUNG: Lock-Timeout (600s) fuer Job '${label}'."
  else
    log "WARNUNG: Job '${label}' mit Exit-Code ${rc} beendet."
  fi
  return "$rc"
}

declare -A LAST_RUN=()

log "Abonniere Topic homelab/update/trigger auf ${MQTT_HOST}:${MQTT_PORT} (TLS=${MQTT_TLS})"
mosquitto_sub -R -k 60 -t "homelab/update/trigger" | while IFS= read -r PAYLOAD; do
  PAYLOAD="${PAYLOAD%$'\r'}"
  JOB_RC=0
  now="$(date +%s)"
  last="${LAST_RUN[$PAYLOAD]:-0}"

  case "$PAYLOAD" in
    system:*)
      TARGET="${PAYLOAD#system:}"
      if [[ ! "$TARGET" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || ! is_allowed_host "$TARGET"; then
        log "WARNUNG: Ungueltiges oder gesperrtes Ziel verworfen: ${TARGET}"
        continue
      fi
      if (( now - last < COOLDOWN_SECONDS )); then
        log "Doppel-Trigger ignoriert (Cooldown ${COOLDOWN_SECONDS}s): ${PAYLOAD}"
        continue
      fi
      LAST_RUN["$PAYLOAD"]="$now"
      run_locked "system:${TARGET}" \
        ansible-playbook "${ANSIBLE_DIR}/update_system.yml" --limit="$TARGET" </dev/null \
        || JOB_RC=$?
      ;;
    native)
      if (( now - last < COOLDOWN_SECONDS )); then
        log "Doppel-Trigger ignoriert (Cooldown ${COOLDOWN_SECONDS}s): ${PAYLOAD}"
        continue
      fi
      LAST_RUN["$PAYLOAD"]="$now"
      run_locked "native" \
        ansible-playbook "${ANSIBLE_DIR}/update_native_apps.yml" </dev/null \
        || JOB_RC=$?
      ;;
    *)
      log "Unbekannter Trigger ignoriert: ${PAYLOAD}"
      continue
      ;;
  esac

  if (( JOB_RC != 75 )); then
    run_locked "mqtt-refresh" /usr/local/bin/ha-mqtt-updates.py </dev/null || true
  fi
done
