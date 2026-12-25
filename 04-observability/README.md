# 04 – Observability (Prometheus, PVE-, Node- & SNMP-Exporter)

Zentrale Metrikerfassung auf `monitoring` (`192.0.2.60`) für beide Proxmox-VE-Hypervisor (`pve-core`, `pve-ai`) und das zentrale NAS (`nas-storage`), visualisiert über **Grafana** (intern via [Caddy Reverse Proxy](../03-ingress-split-dns/README.md) unter `https://grafana.homelab.example.com`).

## Exporter-Architektur

| Komponente | Port | Scraping-Pattern | Ziel |
|---|---|---|---|
| **Prometheus** | `9090` | Direkt | Eigene Metriken + zentrale TSDB |
| **Node Exporter** | `9100` | Direkt | OS-, CPU-, RAM- & Disk-Metriken von `pve-core` (`192.0.2.10`), `pve-ai` (`192.0.2.11`) und lokal |
| **PVE Exporter** | `9221` | Multi-Target-Relabeling | Cluster-, Node-, VM- & LXC-Metriken via Proxmox-API (`192.0.2.10`) |
| **SNMP Exporter** | `9116` | Multi-Target-Relabeling | RAID-, Disk- & Netzwerk-Metriken von `nas-storage` (`192.0.2.20`) |
| **Grafana** | `3000` | Web-Frontend | Dashboards (Provisioning / UI) |

## Enthaltene Dateien

- `prometheus.yml` – Produktive Scrape- & Relabel-Konfiguration für `prometheus`, `node`, `proxmox-pve` und `snmp-nas`.
- `pve.yml.example` – Vorlage für `/etc/prometheus/pve.yml` mit dediziertem Read-Only-API-Token (`PVEAuditor`).

## Validierung & Betrieb

```bash
promtool check config /etc/prometheus/prometheus.yml
systemctl reload prometheus
systemctl status prometheus grafana-server prometheus-pve-exporter prometheus-snmp-exporter prometheus-node-exporter
```

## Known Limitations & Härtungshinweise

- **Proxmox TLS (`verify_ssl: false`):** Standardmäßig nutzt Proxmox ein selbstsigniertes Zertifikat. Sobald Proxmox ein ACME-/Let's-Encrypt-Zertifikat erhält (analog zu DNS-01), sollte `verify_ssl: true` aktiviert werden.
- **SNMP-Auth (`snmp-nas`):** Das Modul `synology` setzt eine passende `snmp.yml` des Exporters voraus; für produktive Netze ist **SNMPv3 (`authPriv`)** gegenüber SNMPv2c zu bevorzugen und die Firewall des NAS auf `192.0.2.60` einzuschränken.
- **Alerting:** Alertmanager-Regeln sind in diesem Blueprint bewusst nicht als leere Platzhalter enthalten und lassen sich bei Bedarf über `alerting:` + `rule_files:` ergänzen.
