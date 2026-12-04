# Pagina publică CloudGaming.ro

Versiunea din 22 noiembrie 2026 este publicată la [gateway-ul HTTPS](https://31.97.46.227/). Pagina folosește Flask și Jinja din aplicația existentă. Login-ul folosește același API și același cookie ca dashboardul.

## Conținut și surse

- GET / folosește `templates/landing.html` și componentele de cont din `templates/landing-account.html`. Stilurile și interacțiunile sunt în `static/landing.css` și `static/landing.js`. `static/main.js` păstrează fluxurile de autentificare și verifică dacă datele de rezervare au controale în pagina curentă.
- PostgreSQL furnizează build-urile GTA cunoscute și numărul plăcilor cu heartbeat recent, fără publicarea identificatorilor rig-urilor sau GPU-urilor. O copie instalată nu garantează un loc disponibil. Dashboardul aplică regulile existente de acces și alocare.
- Ilustrația generată pentru acest release reprezintă o scenă fictivă. Variantele WebP pentru hero au aproximativ 89 KB la 1440 px și 26 KB la 720 px. Imaginea Open Graph și faviconul se află în `static/art/`.
- CTA-ul „Solicită acces” folosește formularul de contact existent. Formularul înregistrează o solicitare pentru echipa pilot. Crearea directă de cont și plata comercială nu sunt deschise pe gateway-ul public.
- Pagina 404 se afișează pentru navigări HTML către adrese publice necunoscute. Rutele API, de gaming și cele interne își păstrează verificările de acces.

## Verificări

- Testele repository-ului au rulat cu PostgreSQL separat. 29 au trecut și 3 au fost sărite de suite.
- Chromium a verificat 375, 390, 768, 1280, 1440 și 1920 px. Testele au inclus overflow, resurse, meniu mobil și Escape, filtrarea edițiilor, FAQ, CTA și 404. Trimiterea formularului de contact a fost testată în baza izolată.
- Login-ul, dashboardul, catalogul autentificat și deconectarea browserului de test au fost verificate și pe gateway-ul public.
- Lighthouse mobil pe IP a raportat Performance 98, Accessibility 100, SEO 69, LCP 1,52 s și CLS 0 în rularea salvată. Auditul de indexabilitate eșuează intenționat pe IP, iar celelalte audituri SEO punctate trec. Rezultatele de laborator pot varia.
- Capturile și raportul Lighthouse sunt în `runtime/landing-screenshots/`.
- HTTPS a trecut pentru gateway-ul public, zecelaexamene.ro și www.zecelaexamene.ro. Vechea adresă pe 51443 prezintă un certificat autofirmat la verificarea standard. Acest release nu schimbă certificatele ori configurația VPS.

## Lansare pe domeniu și rollback

Pentru indexare, domeniul trebuie să aibă DNS, TLS și originea Flask configurată pentru `https://cloudgaming.ro`. Până atunci, IP-ul public rămâne cu noindex și robots.txt închis. Lansarea comercială necesită datele operatorului, revizuirea documentelor juridice, confirmarea drepturilor și tarifelor și o decizie privind înregistrarea publică.

Snapshotul anterior se găsește în `runtime/landing-rollback/`. Verifică întâi `sha256sum -c SHA256SUMS` din acel director. Pentru rollback imediat restaurează `app.py`, `static/main.js` și `templates/public.html` din snapshot. `templates/index.html` a fost păstrat. Dacă fișierele au primit modificări ulterioare, inversează doar diferențele release-ului. Trimite HUP numai procesului master Gunicorn care deservește aplicația CloudGaming pe 127.0.0.1:8879, după ce îi verifici executabilul și directorul de lucru. Verifică apoi pagina principală, `/health`, login-ul și zecelaexamene.ro prin HTTPS.
