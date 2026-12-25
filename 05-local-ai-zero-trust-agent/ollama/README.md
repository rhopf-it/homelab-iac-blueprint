# Ollama – AMD-ROCm-GPU-Passthrough & VRAM-Tuning (`192.0.2.70`)

Lokaler LLM-Inferenz-Host in einem unprivilegierten Proxmox-LXC-Container auf `pve-ai` (`192.0.2.11`) mit direktem Host-GPU-Passthrough ohne VM-Overhead.

## Enthaltene Dateien

- `override.conf` – `systemd`-Drop-in für VRAM-/Kontext-Tuning und CSRF-Schutz (`/etc/systemd/system/ollama.service.d/override.conf`)
- `ollama.fw.example` – Proxmox-VE-Firewall-Vorlage (`/etc/pve/firewall/<ctid>.fw`) zur Zugriffsbeschränkung auf Port `11434`

## Proxmox-LXC Device-Passthrough (PVE 8.1+, AMD ROCm)

Anstelle fragiler `lxc.cgroup2.devices.allow`-Einträge mit dynamischen Kernel-Major-Nummern (`510:*`) nutzt Proxmox VE 8.1+ deklarative `devX:`-Mappings mit automatischer Device-/Major-Auflösung und Standard-AppArmor-Profil:

```ini
# /etc/pve/lxc/<ctid>.conf (Host-GID von "render" vorab prüfen: getent group render)
unprivileged: 1
dev0: /dev/dri/renderD128,gid=104
dev1: /dev/kfd,gid=104
```

- `/dev/dri/renderD128`: Render-Node für GPU-Compute (kein unnötiger KMS-`card*`-Zugriff)
- `/dev/kfd`: AMD ROCm Kernel Fusion Driver
- Im Container muss der `ollama`-Benutzer Mitglied der Gruppen `video` und `render` sein.

> [!NOTE]
> **Migration im aktiven Heimnetz:** Eine Umstellung eines bestehenden privilegierten Containers auf `unprivileged: 1` erfolgt über Backup & Restore in einem kurzen geplanten Wartungsfenster (nur dieser LXC ist betroffen).

## VRAM-, Kontext- & API-Härtung (`override.conf` + `ollama.fw.example`)

- `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q4_0` & `OLLAMA_MAX_LOADED_MODELS=1`: Reduzieren den KV-Cache-Speicherbedarf deutlich und ermöglichen lange Kontextfenster (`OLLAMA_NUM_CTX=65536`) ohne paralleles VRAM-Überlaufen.
- `OLLAMA_ORIGINS=""`: Verhindert Browser-CSRF- und DNS-Rebinding-Angriffe gegen die unauthentifizierte API.
- `OLLAMA_HOST=0.0.0.0:11434`: Da Ollama selbst keine Authentifizierung bietet, muss `ollama.fw.example` den Zugriff zwingend auf `hermes-agent` (`192.0.2.72`) und optional `openwebui` (`192.0.2.71`) begrenzen.

## Betrieb & Prüfung

```bash
systemctl daemon-reload && systemctl restart ollama
journalctl -u ollama -n 50 --no-pager
ollama list
```
