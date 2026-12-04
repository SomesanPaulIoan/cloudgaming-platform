# 07 · Audit de securitate

## Actualizare 2026-12-04

- Gate-ul de autentificare este fail-closed pe `access_status='APPROVED'`.
- Allowlist-urile Windows pentru cont și CS2 au fost eliminate.
- Aprobarea bulk este limitată la administrator, auditată și idempotentă.
- Fișierele runtime Windows sunt `root`, read-only, iar manifestul este verificat.
- Scanarea CVE, AppLocker efectiv și A→B→A rămân deschise și blochează
  lansarea.

## Verdict

**Nu este sigur pentru lansarea comercială.** Există multe controale corecte, dar accesul post-aprobare nu este legat de o singură sursă de adevăr, AppLocker nu este activ, iar două dintre cele mai sensibile zone — izolarea între clienți și operarea infrastructurii — nu au dovada end-to-end cerută.

Scor securitate propus: **42/100**.

## Ce este bine implementat

- Cookie de autentificare host-only `__Host-pcg-auth`, `Secure`, `HttpOnly`, `SameSite=Strict`.
- Tokenurile de login sunt stocate ca SHA-256, nu în clar.
- POST-urile web verifică `Origin`; `SameSite=Strict` reduce CSRF.
- Parolele sunt hash-uite cu Werkzeug, minimum 12 caractere.
- Resetarea parolei consumă tokenul o singură dată și revocă sesiunile.
- Webhook-ul Revolut verifică semnătura HMAC, timestamp-ul și corpul brut.
- Operațiile de creditare sunt tranzacționale și idempotente.
- Endpoint-urile worker sunt legate de rig, GPU, sesiune și token bearer.
- Salvările sunt legate de cont, sesiune și grant temporar.
- Playerul nu expune ID-uri ICE, SDP brut sau input în diagnosticul exportat.
- Profilele Windows sunt pe LUKS2; conturile sunt standard, nu administratori.
- Procesele de joc/Steam sunt verificate prin SID, cale executabil, semnătură și fereastră.
- Release-ul Windows are manifest SHA-256 identic pe toate hosturile.
- API-urile anonime sensibile au răspuns 401/404 în verificarea publică.

## Constatări P0

### SEC-001 · Aprobarea contului nu este modelul unic de acces

`authenticate()` blochează un cont numai dacă există un access request pending. Un cont fără request este tratat ca aprobat. Baza live are 153 conturi, dar numai 5 rânduri în `account_access_requests`.

Impact: conturile istorice sau create pe căi vechi pot ocoli cerința de aprobare explicită.

### SEC-002 · Pool-ul de joc este protejat prin allowlist de ID-uri

`PCG_WINDOWS_CUSTOMER_ACCOUNTS=1,157` și `PCG_WINDOWS_CS2_ACCOUNTS=1,157`. Un cont nou aprobat nu primește automat acces. Invers, retragerea aprobării din DB nu revocă neapărat ID-ul din env.

Impact: atât false negative comerciale, cât și risc de acces rezidual.

### SEC-003 · AppLocker nu este aplicat în fluxul warm

`guest/windows/Apply-GamingAppLocker.ps1` există, dar nu este invocat de bootstrap, warm seat, worker sau lease. Contul standard rulează în Windows normal, cu restricții de UI și proces, dar fără o politică de execuție efectivă.

Impact: utilizatorul poate încerca aplicații, dialoguri, shell-uri sau launcher-e neintenționate. Izolarea nu este un boundary de securitate dovedit.

### SEC-004 · A→B→A nu este testat

Nu există probă completă că, după user A:

- Steam tokenul, Windows Credential Manager și LSA secret nu apar la B;
- salvările, fișierele temporare și clipboard-ul sunt absente;
- user B nu poate afla profilul sau calea A;
- schimbarea de profil eșuată blochează slotul;
- revenirea ulterioară la A restaurează numai datele A.

Testele logice și ACL-urile sunt bune, dar nu înlocuiesc proba pe hardware.

### SEC-005 · Rate limiting global incompatibil cu traficul

`public_login_admitted()` are bucket `site` cu limita 60/5 min. Pe toate cererile publice prin același proxy, acesta este global. La 200 de utilizatori, login-urile legitime pot fi blocate.

## Constatări P1

### SEC-006 · Headere HTTP de securitate absente

Răspunsurile publice nu includ:

- `Strict-Transport-Security`;
- `Content-Security-Policy`;
- `X-Content-Type-Options`;
- `Referrer-Policy`;
- `Permissions-Policy`;
- `X-Frame-Options` sau `frame-ancestors`.

Cloudflare/Caddy poate adăuga o parte, dar la audit nu erau în răspuns.

### SEC-007 · Firewall local permissive

Toate cele patru hosturi au UFW inactiv și `INPUT ACCEPT`; SSH ascultă pe 0.0.0.0/::. Routerul/ISP poate filtra, dar hostul nu are un defense-in-depth dovedit.

### SEC-008 · SMTP operațional pe identitate personală

Platforma folosește `SMTP_USER=zecelainfo@gmail.com`, cu credențial systemd. DNS-ul nu a expus la audit MX sau TXT/SPF/DMARC utilizabile. Livrarea și reputația pot afecta verificările, aprobările și facturile.

### SEC-009 · Lipsă audit administrativ general

Există ledger și evenimente de sesiune, dar nu un audit complet pentru:

- aprobare/respingere/suspendare cont;
- schimbări de configurare;
- acces la date și export;
- acțiuni de compensare;
- modificări de preț;
- intervenții de mentenanță.

### SEC-010 · Sursa de producție nu are istoric Git

Control plane live este un checkout fără commit. Nu se poate dovedi ce cod exact rulează, cine l-a modificat sau ce rollback este sigur.

### SEC-011 · Lipsă scanare CVE

`pip check` a raportat dependențe coerente, dar `pip-audit` nu este instalat. Nu s-a rulat un scanner CVE Python/OS/container. Nu există SBOM de producție.

### SEC-012 · Secret gate file este group-writable

Fișierul care deschide checkout-ul de plăți are mod `0664`. Orice proces compromis în grupul utilizatorului poate re-activa vânzările. Recomandare: fișier root/service-only, mod `0600`, semnătură și audit.

### SEC-013 · Lipsă suspendare și revocare completă a contului

Termenii permit suspendarea. UI/schema nu au status de cont. Ștergerea unui login token oprește autentificarea, dar nu revocă profilul Windows, Steam tokenul, media sau slotul în toate cazurile.

### SEC-014 · Profilul Windows nu are politică globală dovedită

Contul nu este admin, dar:

- shell-ul Windows/UI-ul nu este un boundary;
- nu există AppLocker;
- nu există probă pentru dialoguri de fișiere, protocoale URL și launcher-e;
- retenția profilelor și a tokenurilor Steam trebuie documentată GDPR.

## Matricea atacurilor cerute

| Întrebare | Rezultat |
|---|---|
| Acces la sesiunea altui utilizator | `PASS` în teste: query-uri owner-scoped |
| Acces la salvările altuia | `PASS` în teste: owner + grant |
| Utilizarea Steam a altuia | `PARTIAL`; profile separate planificate, A→B fizic lipsă |
| Modificarea soldului | `PASS` web: ledger doar server-side, idempotent |
| Ore gratuite repetate | `PASS` ca design; abuzul de identitate/telefon rămâne parțial |
| Pornirea mai multor sesiuni | `PASS`: index activ per cont |
| Manipularea rezervărilor | `PASS` în teste, însă ruta nouă este blocată |
| Modificarea parametrilor de alocare | `PASS`: acțiunile privilegiate sunt în worker |
| Endpoint admin | `PASS` public anonim; rol boolean în backend |
| Acces la desktop | `PARTIAL`: playerul capturează fereastra jocului, nu desktopul |
| Instalare aplicații | `FAIL`: AppLocker neintegrat |
| Acces la rețeaua internă | `PASS` parțial: nftables per sesiune blochează LAN/Tailnet/metadata |
| Mining neautorizat | `FAIL` ca boundary OS: fără AppLocker/restricții de proces complete |

## Securitatea rețelei

- Panoul public este filtrat prin Cloudflare și Caddy.
- PostgreSQL ascultă numai pe socket UNIX.
- Serviciile de control sunt pe loopback sau Tailscale.
- Media folosește endpointuri per sesiune și reguli nftables.
- Pe Rig 2 existau și tabele nftables owner-scoped pentru sesiuni anterioare; trebuie inventariate și curățate după crash.
- Regula de firewall a guestului acceptă Steam/Web; `FORWARD` are default drop, dar `INPUT` este accept.
- TURN/STUN există parțial; fallback-ul TURN complet nu este încă dovedit în browser.

## Date și secrete

- Cheile SMTP, Turnstile, transport plăți, SMS și profile sunt în fișiere private, nu în repository.
- Baza QA/producție și dump-urile sunt locale; dump-urile vechi nu au un sistem de criptare/off-site dovedit.
- Save Vault este `0700` și fișierele `0600`.
- Profilul LUKS este `0600 root:root`.
- Profilurile portabile au `0710 root:kvm`, iar fișierele QCOW2 sunt `0600`.
- `portable/1/seat-password` este `0600 root:root`.
- Există artefacte de recovery cu permisiuni root, inclusiv copii ale codului; necesită retenție și ștergere controlată.

## Securitate aplicație

- SQL: parametrizat în punctele sensibile; SQL dinamic provine din allowlists și constante.
- XSS: Jinja autoescape și UI textContent în fluxurile verificate.
- SSRF: providerii și Steam folosesc URL-uri fixe; nu a fost observat URL arbitrar din input.
- Upload: Save Vault impune 32 MiB, 96 fișiere și 24 MiB raw înainte de persistare.
- Path traversal: nume de salvare validate prin regex; profile și path-uri Windows verificate.
- IDOR: testele pentru sesiuni, tichete, salvări și Windows signaling trec.
- JWT/session: nu se folosește JWT pentru utilizator; tokenurile sunt opace și hash-uite.

## Remediere minimă înainte de reluarea auditului

1. Un singur model `accounts.status`: `PENDING_EMAIL`, `PENDING_APPROVAL`, `ACTIVE`, `SUSPENDED`, `DELETED`.
2. Eliminarea tuturor allowlist-urilor de cont pentru accesul comercial.
3. AppLocker, shell restriction, network/file policy și A→B→A.
4. Rate limiter per identitate/IP/asn/proxy cu bucket global mult mai mare și protectat.
5. Header security la Caddy/Cloudflare și test automat.
6. Firewall host cu default deny, SSH restriction și port inventory.
7. Audit log/admin actions și revocare completă.
8. Versionare Git, SBOM și scanner CVE.
9. SMTP tranzacțional cu SPF/DKIM/DMARC și bounce handling.
10. Secrete cu permisiuni minime și rotație documentată.

## Blocaje

- Fără acces explicit LUKS și la profiluri, nu se poate valida ștergerea și izolarea A→B→A pe hardware.
- Fără aprobarea proprietarului, nu se poate testa suspendarea/revocarea în timpul unei sesiuni.
- Fără un mediu staging identic, rezultatele VFIO/network nu se transferă automat în producție.
- Fără dashboardul de provideri, nu se poate confirma reconcilierea tuturor obligațiilor financiare.
