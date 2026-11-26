# Conturi, email și catalog

Conturile existente intră în continuare cu utilizator și parolă. Conturile noi folosesc email și parolă. Versiunea termenilor și momentul acceptării se înregistrează la crearea contului. Linkurile de confirmare expiră după 24 de ore, sunt de unică folosință și pot fi retrimise după două minute. Mesajele de contact apar în Administrare → Mesaje de contact.

## Activare SMTP

Configurează în mediul procesului Flask `SMTP_HOST`, `SMTP_PORT` (implicit 465, TLS implicit) și `SMTP_FROM`. Pentru un releu autentificat setează și `SMTP_USER` și `SMTP_PASSWORD` dintr-un fișier de mediu protejat sau din secret store. După repornirea controlată a serviciului web, verifică înregistrarea din browser și livrarea pe o adresă de test. Linkul HTTPS trebuie deschis de pe un dispozitiv conectat la tailnet. Nu pune credențialele în Git.

## Google OpenID Connect

Catalogul de identități suportă cheia unică `(provider, subject)`. Interfața marchează Google ca fiind în pregătire. Înaintea activării, alege domeniul privat autorizat (sau domeniul propriu pentru lansare), creează un client Web în Google Cloud și verifică în Google Auth Platform că URL-ul complet de callback al domeniului ales poate fi înregistrat. Integrarea trebuie să valideze semnătura tokenului, emitentul, audiența, expirarea, nonce și state, să folosească PKCE și să păstreze subiectul Google ca identificator. La coincidență de email cu un cont deja existent, leagă providerul numai după autentificarea utilizatorului în acel cont. Cere acceptarea termenilor înainte de prima sesiune. [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)

## Lansare

RTX 4090 este singurul profil conectat la schedulerul pilot. RTX 5080 și RTX 4080 sunt în catalog ca planificate. Activarea necesită inventar, teste passthrough și NVENC și integrarea schedulerului pentru fiecare tip. Pachetele rămân gratuite în pilot.

Înainte de lansare publică, completează politicile cu identitatea și datele operatorului, temeiul prelucrării, destinatarii, transferurile, perioadele de retenție și procesul pentru drepturile persoanelor. Verifică cerințele privind contractele de închiriere, licențele, cookies și plățile, după caz. [Regulamentul UE privind protecția datelor](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32016R0679) · [Directiva ePrivacy](https://eur-lex.europa.eu/eli/dir/2002/58/art_5/par_3/oj/eng)

## Cereri de acces și aprobare

Pe adresa publică, „Solicită acces” înregistrează emailul, parola sub formă de hash, acceptul termenilor și mesajul pentru administrator. Contul rămâne blocat până la confirmarea emailului și aprobarea separată. Administratorul vede cererile în **Cont și activitate → Administrare → Cereri de acces**. Butonul de activare este disponibil pentru cererile confirmate. Aprobările păstrează data și ID-ul administratorului. Conturile existente fără cerere păstrează regulile anterioare.

### Activare email

Configurează în mediul serviciului, prin mecanismul de secrete existent, `SMTP_HOST`, `SMTP_FROM`, opțional `SMTP_PORT` (implicit 465, TLS implicit) și, dacă furnizorul cere autentificare, `SMTP_USER` și `SMTP_PASSWORD`. După activare, un solicitant cu cerere în așteptare poate reveni la formular, introduce adresa și apăsa „Retrimite confirmarea emailului”. Nu există trimitere retroactivă automată. Livrarea și confirmarea cu un furnizor real trebuie testate înainte de anunțarea accesului.

### Activare Google

Folosește originea `https://cloudgaming.ro` cu DNS și TLS funcționale. În Google Cloud creează un client OAuth pentru aplicația web și înregistrează redirectul exact `https://cloudgaming.ro/auth/google/callback`. Configurează `GOOGLE_CLIENT_ID` și `GOOGLE_CLIENT_SECRET` în mediul serviciului. Butoanele devin disponibile numai pe originea domeniului și numai cu ambele valori. Fluxul folosește state de unică folosință, nonce, PKCE și verificarea semnăturii tokenului. Adresele Google verificate duc la aceeași coadă de aprobare. Pentru conturi Google cu adrese pe care Google nu le găzduiește, folosește fluxul prin email. Conturile existente nu se asociază automat cu Google. Verificarea live necesită clientul OAuth și domeniul.

### Deploy și revenire

Aplică întâi `migrations/account-access.sql` în baza controllerului. Migrarea introduce tabelele pentru cereri și autentificare Google și păstrează conturile și sesiunile existente. Reîncarcă workerii Gunicorn ai platformei care partajează baza, ca aceeași verificare de aprobare să se aplice pe toate gateway-urile. Pentru rollback, folosește fișierele salvate în directorul indicat de `runtime/access-requests-rollback-directory`. Păstrează tabelele și cererile pentru recuperare. După ce există solicitări confirmate, păstrează verificarea aprobării în orice rollback de cod ca să previi accesul înainte de aprobare.

Aprobarea contului oferă acces la zona de cont. Lansarea GTA rămâne supusă politicii separate de pilot a platformei.

Contul operatorului `paul` are rol de administrator global. Gateway-ul public permite aprobarea cererilor pentru administratori. Administrarea conturilor, creditelor și inventarului se folosește din dashboardul privat Tailscale.

Conectarea prin parolă se face cu adresa de email confirmată. Numele tehnic al contului rămâne intern pentru compatibilitate cu sesiunile pilot existente. Conturile create din dashboard de un administrator sunt aprobate la creare și își confirmă separat adresa de email.

### Gmail pentru pilotul de pe domeniu

Gateway-ul `cloudgaming-domain-origin.service` folosește identitatea
`CloudGaming.ro <zecelainfo@gmail.com>` prin TLS implicit pe
`smtp.gmail.com:465`. Parola de aplicație este încărcată cu
`LoadCredential=smtp-password:%h/.config/cloudgaming/domain-smtp-password`
dintr-un fișier cu mod 0600, în afara repository-ului. Drop-in-ul
`smtp.conf` configurează numai serviciul de domeniu.

Google a acceptat autentificarea SMTP și un mesaj de diagnostic către
căsuța expeditorului. Înregistrarea pe domeniu afișează retrimiterea
confirmării. Vizibilitatea mesajului în inbox și deschiderea linkului de
confirmare se verifică la prima înscriere reală. Pentru dezactivare,
retrage numai drop-in-ul SMTP și reîncarcă serviciul de domeniu într-o
fereastră fără sesiuni.

### Notificări pentru cererile confirmate

Confirmarea emailului înscrie notificarea în `access_request_notifications`
în aceeași tranzacție. Cererile Google noi intră în coadă când Google
confirmă adresa. `cloudgaming-access-mailer.service` folosește aceeași
configurație SMTP și credentialul systemd al gateway-ului. Destinatarul
se configurează prin `PCG_ACCESS_NOTIFICATION_TO` în drop-in-ul
`recipient.conf`. Trimiterile eșuate sunt reîncercate cu backoff.
Trimiterea marcată ca acceptată de SMTP nu se reia. O întrerupere între
acceptarea SMTP și commit-ul PostgreSQL poate provoca o reîncercare.

Linkul din mesaj este `https://cloudgaming.ro/cont#administrare`.
Dacă administratorul trebuie să se conecteze, linkul păstrează destinația
după autentificare. Conturile cu adresă neconfirmată apar separat și nu
pot fi aprobate. Pentru pauză, oprește workerul. Coada se păstrează.
