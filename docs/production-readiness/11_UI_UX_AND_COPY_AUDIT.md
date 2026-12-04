# 11 · UI/UX, loading screens și texte

## Verificare după deployment — 2026-12-04

- Copy public fără „pilot”, „beta”, „early access” sau „experimental”.
- Dashboard desktop și mobil fără overflow orizontal la 390 px.
- Cardurile GTA și CS2 încarcă artwork-ul real; un defect de stacking care
  ascundea imaginile a fost corectat.
- Mesajul de compensare distinge consumul zero de refund și afișează explicit
  bonusul de o oră.
- Capturi actuale:
  `runtime/production-hardening-test/screenshots/dashboard-games.png`,
  `dashboard-mobile.png`, `admin-dashboard.png` și
  `compensation-message.png`.
- Drepturile comerciale asupra artwork-ului rămân launch gate.

## Verdict

Designul public are o identitate premium credibilă și este responsive. Problema principală nu este aspectul general, ci contradicția dintre „produs lansat” și textele/elementele de pilot, plus lipsa stărilor reale de loading, coadă și eroare.

Scor UI/UX: **78/100**. Scor texte: **90/100**.

## Testare vizuală

Chromium headless:

- viewport-uri: 390×844, 768×1024, 1440×900, 1920×1080;
- pagini: `/`, `/solicita-acces`, `/conectare`, `/termeni`, `/confidentialitate`, `/cookies`, `/contact`;
- toate au răspuns HTTP 200;
- overflow orizontal: 0;
- imagini fără alt: 0;
- inputuri fără label/aria: 0;
- meniul mobil, footerul și formularele se adaptează;
- browserul a raportat 401 pentru `/api/profile` din scriptul global; este testul de sesiune, dar poluează consola.

Nu s-a executat axe complet în această etapă și nu s-au testat formularul și dashboardul live cu date reale. Lighthouse-ul istoric raporta 98 performance și 100 accessibility pe o variantă anterioară.

## Ce funcționează

- Hero, typography și paleta transmit tehnologie/performanță.
- Pagina publică are structură clară: jocuri, platformă, performanță, prețuri, FAQ.
- Site-ul afișează datele operatorului și ANPC.
- Formularul de acces explică aprobarea.
- Playerul are fullscreen, pointer lock, timer, meniu sesiune, scor/performanță.
- Footerul are contact, legal și informații companie.
- Stările de loading ale playerului folosesc etape reale, nu procente inventate.

## Probleme vizuale

1. Cardurile RTX de pe homepage au suprafețe goale; imaginile lipsesc sau nu se încarcă.
2. Cardul GTA nu are cover pe homepage.
3. Bannerul roșu „Browserul nu a putut captura mouse-ul. Încearcă din nou.” apare în capturi și domină jocul.
4. Sesiunea începe în meniul jocului, nu direct în gameplay; lipsesc ecrane specifice jocului.
5. `Sesiune`/`Capturează mouse-ul` pot concura vizual cu jocul dacă pointer lock eșuează.
6. Pe mobil, homepage-ul este lung; secțiunile sunt corecte, dar cardurile fără artwork par neterminate.
7. Nu există public status page, empty state pentru waitlist sau loading state pentru coadă.

## Inventar texte interzise / riscante

| Locație | Text actual | Problemă | Înlocuire propusă |
|---|---|---|---|
| meta homepage live | „accesul la pilotul CloudGaming.ro” | SEO pilot | „Acces pe bază de aprobare, cu jocuri RTX direct în browser.” |
| hero homepage live | „Pilot privat. Accesul la jocuri se acordă după aprobare.” | produs neînchis | „Accesul se activează după confirmarea și aprobarea contului.” |
| player preview live | „Previzualizare player” | produs nelansat | „Sesiune CloudGaming.ro” |
| secțiune prețuri | „1 oră de test gratuit” | testare/pilot | „1 oră gratuită de bun venit” |
| API 403 | „în pilotul privat Windows” | boundary tehnic expus | „pentru contul tău momentan” |
| player banner | „Browserul nu a putut captura mouse-ul. Încearcă din nou.” | tehnic și alarmant | „Dă click pe joc pentru a activa controlul.” |
| 403 config setup | „disponibilă în pilotul cu profil persistent” | pilot | „Configurarea Steam nu este disponibilă acum.” |
| audit/admin only | `Pilot Windows · În validare` | poate ajunge user dacă ruta e expusă | „Diagnostic intern · nu se publică” |
| formular default | „Bună, Paul! Te rog să-mi aprobi...” | personalizat nefiresc | „Bună! Aș dori acces la CloudGaming.ro.” |

Termenul „test” rămâne acceptabil numai în documente interne/QA. Nu trebuie să apară în UI public.

## Mesaje de eroare

### Stare goală

Azi, unele erori API sunt afișate direct. Recomandare:

- clientul păstrează un cod tehnic în diagnostic;
- UI primește mesaj comercial și următorul pas.

Exemplu:

> Sistemul de gaming nu este disponibil momentan. Nu ți-am consumat timp și încearcă din nou în câteva momente.

### Toate sistemele ocupate

> Toate sistemele noastre de gaming sunt ocupate momentan. Intră în lista de așteptare sau rezervă următorul interval disponibil.

### Pregătire

> Îți pregătim sistemul de gaming. Te anunțăm aici la fiecare etapă.

### Steam

> Conectează-te la contul Steam pentru a continua. Codurile Steam Guard rămân confidențiale și se introduc numai în fereastra Steam.

### Gata

> Totul este pregătit. Jocul tău începe imediat.

### Conexiune pierdută

> Conexiunea cu sistemul de gaming a fost întreruptă. Încercăm să te reconectăm automat.

### Eroare tehnică

> Momentan nu am reușit să pornim sesiunea ta. Timpul de gaming nu a fost consumat, iar echipa noastră a fost notificată automat.

## Loading screens per joc

### Cerințe obligatorii

- imagine reprezentativă pentru joc, fără a pretinde gameplay live;
- logo CloudGaming.ro;
- numele jocului;
- mesaj de etapă real;
- indicator determinat: reservation, GPU, VM, Steam, first frame;
- time estimate doar când există date suficiente;
- fallback grafic local;
- preload și format AVIF/WebP;
- atribuire/licență pentru fiecare artwork.

### Arhitectură propusă

```text
assets/loading/<app_id>/
  cover.avif
  cover.webp
  mobile.avif
  manifest.json
    title
    credit
    license_reference
    dominant_color
    focal_point
    sha256
```

Backend-ul trimite app ID-ul și starea reală. Frontend-ul alege assetul și mesajul. Manifestul este verificat în build; fallback-ul afișează un fundal CloudGaming generic.

### Surse de imagini

- materiale promoționale aprobate de publisher;
- capturi proprii ale jocului, realizate în mediu autorizat;
- imagini licențiate comercial cu dovadă păstrată;
- imagini proprii CloudGaming, dacă nu există drepturi pentru artwork.

Nu se descarcă aleatoriu imagini de pe Steam, fan sites sau search engines.

### Stări reale

| Stare | Mesaj |
|---|---|
| `REQUESTED` | „Îți rezervăm o configurație disponibilă.” |
| `PREPARING_GPU` | „Pregătim placa video dedicată.” |
| `BOOTING_VM` | „Sistemul tău este pornit. Pregătim jocul.” |
| `AUTH` | „Conectează-te la Steam pentru a continua.” |
| `LAUNCHING` | „Lansăm jocul.” |
| `READY` | „Totul este pregătit.” |
| `FAILED` | mesaj empatic + compensare |
| `QUEUED` | poziție și estimare |

Procentele sunt interzise dacă nu derivă dintr-un progres real.

## UX produs

### Homepage

- înlocuire copy pilot;
- completare artwork;
- status public de disponibilitate;
- link clar la lista de așteptare când e plin;
- secțiune „teste” eliminată.

### Înregistrare

- bulk approval admin;
- email automat la aprobare;
- stare pending ușor consultabilă;
- opțiune resend;
- mesaj personal, nu „Bună, Paul”.

### Dashboard

- secțiune dedicată incidentelor și compensării;
- status worker/GPU/rezervare real;
- istoricul comenzilor cu factura și refund;
- profil Steam cu unlink și revocare.

### Sesiune

- loading specific jocului;
- queue screen;
- fullscreen din primul click;
- pointer-lock recovery discret;
- mesaj 5-minute real;
- acces la ore fără părăsirea sesiunii;
- ieșire controlată și confirmare de salvare.

### Mobile

- nu se promite gameplay validat pe telefoane până nu există test;
- se afișează cerințe minime;
- gamepad, touch, clipboard și fullscreen primesc mesaje explicite.

## Verdict

Designul reține atenția și transmite potențial premium. Încrederea este afectată de cuvintele „pilot/test/previzualizare”, artwork-ul lipsă și expunerea erorilor tehnice. Corectarea textelor este ieftină și trebuie făcută înaintea oricărui alt redesign.
