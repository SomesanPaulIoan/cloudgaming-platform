# 01 · Rezumat executiv

## Stare curentă — 2026-12-04 21:00 UTC

**NO-GO.** Scorul expert actualizat este **57/100**. Deployment-ul controlat
este activ, toate cele 19 VM-uri sunt pe release-ul Windows curent și catalogul
public este disponibil. Accesul post-aprobare, compensarea de 60 de minute,
waitlist-ul, alertarea de bază și ciclurile reale de pornire/oprire au fost
verificate.

Blocajele rămase sunt:

1. primul cadru video end-to-end pe release-ul curent nu a fost dovedit printr-o
   rețea publică independentă;
2. A→B→A cu Steam, profil, salvări, clipboard și token nu a fost dovedit;
3. nu există backup criptat off-host cu restore complet;
4. drepturile comerciale Windows/NVIDIA/Steam/Rockstar/GTA/CS2 nu sunt validate;
5. monitorul rulează pe Rig 4, dar nu există încă un al doilea host în afara
   rețelei CloudGaming pentru dezastre la nivel de ISP;
6. nu s-a executat fereastra de 19 sesiuni comerciale simultane.

Rezultatele curente și comenzile sunt în
[IMPLEMENTATION_PROGRESS.md](IMPLEMENTATION_PROGRESS.md).

## Baseline istoric — audit inițial

## Verdict

**NO-GO pentru lansare publică imediată.** Scorul inițial a fost **38/100**.
Platforma era mai aproape de un serviciu comercial decât documentele vechi
sugerau, însă funcționa ca o infrastructură tehnică bine instrumentată, nu ca un
produs comercial stabil.

> **Actualizare 2026-12-04:** scorul de 38/100 și indicatorii de mai jos
> descriu auditul inițial, înainte de remedieri. În sursă au fost implementate
> accesul fail-closed, aprobarea bulk, waitlist-ul, capacitatea fără plafon,
> incidentele, alertarea, starea GPU/VM și compensarea de 60 minute.
> Verdictul rămâne NO-GO deoarece aceste schimbări nu sunt încă active și
> verificate în producție. Dovada curentă este în
> [17_IMPLEMENTED_HARDENING.md](17_IMPLEMENTED_HARDENING.md).

Nu este sigur să aprobăm mâine 200 de conturi și să permitem cumpărarea de ore. Utilizatorii ar putea plăti, dar:

- majoritatea conturilor aprobate nu ar primi automat acces la pool-ul Windows;
- pornirea ar depăși frecvent 5 minute, iar în ultimele 7 zile doar 42/177 de cereri au atins milestone-ul `READY`;
- capacitatea este de 19 GPU-uri, fără coadă de așteptare sau admission control comercial;
- o cădere de rig elimină brusc 21–26% din capacitate;
- nu există alertare critică și backup operațional programat;
- izolarea aplicațiilor în Windows nu este impusă de AppLocker;
- drepturile comerciale pentru Windows, NVIDIA, Steam și GTA nu sunt încă aprobate.

## Dovezi principale

| Indicator | Rezultat |
|---|---:|
| GPU-uri fizice inventariate | 19 |
| GPU-uri active în VM-uri la audit | 19 |
| VM-uri Windows warm active | 19 |
| Sesiuni care au atins `ready_at` | 42 din 177 (23,7%; 6 au eșuat ulterior) |
| Sesiuni terminale `COMPLETED` | 36 din 177 (20,3%) |
| Sesiuni `FAILED` în ultimele 7 zile | 141 |
| Timp median request → READY | 286,7 s |
| Timp P95 request → READY | 411,6 s |
| Timp maxim request → READY | 519,0 s |
| Cleanup median | 274,5 s |
| Cleanup P95 | 1.815,2 s |
| Latență LAN input → prezentare estimată | P50 97,7–105,2 ms; P95 112,3–129,9 ms |
| Latență WAN GOLDEN | P50 144,4 ms; P95 222,8 ms |
| Frame intervals nativi GTA în VM | P50 16,666 ms; P99 16,771 ms |
| Interval de prezentare browser, sesiune reală GTA | P50 20 ms; P95 99,9 ms; P99 140,8 ms |
| Teste Python izolate | 197 total: 148 trecute, 25 eșuate, 18 erori, 6 omise |
| Teste Node player | 17/17 trecute |
| Conturi profesionale | 153; numai 4 aprobări explicite |
| Conturi incluse explicit în accesul Windows | 2 (`1`, `157`) |
| Ordine plătite live | 1 |
| Facturi emise live | 1 |
| Backup PostgreSQL programat | Nu |
| Restore drill curent | Nu |
| Alertare critică pe email | Nu |
| Listă de așteptare la audit | Nu |
| Listă de așteptare în sursa curentă | Da; testată izolat, neactivată live |
| Compensare automată | Nu |
| Validare juridică finală | Nu |

## Ce funcționează bine

- Infrastructura are 19 GPU-uri reale, iar toate sunt vizibile în guest prin QGA.
- QEMU folosește KVM, OVMF, Secure Boot, TPM 2.0, VFIO, izolare QMP/QGA și overlay-uri per sesiune.
- Bibliotecile de jocuri sunt imuabile și partajate read-only; scrierile sunt în overlay și profile separate.
- Profilele portabile sunt pe volum LUKS2, iar conturile Windows sunt verificate ca utilizatori limitați.
- Scheduling-ul tranzacțional, idempotency ledgerului și excluderile GPU/cont sunt bine gândite.
- Fluxul Revolut → reconciliere → credit unic → SmartBill GAM → email este implementat și protejat împotriva duplicării.
- Playerul are fullscreen, pointer lock, tastatură, mouse, reconectare, timer și revocare media.
- Livrarea WebRTC directă funcționează și a produs cadre reale GTA/CS2 în browser.
- Release-ul Windows este verificat prin SHA-256 identic pe toate cele patru hosturi.
- Site-ul public este responsive la 390, 768, 1440 și 1920 px, fără overflow observat.

## Blocaje P0

1. **Accesul după aprobare este incomplet.** Pool-ul este limitat la ID-urile `1,157`, nu la aprobarea din baza de date.
2. **Aprobarea nu trimite email utilizatorului.** Mailerul notifică doar administratorul.
3. **Modelul de aprobare este fail-open pentru conturile istorice.** 148 din 153 de conturi nu au o aprobare explicită.
4. **Rata până la `READY` este 23,7%, iar rata terminală `COMPLETED` este 20,3%.** Eșantionul include QA/operator.
5. **Nu există listă de așteptare, estimare de așteptare sau notificare de disponibilitate.**
6. **Rezervările GTA noi sunt intenționat blocate.**
7. **Nu există alertare critică, deduplicare, incidente sau dead-man switch extern.**
8. **Nu există backup programat, off-site și testat prin restaurare.**
9. **Izolarea aplicațiilor Windows nu este impusă efectiv.** Scriptul AppLocker există, dar nu este integrat în flux.
10. **Textele publice încă spun „Pilot privat”, meta description conține „pilot”, iar oferta folosește „oră de test”.**
11. **Rate limiting-ul global de login este 60 cereri / 5 minute pentru întreaga platformă**, incompatibil cu 200 de utilizatori.
12. **Drepturile comerciale Windows/NVIDIA/Steam/Rockstar sunt neconfirmate.**
13. **Sursa exactă a producției nu este versionată.** Control plane-ul live nu are niciun commit.
14. **Suita generală nu este verde.** 25 de eșecuri și 18 erori în baza izolată.

## Riscuri comerciale

- Clienții plătesc înainte de a putea garanta accesul sau pornirea.
- 200 de utilizatori nu pot fi serviți simultan cu 19 GPU-uri.
- O pană de rig poate transforma imediat 4–5 clienți în incidente fără mecanism automat de compensare.
- Latența WAN măsurată nu susține încă promisiunea de 90 ms median, cu atât mai puțin 60 ms.
- Termenii nu acoperă suficient capacitatea limitată, lista de așteptare, politica de compensare și validarea drepturilor pe titlu.
- Backup-ul și alertarea insuficiente pot transforma o eroare într-o pierdere de date, venit și încredere.

## Riscuri tehnice

- 6 GPU-uri activează x8 în loc de x16, iar un al șaptelea rulează Gen2 x16 în loc de Gen3.
- Rig 4 a înregistrat repetat erori AER Physical Layer în timpul funcționării.
- GPU-ul `81:00.0` de pe Rig 2 avea 82,6 °C și 438 W sub mining; limita de 320 W nu a fost activă pe Rig 2 la audit.
- Monitorizarea host nu vede GPU-urile cât timp sunt în VFIO; telemetria din DB rămâne stale.
- Workerul legacy multi-VM primește HTTP 403 la advertisement.
- Workerii Windows au avut două restarturi de serviciu azi și au re-inițializat toate VM-urile simultan.
- Session cleanup P95 ajunge la 30 de minute.
- Nu există separare verify/readiness pentru imagine video, audio, input și răspuns la gameplay.
- Un health check `/health` verifică doar PostgreSQL; nu reflectă workerii, media sau capacitatea.

## Estimare de remediere

Estimarea pentru un lansează comercial controlat, nu pentru 200 de utilizatori simultan:

| Etapă | Efort |
|---|---:|
| Acces, aprobare și eliminarea restricțiilor pilot | 3–5 persoane-săptămână |
| Sursă versionată, CI și deployment reproductibil | 3–5 |
| Stabilitate pornire/cleanup | 8–12 |
| Backup, alertare, incidente și dashboard | 6–9 |
| Izolare Windows și audit securitate | 8–12 |
| Waitlist, capacity dinamică și load test | 8–12 |
| Compensare și reconciliere financiară | 4–6 |
| QA end-to-end, stres și DR | 8–12 |
| UI/copy/loading screens | 3–5 |
| Coordonare juridică și licențe | 4–8 |

**Estimare revizuită:** 35–55 persoane-săptămâni software, 12–18 persoane-săptămâni testare, 3–8 persoane-săptămâni intervenții fizice și 4–8 săptămâni calendaristice pentru avocat/licențe. Calendarul software este 10–16 săptămâni; perioadele obligatorii de testare și validările externe pot prelungi lansarea.

## Recomandare finală

**NO-GO.** Prima etapă aprobată pentru implementare trebuie să închidă P0-urile de acces, fiabilitate, alertare, backup, izolare și licențiere. După remediere, este necesar un canary intern, apoi un rollout limitat la 5–10 conturi reale, cu capacitate rezervată pentru incidente, înainte de deschiderea publică.
