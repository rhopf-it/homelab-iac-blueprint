# 05 – Lokaler KI-Stack & Zero-Trust-Agent (`pve-ai`, `192.0.2.11`)

Fokussierte Blueprint-Komponenten für GPU-beschleunigte lokale LLM-Inferenz und den sicheren Betrieb autonomer KI-Agenten im Homelab.

## Kernkomponenten

| Komponente | Host / Beispiel-IP | Engineering-Fokus | Dokumentation |
|---|---|---|---|
| **Ollama (GPU-Passthrough)** | `ollama` (`192.0.2.70:11434`) | Proxmox-LXC AMD-ROCm-Device-Passthrough (`/dev/dri`, `/dev/kfd`) & VRAM-/Kontext-Tuning (`override.conf`) | [ollama/README.md](ollama/README.md) |
| **Hermes Agent Gateway** | `hermes-agent` (`192.0.2.72`) | Zero-Trust-SSH-Sandbox (`hermes-sandbox`, `192.0.2.73`), gehärtete `systemd`-Unit & Home-Assistant-MCP-Allowlist (-90 % Tool-Tokens) | [hermes-agent/README.md](hermes-agent/README.md) |

> **Kontext:** Ein optionales Chat-Frontend wie **Open WebUI** (`192.0.2.71`) konsumiert direkt die Ollama-API unter `http://192.0.2.70:11434`; die Standard-Docker-Compose-Datei wird hier bewusst nicht als Boilerplate dupliziert.
