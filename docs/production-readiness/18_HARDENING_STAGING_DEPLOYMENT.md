# 18 · Hardening staging și activare controlată

## Stare execuție — 2026-12-04

Activarea controlată a fost executată în producție.

- Migrațiile additive au fost aplicate.
- Backup-ul pre-deployment și restaurarea izolată au trecut.
- Control plane-ul, mailerul și workerii au fost reporniți.
- Pachetul Windows imuabil curent este
  `20261204T2036Z`; manifestul are 601 fișiere și SHA-256 identic pe cele patru
  hosturi.
- Toate cele 19 VM-uri au fost oprite și pornite de cinci ori.
- Ultimul ciclu a readus 19/19 sloturi `idle`, cu heartbeat proaspăt.
- Nu existau sesiuni active înainte de operațiunile disruptive.
- VM-urile au rămas pornite la final.

Deployment-ul nu echivalează cu aprobarea lansării. Blocajele de streaming WAN,
A→B→A, backup off-host și licențiere rămân deschise.

## Scop

Procedura activează release-ul `production-hardening-20261204-r2` în staging și
definește pașii pentru un deployment ulterior în producție. Nu înlocuiește
aprobarea de lansare.

## Precondiții

- [ ] backup-ul `20261204T170003Z` are `SHA256SUMS` valid;
- [ ] clona DB restaurată are row counts identice;
- [ ] release-ul sursă este curat și rulează tag-ul aprobat;
- [ ] suita control plane trece fără regresii;
- [ ] staging folosește DB și storage separate;
- [ ] nu există sesiuni comerciale pe mediul țintă;
- [ ] fereastra de mentenanță și responsabilul de rollback sunt nominalizate.

## Ordinea migrațiilor

```text
migrations/account-access-status.sql
migrations/incidents-and-compensation.sql
migrations/waitlist.sql
migrations/asset-health.sql
migrations/session-startup-metrics.sql
```

Fiecare fișier rulează cu `ON_ERROR_STOP=1`. O eroare oprește deployment-ul.
Migrațiile sunt additive; nu se șterg coloane și nu se rescrie ledgerul existent.

## Staging

1. Restaurează dump-ul PostgreSQL într-o bază nouă.
2. Aplică migrațiile în ordinea de mai sus.
3. Verifică distribuția statusurilor de acces.
4. Pornește aplicația pe port intern, cu `APP_ORIGIN` de staging.
5. Verifică `/health`, landing, login, aprobare și catalog.
6. Generează un incident sintetic și verifică emailul `TEST`.
7. Creează o compensare sintetică și verifică ledgerul, claima și emailul.
8. Simulează un worker offline și verifică scoaterea din capacitate.
9. Rulează startup/cleanup pe hardware de staging.

## Activare în producție

1. Confirmă zero sesiuni active sau drenează controlat.
2. Creează un dump pre-migrare nou și verifică hash-ul.
3. Aplică migrațiile în aceeași ordine.
4. Verifică imediat numărul de conturi `APPROVED/PENDING`.
5. Repornește control plane-ul, workerul Windows și mailer-ul.
6. Verifică health, login admin și catalogul.
7. Aprobă un singur cont sintetic și parcurge fluxul până la o sesiune
   necomercială.
8. Verifică lista de așteptare și o ofertă expirată.
9. Verifică dashboard-ul de capacitate, incidente și startup metrics.
10. Ieși din maintenance mode numai după reconciliere.

## Rollback

1. Oprește alocările noi și intră în maintenance mode.
2. Nu opri VM-urile active; drenează sesiunile.
3. Revert la `production-live-baseline-20261204` pentru cod.
4. Păstrează tabelele additive; codul vechi le ignoră.
5. Nu restaura DB decât dacă există corupere sau incompatibilitate dovedită.
6. Dacă restaurarea DB este necesară, păstrează dump-ul pre-rollback și
   documentează pierderea de date dintre momente.
7. Repornește serviciile și rulează smoke tests.

## Criteriu de oprire

Deployment-ul se oprește la orice eroare de migrare, diferență de ledger,
acces la datele altui cont, creștere anormală a erorilor, indisponibilitate
nejustificată a catalogului sau imposibilitatea rollback-ului.
