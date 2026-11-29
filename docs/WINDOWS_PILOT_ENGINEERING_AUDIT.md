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

## Audit nativ și anterior encoderului

Referința urmărită este proba din 27 noiembrie cu mișcare, 58,86 cadre DXGI distincte/s și 146,51 apeluri Present/s în jurnalul persistent. Cifra de 149,3 Present/s raportată de operator este apropiată, dar trasa sa brută și poziția exactă a camerei lipsesc. Probele actuale rulează GTA Enhanced în prolog. ETW numără apeluri ale aplicației, iar checksumsink numără schimbări consecutive în eșantionul de pixeli.

| Zonă | Observație înainte de intervenția asupra ceasului |
| --- | --- |
| GTA și display | Fișierul raster are aceeași amprentă ca profilul validat. 1080p, 60 Hz, VSync 0, FrameLimit 0, ReflexMode 0, ray tracing dezactivat. Titan 0.1.1.0 la 1920×1080, o ieșire activă pentru captură. DXGI a ales DISPLAY5, iar jurnalul vechi consemna DISPLAY6 după alt boot. |
| Windows și resurse | Windows build 26100, Balanced, 8 vCPU, 16 GiB și ~10,8 GiB liberi. GTA, System, SocialClubHelper și DWM au consumat cel mai mult CPU în eșantion. Nu s-a schimbat prioritatea persistentă. |
| GPU | RTX 4090 621.40, motor 3D GTA pe LUID 0x74a4, 22–29% în trei mostre. NVIDIA P8, 540–615 MHz core și 405 MHz VRAM, 33–36 W, limită 500 W, ~40 °C. Motivele de throttling hardware, termic și power cap erau inactive în eșantion. PCIe Gen1 ×8 în mostre, capabilitate GPU Gen4 ×16. Lățimea/speed negociate sub sarcină maximă rămân de măsurat. |
| QEMU și host | q35/KVM, host CPU, 8 vCPU fără pinning pe un singur nod NUMA, 16 GiB configurați, aceleași valori ca runnerul istoric. Nicio cotă CPU activă și presiune mică pe CPU/memorie/I/O. Opt fire vCPU acumulau ~89–93% CPU fiecare, iar timpul de sistem domina în cgroup. |
| Stocare | WD Black SN850X; eșantionul cu GTA deschis a indicat zero transferuri în guest, write await NVMe 0,25 ms și coadă practic goală în host. O singură fereastră de gameplay nu acoperă încărcarea și inițializarea jocului. |

Proba nativă A/B/A cu aceeași fereastră a măsurat 44,09 / 46,53 / 44,22 Present/s pentru BelowNormal / Normal / BelowNormal. Prioritatea a fost restaurată. KVM a urmărit 1,42 milioane ieșiri în proba de 5 s. Nested page faults au reprezentat 63,26% din evenimente și 74,95% din timpul lor. Numărătoarea separată a adreselor a localizat 731.141 din ~957.000 page faults la 0xfed00000, confirmat drept HPET în harta QEMU. Valoarea QPC Windows cu HPET prezent era 100 MHz. În primul test cu HPET eliminat, Windows a rămas în boot și a continuat să acceseze adresa HPET acum nemapată. Următoarea comparație păstrează dispozitivul disponibil și oferă ceasul și timerele sintetice documentate pentru Windows. [Opțiunea HPET](https://www.qemu.org/docs/master/about/removed-features.html) · [Ceasul și timerele sintetice](https://www.qemu.org/docs/master/system/i386/hyperv.html)

### Remedierea ceasului VM și revalidarea

Am păstrat HPET disponibil și am activat doar pentru seat-ul Windows QA opțiunile QEMU `hv-time`, `hv-vpindex`, `hv-synic` și `hv-stimer`. Frecvența QPC a trecut de la 100 MHz la 10 MHz, iar o probă KVM de 3 s a înregistrat zero fault-uri pe pagina HPET după boot. Proporția timpului CPU de sistem al cgroup-ului a coborât de la aproximativ 65% înainte de intervenție la aproximativ 20% în eșantionul cumulativ după repornire. Intervalele cumulative au durate și activități diferite. Noul ceas rămâne în unitatea de boot a VM-ului. Configurația veche a ceasului poate fi reluată cu `PCG_WINDOWS_QA_HYPERV_CLOCK=0` în acea unitate.

În prologul jucabil, cu Sunshine deconectat, am măsurat **156,81 Present/s**, 1.892 apeluri pe un singur swapchain și **17,65 ms P99**. FPS-ul este comparabil cu referința nativă disponibilă. Relația cauzală este susținută de identificarea acceselor HPET și de schimbarea QPC. Intervenția nu identifică evenimentul istoric care a făcut Windows să aleagă HPET.

Proba transport-free `gta-local --gameplay-camera --pre-encoder` numără buffere la intrarea și ieșirea cozii brute și înainte/după NVENC. Pentru GTA confirmat în prolog, cu revenire din pauză în runner, a numărat 621 → 619 → 617 → 616 buffere, în aproximativ 10,3 s. Ramura separată cu eșantionare SHA-1 la 320×180 a văzut 608 schimbări în 616 mostre, **59,22 cadre distincte/s**, P99 16,67 ms între schimbări. Prima probă cu ceasul nou a dat 58,93 distincte/s. Coada locală avea aceeași limită de două buffere și politica leaky downstream ca senderul Golden. Diferențele de câteva buffere includ coada rămasă la oprire. Trasa veche măsura capetele segmentului selecție → NVENC. În segment se află coada leaky urmată de `d3d11convert`. Fără sondele intermediare din acea rulare, nu putem separa contribuția conversiei de blocarea din aval. Căderea susținută la circa 37 buffere/s a dispărut din testul transport-free cu ceasul schimbat.

Sunshine DDx + NVENC și Moonlight VDPAU au negociat H.264 1080p60 la 5 Mbps în aceeași VM, cu Rig 1. Fluxul final a raportat **59,68 FPS** la recepție, decodare și randare, 0,00% pierderi și 0,00% dropuri din jitter, cu 2,8 ms procesare medie pe host. GTA era vizual în prolog jucabil înainte de gesturile X11. Captura de la sfârșit a arătat pauză. Detectorul a întors 19/32 reacții, 98,82 ms mediană și 292,95 ms P95 pentru acestea, insuficient pentru a revalida 62,7 ms în gameplay continuu. Am închis aplicațiile temporare, am retras forwardingul Rig 1 și am verificat restaurarea profilului global NVIDIA din undo-ul Sunshine.

În streaming pe noul ceas, hostul a observat magistrala RTX 4090 la **PCIe Gen4 ×8**. Eșantionul de Gen1 ×8 era la sarcină redusă înaintea intervenției, iar schimbarea generației sub sarcină confirmă că legătura poate urca la 16 GT/s fără ajustări hardware. VM-ul validat rulează pe kernel Ubuntu 6.8.0-147 și QEMU 8.2.2.

### Validare browser după remediere

Profilul direct video-only a rulat **635,622 s** în GTA Story Mode, în prolog, pe Rig 1 și același Chrome QA headless. Capturile de la început, din timpul probei și de la final arată jocul activ. În toate cele 120 de ferestre am aplicat mișcare relativă prin DataChannel. Backspace a scos jocul din pauză înainte de a începe numărătoarea. Playerul a revenit în catalog cu HTTP 200.

| Rig 1, prolog, direct | Înainte | Cu ceasul sintetic |
| --- | ---: | ---: |
| Durată gameplay | 633,261 s | 635,622 s |
| Cadre decodate/s | 36,75 | 59,98 |
| Cadre estimate la prezentare/s | 30,69 | 56,29 |
| Freeze-uri noi | 40 | 0 |
| Abandonuri la elementul video | 3.838 | 2.345 |

Am păstrat codul de transport, encoder, player, audio și input al profilului. Revalidarea este LAN. Contoarele Chrome de prezentare sunt estimări software. Prima imagine a apărut în 32,86 s pentru sesiunea cu GTA deja pornit.

Trasa de la finalul probei lungi conține aproximativ 85,4 s. A măsurat **60,00 buffere/s** după selecție, **60,00/s** la intrarea NVENC, **60,00/s** la ieșire și **60,00 markeri/s** la ieșirea pacerului. Au fost 5.126 evenimente la selecție și la intrarea encoderului. Windows a confirmat 15.097 stări cu GTA în foreground și 1.560 injecții acceptate.

Inventarul DXGI din acea generație a mapat motorul GTA la LUID `0x00000000_0x00007BA2`, adaptorul RTX 4090 care avea atașat DISPLAY5 la 1080p. Acesta a fost separat de adaptorul logic NVIDIA fără ieșire și de Microsoft Basic Render Driver. Imediat după sesiune, motorul 3D GTA raporta 38%, NVIDIA era P3 cu ~1.530 MHz grafică și 5.001 MHz VRAM, ~76 W din limita de 500 W, ~43 °C și Gen4 ×8. Indicatorii curenți termici și de limitare a puterii erau inactivi.

### Sunshine cu scena verificată pe receptor

Am repetat proba de reacție cu capturi X11 ale ieșirii Moonlight înainte și după gesturi. Ambele capturi confirmă prologul jucabil și o schimbare a unghiului camerei. Nu am efectuat capturi Windows sau alte schimbări de focus în intervalul măsurat. Sunshine a livrat H.264 1080p60 la 5 Mbps. Moonlight a raportat **59,68 FPS recepționate, decodate și randate**, zero dropuri de rețea și jitter, 1 ms RTT, 3,0 ms procesare host și 0,27 ms decodare în medie. Detectorul X11 a asociat **32/32** gesturi, cu **46,16 ms P50** și **61,55 ms P95** (nearest rank). Referința istorică a avut 62,7 ms P50 și 28/32 detectări. Detecția folosește pixeli din X11 și nu măsoară optică sau latența de afișare în browser.

Validarea cadenței GOLDEN este completă pe LAN după schimbarea ceasului. Configurația surselor de producere și streaming rămâne cea fixată. WAN și ținta browser sub 100 ms rămân deschise.

## 29 noiembrie · Latența LAN pentru GOLDEN

Referința de infrastructură și streaming este tagul local `windows-pilot-golden-performance` pe `a81138b`. [Fixture-ul și pragurile automate](WINDOWS_GOLDEN_BENCHMARK.md) folosesc același seat 01, prolog și receptor Rig 1.

Am corelat 24/24 impulsuri cu cadre de reacție în Windows. Chrome a confirmat prezentarea estimată a exact primului cadru local în 17/24 cazuri. Pentru acestea, eveniment → prezentare a avut 97,7 ms P50 și 115,4 ms P95. Permițând un cadru ulterior ce trece același criteriu de reacție, am asociat 24/24 și am măsurat **105,0 ms P50 și 112,3 ms P95**, după convenția de percentile a analizorului. Sunshine a obținut 46,16/61,55 ms cu detectorul de pixeli X11. Diferențele de detector, de cale de afișare și de selecție a cadrelor limitează comparația.

| Etapă | P50 | P95 |
| --- | ---: | ---: |
| DataChannel Windows → dequeue | 0,23 ms | 1,19 ms |
| Recepție Windows → apel SendInput | 1,26 ms | 4,37 ms |
| SendInput return → reacție DXGI | 30,99 ms | 49,04 ms |
| Reacție DXGI → selecție | 0,06 ms | 0,17 ms |
| Selecție → intrare NVENC pe trasa completă | 0,34 ms | 1,83 ms |
| NVENC pe trasa completă | 3,41 ms | 5,83 ms |
| Rezidență marker GCC pe trasa completă | 11,36 ms | 15,02 ms |
| Recepție cadru complet → afișare estimată Chrome, eșantionul exact | 42,80 ms | 58,40 ms |

În proba veche LAN directă, primul cadru confirmat avea 142,8 ms P50 cu metode apropiate, pe 15/40 reacții. Rezidența markerului pe pacerul original era 19,86/29,91 ms. Reacția nativă DXGI raportată istoric a fost 44,13/58,18 ms de la finalul injecției. Aceste comparații între sesiuni sugerează câștiguri înainte de browser, fără a atribui întreaga diferență unei singure schimbări. Pe 546 cadre din proba nouă, recepție completă → predare la compositor a avut 27,7 ms mediană, iar predare → afișare estimată 16,5 ms. Prezentarea rămâne o sursă importantă de latență.

### Experimente controlate

- În aceeași conexiune, `jitterBufferTarget` Auto → 0 ms → Auto a măsurat 101,6/127,9, 100,0/116,2 și 106,8/129,9 ms P50/P95 pentru prima reacție disponibilă. Toate cele trei faze au avut 24 reacții asociate, însă numărul primelor cadre exacte a variat la 12/17/13. Recepție → afișare estimată pentru cadrele exacte a avut medianele 41,0/49,0/51,8 ms. Această probă testează ipoteza nouă că pacerul mai stabil după HPET ar permite reducerea bufferului. Rezultatul nu arată un câștig repetabil față de GOLDEN Auto, al cărui P95 separat este 112,3 ms. Setarea de producție rămâne Auto.
- Pe aceeași VM, cu GTA nativ, afinitatea normală → opt fire vCPU fixate pe nuclee fizice 9–16 → normal a dat **159,89 / 157,24 / 159,62 Present/s**. P99 între apeluri a fost 17,21 / 16,60 / 17,72 ms. Am restaurat măștile tuturor firelor. Nu am adoptat pinningul.
- În observația KVM de patru secunde am găsit zero fault-uri HPET. Un eșantion separat a localizat ~350.000 fault-uri pe pagina APIC `0xfee00000`. Numărătoarea indică o direcție pentru un A/B cu `hv-vapic`, care oferă o cale EOI cu mai puține ieșiri. Ea nu dovedește cât timp ar economisi acel mod. Măsurarea NVMe în gameplay avea coadă 0,01 și 0,17 ms write await; nu justifică un schimb de mod I/O în acea stare. Rămâne de profilat separat pornirea rece. [Enlightenments QEMU](https://www.qemu.org/docs/master/system/i386/hyperv.html) · [Afinitate și cpuset Linux](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html)
- MacBook a răspuns pe Tailscale și a respins cheia SSH QA disponibilă. WAN rămâne nevalidat în această rundă. Audio cu latență redusă și controllerul rămân în lucru.

Într-un eșantion separat după browser, cele mai accesate offseturi ale paginii APIC au fost 0x300 (263.262), 0x0b0 (164.008) și 0x310 (129.409). 0x300 și 0x310 corespund registrului de comandă IPI, iar 0x0b0 este EOI. Datele fac relevante două experimente individuale, `hv-ipi` și `hv-vapic`. Se măsoară întâi efectul pe tipurile de ieșiri și pe latența din benchmark, cu boot și rollback validate pentru fiecare. [Enlightenments QEMU](https://www.qemu.org/docs/master/system/i386/hyperv.html)

Chrome QA 158.0.8127.88 a anunțat extensia RTP `playout-delay` în oferta locală fără flaguri de playout. A detectat și `MediaStreamTrackProcessor` și `VideoFrame`. `playout-delay` este o ipoteză nouă față de testul `jitterBufferTarget` deoarece semnalul pe cadru poate influența separat limitele de playout și compoziție. Verificarea a probat suportul de negociere al clientului. Măsurarea cu un sender care scrie extensia rămâne deschisă, inclusiv comportamentul la jitter, retransmisii și audio. [Extensia RTP WebRTC](https://webrtc.github.io/webrtc-org/experiments/rtp-hdrext/playout-delay/) · [Limitele de playout în libwebrtc](https://webrtc.googlesource.com/src/+/refs/heads/main/video/video_receive_stream2.cc)

Benchmarkul automat a trecut cele șase condiții pe date reale. GTA nativ a măsurat 159,57 Present/s și captura locală 59,23 cadre distincte/s. Selecția, intrarea NVENC, ieșirea NVENC și ieșirea pacerului au rămas la aproximativ 60,00/s în trasa finală. Chrome a măsurat **635,28 s**, **60,00 FPS decodate**, **56,13 FPS estimate la prezentare** și **zero freeze-uri**. Windows a confirmat 15.268 stări cu GTA în foreground, o tastă injectată și 1.560 stări cu mișcare, cu 1.561 injecții totale acceptate. Prima imagine în sesiunea deja încălzită a apărut după 23,63 s. Datele native și de captură provin din probele dedicate, iar latența dintr-o generație separată cu trasare. Sunt toate pe aceeași configurație și scenă, cu Rig 1 ca receptor.

Inventarul Windows nu a găsit un bus ViGEm/vJoy sau un endpoint de gamepad prezent. Asistența controllerului rămâne o direcție separată care are nevoie de backend autorizat și calificare end-to-end. Benchmarkul actual validează tastatură și mouse. Pilotul normal a fost reactivat după terminarea fixture-ului și a revenit la traseul autentificat.

## 29 noiembrie · RTP playout-delay după RED

Am urmărit reconstrucția pachetelor în GStreamer. `rtpredenc` scrie un antet nou și copiază numai extensia TWCC. Un `extmap` corect în SDP sau o extensie scrisă în packetizer înainte de RED poate astfel lipsi din traficul SRTP. Patch-ul QA negociază ID 3, verifică același ID în răspuns și inserează cele trei octeți de playout la ieșirea GCC, după RED și înainte de SRTP. MTU-ul packetizerului este 1192 pe durata comparației, pentru a rezerva spațiu în antet. [Codul GStreamer RED](https://github.com/GStreamer/gstreamer/blob/1.28.0/subprojects/gst-plugins-good/gst/rtp/gstrtpredenc.c#L151-L211) · [Formatul extensiei](https://webrtc.github.io/webrtc-org/experiments/rtp-hdrext/playout-delay/)

Trei generații izolate au folosit GTA Story Mode în prolog, DXGI/NVENC, FEC 10%, același MTU și Chrome 158.0.8127.88 pe Rig 1. Fiecare fereastră a aplicat 24 de impulsuri relative. Sondele Chrome estimează prezentarea. Latența Sunshine de 46,16/61,55 ms provine din detecția pixelilor în X11.

| Metrică | Control fără extensie | 0–30 ms | 0–20 ms |
| --- | ---: | ---: | ---: |
| Pachete RED cu valorile așteptate pe eno1 | 0/17.785 | 17.059/17.059 | 20.271/20.271 |
| Timp efectiv în jitter buffer, medie pe cadru | 9,46 ms | 1,20 ms | 1,56 ms |
| Recepție completă → afișare estimată, P50 / P95 | 40,0 / 58,0 ms | 41,1 / 48,3 ms | 30,4 / 38,9 ms |
| Comandă → prima reacție prezentată estimativ, P50 / P95 | 106,6 / 122,7 ms | — | 91,5 / 107,9 ms |
| Reacții asociate / primul cadru local exact | 24 / 14 | — | 24 / 9 |
| FPS decodate / freeze-uri | 60,03 / 0 | 59,99 / 0 | 60,03 / 0 |

SDP-ul Chrome a confirmat ID 3 în ambele candidate. Diferența dintre aproximativ 9,46 și 1,2–1,6 ms în buffer confirmă efectul în receptor în această comparație. Codul libwebrtc folosește limitele de pe frame și pentru calculul bugetului compositorului. La 60 Hz, maximul de 20 ms selectează aproximativ un cadru, iar 30 ms aproximativ două, înainte de ajustarea în funcție de cadrele deja acumulate. Aceasta este o explicație pentru diferența de latență a compositorului, nu o măsurare a ecranului. Trasa Windows pentru 0–30 ms nu a fost colectată din cauza suprapunerii cu eliberarea conexiunii QEMU Guest Agent. [Aplicarea limitelor în libwebrtc](https://webrtc.googlesource.com/src/+/refs/heads/main/video/video_receive_stream2.cc)

Candidatul 0–20 ms a redus P50 cu 15,1 ms și P95 cu 14,8 ms în perechea scurtă, dar a coborât sub pragul GOLDEN de 12 potriviri ale primului cadru. P95 al distanței dintre cadrele observate a rămas 33,4 ms. Profilul rămâne separat. Rezidența markerului în pacer în trasa sa completă a fost 11,22/13,63 ms. Nu s-au schimbat algoritmul GCC și rata de feedback. Timpul SendInput → reacție DXGI a fost 32,3/46,13 ms, astfel încât jocul și captura rămân o parte importantă a bugetului.

Proba de 0–20 ms a avut prima imagine în 22,08 s. Pe host oferta a fost publicată la 21,31 s după intrarea bridge-ului, iar autorizarea a urmat după 0,33 s. În Windows, topologia a fost disponibilă la 0,73 s, semnătura la 1,43 s, verificarea activității 3D la 6,06 s și lansarea copilului la 6,41 s. Pe ceasul procesului copil, compilarea s-a încheiat la 1,64 s și pornirea GStreamer/negocierea la 3,83 s. Aceste ceasuri au origini diferite. Intervalul rămas trebuie măsurat între preflight-ul bridge-ului și intrarea în taskul interactiv. Într-o măsurătoare anterioară, transferul fișierelor QGA a fost doar 0,256 s.

Pe hostul AMD EPYC 7402P cu un nod NUMA am găsit `hv-time`, `hv-vpindex`, `hv-synic` și `hv-stimer` active. `hv-ipi`, `hv-vapic`, `hv-tlbflush` și `hv-stimer-direct` au fost acceptate individual de QEMU/KVM 8.2.2 într-un guest minim oprit înainte de boot, fără disc sau GPU. Aceasta stabilește compatibilitatea argumentelor. Într-o fereastră KVM de 12 s, VM-ul GOLDEN a avut 392.612 evenimente APIC IPI, zero evenimente Hyper-V IPI, 1.163.229 accesări MMIO la registrele ICR și 502.459 la EOI. Aceste contoare justifică testarea individuală `hv-ipi` și `hv-vapic` în Windows. [Documentația QEMU](https://www.qemu.org/docs/master/system/i386/hyperv.html)

NVIDIA confirmă Reflex pentru GTA V Enhanced. Fișierul raster GOLDEN a avut `ReflexMode=0`, limitator oprit și 60 Hz efectivi pe Titan. Cele 120 de buffere/s cerute sursei nu schimbă refresh-ul virtual. O probă cu Reflex sau cu alt refresh trebuie să păstreze restul profilului și să compare reacții la aceleași gesturi. [Notele NVIDIA pentru GTA V Enhanced](https://www.nvidia.com/en-us/geforce/news/fragpunk-dlss-4-multi-frame-generation/)

Pentru controller, ViGEmBus este retras. Distribuția Windows întreținută de LizardByte pentru libvirtualhid are un driver și un broker separate și cere o licență pentru dispozitivele Windows. WinUHid are surse MIT, dar proiectul public nu are un pachet Release publicat. Aceste opțiuni nu au produs încă un backend eligibil instalat și verificat în GTA. [ViGEmBus](https://github.com/nefarius/ViGEmBus) · [Instalarea driverului libvirtualhid](https://github.com/LizardByte/libvirtualhid/blob/master/docs/windows-driver.md) · [WinUHid](https://github.com/cgutman/WinUHid)

### Cadența candidatului 0–20 ms

Runda separată de 634,99 s a parcurs 120 ferestre cu mișcare de cameră în prolog. Browserul a decodat 60,00 FPS, a estimat 53,14 FPS prezentate și a raportat zero freeze-uri. Cele cinci segmente consecutive au avut 52,50–53,80 FPS estimate la prezentare, sub pragul GOLDEN de 55. Referința a avut 56,13 FPS estimate și zero freeze-uri. Candidatul de 20 ms rămâne QA. Un buget de compoziție mai mic a coincis cu mai multe cadre omise la prezentare. Următoarea probă separă cadrele disponibile pe track-ul decodat de cadrele semnalate de compositor, folosind același timestamp RTP.

### Experimente separate

- [x] Localizează pierderea extensiei în RED și verifică pachetele fizice, renegocierea Chrome și două limite de playout.
- [x] Califică durata și fluiditatea candidatului 0–20 ms. Rezultatul cade sub pragul de prezentare și nu schimbă referința.
- [ ] Corelează `MediaStreamTrackProcessor` și `requestVideoFrameCallback` cu markerii RTP ai primelor cadre de reacție. Sonda estimează disponibilitatea decodată, nu scanout fizic.
- [ ] Califică un A/B Windows pe `hv-ipi`, apoi `hv-vapic`, cu markerii Windows, FPS/pacing și contoare KVM în aceeași scenă. Păstrează `hv-tlbflush` și `hv-stimer-direct` pentru probe individuale.
- [ ] Testează senderul direct cu audio Opus, MSID separat și element audio distinct în Chrome. Verifică energie audio, buffer, diferența față de video și sesiune lungă înainte de integrare.
- [ ] Testează lansarea directă a probei într-un seat încălzit, cu verificarea de proces, semnătură și GPU în Windows păstrată și lansarea normală drept fallback. Măsoară separat costurile din Task Scheduler și GStreamer.

### Audio direct cu grup separat

Am prototipat H.264 și Opus pe același transport WebRTC autentificat. Senderul declară un MediaStream ID distinct pentru audio și Chrome redă pista într-un element audio separat. Prima tentativă a confirmat că semnalizarea respinge corect o ofertă audio sub profilul GOLDEN video-only. Proba a rulat apoi cu profilul QA `separate`, care permite audio și păstrează verificarea endpointului UDP.

În fereastra de 10,62 s cu 24 de gesturi în prolog, Chrome a redat elementul audio activ și nemutat. A recepționat 531 pachete Opus, a raportat energie decodată nenulă și zero eșantioane mascate. Bufferul efectiv a măsurat 50,28 ms în medie pe eșantion audio și 16,32 ms în medie pe cadru video. Timestamp-ul WASAPI a fost cu 20,0 ms în urma ceasului pipeline-ului la P50 și P95, pe 2.140 de buffere Windows. Predarea video estimată a avut 46,4/61,4 ms după recepția completă. Input → prima reacție prezentată estimativ a măsurat **101,8/118,6 ms**, cu 24/24 reacții asociate și zece potriviri de prim cadru exact. Video a rămas la 59,89 FPS decodate și zero freeze-uri în această fereastră. Lipsesc detecția fizică a sunetului, skew-ul audio-video pe același eveniment și o probă lungă. Rezultatul susține o comparație cu direct audio în același grup de sincronizare, păstrând restul identic.

Trasa senderului din ultima parte a probei lungi de playout 0–20 ms a rămas la 60,01/s la selecție și intrare NVENC și 60,00/s la ieșire NVENC și pacer. Regresia prezentării estimate a coexistat cu cadența stabilă înainte de browser.

### Probă de boot a VM-ului cu hv-ipi

Am repornit numai seat-ul 01 cu `hv-ipi=on` adăugat lângă cele patru opțiuni GOLDEN. QEMU a pornit cu argumentul verificat, Windows Guest Agent a răspuns și a enumerat RTX 4090. WMI raporta modul Titan 1920×1080 la 60 Hz, însă `DisplayControl status` indica explicit `Monitor: disconnected`. Pregătirea display-ului a blocat lansarea GTA. Valorile WMI pot astfel rămâne disponibile când conexiunea virtuală nu este utilizabilă. Experimentul s-a oprit înainte de prolog, fără o comparație validă a VM exits sau a reacțiilor în joc. Am retras configurația temporară și am repornit seat-ul pe argumentele GOLDEN.

O cale suplimentară pentru controller este vJoy 2.2.2.0 de la Brunner, încă documentat de producător pentru instalare, cu driver semnat prin programul Microsoft. Instalatorul upstream descărcat are SHA-256 `ef569a3105cd301b89580f18f60c66b339e95296acf2c0dfcaf4b4bbf8ab68fe`. vJoy oferă DirectInput, iar Steam Input documentează suportul pentru gamepaduri DirectInput și emularea standard pentru jocuri. Legătura dintre vJoy și GTA Enhanced trebuie verificată cu fluxul Steam oficial și cu configurația BattlEye existentă. [Semnarea vJoy](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) · [Documentația Brunner](https://simux.brunner-innovation.swiss/guide/vjoy/) · [Controllere Steam Input](https://partner.steamgames.com/doc/features/steam_controller/device)

### Recuperarea display-ului după repornire

Simptomul display-ului a reapărut și după revenirea la opțiunile GOLDEN. Astfel, proba de boot nu permite atribuirea lui lui `hv-ipi`. Taskul `WindowsDisplayQA` rămăsese în starea Running deși utilitarul verificat prin hash raporta monitorul deconectat. Repornirea punctuală a taskului a schimbat statusul la `Monitor: connected. Mode: 1920 x 1080 at 60 Hz.`

Am adăugat această recuperare în pregătirea seat-ului. Ea se aplică dacă adaptorul este gata, monitorul apare deconectat și rulează taskul verificat, înainte de pornirea GTA. Scriptul oprește taskul, închide cel mult un helper de conectare rămas la calea verificată, repornește taskul și păstrează verificarea rezoluției și a ratei de refresh. Dispozitivele celorlalte seat-uri și argumentele GOLDEN rămân separate de această recuperare.

Programul vJoy upstream descărcat include un certificat EV în numele Brunner Elektronik AG, emis de Entrust și timestamp Sectigo. Driverul trebuie încă verificat prin politica Authenticode a guestului și validat cu Steam Input în GTA. Instalatorul a rămas în zona temporară de QA.

### Pornire caldă și disponibilitatea cadrelor decodate

Proba `warm-first-dispatch` trimite direct taskul de media pe ruta QA LAN. Verificările din Windows pentru proces, semnătură, sesiune și adaptor rămân active. Dacă prima încercare se închide fără ofertă, bridge-ul revine la verificarea și lansarea normală.

Primul test a găsit un jurnal QA rămas deschis după întreruperea colectorului de trasă. Windows Restart Manager l-a atribuit serviciului QEMU Guest Agent. O repornire punctuală a agentului a eliberat fișierul, iar taskul temporar a fost eliminat. După recuperare, pornirea cu procesul GTA deja deschis a măsurat **22,17 s** până la prima imagine, în meniul GTA. Bridge-ul a trimis proba la 21 ms, stagingul QGA a durat 59 ms, oferta a apărut la 20,96 s și media a fost autorizată la 21,70 s. Referința caldă a fost 23,63 s într-o altă sesiune. Câștigul nu este repetat și ținta de 10 s rămâne deschisă.

După intrarea în Story Mode din meniul normal, sonda `MediaStreamTrackProcessor` a văzut 624 timestamp-uri RTP distincte, 570 dintre ele potrivite cu callback-uri ale elementului video. Toate cele 24 de prime reacții locale au ajuns pe track-ul WebRTC decodat, la **84,3/103,6 ms** de la comandă. Elementul video a confirmat exact 20 dintre ele. Pe cadrele exacte confirmate, diferența dintre disponibilitatea pe track și afișarea estimată a fost **20,8/30,4 ms**. Pe toate cadrele pereche, diferența a fost aproximativ 26,0/38,6 ms. Timpii de disponibilitate de pe track stabilesc cât de devreme poate primi aplicația un cadru. Predarea la un renderer alternativ cere o măsurare proprie. [Timestamp-uri RTP în VideoFrame](https://groups.google.com/a/chromium.org/g/blink-dev/c/up4sP1psaJU/m/WC3_8mTcAwAJ)

### Randare alternativă în Chrome standard

Am folosit același track WebRTC și aceeași scenă pentru două încercări Canvas 2D. Clona are un singur cadru pending, eliberează fiecare `VideoFrame` și păstrează mouse-ul pe rutarea normală a playerului. Imaginile Canvas au confirmat Story Mode. Această probă măsoară revenirea din `drawImage` și asocierea ei cu timestamp-ul video, separat de afișarea fizică.

| Metrică | Canvas la requestAnimationFrame | Canvas la livrarea cadrului |
| --- | ---: | ---: |
| Cadre distincte predate către Canvas pe secundă | 54,49 | 58,17 |
| Disponibilitate pe track → submit Canvas, P50 / P95 | 14,4 / 16,1 ms | 11,7 / 12,3 ms |
| Avans submit Canvas față de afișarea estimată a aceluiași RTP la video, P50 / P95 | 5,5 / 22,1 ms | 13,3 / 20,2 ms |
| Număr cadre Canvas și video asociate | 523 | 573 |
| Prima imagine în generația cu pornire caldă | 19,03 s | 25,22 s |

Trimiterea imediată a păstrat toate cele 629 de cadre observate pe track în acea fereastră și a îmbunătățit acoperirea Canvas față de programarea la refresh. Chrome încă necesită aproximativ 12 ms între primirea cadrului în aplicație și revenirea din randarea Canvas 2D. Aceasta justifică o probă GPU cu `importExternalTexture` și măsurare de afișare comună cu Sunshine. Valorile Canvas sunt submit-uri software. Intervalul de 19,03–25,22 s între două porniri din gameplay confirmă variabilitatea și nu justifică promovarea lansării timpurii.

Prin Canvas la livrare au fost asociate 24/24 reacții cu primul lor marker local. Timpul input → submit a fost **85,0/101,0 ms**. În aceeași generație, elementul video a confirmat 21 prime cadre exacte, iar prima reacție estimată la prezentare a avut 98,1/119,1 ms pe toate cele 24. Proba rulează în Chrome headless și cere validare în Chrome vizibil înainte de calificarea rendererului.

### Comparația browser vizibil cu Sunshine

Rezultatele pe endpointul X11 comun, configurația testului combinat cu audio și planul de integrare a alternativelor open-source se află în [evaluarea Sunshine](WINDOWS_PILOT_SUNSHINE_EVALUATION.md). Criteriile de promovare rămân cele din [GOLDEN PERFORMANCE](WINDOWS_PILOT_GOLDEN_PERFORMANCE.md).

În timpul probei combinate în Story Mode, 12 s de profil KVM pentru procesul QA au înregistrat aproximativ 2,90 milioane de ieșiri, 420.799 IPI APIC, 523.369 întreruperi APIC și 537.358 accesări la EOI. În captura separată de 6 s, pagina APIC `0xfee00000` a avut 900.256 nested page faults. Ceasul sintetic a rămas activ. Acest eșantion din gameplay justifică un boot controlat pentru `hv-ipi` și `hv-vapic`. Comparația în Windows a acestor două opțiuni rămâne deschisă.
