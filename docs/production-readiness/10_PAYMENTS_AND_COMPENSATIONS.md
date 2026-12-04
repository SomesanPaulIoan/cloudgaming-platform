# 10 · Plăți, facturare și compensații

## Verificare live 2026-12-04

- `SESSION_NOT_STARTED` și celelalte reguli tehnice au bonus implicit
  **3600 secunde**.
- Un incident sintetic cu cinci sesiuni a produs cinci claim-uri individuale,
  fiecare cu 0 refund și 3600 bonus.
- Toate cele cinci notificări au ajuns în status `NOTIFIED`.
- Retestarea aceleiași procesări nu a dublat claim-ul pentru aceeași sesiune.
- UI afișează separat „Sesiunea nu a consumat timp” și bonusul de o oră.
- Captura: `runtime/production-hardening-test/screenshots/compensation-message.png`.
- Ledgerul live are 234.109 secunde după testele sintetice; soldurile istorice
  nu au fost rescrise.

## Verdict

Pipeline-ul de plăți este bine construit: providerul nu modifică soldul direct, workerul reconciliază, iar ledgerul are idempotency. Nu este însă complet operațional: nu există refund automat, compensare automată, dashboard de obligații față de clienți sau reconciliere completă a providerilor din audit.

Scor plăți/facturare: **68/100**. Scor compensare: **82/100** după verificarea
live a cazului cu cinci utilizatori.

## Configurație comercială observată

- Checkout Revolut: activ.
- SmartBill: activ, serie `GAM`, mod `non_vat`.
- Email factură: activ.
- SMS trial: activ.
- Fișierul `ready` pentru acceptarea comenzilor există și deschide checkoutul.
- Tarife publice: 2h/10 RON, 10h/40 RON, 50h/150 RON.
- Pachetul public 100h nu este ofertat; backend-ul legacy îl cunoaște în afara gateway-ului public.
- Nu s-au executat tranzacții în audit.

## Dovezi live

| Element | Rezultat |
|---|---|
| Comenzi live `PAID` | 1 |
| Sumă | 10 RON / 2 ore |
| Data plății | 2026-11-24 |
| Credit ledger | 7.200 sec |
| Factură | GAM 0001, `ISSUED` |
| Email factură | `SENT` |
| Evenimente provider pentru comandă | 2 |
| Duplicate webhook | 0 |
| Comenzi plătite fără credit | 0 |
| Comenzi plătite fără factură | 0 |
| Solduri negative | 0 |
| Request IDs duplicate în ledger | 0 |

Aceste verificări sunt punctuale, nu o reconciliere contabilă completă cu extrasul Revolut și SmartBill.

## Fluxul implementat

1. User autentificat cere o comandă idempotentă.
2. Serverul fixează prețul, orele și datele de facturare.
3. Workerul creează checkout la Revolut.
4. Webhook-ul este verificat, dar numai pune comanda în `AWAITING_CONFIRMATION`.
5. Workerul interoghează direct providerul.
6. La `completed`, blochează contul, verifică valoarea, creditează o singură dată și creează factura.
7. SmartBill emite seria GAM.
8. PDF-ul este trimis prin email.
9. Un timeout ambiguu devine `REVIEW`, nu retry orb.

Acest design este corect. Trebuie păstrat.

## Riscuri rămase

| Riset | Severitate | Remediere |
|---|---|---|
| Fișierul de acceptare este group-writable | P1 | root/service `0600`, semnătură/audit |
| Provider VPS poate fi indisponibil | P1 | health check extern, queue, dashboard |
| Refund/chargeback nu are workflow | P1 | entitate refund, reconciliere, factură de storno |
| Compensarea automată a fost implementată în sursă | `IMPLEMENTED_UNVERIFIED` | drill live și notificare reală `TEST` |
| Creditele gratuite și plătite nu au destinație contabilă separată | P1 | ledger cu `funding_type`, `expires_at`, liability |
| Nu există obligație contractuală de sold vizibilă | P1 | raport hours paid vs free vs bonus |
| Emailul facturii are SMTP personal | P1 | provider tranzacțional + SPF/DKIM/DMARC |
| Webhook-ul/workerul pot rămâne în REVIEW fără alertă | P1 | alerte și runbook |
| Email acceptat SMTP poate fi livrat de două ori după ambiguitate | P2 | idempotency la provider/Message-ID |

## Ledger

Ledgerul actual are 45 intrări:

| Tip | Intrări | Secunde |
|---|---:|---:|
| CREDIT | 9 | +284.400 |
| SESSION | 67 | −68.633 |
| ADJUSTMENT | 6 | +183 |
| COMPENSATION | 1 | +159 |

Solduri pozitive: 5 conturi, 216.109 sec (~60 h).

Această cifră nu este „datorie comercială” fără clasificarea sursei. Include pachete gratuite, trialuri, creditare de test și o plată reală. Dashboard-ul trebuie să separe:

- ore plătite în avans;
- ore gratuite;
- bonusuri;
- compensații;
- ore consumate;
- ore expirate;
- obligație de rambursare.

## Compensare: stare actuală

Există tipul `COMPENSATION` în ledger și câteva ajustări manuale. Nu există:

- incident model și incident ID;
- clasificare automată a vinii;
- reguli configurate în admin;
- bonus automat;
- idempotency per incident+beneficiar;
- notificare user;
- aprobare/audit pentru excepții;
- prevenirea compensării duble.

Nu se va atribui automat vina utilizatorului. Cauza trebuie să fie `PLATFORM`, `USER_NETWORK`, `EXTERNAL_PROVIDER`, `GAME`, `VOLUNTARY`, `UNKNOWN`.

## Model contabil propus

### Tabele

```text
incidents
  id, opened_at, closed_at, severity, scope, rig, gpu, vm, session,
  cause_class, evidence_json, status, lost_capacity_seconds

compensation_rules
  code, cause_class, credit_refund, bonus_seconds, max_occurrences, enabled

compensation_claims
  incident_id, account_id, session_id, rule_code, refund_seconds,
  bonus_seconds, status, reason, approved_by

ledger_entries
  existing ledger + funding_type + expires_at + incident_id + claim_id
```

### Politică aprobată la 2026-12-04

| Incident | Refund | Bonus | Condiție |
|---|---:|---:|---|
| Jocul nu pornește | tot timpul afectat | 0 | sesiunea nu a devenit utilizabilă |
| Întrerupere temporară recuperabilă | timp afectat | 0 obligatoriu | sesiunea continuă normal |
| Sesiune închisă prematur din cauză tehnică neimputabilă utilizatorului | timp taxat incorect | **60 min** | după restituire și cleanup |
| Rezervare neonorată din vina platformei | integral arendarea | **60 min** | platformă/necunoscut favorabil clientului |

Bonusul implicit este configurabil, cu valoare inițială **60 minute**. Expirarea și tratamentul fiscal trebuie confirmate de avocat/contabil. Pentru cauza necunoscută nu se atribuie automat vina utilizatorului.

### Idempotency

- unique `(incident_id, account_id, rule_code)`;
- claim status `PROPOSED → APPROVED → POSTED → NOTIFIED`;
- ledger insert în aceeași tranzacție cu claim;
- un singur refund pe sesiune/interval;
- event de reconciliere pentru fiecare claim.

## Notificarea clientului

Mesaj propus:

> Ne pare rău pentru întreruperea sesiunii tale. Timpul afectat a fost restituit automat în cont. În plus, pentru inconvenient, ți-am oferit o oră suplimentară de gaming. Îți mulțumim pentru înțelegere.

Trebuie afișat în cont și trimis prin email numai după commit, cu link la ledger și la detaliile incidentului fără date interne sensibile.

## Verdict

Nu se pot încasa bani de la 200 de utilizatori până când motorul implementat nu
este activat și dovedit în staging/producție. Refundul, bonusul și ledgerul
separat trec testele izolate, inclusiv idempotency și un incident cu mai mulți
utilizatori. Lipsesc drill-ul live, emailul real marcat `TEST`, reconcilierea
unei plăți reale și aprobarea comercială.
