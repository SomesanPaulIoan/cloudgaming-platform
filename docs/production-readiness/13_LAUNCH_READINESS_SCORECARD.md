# 13 · Launch readiness scorecard

## Scor general

**38/100 — NO-GO**, scor expert ponderat și orientativ, nu o măsurătoare științifică independentă.

Scorul este ponderat. O problemă P0 blochează lansarea indiferent de medie.

## Metodologie

Fiecare categorie primește 0–100:

- 0–19: absent sau periculos;
- 20–39: prototype/partial;
- 40–59: funcțional, dar neverificat sau fragil;
- 60–79: aproape production-ready;
- 80–89: production-ready cu riscuri minore;
- 90–100: dovedit repetat sub sarcină și incidente.

Un scor mare nu compensează un P0 deschis.

## Scoruri

| Categorie | Scor | Greutate | Justificare principală |
|---|---:|---:|---|
| Infrastructură | 55 | 5 | 19 GPU reale, KVM/VFIO bun; linkuri x8, Gen2, AER, stocare limitată |
| Stabilitate | 28 | 6 | 141/177 sesiuni eșuate; restarturi warm |
| Performanță | 48 | 5 | randare bună; input-to-display WAN peste obiectiv |
| Streaming | 57 | 5 | WebRTC funcțional; micro-freeze și audio latency |
| Timpi de pornire | 18 | 5 | P50 287 s, P95 412 s |
| Rețea | 45 | 4 | NIC 1Gbps, STUN/TURN parțial; capacitate WAN necunoscută; benchmark WAN istoric |
| Rezervări | 38 | 4 | logică bună, ruta GTA blocată |
| Scheduler | 72 | 4 | tranzacții, locks, excluderi; waitlist lipsă |
| Recuperare automată | 24 | 4 | restart/reconcile parțial, fără incident state machine |
| Monitorizare | 18 | 4 | systemd/journal + inventory stale; fără metrici serviciu |
| Alertare | 5 | 3 | nu există alertare critică |
| Plăți | 68 | 5 | pipeline solid; o singură tranzacție live |
| Facturare | 74 | 3 | GAM funcțional; reconciliere/review manual |
| Compensare | 8 | 4 | fără motor automat |
| Securitate | 42 | 8 | auth bun; AppLocker, headers, firewall, model acces |
| Izolarea utilizatorilor | 44 | 7 | LUKS/ACL bune; A→B→A nedovedit |
| Salvări | 55 | 4 | GTA versionat; backup și alte jocuri incomplete |
| UI/UX | 68 | 3 | design premium responsive; artwork/loading lipsă |
| Texte | 42 | 3 | pilot/test/previzualizare încă publice |
| Suport | 35 | 3 | contact există; fără proces incident/SLA |
| Backup | 15 | 4 | backupuri ad-hoc locale |
| Disaster recovery | 10 | 4 | fără restore curent/RPO/RTO |
| Scalabilitate | 38 | 3 | waitlist implementat în sursă, dar onboarding și validarea la scară lipsesc |
| Pregătire juridică | 20 | 6 | ToS decent, licențe neconfirmate |
| Pregătire comercială | 30 | 5 | prețuri/checkout există, modelul de acces nu |

Media ponderată: **38,18/100**.

## Blocking flags

Următoarele sunt hard blockers independent de scor:

1. niciun acces comercial general după aprobare;
2. rată de pornire sub prag;
3. fără waitlist pentru capacitate limitată;
4. fără alertare/backup/DR;
5. fără izolare AppLocker/A→B→A;
6. fără confirmare licențe Windows/NVIDIA/Steam/publisheri;
7. sursă live neversionată;
8. texte de pilot încă publice.

## Stare implementare

### Implementat și verificat

- PostgreSQL ledger, idempotency și solduri;
- auth/token cookie și reset password;
- scheduling transaction boundaries și excluderi;
- WebRTC direct și player;
- Revolut/SmartBill simulation plus o tranzacție live;
- QEMU/VFIO/TPM/QGA;
- LUKS profile store;
- save versioning/checksum;
- SHA manifest pentru release.

### Implementat, dar neverificat pe fluxul comercial

- aprobarea manuală completă până la acces;
- account email de aprobare;
- checkout cu volum;
- refund/chargeback;
- payment reconciliation complet;
- 19 sesiuni simultane;
- 19 sesiuni simultane validate la capacitatea comercială maximă;
- reducerea controlată a capacității la defectarea unui rig, fără N+1 hardware;
- deployment fără downtime;
- restore DR.

### Implementat parțial

- self-healing;
- observability;
- izolare user;
- salvări;
- rezervări;
- waitlist (implementat în sursă, neverificat live);
- notificări;
- mobile/gaming support;
- legal.

### Neimplementat

- waitlist/ETA;
- incident emailing;
- external dead-man;
- automated compensation;
- bulk approval;
- AppLocker integration;
- off-site backup;
- public status;
- refund workflow;
- full game-specific loading screens.

### Blocat

- validare juridică finală;
- licențe GPU/Windows/Steam/Rockstar;
- restore LUKS/Steam A→B→A;
- load test 19 sesiuni în fereastră aprobată;
- chaos tests.

### Necunoscut

- upload-ul WAN real agregat;
- capacitatea 200 utilizatori pentru control plane;
- stabilitatea unei plăci x8 sub gaming prelungit;
- comportamentul AER;
- livrarea inbox pentru toate emailurile;
- acoperirea CVE a OS/containerelor.

## Launch gates finale propuse

| Gate | Criteriu |
|---|---|
| Acces | 100% conturi noi trec register→verify→admin approve→full access |
| Izolare | A→B→A pe cel puțin 2 riguri, zero date/credentiale |
| Funcțional | 100% fluxuri critice PASS |
| Startup | suport oficial P50 ≤90 s, P95 ≤150 s |
| Succes | ≥99% în soak de 72 h |
| Reservations | ≥99% onorate; <5 min conflict residual |
| Streaming | 1080p60 stabil; P50 input→display ≤90 ms, P95 ≤150 ms pe matrix |
| Network | packet loss ≤0.5%, freeze rate sub buget, max load per rig |
| Capacity | waitlist + ETA + dynamic admission for every healthy GPU |
| Payments | zero duplicate, zero paid-without-credit, full reconcile |
| Compensation | auto, idempotent, audited |
| Security | zero critical/high; headers/firewall/AppLocker/CVE |
| Backup | restore DB+profile+Vault în izolat, RPO/RTO demonstrate |
| Monitoring | external probe + alert email + resolved email |
| Stability | 7 zile fără P0 nerezolvat |
| Quality | 72 h stress + 500 h gaming real/sintetic |
| Legal | ToS + licențe semnate |
| Copy | zero pilot/beta/test în UI public |

## Go decision logic

```text
GO only if:
  no open P0
  AND all critical flows PASS
  AND legal/licensing signed
  AND 7-day observation passed
  AND volume test passed
  AND backup restore passed
  AND security sign-off complete
```

În orice alt caz: **NO-GO**.
