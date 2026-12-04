# 15 · Launch day runbook

## Scop

Procedură propusă pentru deschiderea controlată, monitorizare, incidente, comunicare și rollback. Nu se execută în prezent.

## Roluri

| Rol | Responsabilitate |
|---|---|
| Launch commander | decizie GO/PAUSE/ROLLBACK |
| Control-plane owner | Flask, gateway, PostgreSQL |
| Fleet owner | GPU, VM, QEMU, agent |
| Network owner | Cloudflare, Hostinger, DNS, UDP/TURN |
| Payments owner | Revolut, SmartBill, reconciliere |
| Security owner | acces, incidente, revocare |
| Support lead | utilizatori, email, compensații |
| Scribe | timeline, decizii, dovezi |

O singură persoană poate cumula roluri numai dacă există o a doua persoană independentă pentru rollback și suport.

## T−7 zile

- [ ] toate launch gates din scorecard trecute;
- [ ] 7 zile fără P0;
- [ ] backup complet + restore în mediu izolat;
- [ ] test DNS/TLS/Cloudflare/Cloudflare challenge;
- [ ] test email verificare, aprobare, factură, alertă și rezolvare;
- [ ] test plăți sandbox și reconciliere provider;
- [ ] license dossier semnat;
- [ ] admission control calculat din capacitatea sănătoasă curentă;
- [ ] waitlist tested;
- [ ] refund/compensation tested;
- [ ] runbook de rollback aprobat;
- [ ] release tagged + SBOM + SHA.

## T−1 zi

```text
verify release hash
verify DB schema and migration state
verify last backup + checksum
verify LUKS open and profile replication
verify 19/19 slots healthy or explicit commercial cap
verify all worker heartbeats
verify no active/blocked cleanup
verify alert email and external probe
verify certificate >30 days
verify disk >20% free
verify queue empty
verify checkout acceptance state
```

Nu se fac rebooturi sau upgrade-uri în T−1 dacă nu sunt necesare pentru un P0.

## T0 · fereastră de deschidere

### 1. Mod mentenanță

- pornirea cu checkout dezactivat;
- admiterea nouă limitată;
- status public „Pregătim deschiderea”.

### 2. Smoke read-only

- `/health`;
- homepage;
- register page;
- login page;
- anonymous API rejection;
- cert and headers;
- admin access;
- mail queue;
- alert test to owner.

### 3. Canary intern

Cohortă: 5 conturi interne aprobate.

Ordine:

1. login;
2. catalog;
3. Joacă acum 30 min;
4. Steam/login dacă e necesar;
5. game frame;
6. input;
7. audio;
8. stop;
9. save;
10. cleanup;
11. slot readmit;
12. compensare dry-run.

Toate 5 trebuie să treacă înainte de creșterea cohortei.

### 4. Cohorte publice

| Cohortă | Utilizatori | Sesiuni simultane max | Observație |
|---|---:|---:|---:|
| A | 10 | 5 | 30 min |
| B | 25 | 10 | 60 min |
| C | 50 | 15 | 2 h |
| D | 100 | 18 | fereastră următoare |

Nu se sare peste o cohortă. Creșterea se face numai după toate criteriile.

### 5. Deschidere comercială

- activează checkout;
- activează waitlist;
- activează notificarea de aprobare;
- păstrează capacitatea integrală pentru GPU-urile sănătoase;
- confirmă public status green.

## Dashboard minute-by-minute

### Fleet

- worker online/offline;
- GPU telemetry per guest;
- temperature/power/PCIe;
- Xid/AER;
- VM state;
- slot state;
- Pearl share;
- free disk;
- backup age.

### Gaming

- requests/min;
- READY/min;
- success rate;
- startup P50/P95;
- active sessions;
- timeout;
- cleanup;
- queue length + ETA;
- reconnect rate;
- encoder/frame/audio/input health.

### Business

- approved accounts;
- paid/failed/pending orders;
- credit without invoice;
- invoice/email REVIEW;
- sold hours;
- concurrent purchased capacity;
- compensation claims.

### Security

- auth 401/403/429;
- admin actions;
- worker 401/403;
- webhook invalid signatures;
- WAF/Cloudflare;
- exposed ports;
- cert expiry.

## Praguri de pauză

| Condiție | Acțiune |
|---|---|
| Success rate <99% în 15 min | PAUSE new sessions |
| P95 startup >150 s în 15 min | PAUSE și RCA |
| Queue >25% din cerere timp de 15 min | PAUSE sales |
| Worker offline >2 min | scoate rigul din pool |
| 2 cleanup >10 min | oprește sloturile afectate |
| P95 input→display >150 ms în 10 min | limitează cohorta/calitate |
| Packet loss >1% în 10 min | PAUSE media pentru cohortă |
| Xid/AER nou | QUARANTINE GPU |
| DB unavailable | ALL STOP, checkout off |
| Redis N/A | nu există |
| disk <15% | stop new leases |
| cert <14 zile | block și renew |
| backup >24h | stop schema changes |
| duplicate credit / negative ledger | checkout off + incident critical |
| cross-user leak | SECURITY STOP |

## Severități

| Severitate | Exemplu | Răspuns |
|---|---|---|
| CRITICAL | cross-user, DB down, toate rigurile down, plată dublă | paginație, checkout off |
| ERROR | un rig, VM blocată, factură REVIEW | răspuns 15 min |
| WARNING | GPU x8, temp, retry, waitlist growth | triage 60 min |
| INFO | deploy, approve batch, resolved | audit |

## Email de alertă

Subiect:

```text
Eroare critica la cloudgaming.ro {descrierea problemei}
```

Conținut:

- incident ID;
- UTC time;
- severity;
- rig/GPU/VM;
- descriere;
- suspected cause;
- affected sessions/users count, fără date inutile;
- commercial capacity lost;
- automated actions;
- retry number;
- current state;
- recommended action;
- dashboard link.

La rezolvare:

```text
Rezolvat: Eroare critica la cloudgaming.ro {descrierea problemei}
```

## Comunicare cu clienții

### Degradare

> Lucrăm la o problemă care afectează temporar pornirea unor sesiuni. Serviciul rămâne disponibil pentru sistemele sănătoase. Nu vei fi taxat pentru timpul pierdut din cauza acestei probleme.

### Incident major

> Întâmpinăm o întrerupere tehnică. Am oprit temporar pornirile noi și investigăm. Timpul afectat va fi restituit automat, iar echipa lucrează la restabilire.

### Rezolvat

> Sistemele au revenit la starea normală. Verificăm reconcilierea și compensațiile. Îți mulțumim pentru răbdare.

Nu se promite un ETA nerealist. Mesajele sunt actualizate la fiecare 30–60 min pe incident.

## Rollback

### Cod

- oprește checkout/admitere;
- drenează doar componenta afectată;
- restaurează artefactul anterior byte-for-byte;
- compară hash;
- rulează smoke;
- reactivează incremental.

### Schema

- nu se face restore de DB dacă datele noi sunt valide;
- rollback logic numai cu migrația proiectată;
- dacă integritatea ledgerului e incertă, checkout off și investigație.

### Rig

- nu se repornește rigul dacă VM-ul e izolat;
- se păstrează lease-ul dacă cleanup/save e incert;
- se face `QUARANTINE` și se continuă pe celelalte VM-uri.

### Media

- revocă tokenul/generația;
- retry direct UDP;
- fallback TURN;
- dacă ambele eșuează, păstrează sesiunea în reconnect grace;
- nu taxa incidentul.

## T+24h, T+72h

### T+24h

- export KPI;
- review toate P1;
- reconcile payments/invoices;
- verify backup;
- random 10 profiles A/B separation if approved legal/security test;
- review queues and complaints.

### T+72h

- verifică istoricul de uptime și incidente acumulat prin monitorizarea
  permanentă; acest interval nu blochează continuarea implementării;
- report success rate, P50/P95 startup;
- frame/latency/jitter/loss;
- capacity utilization;
- incidents/MTTR;
- credits/refunds;
- support tickets;
- go/continue/pause.

## Abort criteria

- orice cross-user access;
- DB corruption;
- duplicate financial ledger;
- failure to restore in promised window;
- alerting unavailable during incident;
- policy/legal stop;
- success rate below gate for >30 min;
- două sau mai multe riguri indisponibile fără procedură validă de reducere și compensare.

Lansarea se oprește și se revine la modul aprobat manual, fără vânzări noi, până la rezolvare.
