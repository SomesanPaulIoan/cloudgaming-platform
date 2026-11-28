# Audit și plan de lucru pentru pilotul Windows

## 28 noiembrie 2026

- [x] Verifică independent istoricul, diferențele locale, documentația, codul efectiv și serviciile. Directorul de lucru conținea deja modificări ample ale senderului, playerului și semnalizării.
- [x] Recuperează cele două instanțe PostgreSQL folosind directoarele și socketurile lor existente. QA a intrat în recovery automat și a acceptat conexiuni. Autentificarea live răspunde 401 la o cerere anonimă.
- [x] Recuperează ruta QA. Caddy pe VPS păstrase ruta către 8884. Pe Rig 2 lipsea listenerul Tailscale de pe 8884. Relay-ul dedicat permite doar peer-ul VPS și înaintează către origin-ul de pe loopback. Ruta publică verificată anonim a trecut de la 502 la 401.
- [x] Verifică hold-ul comercial și repornește VM-ul prin mecanismul existent. QEMU deține ambele funcții VFIO pe slotul 01. Supervisorul a fost recreat în namespace-ul atribuit acestei porniri. Celelalte GPU-uri sunt în sarcina lor obișnuită.
- [ ] Confirmă guest agent, sesiunea interactivă QA, lansarea oficială GTA și accesul complet autentificat. După reboot, consola VGA a afișat Windows Boot Manager, iar guest agent a expirat la citire.
- [ ] Fă supervisorul să urmărească namespace-ul VM și reconciliază pornirea după reboot. Politica existentă de boot manual al VM-ului este documentată în progres.
- [ ] Reia o referință LAN și WAN pe aceeași scenă Story Mode, în Chrome vizibil standard, cu audio sincronizat, apoi 10 minute pe fiecare variantă calificată. Pentru Mac, verificarea SSH a întâlnit lipsa cheii host cunoscute. IP-ul endpointului Tailscale coincide cu IPv4-ul configurat pentru direct. SSH a funcționat pe Rig 1 și Rig 3.
- [ ] Prioritizează timpul dintre injecție și prima reacție vizibilă capturată, apoi separă durata de asamblare, bufferul de jitter, decodarea și selecția la prezentare. Înregistrează minutele cu degradare, P50/P95/P99, cadrele distincte și numărul de reacții corelate.
- [ ] Compară directul WebRTC cu WHIP pe același receptor și aceeași rută. Păstrează controlul de congestie, feedback-ul TWCC și fallback-ul autentificat UDP. Candidat separat pentru playout prin WebCodecs, după validarea reinițializării pe keyframe și a compatibilității browserului.
- [ ] Compară audio sincronizat cu Opus 10 ms și grupuri separate în același gameplay. Măsoară audio audibil, skew, drift și distribuția bufferului video. Profilele fără audio servesc izolării cauzei.
- [ ] Verifică pointer lock, clickuri, release la pierderea focusului și reconectare, apoi controller, Game-Only Mode, salvări și izolare. Validarea administratorului trebuie să confirme revenirea în catalog și revocarea fără debit.

## Ipoteze prioritizate

1. Captura și cadența jocului merită investigate împreună. Cele 44,13 ms mediană de la finalul injecției la cadrul de reacție DXGI includ jocul, captura și criteriul detectorului. Cele aproximativ 149 apeluri Present/s măsoară aplicația. Un profil fullscreen și limitator diferit trebuie testate individual cu aceeași scenă și fără a presupune suport Reflex.
2. Receptorul are o contribuție independentă. Istoricul direct LAN folosește același sender și raportează 92,7 / 113,6 ms până la sink-ul nativ și 123,6 / 147,5 ms până la prezentarea estimată Chrome. Aceste puncte finale au semnificații diferite. Degradarea WAN din minutul cinci a avut mai multe explicații posibile, inclusiv pierderi și adaptarea bufferului. Identitatea decodorului nu a fost stabilită.
3. Traseul video direct are valoare ca referință de transport. 22,9 ms mediană selecție–egress din pacer față de 45,7 ms pentru WHIP în comparația LAN istorică justifică izolarea costului senderului. Configurația sincronizată cu audio rămâne disponibilă. Sunshine și Moonlight oferă referința nativă, dar P95 istoric al detectorului X11 a avut doar 28 din 32 de potriviri.
4. Un transport WebTransport ar cere asamblare, recuperarea cadrelor de referință pierdute, pacing, un mecanism de egress și fallback. Un experiment WebCodecs merită să izoleze întâi decodarea și prezentarea pe transportul existent. Datele publice NVIDIA confirmă experiența în browser și cerințele de rețea, fără un buget input–afișare comparabil cu măsurătorile noastre. [Cerințe GeForce NOW](https://www.nvidia.com/en-us/geforce-now/system-reqs/) · [Specificația WebCodecs](https://www.w3.org/TR/webcodecs/) · [Specificația WebTransport](https://www.w3.org/TR/webtransport/)

Pentru comparații, ține FPS decodat, cadre distincte din sursă, callbackurile compositorului și eșantionul optic în coloane separate. Punctul final al reacției trebuie identificat în fiecare tabel. Înregistrările anterioare din fișierul de progres rămân referințe istorice.

## Modificări livrate

- Unitățile user systemd pentru PostgreSQL QA și relay QA sunt instalate și activate. PostgreSQL QA ascultă pe socket Unix. Relay-ul folosește adresele tailnet ale instalării Rig 2–VPS și face filtrarea peer-ului la acceptarea conexiunii. Rollback pentru relay este `systemctl --user disable --now cloudgaming-v2-qa-tailnet-relay.service`.
- Playerul eliberează inputul local și pointer lock înainte să închidă canalele unei sesiuni. Deadline-ul Windows rămâne protecția la pierderea conexiunii. Confirmarea în GTA rămâne deschisă.
- Exportul de diagnostic păstrează până la 30 de minute de contoare rare, inclusiv perechea ICE, generația conexiunii, freeze-uri, statistici ale elementului video și cadre predate compositorului. Fereastra brută per cadru păstrează ultimele 900 de mostre. Exportul se colectează cu panoul de diagnostic deschis.
- Testele de input și semnalizare au trecut pe o bază PostgreSQL izolată, 10 din 10. Suita mai largă a întâlnit o eroare de headroom la publicarea imaginii de test pentru stocare. Testul brokerului WebRTC și verificările Node, Git și systemd au trecut. Un test Node cu WebRTC simulat a verificat limita de 1.200 eșantioane, separarea prin generație și contoarele de prezentare.

## Starea la închiderea probei

Ruta publică a răspuns 401 anonim, pagina principală 200, iar JavaScript-ul public a corespuns fișierului din repository. QEMU era activ, cu activitate de scriere pe discul de sistem și zero lease-uri QA deschise. Cererea de oprire grațioasă ACPI a fost acceptată de QEMU, însă guestul nu a ieșit în fereastra urmărită. Slotul 01 a rămas pe VFIO, cu Pearl oprit pe acel slot. Restul celor patru mineri Rig 2 au rămas activi. Restaurarea minerului pe slotul testat și lansarea autentificată GTA rămân de verificat.

## Reluarea implementării în 28 noiembrie

- Am eliberat 14,44 GiB din șapte overlay-uri Linux Steam de probă, după verificarea proceselor și a lanțurilor de backing QCOW2 din runtime și stocarea de staging. Rezerva pentru imagini Windows a redevenit pozitivă și testul SeatStorage a trecut.
- Am instalat și activat unitățile systemd persistente pentru seat 01 și supervisor. Supervisorul găsește procesul QEMU din cgroup-ul seat-ului și deduce namespace-ul din acel proces. Testul de restart al serviciului a creat un namespace nou și a repornit supervisorul în acesta. Sistemul verifică hold-ul și lockurile existente, revine prin jurnalul VFIO în caz de întrerupere și încearcă ACPI la oprire. Unitățile PostgreSQL sunt configurate pentru pornire prin managerul user systemd. Rebootul fizic al hostului rămâne de verificat.
- Slotul 01 a trecut prin restaurarea driverului host și a produs un share Pearl nou confirmat înainte de revenirea la VFIO. Windows a enumerat RTX 4090, iar agentul a raportat serviciul în stare Running. Celelalte plăci de pe Rig 2 au continuat miningul.
- Canalul host QEMU pentru virtio-serial rămâne conectat printr-un relay Unix privat pe durata VM-ului. Un test sintetic a verificat 12 clienți succesivi pe aceeași conexiune QEMU. Agentul a executat probe repetate și comanda de restart Windows prin relay.
- Contul Windows dedicat a fost trecut în rol de utilizator standard și configurat pentru autologon prin secret LSA, după validarea parolei existente. QEMU Guest Agent rămâne administrarea locală a VM-ului. După restartul Windows, verificarea consolei a trecut și a putut fi cerută lansarea oficială GTA.
- Un Chrome QA pe Rig 1 a primit 401 anonim și 200 cu cookie real al unui cont de test dintr-o bază izolată. Ingress-ul public a răspuns în continuare 401 anonim. SSH pe MacBook a răspuns, iar cheia QA disponibilă nu a autentificat contul încercat.
- Suita Windows a rulat 14 teste cu baza izolată, dintre care 13 au trecut și unul a fost omis. Unitățile au trecut verificarea systemd.

### LAN autentificat după restaurare

GTA a pornit prin Steam și a raportat fereastra jocului după 155,3 s. Controllerul local a confirmat apoi calea și proprietarul procesului. Ridicarea ferestrei și semnalizarea au avut loc în profilul QA Windows cu privilegii standard. Probele următoare folosesc Chrome headless pe Rig 1, un cont efemer și același meniu GTA. Statisticile elementului video estimează ieșirea software.

| Profil LAN | FPS decodați | FPS estimate | Buffer efectiv video / audio | Freeze-uri |
| --- | ---: | ---: | ---: | ---: |
| Sender direct, video-only, 5 Mbps, FEC 10% | 60,62 | 51,18 | — | 0 |
| WHIP sincronizat, H.264 și Opus | 59,93 | 52,53 | 18,84 / 66,53 ms | 0 |
| WHIP Opus 10 ms cu experimentul video nesincronizat | 59,78 | 53,29 | 31,29 / 86,69 ms | 0 |

Fiecare fereastră a durat aproximativ 20 s. În ambele profile cu audio browserul a redat elementul cu mute dezactivat și a recepționat peste 160 kB RTP audio, cu mostre scoase din jitter buffer. Ieșirea fizică a sunetului și sincronizarea cu imaginea rămân de măsurat. Candidatul Opus 10 ms a mărit bufferul video și audio în această probă. Profilul sincronizat rămâne referința. În proba candidatului, browserul a încheiat sesiunea și catalogul a răspuns 200.

Traseul LAN privat acceptă acum aceleași profile audio cât timp sunt active DXGI, DataChannel, trasarea și regula pentru peer-ul LAN verificat. Senderul direct continuă să folosească propriul profil video. Am retras reutilizarea bazată pe SHA-256 după o măsurătoare pereche în Windows. Transferul celor 98.401 octeți a durat 0,256 s, iar pornirea PowerShell și verificarea fișierelor a durat 15,672 s. În alte generații verificarea a durat aproximativ 4 s. Timpul de pregătire a jocului și timpul de negociere media sunt diferite de latența comenzilor în gameplay.

### Pregătirea seat-ului și limita probei lungi

Supervisorul are o opțiune privată de prewarm la pornire. Folosește aceeași verificare Windows și aceeași lansare Steam ca bridge-ul. Pe serviciul activ a detectat jocul deja pornit și a păstrat procesul. Marcajul de boot permite revocarea SDP și eliberarea lease-ului QA dintr-un boot anterior. O probă PostgreSQL izolată a verificat recuperarea lease-ului vechi și păstrarea celui din bootul curent.

Tentativele pentru proba lungă nu au calificat zece minute de Story Mode. Automatizarea a rămas într-o rundă în meniul GTA+. Următoarea rundă nu a confirmat vizual tabul Story. Ultima a negociat după aproximativ 191 s, chiar înainte de revocarea testului. Referința audio sincronizată rămâne selectată. Pornirea media rămâne variabilă.

La final, VM, supervisor și origin QA erau active. Windows a raportat GTA_RUNNING. Slotul 01 rămâne alocat pilotului prin VFIO. Probele au folosit zero intrări de ledger și un cont efemer. Configurația de pornire a fost verificată prin restarturi de servicii și un restart Windows. Un reboot complet al hostului și streamingul autentificat pe MacBook rămân deschise.

## Optimizare după recuperarea pilotului

- **Pornire Windows.** Am mutat filtrarea motoarelor GPU în providerul CIM. La patru perechi, enumerarea completă a durat 16.921 / 913 / 939 / 655 ms, iar interogarea filtrată 545 / 432 / 571 / 464 ms. Toate perechile au găsit același motor activ. Ordinea fixă în prima pereche poate include încălzirea providerului. Cele trei perechi ulterioare arată câștigul repetabil pe interogare. Verificarea procesului, LUID-ul, activitatea 3D și semnătura rămân obligatorii.
- **Topologia capturii.** Pentru streaming, inventarul DXGI enumeră adaptoarele și ieșirile fără să instanțieze D3D11 și D3D12 pentru fiecare adaptor. Proba separată de diagnostic păstrează crearea dispozitivelor. Trasarea QA înregistrează separat topologia, semnătura, verificarea GPU și pornirea senderului.
- **Receptor alternativ.** Workerul QA folosește RTCRtpScriptTransform după depacketizare, H.264 Annex B, VideoDecoder cu hint de latență redusă și OffscreenCanvas. Asamblează configurația din SPS, păstrează un singur cadru decodat pentru desenare și recuperează la keyframe după backlog. Poate comuta în aceeași conexiune pe decodorul nativ. La testul sintetic de 10 s, WebCodecs a decodat 60,0 FPS și a desenat 55,9 cadre/s, în timp ce elementul video nativ a raportat 52,7 callback-uri/s. Acestea sunt puncte software diferite. Testul GTA inițial a avut 17,8 cadre decodate și 16,9 desenate/s, după 121,5 s până la primul output. Prototipul rămâne în QA. [Transform WebRTC](https://www.w3.org/TR/webrtc-encoded-transform/) · [AVC Annex B](https://www.w3.org/TR/webcodecs-avc-codec-registration/)
- **Alternativă de motor.** Moonlight Web poate folosi Sunshine cu video prin WebCodecs și audio WebRTC, cu un relay local între Sunshine și browser. Sunshine-Web-RTC integrează media WebRTC în fork și documentează emularea controllerului printr-un backend Windows separat. Prima măsurătoare utilă pentru aceste variante este o comparație pe același receiver și aceeași scenă, cu traseul de autorizare QA păstrat. [Transporturi Moonlight Web](https://github.com/linckosz/moonlight-web/blob/main/docs/wiki/05-Streaming-and-Transports.md) · [Sunshine-Web-RTC](https://github.com/OpenstreamCo/Sunshine-Web-RTC)

În comparația LAN cu același SDP și aceeași conexiune, în meniul GTA, playerul nativ a primit inițial 14,2 cadre/s. În faza WebCodecs au ajuns 24,2 cadre/s la transform, dintre care 22,3 au fost desenate pe canvas. La revenirea pe decodorul nativ au ajuns 23,9 cadre/s și elementul video a estimat 21,3 cadre prezentate/s. Workerul a măsurat 22,8 ms mediană și 45,7 ms P95 de la predarea cadrului encodat transformului la desenare, fără măsurare fizică. Rezultatul nu susține înlocuirea playerului nativ și indică o cadență insuficientă deja la intrarea receptorului în scena testată.

În aceeași generație, clickul până la primul cadru a durat 116,2 s. Stopwatches Windows au marcat topologia la 5,19 s, semnătura la 9,34 s, verificarea GPU la 17,97 s și pornirea procesului media la 20,32 s de la intrarea în script. Restul timpului conține etape din afara acelui interval. Am adăugat repere separate pentru intrarea procesului de input, compilarea C# și revenirea din inițializarea GStreamer.

Harnașamentul reproductibil `scripts/qa-webcodecs-loopback.cjs` a închis comparația sintetică fără server extern. Pe Rig 1, ambele căi au decodat 60,0 FPS. Playerul nativ a raportat 59,4 callback-uri/s, iar workerul a desenat 56,0 cadre/s, cu 13,4 ms mediană și 16,9 ms P95 de la transform la desenare.

Proba lungă cu audio sincronizat a rulat 669,6 s. Captura finală a arătat în continuare meniul Story și a descalificat runda drept gameplay. Chrome a raportat 2,30 FPS decodate, 2,06 FPS estimate și 110 freeze-uri noi. Din 124 de intervale cu gesturi, 11 nu au avut cadre decodate noi, inclusiv ultimele trei. Revocarea a revenit în catalog cu HTTP 200. Nu folosim aceste date ca estimare a performanței în Story Mode.

Pregătirea media Windows din acea rundă a avut 16,75 s până la lansarea procesului copil, din 119,7 s până la primul cadru. Trasa finală pentru cadre a lipsit. Wrapperul oprea forțat copilul la deadline. Am adăugat un eveniment Windows pe sesiune care îi permite copilului să elibereze inputul și să salveze trasa înainte de fallback-ul forțat. Sintaxa scripturilor și semnalizarea între două procese PowerShell au trecut în VM. Închiderea completă a unui stream pe noua cale rămâne de verificat.

După proba lungă, seat-ul de test a rămas ocupat cu 409. Windows a răspuns târziu la verificarea opririi taskului, iar bridge-ul nu a ajuns la eliberarea lease-ului. Am mărit bugetul verificării de cleanup și am adăugat revocarea la eșec, cu păstrarea rezervării până la confirmare. Am refolosit seat-ul izolat numai după verificarea separată a absenței taskurilor Windows și a unității de media. Bridge-ul a publicat ulterior oferta la 94,9, 85,2 și 87,9 s de la pornire. Verificarea GTA_RUNNING a consumat 9–11 s. Unul dintre starturile complete a avut 90,9 s până la primul cadru.

O comandă Win32 verificată în fereastra QA a încărcat salvarea Story. Captura browserului a arătat harta din meniul de pauză. Comanda Escape prin consola VM și proba separată prin DataChannel nu au produs o ieșire vizibilă din pauză în eșantioanele urmărite. Am oprit testul înaintea unei alte ferestre lungi. Calificarea gameplay-ului rămâne deschisă.

Verificarea ulterioară a inputului a numărat 722 stări recepționate în timp ce GTA avea focus, zero încercări de injecție și zero injecții acceptate. O probă separată în aceeași versiune PowerShell a confirmat că mesajul JSON cu Escape are valorile Int32 așteptate și trece lista de taste permise. Următoarea observație necesară este asocierea unei apăsări din browser cu seq-ul pachetului de stare nenulă și cu trasa Windows. Datele actuale nu atribuie blocajul focusului sau tipurilor JSON.

Trasarea ultimei negocieri a confirmat 87,95 s până la ofertă și 89,32 s până la autorizare pe host. Scriptul Windows a notat topologia la 2,88 s, semnătura la 5,09 s, gateway-ul GPU la 12,36 s și lansarea copilului la 13,88 s. În copil, compilarea s-a terminat la 7,17 s și Start GStreamer a revenit la 13,86 s pe propriul ceas. Compararea etapelor în afara acestor ceasuri cere repere la intrarea și înregistrarea taskului Windows.

Accesul SSH prin Tailscale a răspuns la nivel de server, iar autentificarea cu cheia QA disponibilă a eșuat. Testele s-au executat cu Rig 1, fără schimbări de securitate pe MacBook.

## Recuperarea referinței WAN

Experimentele cu receptorul și pornirea sunt suspendate. [GOLDEN PERFORMANCE](WINDOWS_PILOT_GOLDEN_PERFORMANCE.md) fixează calea WebRTC directă, DXGI/NVENC 5 Mbps și FEC 10%, iar profilul cu audio rămâne separat. Ordinea de lucru este verificarea tastaturii și mouse-ului, proba LAN calificată în Story Mode, apoi reproducerea WAN cu aceeași scenă și metoda de asociere a cadrelor. Probele în meniu sunt diagnostice de funcționare.

Înainte de remediere, Rig 1 a emis șase stări Backspace nenule, confirmate în browser. Niciuna nu apare în trasa de procesare Windows. După introducerea confirmării Windows înainte de activarea controlului, Backspace a reluat Story Mode, iar mouse-ul relativ a schimbat direcția camerei. Snapshotul surselor este `17f23770b3a11ad654333647334eda3e86d53d22`. Revalidarea continuă pe aceeași configurație.

Revalidarea a rulat 633,261 s în prolog pe Rig 1. Browserul a mediat 36,75 FPS decodate și 30,69 FPS estimate la prezentare, cu 40 freeze-uri noi. Windows a confirmat o injecție de tastă și mișcări acceptate. La închidere, playerul a revenit în catalog. La coada probei, selecția video a păstrat 59,99 buffere/s, intrarea NVENC a primit 36,93/s, iar ieșirea 36,92/s. Perechile de markeri au indicat și rezidență ridicată în pacer. Proba nativă consecutivă a măsurat 27,93 apeluri DXGI Present/s fără streaming, cu setările raster istorice verificate. Acest rezultat justifică un control al focusului, cadenței native și schedulingului GPU cu aceeași scenă, urmat de izolarea etapelor între selecție și encoder. Profilul Golden rămâne fix în timpul acestor comparații. Latența WAN și recuperarea aproape de 60 FPS rămân criterii deschise.
