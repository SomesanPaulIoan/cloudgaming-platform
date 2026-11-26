# Auditul zonei autentificate CloudGaming.ro

Publicat la [gateway-ul HTTPS](https://31.97.46.227/cont#jocuri), 22 noiembrie 2026.

| Audit | Modificare |
| --- | --- |
| Revenirea în joc era disponibilă doar în biblioteca de jocuri. | Bara de sesiune apare în toate secțiunile și include titlul jocului și starea reală. |
| Portofelul public oferea pachete de 50/100 h pe care limita serverului le respingea. | Portofelul și playerul public afișează pachetele configurate pentru gateway. Limita rămasă este calculată de API pentru intervalul mobil de 24 de ore. |
| Conturile fără acces de lansare vedeau un selector inutilizabil și puteau consuma ore prin rezervări. | Accesul la pilot este explicat în bibliotecă. Rezervările noi sunt blocate înainte de debit. Reluarea cererilor idempotente existente rămâne compatibilă. |
| Utilizatorii vedeau informații de diagnostic despre plăci. | Lista publică din cont arată nume și stări, cu filtru. Datele PCI, IOMMU și metricile de host sunt restrânse la răspunsurile administrative. Identificatorii de selecție sunt încă folosiți de API. |
| Erorile de încărcare puteau lăsa zona de cont goală. | Ecranul de încărcare oferă o acțiune „Reîncearcă”. |
| Textele de pornire presupuneau RTX 4090 și disc persistent. | Mesajele se referă la placa și stocarea sesiunii. Playerul păstrează funcțiile de input și fullscreen existente. |

Am actualizat `app.py`, `templates/index.html`, `templates/gaming.html`,
`static/main.js`, `static/session-state.js` și `static/workspace.css`.
Testele backend au folosit PostgreSQL izolat. 30 au trecut și trei au fost
sărite de suită. Chromium a verificat 375, 390, 768, 1280 și 1440 px;
fluxul public a fost verificat cu contul pilot. Contul obișnuit și starea
playerului la pornire au fost verificate cu date de test. Un HTTP 503
simulat a fost recuperat din UI. Axe nu a raportat încălcări în proba
mobilă efectuată. Nu a fost pornită o sesiune gaming pentru auditul UI.

Capturile sunt în `runtime/workspace-ux-qa/`. Fișierele anterioare se află
în directorul din `runtime/workspace-ux-rollback-directory`. Restaurarea
lor urmată de HUP pentru masterii Gunicorn CloudGaming inversează release-ul.
Versiunea nu necesită migrare de schemă.

## Blocaje înainte de lansarea publică

1. HTTPS pe domeniu. Cloudflare răspunde 525, iar o conexiune directă la
   31.97.46.227 cu SNI cloudgaming.ro eșuează în handshake. Gateway-ul pe IP
   și zecelaexamene.ro au răspuns cu TLS valid. Trebuie configurat virtual
   host-ul domeniului pe origin și certificatul, apoi verificată compatibilitatea
   originii cu autentificarea și semnalizarea. Configurația comună Caddy și
   DNS-ul nu au fost modificate în acest release.
2. Onboarding. SMTP și Google OAuth necesită configurare și probe reale.
3. Accesul la joc. Pornirea GTA rămâne rezervată configurației pilot.
   Lansarea pentru clienți cere o politică de acces explicită, verificarea
   drepturilor de exploatare și probe cu conturi, licențe și salvări separate.
4. Validare operațională. Mai sunt necesare probe de gameplay end-to-end
   pentru utilizatori noi și validare pe rețele și browsere diferite.
