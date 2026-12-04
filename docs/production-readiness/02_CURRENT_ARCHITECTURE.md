# 02 · Arhitectura actuală

## Rezumat

```text
Browser client
  ├─ HTTPS: Cloudflare → Hostinger Caddy → Tailscale relay → Rig 2 Flask/Gunicorn
  ├─ WebRTC media: browser ↔ guest/rig prin UDP direct; STUN/TURN separat
  └─ Input: DataChannel SCTP → guest → proces joc verificat

Rig 2
  ├─ control plane public/privat
  ├─ PostgreSQL 16 pe socket UNIX
  ├─ commerce/access mailers
  ├─ 5 × VM Windows warm, RTX 4090 VFIO
  └─ profile store LUKS2 + Save Vault

Rig 1 / Rig 3 / Rig 4
  ├─ 4 / 5 / 5 × VM Windows warm
  ├─ worker dedicat per GPU
  ├─ profile replication prin SSH/Tailscale
  └─ media direct prin IP/port propriu
```

## Source of truth

Există trei surse care trebuie reconciliate înainte de orice implementare:

| Sursă | Rol | Problemă |
|---|---|---|
| `cloudgaming-v2` | dezvoltare, teste, player, worker Windows, release-uri | commit `da7173f`, tag r5 |
| `private-cloud-gaming` | control plane public/privat, bază de date, plăți, ingress | commit `1540d9e`, tag r5 |
| `/opt/cloudgaming-windows-all-20261204T2205Z` | runtime canary pe Rig 2 `warm01` | 601 fișiere, SHA-256 verificat |

Control plane-ul public şi intern a fost reîncărcat din `1540d9e`. Slotul
canary Rig 2 `warm01` rulează pachetul construit din `74005ea`. Celelalte 18
VM-uri rulează în continuare pachetul anterior `20261204T2036Z`; trecerea lor
este blocată de autentificarea SSH către Rig 1, 3 şi 4.

## Componente și fluxuri

| Componentă | Rol | Stare | Dependențe | Dacă pică | Detecție actuală | Recuperare |
|---|---|---|---|---|---|---|
| Cloudflare | DNS, TLS public, proxy | `VERIFIED` | DNS, Hostinger | domeniul indisponibil | extern/manual | configurare DNS/Cloudflare |
| Hostinger Caddy | ingress HTTPS, relay Tailscale | `VERIFIED` | VPS, Tailscale, Rig 2 | web și signaling indisponibile | systemd/loguri manuale | restart serviciu, rollback Caddy |
| Flask public | conturi, catalog, wallet, API | `VERIFIED` | PostgreSQL, Rig 2 | tot control plane-ul web | `/health`, systemd | restart Gunicorn |
| Gateway streaming | ticket, grant, proxy signaling | `VERIFIED` | Flask, PostgreSQL, worker | sesiune nouă/reluare indisponibilă | loguri, heartbeat parțial | restart controlat |
| PostgreSQL 16 | ledger, sesiuni, rezervări, audit | `VERIFIED` | disc local, proces | platformă complet indisponibilă | `/health` | backup/restore manual |
| Commerce worker | Revolut, SmartBill, email | `VERIFIED` simulat + 1 tranzacție live | PostgreSQL, provideri VPS, SMTP | plăți/facturi întârziate | loguri, dashboard | retry/REVIEW manual |
| Access mailer | notifică administratorul | `VERIFIED` | SMTP Gmail | aprobări neobservate; **lipsă email client** | coadă DB | backoff |
| Windows catalog worker | GPU→VM warm, lease, media, cleanup | `PARTIAL` | QEMU, QGA, LUKS, Pearl, controller | GPU/slot indisponibil | heartbeat slot 15 s | restart systemd, reconciliere manuală |
| QEMU/KVM | VM Windows izolată | `VERIFIED` | KVM, OVMF, TPM, VFIO | acel slot cade | proces/systemd/QMP | cleanup/restart per VM |
| GPU VFIO | placă dedicată sesiunii | `PARTIAL` | IOMMU, BIOS/PCIe, driver | VM fără GPU/artefacte | QGA guest, host manual | rebind + verificare |
| Profile LUKS | profil portabil per cont | `VERIFIED` | loop device, key, profile volume | sesiunea contului nu pornește | attach/detach receipts | remount/reconcile |
| Save Vault | salvări GTA versionate | `PARTIAL` | PostgreSQL, filesystem, QGA | risc pierdere progres | checksum/status | restore/conflict handling |
| GStreamer sender | captură WGC/DXGI + NVENC + RTP | `VERIFIED` pe scenarii | GPU/NVENC, guest scripts | lipsă imagine/audio | browser stats, logs | revoke/retry |
| Browser player | WebRTC, fullscreen, input, timer | `VERIFIED` pe scenarii | signaling, UDP, guest | client blocat | UI status | reconnect/new generation |
| SMTP | verificare, resetare, facturi, admin | `PARTIAL` | Gmail, credential file | emailuri nu pleacă | cozi/loguri | backoff manual |
| Revolut | checkout | `VERIFIED` în cod + o comandă live | VPS, webhook | checkout indisponibil | order states | reconcile |
| SmartBill | facturare GAM | `VERIFIED` în cod + o factură live | VPS | factura în REVIEW | dashboard | reconciliere manuală |

## Starea live observată

- Rig 2 rulează 5 VM-uri Windows warm, câte 8 vCPU și 16 GiB.
- Toate 19 plăci sunt legate la VM-uri warm. Slotul Rig 2 `warm01` folosește
  pachetul `20261204T2205Z`; celelalte sloturi folosesc `20261204T2036Z`.
- Catalogul intern are 19 sloturi Windows `idle`, cu heartbeat proaspăt și ambele AppID-uri.
- Nu există sesiune activă sau rezervare la momentul auditului.
- Baza are 160 conturi: 153 istorice plus 7 sintetice; 11 sunt `APPROVED` și
  149 `PENDING`.
- Baza conține 391 sesiuni, inclusiv testele sintetice; toate VM-urile erau
  `idle` și nu exista sesiune activă la finalul auditului.
- Serviciul legacy `pcg-rig-worker` primește HTTP 403 la advertisement.
- `/health` răspunde 200; endpoint-urile anonime sensibile răspund 401/404.

## Single points of failure

1. Un singur control plane Flask/PostgreSQL pe Rig 2.
2. Un singur VPS ingress Hostinger.
3. Un singur link internet pentru Rig 1–3, care împart aceeași adresă publică.
4. Stocarea profilelor și Save Vault pe un singur host.
5. Lipsa unui al doilea control plane sau standby PostgreSQL.
6. Lipsa N+1: un rig reprezintă 21–26% din capacitate.
7. Monitorul Hostinger este independent; monitorul secundar de pe Rig 4 este
   indisponibil cât timp nodul rămâne offline.
8. Lipsa unui deployment și backup automat verificat.
9. Lipsa Redis nu produce dependență separată, dar nici nu există un rate limiter/cache distribuit.

## Interacțiuni critice

- Aprobarea contului și dreptul de a rula jocul sunt implementate separat; aprobarea nu este suficientă astăzi.
- Workerul raportează slot `idle` după ce Pearl confirmă un share, nu după un test media/audio/input.
- Guestul poate avea GPU, dar hostul nu mai vede telemetria lui în `nvidia-smi`; inventarul păstrează valoarea anterioară.
- Session cleanup blochează re-admiterea până când salvarea și profilul sunt confirmate.
- Media directă ocolește VPS-ul; un ingress web sănătos nu demonstrează că UDP media funcționează.
- Un restart al control plane-ului nu trebuie să oprească QEMU, dar niciun chaos test recent nu demonstrează reconcilierea completă.
