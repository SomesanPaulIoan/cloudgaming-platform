# 08 · Fiabilitate, self-healing și recuperare

## Verificare după deployment — 2026-12-04

- Workerii au fost opriți și porniți simultan pentru toate cele 19 VM-uri de
  cinci ori.
- Ciclurile 4 și 5 au readus fiecare 19/19 heartbeat-uri proaspete.
- GPU-ul de boot Rig 1 a fost recuperat fără reboot de rig, după păstrarea
  excepției `allow_boot_gpu` în jurnalul VFIO.
- Minerul nu mai scoate slotul din capacitate cât timp așteaptă un share;
  următorul lease îl quiescează înainte de atașarea profilului.
- Emailul de alertă `TEST` a fost livrat; deduplicarea și recovery notification
  au teste automate.
- Monitorul extern rulează pe Hostinger, verifică la fiecare minut
  `https://cloudgaming.ro/health` și certificatul HTTPS; self-testul SMTP a
  ieșit cu succes și a fost marcat `TEST`.
- Backup-ul PostgreSQL și configurațiile sensibile sunt criptate GPG și
  copiate pe Hostinger la fiecare oră, cu retenție de 30 zile.
- Restaurarea din copia off-host a fost verificată într-o bază izolată:
  160 conturi, 412 sesiuni, 108 intrări ledger, 66 incidente și 118
  notificări au fost restaurate.

## Verdict

Platforma are incident manager persistat, alertare deduplicată și backup
off-host criptat. Rezerva N+1 nu este obligatorie; riscul este asumat explicit.

## Ce există

| Mecanism | Stare |
|---|---|
| systemd restart pentru workeri HTTP și Windows | `VERIFIED`, bounded parțial |
| `StartLimitBurst=5`, interval 300 s pentru workerii Windows | `VERIFIED` |
| QEMU `sandbox=on` și fără display local | `VERIFIED` |
| QGA/QMP private channels | `VERIFIED` |
| cleanup blocat la salvare/profil incert | `VERIFIED` în cod și teste |
| reconectare 5 min | `VERIFIED` |
| revocare media la stop | `VERIFIED` |
| reconciliere ledger idempotentă | `VERIFIED` |
| worker advertisement cu heartbeat 15 s | `VERIFIED` |
| session reap la expirare/deconectare | `VERIFIED` în teste |
| backup local și off-host criptat | `VERIFIED` |
| alertare critică cu dedup și recovery | `VERIFIED` |
| restaurare off-host | `VERIFIED` |
| chaos testing | `NOT TESTED` |

## Stare observată

- Toate cele cinci unități warm de pe Rig 2 aveau `NRestarts=2` și rulau de ~17 minute.
- Workerul legacy are 403 la advertisement.
- Hardware-ul a trecut `qemu-img check`; discurile au raportat SMART `PASSED`.
- Nu existau sesiuni active, dar workerii warm și minerii erau active.
- `private-cloud-gaming-inventory.timer` rulează la minut. În VFIO, colectorul nu vede GPU-urile și păstrează ultima telemetrie.

## Mașini de stări propuse

### GPU

```text
AVAILABLE → RESERVED → PREPARING → IN_USE → RECOVERING → AVAILABLE
     │          │           │          │           │
     └──────────┴───────────┴──────────┴────→ DEGRADED
                                                  │
                                    ┌─────────────┴─────────────┐
                                    ↓                           ↓
                                MAINTENANCE                 QUARANTINED
                                    │                           │
                                    └──── verificare OK ────────┘
                                                OFFLINE (dacă nu revine)
```

Reguli:

- `IN_USE` nu poate fi eliberat fără cleanup confirmat.
- `UNKNOWN`/stare incertă se tratează ca indisponibil, niciodată ca AVAILABLE.
- `QUARANTINED` necesită verificare hardware și un incident închis de administrator.
- Un GPU cu Xid, AER repetat, link degradat sau temperatură peste prag nu intră automat în pool.

### VM

```text
STOPPED → PREPARING → BOOTING → AGENT_READY → GAME_READY → IN_USE
                                               │             │
                                               └→ DEGRADED ←─┘
                                                     │
                                                 RECOVERING
                                                     │
                                      ┌──────────────┴──────────────┐
                                      ↓                             ↓
                                   IDLE_OK                       QUARANTINED
```

VM-ul nu se repornește mai mult de o încercare automată odată. A doua eroare în 15 minute → `DEGRADED`, apoi `QUARANTINED`.

## Detecție și recuperare

| Eveniment | Detectare propusă | Acțiune sigură | Escaladare |
|---|---|---|---|
| Agent deconectat | heartbeat > 20 s | slot indisponibil, păstrează leasele | warning 60 s, critical 5 min |
| Rig offline | 3 missed heartbeats | oprește admiterea rigului | critical; nu reboota automat |
| GPU dispărut | QGA + QMP/PCIe + worker | izolează slotul, păstrează VM pentru diagnoză | critical |
| GPU blocat | no frame + NVENC idle | revocă media, retry cleanup o dată | critical |
| GPU Xid | kernel journal + NVML | `QUARANTINED` | critical |
| AER repetat | kernel counter/rate | `DEGRADED`, oprește admiterea | warning→critical |
| VM blocată | QMP/QGA timeout | stop per VM, nu per rig | critical dacă lease activ |
| Windows neresponsiv | QGA timeout 3× | snapshot sigur/cleanup, nu force dacă salvare incertă | critical |
| Steam blocat | process/window timeout | retry bounded, apoi cleanup | error |
| Joc nu pornește | no window/frame | retry 1× pe hardware echivalent | critical dacă rezervare |
| Joc închis | process disappeared | păstrează input/media, marchează `DEGRADED` | warning |
| Encoder blocat | FPS encoder 0 > 10 s | reinit encoder; fallback controlat | error |
| Fără imagine | no frames > 10 s | revocă media, new generation | critical |
| Fără audio | audio RTP 0 | nu taxează; reconnect/new profile | warning |
| Fără input | input ACK missing > 5 s | revocă pointer lock, retry channel | critical |
| WebRTC întrerupt | connection state | fereastră 5 min reconnect | warning |
| Degradare severă | P95 latency/fps/jitter | limitează calitatea sau mută sesiunea | error |
| Sesiune backend fără client | last_seen/reaper | STOPPING după grace | warning |
| GPU ocupat eronat | reconcile DB vs QMP/QGA | păstrează fenced până la dovadă | critical |
| GPU alocat de două ori | unique DB + audit worker | oprește admiterea, investighează | critical |
| PostgreSQL indisponibil | health external | backend degraded, nu porni sesiuni noi | critical |
| Redis indisponibil | N/A | nu există Redis; rate limiter-ul este în PostgreSQL | — |
| Disk full | predictiv + threshold | nu deschide lease noi; cleanup | critical |
| Certificat aproape de expirare | probe extern | renew/rollback ingress | warning 30 zile |
| Backup eșuat | worker backup | retry; alertă după 2 eșecuri | critical |
| Save sync eșuat | Vault receipt | fereastră slot; nu re-admite | critical |

## Retry și circuit breaking

Valori propuse:

- worker heartbeat: 5 s;
- lease health: 15 s;
- recovery attempt 1: după 30 s;
- recovery attempt 2: după 120 s;
- circuit breaker: 3 eșecuri în 30 min → `QUARANTINED`;
- cooldown GPU: minimum 15 min;
- cooldown VM: minimum 10 min;
- alert dedup: 15 min per `component + incident_class`;
- escalation: 15 min critical, 60 min warning persistent;
- alert repeat: maximum 4 pe oră;
- no auto-reboot during active session.

## Alertare email

Cerința obligatorie:

- destinatar: `paul.somesan02@gmail.com`;
- subiect: `Eroare critica la cloudgaming.ro {descriere}`;
- incident ID, timp UTC, severitate, rig, GPU, VM, cause, impact, users/sessions afectate fără PII inutil, capacitate pierdută, acțiuni, retry count, stare, recomandare, link admin;
- email de rezolvare;
- dedup și grouping;
- istoric incidente;
- monitor extern independent.

Starea actuală: incident managerul, deduplicarea, corelarea, reminderele și
notificările de recuperare sunt implementate. Monitorul Hostinger rulează
independent de backendul principal.

Arhitectură propusă:

1. Un `incident-collector` pe fiecare host trimite heartbeat-uri semnate către un VPS independent.
2. Un `alert-dispatcher` pe VPS păstrează incidente, dedup, rate limit, retry și email.
3. Un al doilea monitor extern verifică Cloudflare, domeniul, origin, PostgreSQL și ultimul heartbeat al fiecărui rig.
4. Dacă backend-ul principal e indisponibil, monitorul independent trimite direct alerta.
5. Toate secretele sunt în systemd credentials/secret store.

## Backup și disaster recovery

### Stare curentă

- Dump-ul PostgreSQL, configurațiile workerilor și unitatea systemd sunt
  împachetate, criptate cu cheia publică GPG de backup și trimise pe Hostinger.
- Cheia privată GPG rămâne pe hostul extern, root-only, protejată cu
  passphrase; Rig 2 primește numai cheia publică.
- Timerul `cloudgaming-offhost-backup.timer` rulează orar, persistent.
- Mailerul deschide un incident `BACKUP_FAILURE` dacă heartbeat-ul de backup
  lipsește mai mult de 90 minute și îl închide după succese consecutive.
- Profilurile LUKS/Steam, Save Vault și recuperarea cheii LUKS rămân fără
  backup off-host independent.

### Obiective propuse

| Dată | RPO | RTO | Off-site |
|---|---:|---:|---|
| Conturi, ledger, comenzi, facturi | ≤ 5 min | ≤ 30 min | PostgreSQL WAL + dump criptat |
| Configurații control plane | ≤ 15 min | ≤ 30 min | Git + secret snapshot |
| Profile Steam/Rockstar | ≤ 30 min | ≤ 2 h | volum criptat incremental |
| Save Vault | ≤ 15 min | ≤ 1 h | object storage versionat |
| Imagini golden/games | ≤ 24 h | ≤ 4 h | re-download/replicate verificat |

RPO zero nu este promis. Progresul nesalvat în joc poate fi pierdut.

### Cerințe de backup

- backup zilnic complet + WAL continuu;
- retenție 7 zile / 4 săptămâni / 12 luni;
- criptare în tranzit și la repaus;
- obiect store cu versionare și immutable lock;
- restore lunar automat într-un host izolat;
- dovadă de checksum și număr de conturi/ledger/sesiuni;
- test de rotire a cheilor LUKS;
- document de pierdere parțială/defectare SSD.

## Deployment și rollback

- Release-ul Windows este imuabil și hash-verified.
- Control plane-ul live nu este versionat Git.
- Deploy-urile folosesc copii de fișiere și HUP/restart; nu există canary, rolling deploy sau feature gate unificat.
- Nu s-a testat deployment în timpul sesiunilor.
- Migrările au preflight și rollback, dar nu toate au fost executate pe un restore real.

Necesar:

- CI cu teste complete;
- artefact semnat și SBOM;
- deployment canary pe un slot;
- drain per GPU, nu per platformă;
- compatibility window pentru worker/controller;
- rollback automat la health regression;
- release notes și schema migration plan.

## Chaos testing propus

Se execută separat, după aprobare:

1. GPU disappear într-o VM.
2. VM freeze.
3. rig offline.
4. backend restart.
5. worker restart.
6. DB unavailable.
7. Redis unavailable — N/A până există Redis.
8. client internet drop.
9. infrastructure internet drop.
10. Steam timeout.
11. disk full.
12. duplicate payment.
13. monitoring failure.
14. certificate near expiry.
15. simultaneous multi-rig incident.

Nu se acceptă recuperarea dacă un GPU este readmis fără verificare guest, media, salvare și miner.
