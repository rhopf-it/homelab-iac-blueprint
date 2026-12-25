# 04 – Observability (Prometheus, PVE-, Node- & SNMP-Exporter)

Zentrale Metrikerfassung auf `monitoring` (`192.0.2.60`) für beide Proxmox-VE-Hypervisor (`pve-core`, `pve-ai`) und das zentrale NAS (`nas-storage`), visualisiert über **Grafana** (intern via [Caddy Reverse Proxy](../03-ingress-split-dns/README.md) unter `https://grafana.homelab.example.com`).

## Exporter-Architektur

| Komponente | Port | Scraping-Pattern | Ziel |
|---|---|---|---|
| **Prometheus** | `9090` | Direkt | Eigene Metriken + zentrale TSDB |
| **Node Exporter** | `9100` | Direkt (`nodename`-Labels) | OS-, CPU-, RAM- & Disk-Metriken von `pve-core` (`192.0.2.10`), `pve-ai` (`192.0.2.11`) und `monitoring` (`192.0.2.60`) |
| **PVE Exporter** | `9221` | Multi-Target-Relabeling | Cluster-, Node-, VM- & LXC-Metriken via Proxmox-API (`192.0.2.10`, CA-Pinning) |
| **SNMP Exporter** | `9116` | Multi-Target-Relabeling | RAID-, Disk- & Netzwerk-Metriken von `nas-storage` (`192.0.2.20`, SNMPv3 `authPriv`) |
| **Grafana** | `3000` | Web-Frontend | Dashboards (Provisioning / UI) |

## Enthaltene Dateien

- `prometheus.yml` – Scrape- & Relabel-Konfiguration für `prometheus`, `node`, `proxmox-pve` und `snmp-nas` (`auth: [synology_v3]`, 60s/50s Budget).
- `pve.yml.example` – Vorlage für `/etc/prometheus/pve.yml` mit dediziertem Read-Only-API-Token (`PVEAuditor`) und Proxmox-CA-Pinning.
- `snmp.yml.example` – Vorlage für das SNMPv3-`authPriv`-Profil (`synology_v3`) in `/etc/prometheus/snmp.yml`.
- `alerts.yml.example` – Vorlage für `/etc/prometheus/alerts.yml` inkl. `Watchdog`, `InstanceDown`, `HostRootDiskSpaceLow` und `ProxmoxNodeOffline`.

## Proxmox Read-Only-Token (`privsep=1`) & CA-Pinning

Bei aktiviertem `privsep=1` reicht die Rolle `PVEAuditor` auf dem Benutzer allein nicht — die ACL muss explizit **auch** auf das Token zugewiesen werden:

```bash
# Auf pve-core (192.0.2.10)
pveum user add prometheus@pve --comment "Read-only Prometheus PVE exporter"
pveum user token add prometheus@pve prometheus --privsep 1
pveum acl modify / --user prometheus@pve --role PVEAuditor
pveum acl modify / --token prometheus@pve!prometheus --role PVEAuditor

# Integrierte Proxmox-CA auf monitoring ausrollen (kein verify_ssl: false nötig)
scp root@192.0.2.10:/etc/pve/pve-root-ca.pem /etc/prometheus/pve-root-ca.pem
chmod 644 /etc/prometheus/pve-root-ca.pem
```

## Validierung & Betrieb

```bash
promtool check config /etc/prometheus/prometheus.yml
promtool check rules /etc/prometheus/alerts.yml
systemctl reload prometheus
systemctl status prometheus grafana-server prometheus-pve-exporter prometheus-snmp-exporter prometheus-node-exporter
```

## Härtung & Zero-Downtime-Hinweise

- **SNMPv3-Migration ohne Downtime:** `synology_v3` zuerst parallel auf dem NAS (`authPriv`, `SHA` + `AES`) anlegen und die NAS-Firewall für UDP/161 auf `192.0.2.60` beschränken. Danach `snmp.yml` aktualisieren, `prometheus` neu laden und erst zuletzt SNMPv2c am NAS abschalten.
- **Node Exporter Firewall:** TCP/9100 auf `pve-core`, `pve-ai` und `monitoring` per Firewall ausschließlich für `192.0.2.60` freigeben.
- **Cluster vs. Standalone PVE:** `cluster: ["1"]` auf `192.0.2.10` erfasst beide Nodes nur in einem Proxmox-Cluster. Bei zwei eigenständigen Hosts (`Standalone`) `cluster: ["0"]` setzen und sowohl `192.0.2.10` als auch `192.0.2.11` unter `targets:` aufführen.

## Ausbaustufe: SPOF-Entkopplung, Watchdog & Off-Host-Alerting

Da `monitoring` (`192.0.2.60`) im Basis-Blueprint auf `pve-core` (`192.0.2.10`) läuft, fällt das lokale Monitoring bei einem Totalausfall von `pve-core` mit aus. Für höhere Resilienz ohne Bruch des `192.0.2.0/24`-Schemas:

1. **Externer Dead-Man's-Switch (`Watchdog`):** `alerts.yml.example` definiert den dauerhaft feuernden `Watchdog`-Alert. Ein Alertmanager oder externes Ping-Target (z. B. Healthchecks / Uptime-Dienst) schlägt an, sobald der `Watchdog` ausbleibt.
2. **Entkopplung des Monitoring-Hosts:** Mittelfristig Prometheus/Alertmanager auf eine unabhängige Hardware (z. B. `pve-ai`, Raspberry Pi oder kleinen separaten Host) auslagern, damit `pve-core`-Ausfälle zuverlässig erkannt und gemeldet werden.
