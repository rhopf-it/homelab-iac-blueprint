# 03 – Ingress, Split-DNS & Let's Encrypt DNS-01

Interne HTTPS-Terminierung ohne Port-Forwarding und ohne eigene Root-CA durch Kombination von **Pi-hole v6** (`pihole`, `192.0.2.50`) und **Caddy** (`caddy`, `192.0.2.51`).

## Architektur: Split-DNS + DNS-01

1. **Lokale Namensauflösung (Pi-hole):** Interne Clients fragen Pi-hole (`192.0.2.50`) an. Über `dns.hosts` in `/etc/pihole/pihole.toml` zeigen interne FQDNs (`vault`, `paperless`, `grafana`) direkt auf den internen Caddy-Host (`192.0.2.51`).
2. **Öffentlich vertrauenswürdiges TLS (Caddy + Cloudflare DNS-01):** Caddy (mit `dns.providers.cloudflare`-Modul) bezieht gültige Let's-Encrypt-Zertifikate per DNS-01-Challenge über ein auf `Zone:DNS:Edit` eingeschränktes API-Token. Weder Port-Freigaben am Router noch das Ausrollen eigener Zertifikate auf Endgeräten sind nötig.
3. **DRY-Routing per Caddy-Snippet:** Alle Routen importieren zentral `(cloudflare_tls)` und reichen `X-Real-IP` sauber an die Backends (`192.0.2.52`, `192.0.2.53`, `192.0.2.60`) weiter.

## Enthaltene Dateien

| Datei | Zielpfad | Zweck |
|---|---|---|
| `caddy/Caddyfile` | `/etc/caddy/Caddyfile` | Zentrales DNS-01-Snippet & Reverse-Proxy-Routen |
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

> [!IMPORTANT]
> `/etc/caddy/cloudflare.env`, private Zertifikatsschlüssel unter `/var/lib/caddy/.local/share/caddy/` sowie Passwort-Hashes aus `/etc/pihole/pihole.toml` niemals in Git committen.
