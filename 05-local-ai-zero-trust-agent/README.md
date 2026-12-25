# 05 – Lokaler KI-Stack & Zero-Trust-Agent (`pve-ai`, `192.0.2.11`)

Fokussierte Blueprint-Komponenten für GPU-beschleunigte lokale LLM-Inferenz und den sicheren Betrieb autonomer KI-Agenten im Homelab.

## Kernkomponenten

| Komponente | Host / Beispiel-IP | Engineering-Fokus | Dokumentation |
|---|---|---|---|
| **Ollama (GPU-Passthrough)** | `ollama` (`192.0.2.70:11434`) | Proxmox-VE-8.1+ `dev0:`/`dev1:`-Passthrough (`/dev/dri/renderD128`, `/dev/kfd`), VRAM-/CSRF-Tuning (`override.conf`) & Proxmox-Firewall (`ollama.fw.example`) | [ollama/README.md](ollama/README.md) |
| **Hermes Agent Gateway** | `hermes-agent` (`192.0.2.72`) | Zero-Trust-SSH-Sandbox (`hermes-sandbox`, `192.0.2.73` + `hermes-sandbox.fw.example`), Telegram-Allowlist, gehärtete `systemd`-Unit & Read-Only Home-Assistant-MCP-Allowlist (5 Tools) | [hermes-agent/README.md](hermes-agent/README.md) |

> **Kontext & externer Proxy:**
> - Ein optionales Chat-Frontend wie **Open WebUI** (`192.0.2.71`) konsumiert direkt die Ollama-API unter `http://192.0.2.70:11434`; die Standard-Docker-Compose-Datei wird hier bewusst nicht als Boilerplate dupliziert.
> - **`litellm.example.com`** (`https://litellm.example.com/v1`) ist ein **externer**, OpenAI-kompatibler LiteLLM-/API-Proxy (kein interner Homelab-Host im Subnetz `192.0.2.0/24`) und dient als primäres Modell-Routing für den Hermes Agenten, während Ollama als lokaler Fallback arbeitet.
