# 03 – Ingress, Split-DNS & Let's Encrypt DNS-01

Interne HTTPS-Terminierung ohne Port-Forwarding und ohne eigene Root-CA durch Kombination von **Pi-hole v6** (`pihole`, `192.0.2.50`) und **Caddy** (`caddy`, `192.0.2.51`).

## Architektur: Split-DNS + DNS-01

1. **Lokale Namensauflösung (Pi-hole):** Interne Clients fragen Pi-hole (`192.0.2.50`) an. Über `dns.hosts` in `/etc/pihole/pihole.toml` zeigen die expliziten FQDNs (`vault`, `paperless`, `grafana`) direkt auf den internen Caddy-Host (`192.0.2.51`).
2. **Öffentlich vertrauenswürdiges TLS (Caddy + Cloudflare DNS-01):** Caddy (mit `dns.providers.cloudflare`-Modul) bezieht gültige Let's-Encrypt-Zertifikate per DNS-01-Challenge über ein auf `Zone:DNS:Edit` eingeschränktes API-Token. Weder Port-Freigaben am Router noch das Ausrollen eigener Zertifikate auf Endgeräten sind nötig.
3. **DRY-Routing & Härtung per Caddy-Snippets:** Globaler Block bindet die Admin-API explizit an `localhost:2019`. Alle Routen importieren zentral `(cloudflare_tls)` sowie `(security_headers)` (`HSTS`, `nosniff`, `Referrer-Policy`, `X-Frame-Options`, `-Server`) und reichen `X-Real-IP` sauber an die Backends (`192.0.2.52`, `192.0.2.53`, `192.0.2.60`) weiter.
4. **Vaultwarden `/admin`-Schutz:** Die Route `/admin*` auf `vault.homelab.example.com` wird im Standard mit HTTP `403` geblockt (bei Bedarf gezielt per VPN-/IP-Allowlist oder temporär freigeben).

## Enthaltene Dateien

| Datei | Zielpfad | Zweck |
|---|---|---|
| `caddy/Caddyfile` | `/etc/caddy/Caddyfile` | Global-Block, DNS-01- & Security-Header-Snippets, `/admin`-Block & Reverse-Proxy-Routen |
| `caddy/override.conf` | `/etc/systemd/system/caddy.service.d/override.conf` | Entkoppelt `CLOUDFLARE_API_TOKEN` über `EnvironmentFile` |
| `caddy/cloudflare.env.example` | `/etc/caddy/cloudflare.env` | Token-Vorlage (`chmod 440`, `chown root:caddy`) |
| `pihole/pihole-split-dns.toml.example` | `/etc/pihole/pihole.toml` (Auszug) | Relevante Split-DNS- & Conditional-Forwarding-Sektionen für Pi-hole v6 |

## Validierung & Betrieb

```bash
# Caddy: Syntax prüfen, DNS-Modul verifizieren & ohne Downtime neu laden
caddy validate --config /etc/caddy/Caddyfile
caddy list-modules | grep cloudflare
systemctl reload caddy

# Pi-hole: Split-DNS testen
dig @192.0.2.50 vault.homelab.example.com +short
```

## Security- & Betriebshinweise

- **Interner HTTP-Hop (Transparenz):** Caddy terminiert TLS am Reverse Proxy und spricht zu lokalen Backends (`192.0.2.52:8000`, `192.0.2.53:8000`, `192.0.2.60:3000`) im Standard per unverschlüsseltem HTTP. Im flachen `192.0.2.0/24`-LAN sollte der Zugriff auf die Backend-Ports per Host-/Proxmox-Firewall auf `192.0.2.51` beschränkt werden. Ausbaustufe: VLAN-Segmentierung oder End-to-End-TLS/mTLS (siehe [Architektur-Ausbaustufen](../README.md#architektur-ausbaustufen-zielbild)).
- **Conditional-Forwarding-Loop vermeiden:** `revServers` in `pihole-split-dns.toml.example` darf nur aktiviert bleiben, wenn der Router (`192.0.2.1`) Pi-hole (`192.0.2.50`) lediglich per DHCP Option 6 an Clients verteilt und selbst **einen externen Upstream-DNS** nutzt — sonst entsteht eine Endlos-DNS-Schleife.

> [!IMPORTANT]
> `/etc/caddy/cloudflare.env`, private Zertifikatsschlüssel unter `/var/lib/caddy/.local/share/caddy/` sowie Passwort-Hashes aus `/etc/pihole/pihole.toml` niemals in Git committen.
