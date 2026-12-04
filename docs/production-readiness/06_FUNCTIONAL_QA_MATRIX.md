# 06 · Matrice QA funcțională

## Actualizare după deployment — 2026-12-04

| Verificare | Rezultat curent |
|---|---|
| Control plane suite pe DB nouă | **125 OK, 15 skipped** |
| Windows catalog/player targeted | **29 OK, 1 skipped** |
| Profile replication | **PASS** |
| Aprobare individuală + bulk + email | **PASS** |
| Toate cele 19 poziții pentru cont aprobat | **PASS** |
| Cont `PENDING` blocat la login | **PASS — 403** |
| 5 utilizatori afectați de un incident | **PASS — cinci bonusuri × 60 min** |
| Compensare înainte de primul cadru | **PASS — 0 refund, 60 min bonus** |
| Email compensare, cinci conturi sintetice | **PASS — NOTIFIED** |
| Catalog public disponibil | **PASS** |
| UI fără overflow la 390 px | **PASS** |
| Copy public fără termeni pilot/beta | **PASS** |
| Sesiune GTA reală: captură | **PASS — 57,1 FPS, 0 drop** |
| Sesiune GTA reală: primul cadru browser | **FAIL în topologia locală NAT** |
| A→B→A pe hardware | **NOT TESTED** |

Testele omise sunt în continuare omise; nu se numără ca reușite.

## Legendă

- `PASS`: fluxul relevant a fost verificat end-to-end.
- `PARTIAL`: numai componente sau scenarii limitate au fost verificate.
- `FAIL`: fluxul nu respectă cerința.
- `NOT TESTED`: nu există dovadă suficientă.

## Rezultatul suitei software

Comanda a rulat într-o bază PostgreSQL nouă, creată exclusiv pentru audit, cu `schema.sql` și migrările relevante:

```text
197 teste
148 trecute
25 eșuate
18 erori
6 omise
```

Unele eșecuri provin din fixture-uri care partajează starea între clase sau depind de hardware-ul local; ele nu sunt toate defecte de producție. Rezultatul rămâne important: suita curentă nu poate fi folosită ca gate CI și nu demonstrează că toate contractele aplicației sunt verzi. Testele Node pentru player au trecut 17/17.

## Cont și autentificare

| Flux | Stare | Dovezi / observații |
|---|---|---|
| Înregistrare | `PASS` în teste; `NOT TESTED` live | test PostgreSQL izolat |
| Confirmare email | `PASS` în teste; livrare reală neconfirmată | token 24h, un singur consum; SMTP Gmail configurat |
| Retrimitere email | `PASS` în teste | cooldown 2 min |
| Aprobare manuală | `PARTIAL` | admin poate aproba individual; fără bulk/filtre |
| Email la aprobare | `FAIL` | mailerul notifică administratorul, nu utilizatorul |
| Login | `PASS` | cookie host-only, Secure, HttpOnly, SameSite Strict |
| Logout | `PASS` | revocă token și pune sesiunile eligibile în STOPPING |
| Resetare parolă | `PASS` în teste | token 30 min, revocă toate sesiunile |
| Schimbare parolă în cont | `NOT IMPLEMENTED` | nu există endpoint |
| Cont neaprobat | `PARTIAL` | conturile cu request pending sunt blocate; conturile istorice fără request sunt fail-open |
| Cont suspendat | `NOT IMPLEMENTED` | termenii menționează suspendarea, schema nu are status |
| Expirare sesiune auth | `PASS` | token 12h |
| Protecție abuz | `PARTIAL` | global site limit 60/5min poate bloca toți utilizatorii |

## Ora gratuită

| Flux | Stare | Dovezi / observații |
|---|---|---|
| Acordare 1h | `PASS` în teste; live nu s-a consumat | OTP SMS implementat |
| O singură dată/cont | `PASS` | constraint DB |
| O singură dată/telefon | `PASS` | fingerprint și unique |
| Abuz conturi multiple | `PARTIAL` | limită per telefon + IP; nu acoperă toate rețelele/NAT/proxy |
| Consum corect | `PARTIAL` | ledger și sesiune; compensarea nu este automată |
| Buton live | `IMPLEMENTED_UNVERIFIED` | serviciul SMS este activ; nu s-a trimis SMS real |

## Plăți și facturare

| Flux | Stare | Dovezi / observații |
|---|---|---|
| Selectare pachet | `PASS` | 2h/10, 10h/40, 50h/150 RON |
| Checkout Revolut | `PARTIAL` | cod + o comandă live `PAID`; nu s-a executat plată nouă |
| Webhook semnat | `PASS` în teste | HMAC, timestamp 5 min, corp brut |
| Credit unic | `PASS` | idempotency și tranzacție |
| Webhook duplicat | `PASS` | digest unique |
| Reconciliere fără webhook | `PASS` în teste | worker interoghează providerul |
| SmartBill GAM | `PASS` în teste + o factură live | non-VAT, serie GAM |
| Email factură | `PASS` în teste + status live SENT | livrarea reală în inbox nu a fost reverificată |
| Plată eșuată/anulată | `PASS` în teste | state machine |
| Rambursare | `NOT IMPLEMENTED` | proces manual |
| Reconciliere contabilă | `PARTIAL` | dashboard minimal |

## Gaming

| Flux | Stare | Dovezi / observații |
|---|---|---|
| Alegere joc | `PASS` | GTA Enhanced și CS2 |
| Joacă acum | `PARTIAL` | funcționează pe cont allowlisted; succes 23,7% recent |
| Rezervare | `FAIL` | ruta nouă GTA este blocată cu 409 |
| Waitlist | `NOT IMPLEMENTED` | nici schemă, nici UI |
| Alocare GPU | `PASS` | tranzacții și excluderi; suprapuneri curente zero |
| Pornire VM | `PASS` pe scenarii | 19/19 vizibile în guest |
| Steam login | `PARTIAL` | fereastră oficială; flow nou complet necalificat |
| Steam Guard | `NOT TESTED` | necesită interacțiune umană |
| Lansare joc din browser | `PASS` pe scenarii | GTA/CS2 au produs cadre |
| Fullscreen | `PASS` în teste și probe | stare UI |
| Tastatură | `PASS` parțial | combinații, navigație, modificatori testate |
| Mouse | `PARTIAL` | pointer lock și meniuri; unele capturi afișează eroare de capture |
| Controller | `FAIL` | driver/controller final neinstalat |
| Audio | `PARTIAL` | RTP audio primit; audit auditory complet lipsește |
| Control+Shift+X | `PASS` în test player | deschide meniul sesiunii |
| Reconectare | `PARTIAL` | cazuri testate; pierdere bruscă completă nu |
| Închidere sesiune | `PARTIAL` | cleanup poate lua până la 30 min P95 |
| Salvări | `PARTIAL` | GTA Vault versionat; CS2 nu are aceeași strategie |
| Continuare pe alt rig | `PARTIAL` | replicare logică; A→B→A fizic deschis |

## Finalul sesiunii

| Flux | Stare | Dovezi / observații |
|---|---|---|
| Avertizare 10/5/1 min | `PASS` UI | bazat pe ceas backend |
| Prelungire | `PASS` în teste | idempotentă; respectă rezervarea |
| Cumpărare ore în sesiune | `PARTIAL` | UI și ledger; checkout trebuie folosit separat |
| Sold insuficient | `PASS` | refuz |
| Conflict rezervare | `PASS` în teste | fără întreruperea arbitrară |
| Salvare progres | `PARTIAL` | checkpoint GTA; recuperarea completă nu |
| Eliberare GPU | `PARTIAL` | confirmări multiple; cleanup P95 prea mare |
| Istoric/sold | `PASS` | ledger și sessions |
| Curățare date temporare | `PARTIAL` | profile detach/logoff; A→B lipsă |

## Administrare

| Flux | Stare | Observații |
|---|---|---|
| Aprobare individuală | `PASS` | numai email verificat |
| Aprobare multiplă | `NOT IMPLEMENTED` | — |
| Filtre cereri | `FAIL` | limită 100, fără paginare/filtre |
| Notificare administrator | `PASS` | coadă și retry |
| Notificare utilizator la aprobare | `NOT IMPLEMENTED` | — |
| Inventar GPU | `PARTIAL` | status derivat; telemetrie stale în VFIO |
| Sesiuni active | `PARTIAL` | fără detalii RCA, alertă sau compensare |
| Dashboard SLA | `NOT IMPLEMENTED` | fără MTTR/MTBF/capacity/cost |
| Public status page | `NOT IMPLEMENTED` | — |

## UI și accesibilitate

Audit Chromium:

| Viewport | Pagini | Overflow | Eroare console |
|---|---:|---|---|
| 390 px | 7 | 0 | `/api/profile` 401 așteptat; Turnstile zgomotos |
| 768 px | 7 | 0 | idem |
| 1440 px | 7 | 0 | idem |
| 1920 px | 7 | 0 | idem |

Imagini fără `alt`: 0. Inputuri fără label/aria: 0 în paginile verificate.

Probleme vizuale:

- cardurile hardware afișează suprafețe mari goale;
- cardul jocului nu are artwork pe homepage;
- bannerul „Browserul nu a putut captura mouse-ul” este dominant în player;
- textele „Pilot privat”, „Previzualizare player” și „oră de test” subminează lansarea oficială.

## Securitate și izolare

| Test / cerință | Stare |
|---|---|
| Acces anonim la date de cont | `PASS` |
| IDOR la sesiune/salvare | `PASS` în teste |
| Semnătură webhook | `PASS` |
| Token agent legat de rig/GPU/sesiune | `PASS` în teste |
| Cookie/auth token security | `PASS` |
| Headers HTTP de securitate | `FAIL` |
| CSRF | `PASS` pentru POST-urile web prin Origin + SameSite |
| AppLocker efectiv | `FAIL` |
| A→B→A fără date reziduale | `NOT TESTED` |
| SSH/DB expuse public | `UNKNOWN` la router; host firewall permissive |
| Dependency CVE scan | `NOT TESTED` |
| Incident/audit admin | `PARTIAL` |

## Verdict

Fluxurile comerciale critice nu sunt toate testate. Matricea completă este **FAIL** din cauza accesului post-aprobare, rezervărilor, waitlist-ului, compensării și izolării A→B→A.
