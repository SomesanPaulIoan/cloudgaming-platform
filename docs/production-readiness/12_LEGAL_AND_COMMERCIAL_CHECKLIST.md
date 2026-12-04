# 12 · Checklist juridic și comercial

## Avertisment

Acesta este un audit tehnic, nu consultanță juridică. Documentele publice existente sunt bune puncte de plecare, dar nu sunt aprobate final de avocat și nu acoperă integral modelul comercial.

## Confirmări externe obligatorii

| Domeniu | Ce trebuie confirmat | Stare |
|---|---|---|
| Microsoft Windows | ediția, activarea, VDA/hosting comercial, acces de la distanță pentru clienți | `BLOCKED` |
| NVIDIA | drept de hosting comercial pentru GeForce/RTX și driverul folosit | `BLOCKED` |
| Steam | Subscriber Agreement, OpenID/API Terms, client în imagine, jocuri găzduite | `BLOCKED` |
| Rockstar | licență, hosting, streaming, online/anti-cheat, artwork | `BLOCKED` |
| Publisheri | drepturi per titlu, distribuție/cache, teritoriu, imagini | `BLOCKED` |
| Open source | licențe QEMU, GStreamer, Selkies/Sunshine, codec, forkuri | `PARTIAL` |
| Windows media | drept de păstrare/replicare a imaginii golden | `BLOCKED` |
| Game media | drept de păstrare a fișierelor jocului pe server | `BLOCKED` |

Declarația că modelul „utilizatorul folosește propriul cont Steam” a fost validat juridic nu elimină nevoia de confirmare pentru hosting comercial, cache-ul jocurilor și anti-cheat.

## Termeni și condiții — completări necesare

1. Aprobarea manuală este discreționară și poate avea timp variabil.
2. Un pachet de ore nu garantează un GPU liber la orice oră.
3. Catalogul și jocurile pot fi indisponibile din motive tehnice sau de licență.
4. Rezervarea este opțională; waitlist-ul nu garantează o oră exactă până la confirmare.
5. ETA este estimativă, nu contractuală, cu excepția unei rezervări confirmate.
6. Fereastra de 5 minute între sesiuni și timpul de pregătire sunt descrise.
7. Notificarea de 5 minute înainte de final și regulile de prelungire.
8. Ne-prezentarea și anularea trebuie diferențiate de nefurnizarea platformei.
9. Compensațiile exacte și idempotency-ul lor.
10. Rambursarea/chargeback-ul și stingerea creditului promoțional.
11. Valabilitatea orelor plătite, gratuite și bonus.
12. Menținerea soldului la suspendare și închidere cont.
13. Dreptul de retragere și începerea prestării digitale.
14. Cerințe minime browser, rețea, regiune, IPv4/IPv6.
15. Limitarea de viteză/calitate depinde de rețeaua clientului.
16. Salvările: ce se păstrează, când, riscul progresului nesalvat.
17. Steam Cloud și serviciile editorului nu sunt garantate.
18. Licențe și conturi Steam/Rockstar proprii; Steam Guard.
19. Interzicerea accesului la desktop, shell, rețea internă și mining.
20. Dreptul de suspendare pentru fraudă/abuz, cu remediu.
21. Retenția GDPR, părți, subprocesatori, transferuri.
22. Minori și vârsta minimă.
23. Suport, reclamații, ANPC/SAL, competență.
24. SLA/SLO comerciale: uptime, latență, timp de răspuns și excluderi.
25. Forță majoră/provide­ri terți fără a limita drepturile consumatorului.
26. Modificarea prețurilor și a catalogului.
27. Răspunderea pentru cheltuieli/date în VM.
28. Termeni de acceptare la fiecare versiune.
29. Canal oficial, nu doar Gmail/WhatsApp personal.
30. Auditul de licențe per titlu, cu jurnal de validare.

Termenii actuali acoperă discret:

- plata/factura;
- ora gratuită SMS;
- pornirea;
- rezervarea;
- refuzul neprezentării;
- retragerea;
- OUG 141/2021;
- interzicerea accesului/mining;
- competența.

Nu sunt suficiente pentru un launch comercial fără completările de mai sus.

## Politica de confidențialitate

Există operator, scopuri, temeiuri, destinatari și drepturi. Trebuie completate:

- categorii exacte de date pentru fiecare subprocesator;
- perioade de retenție concrete, nu numai „cât este necesar”;
- locația profilelor și a tokenurilor Steam;
- ștergerea profilelor și a copiilor de backup;
- politica pentru jurnalele de sesiune/latență/capturi;
- accesul administratorului la date;
- procedura de export/ștergere;
- temeiurile pentru anti-fraudă;
- procesarea datelor minore;
- DPA pentru VPS, email, Cloudflare, Revolut, SmartBill, SMSLink, Steam.

## Politica de cookies

- `__Host-pcg-auth` este descris.
- Cookiele Google/Turnstile sunt menționate.
- Trebuie confirmat banner/consimțământ dacă se adaugă analytics, marketing sau chat.
- Cookie-ul Steam/launcher din guest nu este cookie public, dar trebuie clarificat în Privacy.

## Prețuri și fiscalitate

- Prețurile sunt consistente 2/10/50h = 10/40/150 RON.
- Societatea este neînregistrată în scopuri de TVA la data auditului.
- SmartBill este configurat non-VAT.
- Orice schimbare de TVA sau expirare a perioadei de scutire trebuie reflectată în backend, frontend, factură și termeni.
- Trebuie confirmat tratamentul bonusurilor și al creditelor promoționale.

## Catalog și imagini

Fiecare titlu are nevoie de un dosar de validare:

- publisher și ediție;
- AppID/build;
- drept de găzduire/cache;
- drept de streaming comercial;
- anti-cheat/gameplay mode acceptat;
- artwork și credit;
- teritoriu;
- data validării și persoana care a aprobat.

GTA Enhanced, GTA Legacy și CS2 sunt încă `LICENSE_PENDING` în QA. Catalogul public promovează GTA; acest lucru nu poate rămâne ambiguu la lansare.

## Modele comerciale

### Recomandare pentru launch controlat

- aprobare manuală;
- waitlist;
- rezervare opțională;
- vânzare fără promisiune de acces instant;
- capacitate comercială dinamică, fără rezervă hardware N+1 obligatorie;
- riscul de indisponibilitate la defectarea unui rig, asumat explicit de fondator;
- compensare automată;
- SLA public după 7 zile de date stabile;
- fără promisiune 60 ms sau zero freeze.

## Checklist de semnare

- [ ] avocat a citit Terms/Privacy/Cookies;
- [ ] Microsoft a confirmat modelul;
- [ ] NVIDIA a confirmat hostingul;
- [ ] Steam/Rockstar au confirmat utilizarea;
- [ ] fiecare joc are dosar de licență;
- [ ] artwork-urile au licență;
- [ ] DPA/subprocesatorii sunt inventariați;
- [ ] politica de retenție este implementată, nu doar text;
- [ ] procesul de ștergere/export funcționează;
- [ ] politica refund/compensation este testată;
- [ ] prețurile afișate sunt identice în UI/API/DB/factură;
- [ ] ToS version și accept per user sunt in DB;
- [ ] canal de suport oficial este publicat.
