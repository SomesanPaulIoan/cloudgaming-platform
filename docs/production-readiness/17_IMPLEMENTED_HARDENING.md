# 17 · Implementare production hardening

## Verificare production — 2026-12-04 21:00 UTC

Pe lângă hardening-ul inițial:

- accesul Windows nu mai depinde de allowlist de cont;
- scheduler-ul folosește toate cele 19 poziții sănătoase;
- `mining` nu mai elimină un slot sănătos din capacitatea comercială;
- recovery-ul păstrează excepția aprobată pentru GPU-ul de boot Rig 1;
- sesiunea care nu devine utilizabilă primește 60 minute, fără consum;
- cazul cu cinci utilizatori a produs cinci bonusuri independente și cinci
  notificări;
- UI-ul de compensare și artwork-ul jocurilor au fost corectate;
- 19/19 VM-uri au supraviețuit a cinci cicluri simultane de pornire/oprire.
- monitorul extern rulează pe Rig 4 și a trimis self-testul SMTP marcat `TEST`.

## Stare

Această etapă implementează în control plane-ul live, fără repornirea serviciilor
sau modificarea bazei de producție:

- stare explicită de acces pentru cont;
- aprobare individuală și în masă;
- notificări persistente pentru aprobare și compensare;
- capacitate comercială fără plafon artificial;
- waitlist cu oferte atomice și expirare;
- incidente, compensare de 60 de minute și ledger separat;
- reconcilierea stării GPU/VM;
- alertare pentru rig offline și rezolvare;
- monitor extern independent.

Commit software curent:
`8f27529b56f4f44b6938686ab9e79ce12e78b5d6`.
Tag curent: `production-hardening-20261204-r3`.

Commit-urile anterioare din aceeași etapă:
`74945ac52825ed617ab5d19c59ee4b23023d1e32` și
`5048aa460de414b5b9079c71bb5af32929341337`,
`84f877a484b8c58253458a919d769c9d5189554c`.

## Acces

Migrarea `migrations/account-access-status.sql` adaugă stările:

```text
PENDING, APPROVED, SUSPENDED, REJECTED
```

Comportamentul este fail-closed. Sunt aprobate automat numai conturile care
erau administratori sau aveau deja o cerere aprobată. Toate celelalte conturi
istorice rămân `PENDING` și sunt afișate administratorului, inclusiv cele fără
cerere de acces.

Rezultatul repetiției pe clona dump-ului de producție:

```text
APPROVED    5
PENDING   148
```

Autentificarea, tokenurile existente și workerul verifică `APPROVED`, nu
existența sau absența unei cereri. Aprobarea este auditabilă, iar emailul este
pus într-o coadă persistentă cu retry.

Allowlist-urile comerciale `PCG_WINDOWS_CUSTOMER_ACCOUNTS`,
`PCG_WINDOWS_CS2_ACCOUNTS` și `PCG_WINDOWS_PERSISTENT_ACCOUNTS` nu mai
controlează accesul după aprobare. Disponibilitatea este decisă de catalog,
inventar, worker, rezervări și sănătate.

## Capacitate, rezervări și waitlist

- markerul `production-fleet-v1` nu mai limitează comercial la rig-urile 1–3;
- toate GPU-urile cu worker sănătos și catalog valid pot fi folosite;
- rezervările pentru jocurile din catalog nu mai sunt blocate artificial;
- claim-ul poate pregăti o rezervare cu 5 minute înainte și poate relansa pe
  hardware echivalent;
- un booking nu este eliberat după prima pregătire eșuată, ci permite retry;
- după două eșecuri, creditul este eliberat și se aplică bonusul de 60 minute;
- waitlist-ul ține cont de prioritate și rezervă o singură ofertă per slot;
- oferta expiră după 10 minute, este notificată prin email și nu este taxată;
- un GPU cu ofertă activă nu este oferit altui utilizator.

## Compensare

Compensarea este postată în aceeași tranzacție cu settlement-ul:

| Situație | Refund | Bonus |
|---|---:|---:|
| Sesiune care nu a devenit utilizabilă | timp taxat incorect | 0 |
| Sesiune utilizabilă închisă prematur | timp taxat | 3.600 s |
| Rezervare neonorată după retry | credit rezervare | 3.600 s |

Unicitatea `(session_id, booking_id, account_id, rule_code)` împiedică
dublarea. Sesiunile aceluiași incident sunt grupate operațional, dar fiecare
cont primește propria claimă și propriile intrări de ledger.

Ledgerul separă:

- debit `SESSION`;
- refund `CORRECTION`, `funding_type=REFUND`;
- bonus `COMPENSATION`, `funding_type=BONUS`;
- legătura către incident și claim.

Valoarea implicită este configurabilă din dashboard între 0 și 240 minute.

## Incidente și sănătate

- `asset_health` proiectează starea GPU și VM în:
  `AVAILABLE`, `RESERVED`, `PREPARING`, `IN_USE`, `MAINTENANCE`,
  `QUARANTINED`, `OFFLINE`;
- workerul fără heartbeat peste 60 secunde scoate rig-ul din capacitatea
  comercială;
- un incident `RIG_OFFLINE` este deschis o singură dată și rezolvat automat
  când heartbeat-ul revine;
- administratorul poate închide un incident cu rezoluție auditată, iar
  notificarea `RESOLVED` este pusă în coada de email;
- emailurile folosesc subiectul
  `Eroare critica la cloudgaming.ro {descriere}`;
- notificările conțin utilizatorii, sesiunile, capacitatea, refundul, bonusul,
  retry-urile și acțiunile automate;
- dashboard-ul afișează capacitatea fizică, sănătoasă, comercială, rezervată,
  ocupată, disponibilă și starea fiecărui asset;
- dashboard-ul afișează durata fiecărei tranziții de startup, request→READY și
  cleanup, ca P50/P95/max pe 30 de zile;
- monitorul extern rulează separat, necesită trei eșecuri consecutive,
  deduplică alerta, verifică expirarea certificatului HTTPS și trimite mesaj
  de revenire.

## Teste

Rezultat pe o bază PostgreSQL goală și izolată, release curent:

```text
Ran 123 tests
OK
skipped 10
```

Cele 10 teste omise depind de hardware live, migrații de fleet/QA sau imagini
QEMU configurate; ele nu sunt raportate ca trecute.

Testele noi acoperă:

- migrare fail-closed și aprobare bulk;
- email de aprobare;
- refund + 60 minute fără dublare;
- gruparea mai multor utilizatori;
- eliberarea unei rezervări și bonusul de 60 minute;
- waitlist, expirare și izolarea ofertei;
- incident rig offline și rezolvare;
- subiectul și conținutul emailului critic;
- monitor extern, deduplicare și recovery.
- alertă de certificat HTTPS aproape de expirare și recovery.
- metrici de tranziție pentru startup și cleanup.
- închidere manuală de incident cu notificare de recovery.

Termenii comerciali au fost actualizați la versiunea `2026-12-04` pentru
aprobarea manuală, capacitatea dinamică, lista de așteptare și compensația de
60 minute. Textul rămâne supus validării avocatului.

Smoke test WSGI într-un proces izolat, conectat la clona DB restaurată:

```text
GET /health                   200 {"ok":true}
GET /api/catalog-availability 200 {"available":false}
GET /                          200 HTML
```

`available=false` este rezultatul corect al clonei statice, fără heartbeat-uri
live; nu a fost interpretat ca disponibilitate comercială.

Un email real marcat `TEST` a fost trimis la adresa administrativă:

```text
Subiect: Eroare critica la cloudgaming.ro TEST sistem de alertare
Mesaj: TEST-20261204-01
Rezultat SMTP: sent
```

## Ce nu este încă validat

- migrațiile nu au fost aplicate bazei de producție;
- serviciile nu au fost repornite pe codul nou;
- monitorul extern nu este încă instalat pe un host independent;
- nu există backup off-host criptat;
- nu s-au executat cele 19 sesiuni simultane pe release-ul curent;
- benchmark-urile WAN și startup trebuie rerulate;
- testele de chaos, plățile reale și lansarea publică necesită aprobare separată.

Prin urmare, implementarea ridică maturitatea software, dar decizia de lansare
rămâne **NO-GO** până la deployment, validarea live și îndeplinirea launch
gates.
