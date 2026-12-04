# 14 · Plan de implementare

## Stare execuție — 2026-12-04

Următoarele faze au fost implementate și activate controlat:

- acces fail-closed și aprobare bulk;
- capacitate dinamică pentru toate cele 19 GPU-uri;
- waitlist, rezervări și protecția overlap-ului;
- incidente, email de alertă și email de aprobare;
- compensare automată de 60 minute, inclusiv 5 utilizatori/incident;
- recovery VFIO pentru GPU-ul de boot aprobat;
- cinci cicluri simultane de pornire/oprire pentru 19 VM-uri;
- UI premium fără copy pilot.

Rămân secvențiale înainte de GO:

1. test WAN extern pe release-ul curent;
2. A→B→A pe hardware;
3. backup criptat off-host + restore;
4. monitor extern independent;
5. fereastra de 19 sesiuni simultane;
6. validare juridică și licențe.

## Principii

- Nu rescrie platforma. Consolidează contractele existente.
- Source of truth unic pentru cote, acces, capacity și incidente.
- Orice migrare are preflight, backup, restore test și rollback.
- Orice recovery este bounded, idempotent și fail-closed.
- Fiecare etapă se încheie cu dovadă automată, nu cu verdict manual.

## Faze și dependențe

| Fază | Livrabil | Durată estimată | Paralel cu |
|---|---|---:|---|
| 0 | Freeze, sursă, release baseline, P0 confirmat | 1 săpt. | legal |
| 1 | Acces aprobat, copy pilot removal, rate limit | 2–3 săpt. | backup |
| 2 | Stabilitate startup/cleanup, test suite, CI | 3–6 săpt. | security |
| 3 | Alerting, incidente, backup, DR | 3–5 săpt. | access |
| 4 | Izolare Windows și security hardening | 3–5 săpt. | backup |
| 5 | Capacity, waitlist și rezervări | 3–5 săpt. | compensation |
| 6 | Compensare, refund, reconciliere | 2–4 săpt. | capacity |
| 7 | Performance, loading screens, UI | 3–5 săpt. | ops |
| 8 | Full QA, load, chaos, DR | 3–5 săpt. | legal |
| 9 | Canary intern și hipercare | 2–4 săpt. | documentație |

Calendar realist cu 3–5 ingineri: **12–18 săptămâni**. Licențele și avocatul pot prelungi independent.

## Registru P0

| ID | Titlu | Dovezi | Componente | Soluție | Efort | Dependențe | Acceptare | Riscuri / rollback |
|---|---|---|---|---|---|---|---|---|
| P0-01 | Acces complet după aprobare | env allowlist `1,157` | app, customer stream, env, DB | eliminare allowlist; gate pe `accounts.status=ACTIVE` | 1–2 săpt. | migrare status | cont nou aprobat vede toate jocurile și poate porni | rollback fails closed; păstrează aprobările |
| P0-02 | Model aprobare fail-closed | 148/153 fără request | auth, migration, admin | status explicit și migrare legacy | 1–2 săpt. | backup DB | cont fără APPROVED primește 403 | rollback fără a reactiva conturi incerte |
| P0-03 | Email aprobare user | mailer notifică admin | mailer, queue, templates | outbox și eveniment `APPROVED` | 1–2 săpt. | SMTP | email primit și auditat, fără dublare | queue păstrată |
| P0-04 | Bulk approval și filtre | UI individual | admin UI, API | selecție multiplă, filtre, paginare, audit | 1–2 săpt. | P0-02 | 50 aprobări în <5 min, idempotent | rollback UI, DB audit păstrat |
| P0-05 | Rate limit login global | 60/5 min global | app, DB | per account/IP + global 1000/min | 0,5–1 săpt. | rate store | 200 loginuri legitimate fără 429 | config disable fail-closed |
| P0-06 | Startup ≥99% | 42/177 READY | worker, Steam, cleanup, scheduler | RCA, staged readiness, retries, quarantine | 3–6 săpt. | hardware QA | P0 matrix + 99% în soak | release-per-slot |
| P0-07 | Waitlist + ETA | absent | DB, API, UI, notifier | coadă fair, ETA, offer TTL, notification | 3–4 săpt. | capacity model | 100 simulări corecte, fără double allocation | feature flag off |
| P0-08 | Rezervări active | GTA returns 409 | scheduling, UI | deschidere după acceptarea Windows | 1–2 săpt. | P0-06 | booking→VM→cleanup 100% | rollback route |
| P0-09 | Capacity admission dinamic | zero rezervă; risc asumat de fondator | capacity, scheduler, UI | capacitate 19→14 automat, rezervări/waitlist reconciliate | 2–3 săpt. | health state | rig loss reflectat imediat; GPU sănătos readmis | feature flag; fără plafon artificial |
| P0-10 | Incident email | absent | collector, VPS, email | incident DB, dedup, severity, resolved | 2–3 săpt. | VPS | email pentru 5 scenarii + dead-man | queue persistă |
| P0-11 | Backup/DR | ad-hoc local | DB, LUKS, Vault | WAL, off-site, encrypted, restore | 2–3 săpt. | storage | restore drill RPO/RTO | păstrează backupurile vechi |
| P0-12 | AppLocker/isolation | script neintegrat | Windows image, guest, policy | policy semnată, apply at boot, test A-B-A | 3–5 săpt. | hardware window | zero leak pe 2 riguri | golden rollback |
| P0-13 | Pilot copy removal | live strings | templates, meta, API text | copy inventory + tests | 0,5 săpt. | none | grep public=0 | revert copy |
| P0-14 | Legal/licensing | pending | catalogs, contracts | dossier per title + lawyer | extern | Microsoft/NVIDIA/Steam/publisheri | signed evidence | catalog hide |
| P0-15 | Versionare/CI | private no commits | both repos, release | initial commit, tag, CI, SBOM, signed artifact | 2–3 săpt. | security | same commit deployed/tested | prior artifact |
| P0-16 | Test suite green | 25 fail/18 error | tests, CI | isolation fixtures, fix contracts, thresholds | 2–4 săpt. | test DB | 0 failure in CI | quarantine tests with owner/date |
| P0-17 | Compensation engine | ledger only | incidents, ledger, email, player | 60 min bonus + refund + idempotency + recovery | 3–4 săpt. | P0-10 | 5 utilizatori afectați → 5 claimuri, un bonus/sesiune, email | disable auto by flag |
| P0-18 | Security launch hardening | headers/firewall absent | Caddy, host, secret, CVE | headers, default deny, scanners, secret perms | 1–2 săpt. | infra window | scan clean, headers pass | retain old config |
| P0-19 | E2E commercial canary | no volume test | whole platform | 5→10→25 users, no-sale dry run | 2–3 săpt. | all | all launch gates | stop sales, drain |

### Stare după implementarea din 2026-12-04

| Task | Stare sursă | Dovadă | Blocaj rămas |
|---|---|---|---|
| P0-01 Acces după aprobare | implementat | allowlist comercial eliminat; test acces | validare staging/live |
| P0-02 Stare fail-closed | implementat | migrare pe clona dump-ului: 5 approved / 148 pending | aprobare operațională explicită |
| P0-03 Email aprobare | implementat | coadă + mailer + test | email real `TEST` |
| P0-04 Bulk approval | implementat | API bulk, audit, UI selecție | test 50 conturi reale sintetic |
| P0-06 Startup ≥99% | parțial | instrumentare existentă | benchmark pe release-ul curent |
| P0-07 Waitlist + ETA | implementat | ofertă atomică/TTL/email + teste | 100 simulări și load |
| P0-08 Rezervări active | implementat | blocaj artificial eliminat; retry testat | flux complet pe hardware |
| P0-09 Capacity admission | implementat | capacitate din sloturi sănătoase; 19 fără plafon | test 19 simultan |
| P0-10 Incident email | implementat | incidente, dedup, resolved, monitor extern | SMTP real și host extern |
| P0-11 Backup/DR | parțial | backup + restore DB/Vault PASS | copie off-host criptată |
| P0-13 Pilot copy removal | implementat | copy public și câmpuri API curățate | audit vizual final |
| P0-15 Versionare/CI | parțial | baseline commit/tag | CI remote și artifact semnat |
| P0-16 Test suite | implementat în izolat | 120 teste, OK, 10 skipped | aceleași teste în CI |
| P0-17 Compensation engine | implementat | refund/bonus/idempotency/5-user test | activare și drill live |

Restul taskurilor P0 rămân deschise până există dovada cerută. Un rând
`implementat` în sursă nu înseamnă `VERIFIED` în producție.

## Registru P1

| ID | Titlu | Dovezi | Soluție | Efort | Acceptare |
|---|---|---|---|---|---|
| P1-01 | WAN latency/frame pacing | P50 144 ms/P95 223 ms | captură WAN, pacing/buffer, hardware decode | 3–6 săpt. | P50 ≤90/P95 ≤150 pe matrix |
| P1-02 | PCIe degraded | 6 x8, 1 Gen2 | inspect BIOS/riser/slot, reseat, remap | 1–3 săpt. | x16 Max/Current or quarantine |
| P1-03 | AER Rig 4 | repeated Physical Layer | isolate slot, firmware/driver, stress | 1–3 săpt. | zero repeats over 72h |
| P1-04 | Thermal/power policy | Rig2 82.6°C, 438W | apply limits, monitor per guest, tune policy | 1–2 săpt. | temp/power thresholds under load |
| P1-05 | GPU telemetry in VFIO | stale inventory | guest agent metrics → central time series | 2–3 săpt. | 15s telemetry per GPU |
| P1-06 | Configured cleanup P95 | 1.815s | instrument stages, fix close/profile save | 2–4 săpt. | P95 <180s |
| P1-07 | Legacy worker 403 | pcg-rig-worker | reconcile tokens/contract | 0,5–1 săpt. | fallback worker advertised |
| P1-08 | Profile capacity/storage quota | 108GiB, 2 profiles | quotas, forecasting, expandable storage | 2–3 săpt. | 200 profiles logical, measured physical |
| P1-09 | Save coverage | only GTA | per-game save policy, CS2 limitations | 3–6 săpt. | A→B→A per title |
| P1-10 | Controller | driver absent | signed virtual gamepad | 2–4 săpt. | controller pass on supported browsers |
| P1-11 | Refund/chargeback | absent | DB state, provider workflow, storno | 2–4 săpt. | reconciled test |
| P1-12 | Paid/free liability | no funding type | ledger taxonomy/dashboard | 2–3 săpt. | outstanding obligations exact |
| P1-13 | SMTP/domain auth | Gmail, no SPF/DMARC proven | transactional email, DKIM/DMARC/bounces | 1–2 săpt. | deliverability test |
| P1-14 | Security audit logs | partial | admin audit log, retention, export | 2–3 săpt. | every admin action traceable |
| P1-15 | Monitoring/status | health=DB only | metrics, traces, external probe, status page | 3–5 săpt. | dashboard + public status |
| P1-16 | Admin dashboard | basic | capacity, SLA, incidents, cost, filters | 3–5 săpt. | founder daily operation |
| P1-17 | Game loading screens | generic | asset manifests, transitions, fallback | 2–4 săpt. | approved art + responsive + real states |
| P1-18 | Full deploy/rollback | ad-hoc | canary, drain, migrations, smoke | 2–4 săpt. | deploy during sessions no impact |
| P1-19 | Support runbook | ad hoc | SLA, macros, escalation, complaint flow | 1–2 săpt. | response and refund handling |
| P1-20 | Chaos/DR tests | absent | all 35 scenarios safe subset | 3–5 săpt. | pass criteria + restoration |

## Ordinea recomandată

### Săptămâna 1

- freeze pe schema/source;
- initial Git commit/tag pentru live;
- aprobare incident/severity model;
- eliminare copy pilot;
- backup manual verificat înainte de orice migrare.

### Săptămânile 2–4

- account status + approval emails + bulk;
- rate limiter;
- alerting/incident infra;
- DB backup WAL/off-site;
- headers/firewall/secrets.

### Săptămânile 3–8

- startup RCA and reliability;
- AppLocker/A→B→A;
- full tests green;
- canary release process;
- P1 thermal/link investigations.

### Săptămânile 5–10

- capacity model, waitlist, ETA;
- reservations;
- dynamic capacity admission;
- load test 5→10→19.

### Săptămânile 6–11

- compensation engine/rules;
- refund/liability;
- notifications;
- reconciliation controls.

### Săptămânile 8–14

- performance and loading UX;
- monitoring/admin/status;
- backup restore and chaos;
- TOS/license dossier closure.

### Săptămânile 14–18

- full QA;
- cinci cicluri VM + teste funcționale relevante;
- 7-day observation;
- controlled canary;
- final GO/NO-GO.

## Taskuri paralele

Pot rula în paralel:

- copy/UI cu schema;
- backup cu access;
- alerting cu CI;
- AppLocker cu rate limiting;
- legal cu technical readiness;
- monitoring dashboard cu waitlist;
- game-specific loading screens cu performance diagnostics.

Trebuie secvențiale:

- schema status → access changes;
- AppLocker → A→B→A → canary;
- capacity model → waitlist → load test;
- incident model → alert automation → compensation;
- backup → migration → rollback test;
- source commit → CI artifact → deploy.

## Criterii de oprire

Un task nu se declară închis dacă:

- există numai test unitar;
- nu are metric de acceptare;
- nu are rollback;
- nu are monitorizare/alarmă;
- nu are probă pe hardware când schimbă QEMU/VFIO/Windows;
- lasă date sau resurse fără cleanup;
- necesită intervenție manuală nescrisă.

## Estimare totală

Estimarea revizuită separă **35–55 persoane-săptămâni software**, **12–18 persoane-săptămâni testare**, **3–8 persoane-săptămâni intervenții fizice** și **4–8 săptămâni calendaristice** pentru avocat/licențe. Calendarul software este 10–16 săptămâni; testarea obligatorie și validările externe pot prelungi lansarea.
