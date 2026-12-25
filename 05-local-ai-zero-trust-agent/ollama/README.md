# Ollama – AMD-ROCm-GPU-Passthrough & VRAM-Tuning (`192.0.2.70`)

Lokaler LLM-Inferenz-Host in einem Proxmox-LXC-Container auf `pve-ai` (`192.0.2.11`) mit direktem Host-GPU-Passthrough ohne VM-Overhead.

## Proxmox-LXC Device-Passthrough (AMD ROCm)

In der Container-Konfiguration (`/etc/pve/lxc/<ctid>.conf`) werden DRM- und ROCm-KFD-Schnittstellen durchgereicht:

```ini
lxc.cgroup2.devices.allow: c 226:* rwm
lxc.cgroup2.devices.allow: c 510:* rwm
lxc.mount.entry: /dev/dri dev/dri none bind,optional,create=dir
lxc.mount.entry: /dev/kfd dev/kfd none bind,optional,create=file
```

- `/dev/dri` (`card*`, `renderD*`): Direct Rendering Manager für GPU-Zugriff
- `/dev/kfd`: AMD ROCm Kernel Fusion Driver
- Im Container muss der `ollama`-Benutzer Mitglied der Gruppen `video` und `render` sein (passende Host-/Container-GID-Zuordnung prüfen).

## VRAM- & Kontext-Optimierung (`override.conf`)

Die `systemd`-Drop-in-Datei `/etc/systemd/system/ollama.service.d/override.conf` optimiert die Inferenz für begrenzte Consumer-GPU-VRAM-Kapazitäten:

- `OLLAMA_FLASH_ATTENTION=1` & `OLLAMA_KV_CACHE_TYPE=q4_0`: Reduzieren den Speicherbedarf des KV-Caches deutlich und ermöglichen lange Kontextfenster (`OLLAMA_NUM_CTX=65536`).
- `OLLAMA_HOST=0.0.0.0:11434`: Stellt die API intern für `hermes-agent` (`192.0.2.72`) und optional `openwebui` (`192.0.2.71`) bereit (Zugriff per Proxmox-Firewall auf berechtigte Clients begrenzen).

## Betrieb & Prüfung

```bash
systemctl daemon-reload && systemctl restart ollama
journalctl -u ollama -n 50 --no-pager
ollama list
```
