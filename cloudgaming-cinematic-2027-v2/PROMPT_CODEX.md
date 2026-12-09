# CloudGaming.ro — cinematic homepage, final visual direction

Aceasta este o implementare web, nu un nou concept de design. Referințele PNG din arhivă sunt direcția vizuală aprobată. Vreau să transpunem cât mai fidel pe cloudgaming.ro atmosfera cinematică: rocă vulcanică neagră, fisuri verzi, arc de lumină verde, artwork bogat, tipografie puternică. Păstrează layout-ul compact, lizibil și premium. Nu reveni la fundaluri plate, mockup-uri goale sau la estetica SaaS generică.

## 0. Pornire și limite
- Inspectează repo-ul web actual și deployment-ul real; poate exista un agent separat care lucrează la secțiunea Cum funcționează sau la streaming. Coordonează branch/worktree și fișiere comune, păstrează modificările existente, nu face reset/clean distructiv. Citește doar fișierele necesare.
- Folosește arhiva din ~/cloudgaming-v2 (Rig 2) sau locația în care a fost copiată. Extrage într-un director separat, inspectează toate imaginile și citește acest fișier.
- Scope: homepage public, assets, stiluri și metadata aferente. Nu modifica streaming, Windows, mining, scheduler, acces, prețuri, plăți, facturare, conturi, solduri sau rezervări. Păstrează rutele, linkurile, politicile legale și backend-ul real. Nu afecta alte site-uri.
- Fără beta/pilot pe homepage. Condițiile aprobării contului și telefonului pentru feedback rămân explicate transparent în fluxul signup. Nu promite acces instant pentru un cont neaprobat.
- Nu publica un titlu ca jucabil fără READY și commercial_authorized; nu modifica aceste stări. Nu inventa testimoniale, parteneriate NVIDIA, metrici, inventar sau vânzări. Nu efectua tranzacții reale.

## 1. Ordinea de prioritate a referințelor
1. `references/01-hero-catalog.png` — referința PRINCIPALĂ pentru header, hero, banda de specificații și catalog. Acesta este designul care mi-a plăcut foarte mult. Reproduce compoziția, paleta, roca, lumina și imaginea browserului cu mașina la apus.
2. `references/02-how-it-works.png` — secțiunea aprobată, autoritară pentru cei trei pași. Păstrează cardurile și imaginile identice.
3. `references/03-performance-devices.png` — scena hardware, GPU-urile pe rocă și laptopurile. Header-ul ilustrat aici NU se repetă în pagină.
4. `references/04-full-homepage.png` — ordinea secțiunilor, ritmul, continuitatea vizuală, pricing, FAQ, CTA și footer. Nu copia literal texte sau valori deformate de generarea imaginii.
5. `references/05-alternative-overview.png` — referință secundară de ansamblu, nu două coloane ale site-ului; pagina reală este o singură coloană verticală. `references/06-pricing-faq-footer-detail.png` este decupaj din 04, nu o altă ofertă comercială.

Dacă referințele diferă, respectă ordinea de mai sus. Textele și valorile din acest brief/backend au prioritate față de orice text ilustrativ. Nu folosi capturile complete ca fundal al paginii. Toate titlurile, CTA-urile, prețurile, cardurile funcționale, linkurile și FAQ trebuie să fie HTML real. Imaginile de referință sunt randări raster, nu fișiere Figma; fontul exact nu este identificabil. Folosește fontul existent dacă este apropiat sau Geist/Inter (alege după overlay vizual), cu diacritice corecte. Nu pretinde că ai identificat fontul original.

## 2. Design system
- Fond: #050705 / #080A08; suprafețe: #10150F / #141914; text #F7F7F7; text secundar #C0C4BD; borduri #30382B. Verde neon #A3FF12 (accent mai acid #B5FF00), verde închis #233A09. Valori aproximative: eșantionează referința și ajustează după capturi.
- Font geometric sans-serif, weight 700–800 pentru titluri; tracking -0.045em până la -0.055em; line-height 0.98–1.08. Corp 16–19px, 1.5 line-height. Eyebrows 13–15px uppercase, tracking .10–.16em, linie neon în stânga 42–48px.
- Container max 1500–1540px, margini fluide 5–7% pe ecrane mari, 20–24px pe mobil. Hero H1 orientativ clamp(36px,4.1vw,76px), titluri secțiuni clamp(32px,3vw,56px). Evită titluri prea mari care împing CTA-ul sub fold.
- Butoane principale neon, text aproape negru, radius 10–14px, height 48–56px. Secundare transparente cu border gri sau neon. Carduri radius 16–24px, gradient charcoal foarte subtil; glow localizat, nu border neon pe toate.
- Fundalurile trebuie să se lege între secțiuni. Folosește `rock-strip-hero.png`, `rock-texture-left.png`, `background-bottom.png`, `arc-texture.png` ca elemente decorative, CSS radial gradients pentru atmosferă și măști/feather pentru tranziții. Fără rosturi dreptunghiulare vizibile, fără repetare evidentă, fără parallax agresiv. Nu extinde artificial un crop mic dacă devine pixelat. Acestea sunt decupaje din compoziții, nu o textură curată seamless; adaptează măștile și layout-ul pentru continuitate.

## 3. Header și hero — reproduce 01
Header ~76px, wordmark alb CloudGaming și .ro neon, icon cloud outline cu triunghi play (vezi `assets/hero-logo-reference.png`; recreează vectorial folosind geometrie simplă, nu folosi wordmark raster ca text principal). Navigație Jocuri / Cum funcționează / Performanță / Prețuri; Intră în cont outline și Începe gratuit neon. Sticky discret, contrast și focus corecte. Pe mobil meniu accesibil.

Hero două coloane aproximativ 46/54. Stânga text, dreapta browser în perspectivă pe rocă, cu apus portocaliu natural. Folosește `assets/hero-browser-rocks.png` ca imagine ilustrativă exactă, cu fade în fundal. Nu înverzi apusul. Nu adăuga player real dacă nu există video autorizat; triunghiul play din artwork este ilustrativ, nu un control fals (marchează vizual ca ilustrație sau elimină-l discret dacă induce în eroare).

Eyebrow: CLOUD GAMING DE PERFORMANȚĂ
H1 pe două rânduri:
Gaming ultra-performant.
Direct în browser.
Primul alb, al doilea neon. Păstrează exact formularea.
Subtitlu: Joacă titlurile tale preferate pe configurații NVIDIA GeForce RTX 5080, RTX 4090 și RTX 4080, cu streaming de până la 1440p și 60 FPS. Fără instalări. Fără abonament obligatoriu.
(În versiunea live există o repetare „Direct în browser” la finalul subtitlului; elimin-o aici, titlul deja o transmite.)
CTA: Începe gratuit / Explorează jocurile. Sub ele: Prima oră de gaming este din partea noastră, după aprobarea contului și conform condițiilor ofertei.
Banda de specificații peste roca de la baza hero: Până la 1440p | 60 FPS | NVIDIA RTX. Iconuri vectoriale simple, separatoare verticale. Text discret: Performanță validată în benchmark-uri de streaming; experiența variază în funcție de joc, dispozitiv și conexiune. 1440p/60 nu este o garanție de gameplay. Nu promite 60ms, 4K sau 120FPS.

## 4. Catalog — reproduce 01, conectat la starea reală
Eyebrow: CATALOGUL DE JOCURI. Titlu: Ce jucăm astăzi? Subtitlu: Descoperă următoarea ta aventură. CTA: Explorează catalogul.
Desktop: text stânga ~27%, carduri ilustrate dreapta. Folosește `category-adventure.png`, `category-racing.png`, `category-action.png`, `category-strategy.png` pentru Aventură, Curse, Acțiune, Strategie. Textele și săgețile sunt HTML, iar artwork-ul este decorativ. Dacă nu există filtru funcțional, nu crea linkuri moarte către categorii: du CTA la catalog și tratează cardurile ca ilustrații. Nu sugera că fiecare categorie are jocuri disponibile dacă nu are.
Când există titluri reale READY + commercial_authorized, coperțile reale licențiate pot apărea în locul/în completarea cardurilor de categorie. Fără jocuri necalificate prezentate drept disponibile. Dacă lista este goală, păstrează designul cinematic al categoriilor și mesaj clar: „Catalogul este actualizat pe măsură ce jocurile devin disponibile.” Nicio disponibilitate inventată.
Menționează pe scurt diferența free-to-play / licență personală. Jocurile gratuite nu necesită cumpărarea jocului; pentru cele cu plată utilizatorul folosește licența proprie. Verifică drepturile imaginilor de joc și înlocuiește doar materialele a căror utilizare nu este autorizată, păstrând compoziția vizuală.

## 5. Cum funcționează — reproduce 02 exact
Eyebrow CUM FUNCȚIONEAZĂ; titlu „Cum începi” alb / „o sesiune.” gri cu punct neon. În dreapta, separator vertical, icon cloud outline și text: Hardware-ul rămâne responsabilitatea noastră. Tu ai nevoie doar de browser, de cont și de o conexiune stabilă.
Trei carduri egale, gap 24–28px, padding 18–20px, radius ~24px. Preview-urile `step-01-signup.png`, `step-02-library.png`, `step-03-stream.png` în această ordine. Păstrează artwork-ul și proporțiile; sunt mockup-uri illustrative, nu formulare/player active. Nu schimba formularul real după mockup. Numere 01/02/03 în casetă mică outlined neon, linie gri, titlu, descriere sub titlu.
01 Creează-ți contul — Pregătește-te pentru prima ta sesiune de gaming.
02 Alege jocul — Selectează titlul preferat și folosește contul tău de gaming.
03 Joacă-te — Intră direct în joc, din browser, fără instalări pe laptop.
Banner îngust centrat cu icon fulger: Poți porni imediat dacă există o configurație disponibilă sau poți rezerva un interval pentru mai târziu.
Folosește fundalul cinematic și accentele luminoase identice cu referința; păstrează munca deja făcută pe secțiune dacă este în curs.

## 6. Performanță și dispozitive — reproduce 03
Eyebrow PERFORMANȚĂ. Titlu „Performanță de top.” / „NVIDIA GeForce RTX.” (verde). Subtitlu: Configurații dedicate pentru gaming, cu streaming de până la 1440p și 60 FPS.
Dreapta: `gpu-stage.png` (artwork compozit cu trei GPU-uri pe socluri vulcanice); etichete RTX 5080 / RTX 4090 / RTX 4080 în HTML dacă sunt separate, evită dublarea textelor deja din crop. Artwork-ul este o ilustrație, nu fotografie exactă a hardware-ului instalat; dacă se folosesc fotografii oficiale, verifică licențele și modelele. Nu afirma inventar pe baza randării. Modelele reale provin din datele existente.
Banda: Până la 1440p | 60 FPS | GPU dedicat. Păstrează disclaimerul benchmark-urilor.
Subsecțiune ACCESIBILITATE: Gaming direct de pe laptop. Text: Bucură-te de performanța unui PC de gaming pe dispozitivul tău, printr-un browser compatibil și o conexiune stabilă. `device-stage.png` în dreapta, mască pentru topirea în fundal. Beneficii în linie: Fără instalări pe laptop / Fără abonament obligatoriu / Joacă acum sau rezervă. Nu promite suport telefoane/TV ori controller nevalidat.

## 7. Prețuri — 04/06, dar valori reale
Eyebrow PREȚURI. Titlu: Alege pachetul potrivit. Subtitlu: Plătești doar timpul de gaming. Fără abonament lunar obligatoriu.
Founder Pack ca un banner premium pe o rocă iluminată discret, cu icon coroană outlined, mult spațiu negativ, text și ofertă clară. Titlu: Fă parte dintre primii 100. Subtitlu: Devino Founding Member și bucură-te de 10 ore de gaming la un preț exclusiv. 29 lei; referință 40 lei (prețul standard pentru 10 ore); 27,5% mai puțin, 2,90 lei/oră. Statut permanent Founding Member, badge exclusiv în profil. CTA Devino Founding Member. O singură achiziție/utilizator; maximum 100 de cumpărători. Disponibilitate și progress din backend existent; nu hardcoda 37/100 sau 100/100, niciun număr din randare. Dacă API e indisponibil, nu inventa un contor. Dacă e sold out, dezactivează oferta corect.
Patru carduri în același rând desktop, layout 2×2 sau vertical pe mobil; toate accesibile fără carusel ascuns. Date de verificat cu backend:
Starter: 2 ore — 10 lei — 5 lei/oră.
Gamer: 10 ore — 40 lei — 4 lei/oră — 20% față de costul/oră Starter.
Pro Gamer: 50 ore — 150 lei — 3 lei/oră — 40% față de Starter.
Ultra: 100 ore — 250 lei — 2,50 lei/oră — 50% față de Starter.
Folosește recomandat pentru Gamer, nu pretinde popularitate fără date. Prețurile, soldurile și CTA-urile rămân legate de sistemul comercial real, nu modifica backend-ul. Prima oră gratuită după aprobarea contului, conform condițiilor. Pachetele includ timpul de gaming; jocurile cu plată necesită licență proprie. 1440p fără cost suplimentar, când jocul/dispozitivul/conexiunea permit.

## 8. FAQ, CTA și footer — finalul din 04/06
Titlu Întrebări frecvente. Subtitlu Răspunsuri rapide la cele mai importante întrebări. Două coloane desktop, una mobil; accordion compact, focus/aria-expanded și tastatură. Păstrează răspunsurile existente corecte și cele opt întrebări: Ce este CloudGaming.ro? / Pot juca de pe MacBook? / Am nevoie de un PC performant? / Trebuie să cumpăr jocurile? / Ce conexiune la internet îmi trebuie? / Cum funcționează pachetele de ore? / Trebuie să rezerv? / Cum pot testa gratuit?
CTA cinematic cu rocă și lumină verde în spate, fără slogan forțat: Începe experiența CloudGaming.ro. Subtitlu: Creează-ți contul, primește aprobarea și bucură-te de prima oră gratuită, conform condițiilor ofertei. Buton Începe gratuit. Footer compact cu logo, linkuri Platformă / Cont / Legal, datele reale ale societății și contact, copyright dinamic. Păstrează toate linkurile legale existente și nu inventa conturi social media.

## 9. Implementare și verificare vizuală
- Folosește PNG-urile originale din arhivă pentru lucru; livrează WebP/AVIF optimizate local dacă aspectul rămâne fidel. Folosește CSS masks și gradient pentru îmbinarea decupajelor. Nu folosi fonturi externe inutile și nu schimba toate stilurile globale fără motiv. Imaginile decorative au alt=""; imaginile informative au alt adecvat. Evită butoane false în previzualizări. Asigură contrast WCAG și prefers-reduced-motion. Nicio animație care consumă GPU permanent.
- 1602×981 este referința detaliată pentru hero; 1672×941 pentru cei trei pași; 1602×982 pentru hardware; 1024×1536 este overview, nu dimensiunea finală a paginii web. La desktop, testează capturi de secțiune la lățimile native, 1440, 1920; la mobil 375/390 și tabletă 768/820. Pe mobil, stivuiește text/imagine și cardurile, păstrează CTA vizibil, nu micșora pagina desktop. Fără overflow.
- Execută minim trei iterații reale: compoziție și proporții, lumină/artwork și tipografie, responsive și detalii. Capturează Playwright după fiecare. Inspectează imaginile efectiv dacă integrarea modelului permite; altfel utilizează image diff/overlay pentru secțiuni și explică limita. Compară vizual cu 01/02/03, nu doar cu overview. Nu pretinde că ai obținut pixel-perfect dacă există diferențe.
- Testează rutele, CTA, catalogul gol și populat cu date QA, signup link, pricing și Founder Pack (fără plăți reale), accordion, meniu, focus, axe, Lighthouse, imagini, consolă. Verifică că marketingul nu consumă resurse în playerul de gaming. Nu introduce biblioteci grele.
- Deploy web numai după validare, cu backup și rollback, coordonat cu ceilalți agenți; confirmă domeniul public și health. Commit separat, capturi BEFORE/AFTER pentru toate secțiunile, raport scurt cu diferențe, teste, limitări și rollback. Nu schimba prețurile, stările jocurilor sau infrastructura. Lucrează în TOKEN EFFICIENCY MODE.

Obiectiv: prima randare aprobată să fie recognoscibilă imediat în implementare, iar restul paginii să pară proiectat de aceeași echipă. Nu mai inventa alt stil. Implementează, verifică vizual, rafinează, publică modificările web validate.
