# Plăți, facturi și verificare SMS

Migrarea aditivă este `migrations/commerce.sql`. Aplic-o întâi într-un
PostgreSQL separat și verifică integrarea cu ledgerul existent. Conturile,
soldurile, rezervările și schema de gaming existente rămân intacte.

Controllerul web și workerul de coadă folosesc PostgreSQL-ul existent.
Apelurile către Revolut, SmartBill, SMTP și SMSLink rulează pe VPS prin
două identități SSH cu comandă forțată și forwarding dezactivat.
Configurațiile providerilor sunt separate în `/etc/cloudgaming-payments`
și `/etc/cloudgaming-sms`. Unitatea de producție pentru coadă este
`cloudgaming-commerce-worker.service`.

Checkoutul este deschis prin fișierul `ready` de lângă configurația
transportului de plăți. Retragerea acestui fișier închide comenzile noi
și lasă workerul să finalizeze comenzile existente. Păstrează ruta
webhook și accesul la joc deja acordat pe durata revenirii.

- `PCG_COMMERCE_PAYMENTS=1` pornește checkoutul și reconcilierea.
- `PCG_COMMERCE_MODE` corespunde originii și mediului Merchant.
- `PCG_COMMERCE_INVOICES=1` pornește emiterea. Sunt necesare
  `SMARTBILL_SERIES_NAME=GAM`, `SMARTBILL_VAT_MODE=non_vat` și
  datele de acces SmartBill pentru Zece la Grile SRL.
- `PCG_COMMERCE_SMS=1` activează verificarea telefonului.
- `PCG_COMMERCE_GAME_ACCESS=1` permite accesul la joc și al conturilor
  cu trial sau plată confirmată. La rollback-ul checkoutului, păstrează
  accesul deja acordat.
- `REVOLUT_WEBHOOK_SECRETS` conține secretele active separate prin spațiu.
  Adaugă cheia nouă înainte de a retrage cheia veche și repornește originile.
- `PCG_OTP_KEY` poate fi înlocuită cu o cheie nouă. Păstrează valoarea
  veche în `PCG_OTP_PREVIOUS_KEYS` până expiră provocările existente.
  `PCG_PHONE_ID_KEY` este cheia stabilă a istoricului de trial.
  Înlocuirea ei cere o migrare a identităților, altfel același telefon
  ar primi o amprentă diferită. Păstrează copia de recuperare securizată.
- Schimbă cheile API Merchant, SmartBill și SMSLink prin fișierul privat
  și repornește procesele care le citesc. Configurația rigurilor rămâne separată.

Webhookul este `POST /api/webhooks/revolut`. Poarta trebuie să păstreze
corpul brut și cele două headere Revolut. Verifică URL-ul în lista
webhookurilor Merchant înainte de înregistrare. Proba sandbox trebuie
să acopere trimiterea prin domeniu, confirmarea și reconcilierea.
Selectează `ORDER_COMPLETED` și evenimentele de stare folosite.
Secretele se salvează numai în configurația privată.

O comandă sau o factură în `REVIEW` cere confirmare în contul
furnizorului. Un răspuns pierdut după POST poate ascunde un document
emis. Leagă documentul existent prin referința comenzii înainte de
orice reîncercare. Pentru e-Factura, confirmă configurarea SmartBill
și evită o a doua transmitere.

Ieșirea fiscală folosește seria GAM pentru plăți confirmate. Trialurile
intră numai în ledger. Panoul privat de administrare listează facturile
GAM pentru transmitere manuală. Pentru rollback păstrează tabelele și
operațiunile deja înregistrate.

## Seria CloudGaming și email

Seria dedicată `GAM` a fost confirmată prin API-ul SmartBill. Emiterea
folosește profilul firmei neplătitoare de TVA, cu câmpurile cotei TVA
omise. Trimiterea în SPV rămâne manuală. Configurează
`SMTP_FROM=zecelainfo@gmail.com` și autentificarea SMTP existentă.

Aplică `commerce-delivery.sql` și `commerce-invoice-retry.sql` după
migrarea de bază. Activează `PCG_COMMERCE_INVOICE_EMAIL=1` după
verificarea SMTP. Workerul atașează PDF-ul din SmartBill și grupează
încercările după ID-ul comenzii. Un download PDF eșuat se reprogramează.
Un răspuns ambiguu de la SMTP intră în verificare pentru a preveni
retrimiterile automate după o livrare posibilă. Un refuz SmartBill 429
reprogramează emiterea.
