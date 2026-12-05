# 13 · Launch readiness scorecard

## Scor general

**60/100 — NO-GO**, scor expert ponderat după verificările din
2026-12-05. Scorul inițial din audit a fost 38/100. Scorul rămâne orientativ,
nu o măsurătoare științifică independentă.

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
| Infrastructură | 40 | 5 | 19 VM-uri și GPU-uri active; toate cele 19 sunt blocate de licență |
| Stabilitate | 65 | 6 | watchdog/licență fail-closed; streaming WAN curent nevalidat |
| Performanță | 50 | 5 | randare/captură bune; WAN curent nemăsurat |
| Streaming | 45 | 5 | corecția TURN este testată software; relay-ul și jocul sunt blocate |
| Timpi de pornire | 45 | 5 | warm prep 75,85 s; time-to-play final nedovedit |
| Rețea | 55 | 4 | UDP direct bun; URI TURN corectat, relay-ul real nevalidat |
| Rezervări | 75 | 4 | scheduling, buffer, retry și overlap testate |
| Scheduler | 78 | 4 | alocare atomică, waitlist și capacitate dinamică |
| Recuperare automată | 65 | 4 | quarantine/reconcile/recovery și licență fail-closed |
| Monitorizare | 88 | 4 | Hostinger independent, backup heartbeat și dashboard |
| Alertare | 90 | 3 | debounce, corelare, dedup, reminder și recovery testate |
| Plăți | 68 | 5 | pipeline solid; o singură tranzacție live |
| Facturare | 74 | 3 | GAM funcțional; reconciliere/review manual |
| Compensare | 80 | 4 | 5 utilizatori verificați, 60 min fiecare, idempotent |
| Securitate | 60 | 8 | auth fail-closed, RBAC și izolare; scanare/CVE și AppLocker de finalizat |
| Izolarea utilizatorilor | 50 | 7 | profiluri separate; A→B→A nedovedit |
| Salvări | 55 | 4 | GTA versionat; backup și alte jocuri incomplete |
| UI/UX | 80 | 3 | homepage premium verificată vizual; loading-urile reale rămân |
| Texte | 90 | 3 | copy public fără pilot/beta/test |
| Suport | 50 | 3 | contact și compensare; proces/SLA nesemnat |
| Backup | 80 | 4 | backup orar criptat off-host și checksum verificat |
| Disaster recovery | 70 | 4 | restore off-host PASS; cheia privată trebuie păstrată offline |
| Scalabilitate | 50 | 3 | dinamicitate implementată; onboarding și 19 sesiuni lipsesc |
| Pregătire juridică | 25 | 6 | ToS pregătit; licențele nu sunt validate |
| Pregătire comercială | 25 | 5 | fluxurile există, dar capacitatea comercială este 0 |

Media ponderată: **59,65/100**, afișată conservator ca **60/100**.

## Blocking flags

Următoarele sunt hard blockers independent de scor:

1. licența Windows Evaluation este expirată; 5 GPU-uri sunt fail-closed;
2. primul cadru end-to-end pe release-ul curent și pe o rețea WAN independentă nu este dovedit;
3. A→B→A cu Steam/profil/salvare/token nu este dovedit;
4. release-ul și scanarea CVE nu sunt încă aplicate pe Rig 1/3/4 din cauza SSH;
5. licențele Windows/NVIDIA/Steam/Rockstar/GTA/CS2 nu sunt validate;
6. nu s-a executat fereastra de 19 sesiuni comerciale simultane.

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
- toate cele 19 sloturi pentru orice cont aprobat;
- compensarea pentru 5 utilizatori;
- cinci cicluri de pornire/oprire pentru 19 VM-uri;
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

- AppLocker integration;
- off-site backup;
- public status;
- refund workflow;
- A→B→A și primul cadru WAN.
- al doilea dead-man extern, independent de rețeaua CloudGaming.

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
| Succes | ≥99% pe eșantion reprezentativ repetat; fără soak artificial de 72 h |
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
| Quality | 5 cicluri VM + teste funcționale + monitorizare permanentă |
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
