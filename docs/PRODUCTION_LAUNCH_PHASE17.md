# CloudGaming.ro · Starea lansării

Verificări din 25 noiembrie 2026. Sunt în scop 14 GPU-uri fizice. Motorul Rust rămâne în QA.

| Rig | Inventar comercial | Porturi verificate individual din WAN | Dovezi de calificare | Capacitate simultană golden demonstrată |
|---|---|---|---|---|
| Rig 1 | 1 RTX 4080, 3 RTX 4080 SUPER | UDP 50000–50003 | VFIO și NVENC 4/4. Vulkan pe 17 și b4. WebRTC READY în VM pe 17. Browser extern în așteptare. | Nevalidată |
| Rig 2 | 5 RTX 4090 | UDP 51000–51004 | VFIO și NVENC 5/5. Profilul de referință și GTA cu receptorul MacBook pe 01. Vulkan pe 81, 82, c1 și c2. | O sesiune de referință, concurență nevalidată |
| Rig 3 | 5 RTX 5080 | UDP 52000–52004 | VFIO și NVENC 5/5. Vulkan pe 01, 81 și c1. WebRTC READY în VM pe 01. Browser extern sănătos în așteptare. | Nevalidată |
| Rig 4 | Excluse toate cele cinci plăci | În afara scopului | Carantină în producție. | 0 |

Verificarea WAN folosește un nonce UDP, cu destinatarul și răspunsul confirmate. Ea verifică redirecționarea, separat de ICE și redarea în browser. Sloturile de referință QA folosesc Selkies Rust 1af613f, NVENC H.264 P3, 1080p60, țintă 15 Mbps, buffer Auto și 8 vCPU / 16 GiB. Imaginile de bază rămân adaptate fiecărui host. Detaliile reproductibile și hash-urile sunt în [referința Rig 2](../deploy/qa/rig2-golden.json).

Noile probe controlate RTX 4090 pe 81, 82, c1 și c2 au encodat câte 1.800 de cadre. P99 pentru blocarea bitstreamului a fost 2,120–2,157 ms. Cel mai mare interval la ieșirea encoderului a fost 19,375 ms. Toate cele patru au vizualizat 300 de cadre Vulkan cu renderer NVIDIA și au terminat cleanup-ul. Proba Rig 3 pe 01 a encodat 1.800 de cadre, cu maxim 17,022 ms între ieșiri, și a terminat cleanup-ul.

## Producție curentă

- `runtime/production-fleet-v1` activează lista comercială Rig 1–3 în catalog, inventar, opțiuni de rezervare și alocare. Claim-ul workerului refuză Rig 4. Inventarul administrativ îl păstrează vizibil cu starea de carantină. Nu existau sesiuni sau rezervări viitoare pe Rig 4 în momentul activării.
- `migrations/password-reset.sql` adaugă recuperarea parolei. Producția a răspuns HTTP 200 pentru formular și HTTP 202 pentru o adresă sintetică. Trimiterea emailului a fost simulată în testul de integrare. Tokenul expirat sau reutilizat este respins. Un reset reușit revocă sesiunile de conectare.
- Backup PostgreSQL în `runtime/phase17/pre-password-reset.B83ciwra`, cu manifest SHA-256 și cuprins citit prin pg_restore. Migrarea este aditivă și permite revenirea la codul anterior cu tabela păstrată.
- Un restart de gateway a generat răspunsuri 502 și a coincis cu solicitarea de oprire a unei probe QA. Proba a ajuns ulterior în COMPLETED, iar endpointul public a revenit la 200. Runnerul QA are retry limitat pentru erori de transport la închidere. Pentru publicarea aplicației Flask se preferă HUP către masterul Gunicorn.
- Verificarea read-only a producției a găsit o comandă achitată, factura aferentă emisă și trimisă și un trial acordat. Probele de integrare au folosit furnizori simulați. În această rundă nu s-au efectuat plăți reale.

## Validare de către proprietar

1. Conectează-te cu contul de administrator și deschide [selectorul QA](https://cloudgaming.ro/qa/stream) de pe IPv4 aprobat.
2. Alege pe rând Rig 1, Rig 3 și Rig 2. Pornește GTA Legacy. Confirmă în monitor o pereche ICE directă prin UDP, redare, audio, tastatură, mouse, gamepad, fullscreen și pointer lock. Închide și redeschide playerul pentru a verifica reconectarea la același ID de sesiune. Încheie fiecare sesiune de la butonul de oprire.
3. Cu un cont de test separat, confirmă emailul, verifică recuperarea parolei și activează trialul pe un număr eligibil. Încearcă o pornire fără rezervare cu timp disponibil și o rezervare viitoare separată.
4. Efectuează personal plata de 10 lei. Verifică Revolut, creditarea unică a 7.200 de secunde, factura SmartBill GAM, PDF-ul din cont și emailul.

## Condiții pentru trecerea la profilul comercial

`scripts/qa-fleet-qualification.py EVIDENCE --launch-report` raportează exclusiv dovezile curente pe slot și treptele de concurență verificate succesiv. Inventarul fizic și probele UDP/NVENC nu conferă automat calificare comercială.

Transportul direct QA folosește o regulă de ingress pentru o singură adresă publică aprobată și o VM. Admiterea comercială necesită autorizare media pentru fiecare client, inclusiv la o VM pregătită din rezervare înainte de conectarea clientului. Mai sunt necesare validarea browserului per slot, concurența hardware, plafonul aplicat în scheduler, testul de revenire al canary-ului și confirmarea drepturilor comerciale Steam/Rockstar pentru catalog. Până atunci, accesul comercial păstrează transportul existent. Markerii QA sunt revocabili și nu autorizează conturile comerciale. Carantina Rig 4 este un control separat de orice revenire a motorului.
