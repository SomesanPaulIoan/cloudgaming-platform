# „Cum funcționează” — implementare și comparație

Sursa de adevăr este `reference.png` din arhiva
`cloudgaming-section-assets.zip`. Toate cele cinci PNG-uri furnizate au fost
verificate SHA-256 față de arhivă și păstrate nemodificate.

## Capturi

- `final/desktop-1672x941.png` — secțiunea finală la dimensiunea referinței;
- `final/live-production-1672x941.png` — aceeași secțiune capturată de pe
  `https://cloudgaming.ro` după publicare;
- `final/tablet-1024.png`, `final/tablet-768.png`, `final/mobile-390.png` —
  verificările responsive;
- `comparison-overlay-50.png` — referința și implementarea suprapuse;
- `comparison-side-by-side.png` — referință la stânga, implementare la dreapta;
- `comparison-difference.png` — diferența absolută, cu contrast mărit;
- `comparison.json` — rezumatul măsurătorilor.

Comparația a trecut prin șapte capturi succesive. `iteration-1-baseline.png`
este starea inițială, iar directoarele `iteration-2` până la `iteration-7`
păstrează capturile și măsurătorile folosite la rafinare.

## Măsurători desktop

- container: 1512 px, margine laterală 80 px;
- carduri: 486,66 px lățime, 449,77 px înălțime, încep la 305,27 px;
- imagini: aproximativ 454,66 × 278,39 px, fără filtre aplicate;
- banner: 1018 × 65 px, începe la 802 px;
- secțiune: 1672 × 941 px, fără overflow orizontal.

Inter este autogăzduit și folosit exclusiv în această secțiune. Licența SIL
Open Font License este păstrată în `static/fonts/Inter-OFL.txt`.

## Publicare

Commit: `e9854a0` (`feat: reproduce approved how-it-works section`).

Publicarea a actualizat exclusiv template-ul homepage-ului, CSS-ul secțiunii,
fontul și asset-urile vizuale. Gunicorn a primit `HUP` pentru reîncărcarea
graceful a workerilor; `cloudgaming-domain-origin.service` a rămas activ.
Backupul fișierelor înlocuite este în
`/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/runtime/how-it-works-deploy.C7QoNJiD`.

Verificarea live a returnat HTTP 200, fără overflow orizontal, cu CSS-ul
`home-2027.min.css?v=2027-12-09-14` și fontul Inter încărcat local.

## Drepturi asupra artwork-urilor

Ilustrațiile includ proprietate intelectuală și mărci ale unor terți,
inclusiv Cyberpunk 2077, Forza Horizon 5 și Red Dead Redemption 2. Includerea
lor în macheta furnizată nu demonstrează un drept de utilizare comercială.
Publicarea pe cloudgaming.ro necesită confirmarea drepturilor de la titularii
respectivi sau înlocuirea acestor elemente cu artwork licențiat. Capturile sunt
ilustrații statice: nu reprezintă un formular real, un player video funcțional
sau o confirmare a disponibilității comerciale a jocurilor.
