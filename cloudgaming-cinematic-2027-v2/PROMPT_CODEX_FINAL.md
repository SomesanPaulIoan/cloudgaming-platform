# CloudGaming.ro — homepage final cinematic overhaul (FINAL BRIEF)

Vreau să transform homepage-ul CloudGaming.ro în cea mai spectaculoasă versiune de până acum, folosind exact direcția vizuală cinematică deja aprobată: negru profund, verde electric, rocă vulcanică, lumină atmosferică, artwork bogat și tipografie premium.

IMPORTANT: nu mai pornești de la zero și nu inventezi un alt stil. Implementezi pagina pe baza referințelor din arhivă.

## 1. Obiectiv general
Construiește homepage-ul final ca o experiență coerentă, foarte premium și foarte spectaculoasă, folosind aceleași principii vizuale pe tot site-ul:
- fundal cinematic dark cu rocă vulcanică;
- accente verzi puternice, dar controlate;
- mult mai mult spațiu între secțiuni;
- mai mult spațiu intern în fiecare secțiune;
- layout mai aerisit decât în randările anterioare;
- atmosferă de produs premium, nu de SaaS generic.

Vreau aceeași energie vizuală, dar cu mai mult aer. Pagina trebuie să respire.

## 2. Ordinea referințelor din arhivă
Respectă această ordine de prioritate:
1. `references/07-airier-full-homepage-latest.png` — direcția globală cea mai apropiată de ce vreau acum.
2. `references/01-hero-catalog.png` — referință principală pentru hero și catalog.
3. `references/02-how-it-works.png` — referință autoritară pentru secțiunea „Cum funcționează”.
4. `references/03-performance-devices.png` — referință pentru zona de performanță și dispozitive.
5. `references/04-full-homepage.png` — structură generală și legătura dintre secțiuni.
6. `references/06-pricing-faq-footer-detail.png` — pricing, FAQ, CTA și footer.

Dacă există neconcordanțe, `07-airier-full-homepage-latest.png` are prioritate pentru compoziție și aerisire.

## 3. Elemente obligatorii de stil
Păstrează peste tot:
- aceeași familie tipografică / aceeași personalitate tipografică ca în referințe;
- aceeași paletă negru + verde neon + alb/gri cald;
- aceeași rocă / același relief / aceeași atmosferă;
- aceleași tipuri de glow, aceleași contururi, aceeași profunzime;
- aceeași calitate premium pe tot homepage-ul.

Nu vreau secțiuni care par făcute de altă echipă.

## 4. Aerisire — feedback nou foarte important
Aici este una dintre cele mai importante modificări:
- mărește spațiul vertical dintre secțiuni;
- mărește spațiul intern în hero, catalog, performanță, pricing și footer;
- cardurile să nu fie înghesuite;
- titlurile și subtitlurile să aibă mai mult loc să respire;
- grilele să aibă gap-uri puțin mai mari;
- FAQ și pricing să nu pară comprimate;
- păstrează dramatismul vizual, dar redu senzația de „prea plin”.

Nu exagera până la aspect gol. Vreau o pagină mai aerisită, nu o pagină rară.

## 5. Conținutul homepage-ului
Structura finală trebuie să includă, în această ordine:
1. Header
2. Hero
3. Catalog / jocuri
4. Cum funcționează
5. Performanță / infrastructură
6. Dispozitive / avantaje
7. Pricing + Founder Pack
8. FAQ
9. CTA final
10. Footer

Nu elimina nicio secțiune importantă.

## 6. Hero
Titlu exact:
- Gaming ultra-performant.
- Direct în browser.

Subtitlu exact:
Joacă titlurile tale preferate pe configurații NVIDIA GeForce RTX 5080, RTX 4090 și RTX 4080, cu streaming de până la 1440p și 60 FPS. Fără instalări. Fără abonament obligatoriu.

CTA principal: Începe gratuit
CTA secundar: Explorează jocurile

Păstrează atmosfera cinematică și imaginea spectaculoasă din browserul ilustrat.

## 7. Catalog
Secțiunea trebuie să rămână foarte atractivă.
Nu afișa jocuri ca disponibile dacă nu sunt READY și commercial_authorized.
Păstrează conexiunea cu backend-ul și nu inventa disponibilitate.

## 8. Cum funcționează
Această secțiune trebuie să fie implementată cât mai fidel după `references/02-how-it-works.png`.
Nu reinterpretăm designul.

## 9. Performanță / plăci video — feedback nou important
Aici vreau o îmbunătățire clară față de randările anterioare.

În locul plăcilor video stilizate/generate, vreau să folosești poze reale cu modelele NVIDIA Founders Edition, cât mai curate și premium vizual.

Modelele din infrastructură sunt:
- 10 × RTX 5080
- 5 × RTX 4090
- 4 × RTX 4080 SUPER

Vreau ca aceste numere să fie integrate elegant în design, nu aruncate brut.
Exemple de formulare potrivite:
- 10 × RTX 5080
- 5 × RTX 4090
- 4 × RTX 4080 SUPER

sau
- Infrastructură: 10 GPU-uri RTX 5080
- Infrastructură: 5 GPU-uri RTX 4090
- Infrastructură: 4 GPU-uri RTX 4080 SUPER

Alege varianta care arată cel mai premium.

IMPORTANT:
- păstrează prezentarea vizuală premium, ca niște „hero objects” de produs;
- folosește fotografii reale FE sau imagini oficiale curate, dacă drepturile și implementarea permit;
- nu folosi poze low-quality sau decupaje urâte;
- dacă trebuie să descarci imaginile, preferă imagini oficiale NVIDIA sau imagini curate deja disponibile în proiect;
- dacă nu poți folosi legal/public poze oficiale, semnalează clar și păstrează fallback-ul vizual premium.

## 10. Founder Pack și prețuri
Nu modifica prețurile.
Păstrează exact strategia comercială reală și datele din backend.

Pachetele:
- Starter: 2 ore — 10 lei
- Gamer: 10 ore — 40 lei
- Pro Gamer: 50 ore — 150 lei
- Ultra: 100 ore — 250 lei
- Founder Pack: 10 ore — 29 lei

Founder Pack rămâne piesa centrală în pricing.
Disponibilitatea și contorul trebuie să rămână reale, din backend.

## 11. FAQ, CTA și footer
Păstrează finalul paginii în aceeași atmosferă premium.
FAQ-ul trebuie să fie aerisit și ușor de scanat.
CTA-ul final trebuie să arate spectaculos, dar curat.
Footer-ul trebuie să fie elegant, compact și integrat natural.

## 12. Restricții
Nu modifica:
- backend-ul comercial;
- prețurile;
- stările jocurilor;
- sistemul de streaming;
- VM-urile;
- mining-ul;
- scheduler-ul;
- logicile de plăți;
- soldurile;
- conturile.

Un alt agent poate lucra la infrastructură; nu-i suprascrie modificările.

## 13. Implementare obligatorie
Nu simula pagina cu o singură imagine mare.
Toate secțiunile trebuie implementate real, în HTML/CSS/componente reale.
Imaginile din arhivă sunt referințe vizuale și assets, nu un screenshot pus ca background.

## 14. Testare și iterații
Vreau minimum 3 iterații reale:
1. prima transpunere;
2. ajustarea spațierii, luminii, tipografiei și compoziției;
3. polish final.

Fă capturi Playwright și compară vizual cu referințele.
Testează desktop, tabletă și mobil.

## 15. Livrare finală
La final vreau:
- homepage implementat și publicat;
- design mult mai aerisit;
- aceeași direcție cinematică pe tot site-ul;
- plăci video FE reale, dacă implementarea și drepturile permit;
- numărul de plăci integrat elegant în secțiunea de performanță;
- capturi BEFORE / AFTER;
- commit, tag și rollback.

Lucrează în TOKEN EFFICIENCY MODE.
Nu mai experimenta cu stiluri noi.
Vreau această direcție, dusă la nivelul maxim.
