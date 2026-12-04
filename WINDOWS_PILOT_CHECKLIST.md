# Pilot privat GTA V Enhanced

- [x] Alocare exclusivă și semnalizare legată de cont și generație.
- [x] Adaptor WHIP pentru senderul Windows și permisiune UDP temporară.
- [x] Supervisorul pornește controllerul real pentru o generație din PostgreSQL. Oferta WHIP GTA a fost observată.
- [x] Publicarea rutei private și autorizarea administratorului la ingress.
- [ ] Reconciliază supervisorul, configurația origin-ului și regulile UDP după restartul hostului.
- [ ] Lansare Steam automatizată și verificată în profilul Windows al proprietarului.
- [x] Chrome extern autentificat în QA a redat GTA 1080p cu track audio, a intrat în fullscreen și a restabilit media după renegociere.
- [x] Tastatură și mouse relativ cu pointer lock. Efect vizibil în GTA din Chrome extern QA.
- [ ] Confirmare vizuală separată a clickurilor stânga/dreapta în GTA.
- [ ] Controller Windows autorizat și validat din Gamepad API.
- [ ] Game-Only Mode verificat împotriva accesului la desktop.
- [x] Încheiere în browser, revocarea permisiunii media și revenire în catalog.
- [ ] Salvare, oprirea jocului și eliberarea slotului cu confirmare Windows.
- [ ] Probă externă completă cu browserul autorizat și permisiune revocată.
- [x] Joacă pentru proprietar prin fluxul QA, fără apel la ledgerul comercial.

## P0 în lucru, Rig 2 / RTX 4090 01:00.0

- [x] Reconfirmă accesul la Mac prin SSH QA și folosește profilul Chrome separat. Semnalizarea directă a trecut, dar ICE a eșuat în două probe. Traseul UDP prin VPS a redat 1080p cu pistă Opus și a revenit în catalog după revocare.
- [x] Probează DataChannel în Story Mode pe Mac, inclusiv pointer lock, mișcarea camerei, fullscreen și revenirea în catalog. Din 52 de secvențe asociate cu un eveniment, 51 au avut o injecție acceptată. P99 eveniment–trimitere a fost 27 ms, iar P99 recepție–terminare injecție în Windows 32 ms.
- [ ] Califică DataChannel pentru activare. Închide sau recuperează corect senderul la pierderea SCTP, testează reconectarea, clickurile, eliberarea și controllerul. Măsoară reacția vizibilă cu un reper specific jocului. Discontinuitățile ceasului Chrome au invalidat calculul absolut din prima probă.
- [x] Compară capturele locale cu mișcare. WGC D3D11 a măsurat 36,6 cadre distincte/s, WGC D3D12 a livrat 59,5 buffere/s și 35,2 cadre distincte/s, DXGI a livrat 60,2 buffere/s și 52,1 cadre distincte/s. Captura monitorului a rămas în guest.
- [ ] Califică o captură de fereastră cu 60 de cadre distincte/s și măsoară separat prezentările native GTA. Rămâne de izolat costul capturii față de cadența aplicației și a displayului virtual.
- [x] Corelează RTP egress cu Chrome pe traseul UDP prin VPS. În gameplay, ~39 FPS decodate, RTT 120 ms și P99 de 75/81/67 ms la egress/recepție/prezentare. 35 din 37 de pauze de recepție peste 50 ms erau deja vizibile la egress.
- [ ] Compară direct și relay pe aceeași secvență de gameplay când perechea ICE directă funcționează. Schimbă un singur parametru de transport per comparație.
- [ ] Validează fullscreen, audio audibil și gameplay GTA 1080p60 pe Mac, apoi fluxul comercial, profilurile izolate și salvările. Menține accesul limitat la proprietar până la verificarea izolării și a licențierii.

## DXGI și DataChannel

- [x] DXGI pe unicul monitor NVIDIA al pilotului privat. Selecția 120→60 a livrat 58,86 cadre distincte/s local. Chrome a decodat ~60 FPS cu ambele moduri de input.
- [x] Prezentări native GTA măsurate prin ETW separat de captură și NVENC.
- [x] Canale separate pentru tastatură și butoane, respectiv mouse relativ, fără POST per comandă în proba DataChannel. Închiderea explicită a trecut fără panic SCTP.
- [ ] Măsoară cadența și reacția pe sesiuni mai lungi. Califică pierderea bruscă a conexiunii și reconectarea cu taste ținute.

## Latența camerei și prezentarea

- [x] Repetă măsurătoarea de 832 ms cu două praguri vizuale și corelează inputul, injecția, DXGI, NVENC, WHIP, RTP și prezentarea estimată pe segmente monotone. Valoarea istorică nu s-a repetat. Sincronizarea furnizează intervale pentru întârzierile unidirecționale.
- [x] Probează parserul H.264, o coadă de o unitate după NVENC, ținte de jitter și playback fără audio. Păstrează configurația de bază în urma comparațiilor.
- [x] Validează separat ICE direct și relay UDP pe MacBook. Relay rămâne implicit. Autorizația media rămâne limitată la un singur endpoint UDP per generație.
- [ ] Repetă simultan măsurarea de cadre distincte cu eșantionare Chrome cu cost măsurat și o fereastră comună mai lungă. Izolează întârzierile în encoder/sender de jitter buffer și prezentare.
- [ ] Atinge și confirmă prin gameplay repetabil 1080p60 distincte, sub 100 ms până la reacția camerei și P99 de prezentare sub 33 ms.

- [x] Auditează procesele și limbajele din DXGI, NVENC, WHIP, WebRTC și input. Localizează așteptarea de aproximativ 38 ms în sender și califică un experiment QA care păstrează dependențele H.264.
- [ ] Repetă în gameplay suficient comparația sincronizării video în WHIP pentru P95/P99 input–prezentare, cadre distincte și sincronizare audio–video. Activează experimental doar pentru pilot până la un câștig end-to-end repetabil.

- [x] Măsoară playout-ul Chrome zece minute cu profilul QA și compară grupurile RTP pe aceeași rută. Sincronizarea cu audio a ridicat ținta video. Păstrează modul sincronizat în pilot până la validarea calității audio și video.
- [x] Corelează o comandă cu același PTS Windows, marker RTP, relay și cadru Chrome. Trasa a prioritizat scurtarea playoutului și a traseului media față de mutarea parserului JSON.
- [ ] Izolează bufferul audio Chrome, timpul WHIP–marker RTP și segmentul de transport înainte de următorul candidat de optimizare. Validarea sub 100 ms rămâne deschisă.

## Profilurile media ale pilotului privat

- [ ] Validează zece minute de mișcare în GTA, cu profilul A fără secțiune audio în SDP, DXGI 120→60, DataChannel și coada video optimizată.
- [ ] Compară profilurile A, B cu grupuri RTP separate și C cu audio sincronizat și Opus de 10 ms. Păstrează referința sincronizată pentru revenire.
- [ ] Atribuie separat întârzierea DataChannel, procesarea Windows, predarea către packetizer, pacing RTP și playout Chrome. Calibrează segmentele între ceasuri prin intervale monotone.

## Bitrate și prezentare în profilul A

- [x] Două porniri după închiderea din browser au trecut pe MacBook, cu SDP fără pistă audio, ambele canale de input și revenire în catalog.
- [x] Compară 5 și 8 Mbps pe același relay UDP. La 5 Mbps măsurăm 4,66 Mbps în encoder, 9,63 Mbps la ieșirea pacerului și 25/46 ms mediană/P99 în pacer. La 8 Mbps măsurăm 7,28 Mbps, 15,01 Mbps și 27/51 ms. Pilotul privat oferă 5 Mbps în profilul A.
- [ ] Finalizează 12/15 Mbps și adaptiv pe MacBook. Verifică în funcționare limitarea FEC la 10% în profilul adaptiv și bugetul GCC după codarea H.264 externă. Folosește capetele RTP pentru a separa H.264, FEC, RTX și padding.
- [ ] În aceeași sesiune Chrome, compară măsurarea rară cu diagnosticul per cadru. La 5/8 Mbps, modul minimal a decodat aproximativ 60 FPS și a predat aproximativ 48 FPS compositorului. Testul headless nu măsoară afișarea fizică.

## Confirmare RTP la interfață și traseul LAN

- [x] Analizează captura eno1 din gameplay. Captura relay de 40,26 s însumează 10,66 Mbps la nivel IPv4, din care 10,286 Mbps payload UDP pe PT RED, 0,076 Mbps pe Opus și 0,023 Mbps pe PT RTX. Zero duplicate SRTP după SSRC, secvență și timestamp și zero biți RTP de padding. Repetabil cu `scripts/analyze-windows-pilot-wire.py` și filtrul fluxului UDP de ieșire.
- [ ] Califică procentul FEC cu o fereastră comună a contorului `trace_ulp_fec` din Windows și a capturii eno1. Payload-ul RED criptat nu arată proporția media/FEC. Păstrează rata de 5 Mbps și compară FEC cu RTX activ, pe aceeași rută.
- [x] Adaugă proba izolată LAN prin `windows-pilot-bridge.py --lan`, cu profilul video-only la 5 Mbps, fără STUN extern pe sender și fără TURN. Signalingul QA trebuie să accepte candidatul host IPv4 al receptorului, iar regula expirabilă de egress permite exact IP-ul local și portul negociat. Proba pe MacBook a ajuns la answer SDP și la verificări STUN pe eno1.
- [ ] Închide ICE local. În captura bidirecțională eno1, Rig 2 a trimis trei cereri STUN la portul negociat fără răspuns observat de la MacBook. Abia apoi compară gameplay-ul în Windows, prin LAN și prin relay pe aceeași scenă.
- [ ] Califică playerul vizibil fullscreen și headless pe Mac în sesiuni identice. Chrome vizibil a raportat GPU compositing și video decode disponibile la nivel de browser. Confirmă calea efectivă și cadența după conectarea fluxului.
- [x] Măsoară referința Windows fără streaming. În eșantionul ETW de 12 s, GTA a emis 149,29 apeluri Present/s, cu P99 de 17,57 ms. Măsura este din aplicație și nu reprezintă cadre distincte afișate sau o comparație sincronizată cu LAN.

## FEC la 5 Mbps și verificarea receptorului LAN

- [x] În QA, fixează profilul A la 1080p60 și 5 Mbps prin `PCG_V2_WINDOWS_PILOT_VIDEO_KBPS=5000`. Lasă `PCG_V2_WINDOWS_PILOT_FEC_PERCENT` absent pentru referință. Valorile permise pentru comparație sunt 0, 10 și 20. GCC și negocierea RTX rămân active.
- [x] Măsoară pachetele și octeții ULPFEC pe ieșirea encoderului FEC, înainte de RED, cu `trace_ulp_fec`. Raportează procentul efectiv din flux, separat de valoarea configurată a proprietății.
- [x] În QA LAN, ia IPv4 și MAC de la interfața receptorului autentificat prin canalul de administrare. Verifică gateway-ul și rezoluția ARP pe ambele sisteme. Rulează bridge-ul cu `--lan --lan-mac <MAC verificat>`, fără STUN extern și fără TURN. Alocația egress se instalează numai dacă vecinul on-link este verificat în prezent.
- [ ] Validează ICE când MacBook-ul este pe aceeași rețea fizică. Cele două rețele foloseau același prefix IPv4, dar gateway-uri diferite. Adresa privată atribuită MacBook-ului identifica altă stație din perspectiva Rig 2, iar rezoluția către Rig 2 a rămas incompletă dinspre MacBook.
- [x] Compară FEC în Chrome vizibil pe MacBook pe același relay UDP. Ferestrele de gameplay au avut 25 s fiecare, corelate prin timestamp RTP între browser și captura eno1. Referință / 0 / 10 / 20 au avut 10,56 / 5,17 / 5,73 / 6,33 Mbps pe interfață, respectiv 50,53 / 0 / 10,70 / 19,30% din octeți FEC înainte de RED. La 10%, coada eșantionată P95 a scăzut de la 61 la 14 kB, iar întârzierea markerului în pacer P99 de la 52,6 la 28,5 ms.
- [ ] Califică FEC 10% pe sesiuni reprezentative înainte de promovare. Cele șase reacții ale camerei corelate în matrice au fost între 264 și 308 ms. Probele au avut pierderi și freeze-uri, iar comparația nu a confirmat un câștig la latența totală. Păstrează valoarea implicită drept fallback.
- [x] Identifică blocajul TURN pentru proba WAN. Traficul MacBook a ajuns la VPS, dar provenea de la o adresă publică diferită de cea permisă anterior. Pentru matrice a fost permis temporar doar IPv4-ul verificat către UDP 27050, păstrând autentificarea TURN și filtrul porturilor media.

## Comparație LAN Rig 1 și relay UDP

- [x] Receptorul Rig 1 a redat GTA prin LAN, cu același player, profil audio absent, DXGI 120→60, NVENC 5 Mbps, FEC 10% și DataChannel. SDP QA a fost servit temporar prin HTTPS pe LAN cu certificat fixat în profilul QA. Captura eno1 a confirmat traficul media către portul host negociat. Browserul a folosit decodare software, cu sandbox activ. Miningul a rămas pornit.
- [x] Compară pe Rig 1 LAN și relay UDP. Ambele au decodat ~60 FPS fără pierderi raportate sau înghețări în ferestrele de 20 s. LAN a avut RTT 1,5 ms, 53,1 FPS predate compositorului și P99 callback 33,4 ms. Relay a avut RTT 117,5 ms, 50,1 FPS predate și P99 callback 50 ms. Cadența markerelor pe interfața senderului a avut P99 ~49,6 ms pe ambele rute.
- [x] Validează profilul WAN pe MacBook. Chrome vizibil a decodat 59,8 FPS, a predat ~27,1 FPS compositorului și a măsurat P99 callback 133,6 ms în proba de 20 s. Pentru singurul cadru de reacție corelat complet au fost 291,5 ms, dintre care bugetul combinat din jurul transportului după pacer a fost 122,9 ms. În LAN, singura potrivire a măsurat 129,6 ms și 1,55 ms pentru același buget combinat. Contorii nu măsoară afișarea fizică.
- [x] Retrage plafonul GCC LAN de 9 Mbps. În proba controlată a mărit P99 în pacer de la 30,2 la 31,3 ms și P99 callback de la 33,4 la 50 ms. Plafonul rămâne 6,25 Mbps la encoder de 5 Mbps.
- [x] Testează ținta de jitter buffer 0 versus Auto în patru blocuri pe aceeași conexiune LAN, cu 40 de gesturi. Întârzierea efectivă în blocurile Auto a fost 22,8 și 19,1 ms, iar la ținta 0 a fost 20,9 și 21,8 ms. Păstrează Auto. Din cauza ferestrei inițiale de numai 300 de recepții input, au putut fi asociate complet doar șapte cadre. Păstrează o fereastră mai lungă de diagnostic pentru LAN.
- [ ] Califică decodarea H.264 hardware în Chrome pe un receptor Linux fără a schimba driverul de mining. Verifică apoi câte cadre distincte ajung la prezentarea estimată și măsoară P95/P99 complet cu eșantion suficient. Ținta LAN de 70 ms rămâne deschisă.
- [x] Revino la VBV 350 kbit după proba la 175 kbit. Candidatul a redus P99 al pauzelor dintre markerii de pe interfața fizică de la 49,6 la 45,2 ms. Chrome a continuat să aibă P99 callback 33,4 ms, iar FPS-ul predat compositorului a scăzut de la 53,1 la 51,2. În proba candidatului, 12 din 20 de gesturi au fost corelate complet, cu mediană 146,9 ms și interval 126,9–181 ms. Eșantionul nu califică P95/P99 end-to-end.

## WAN direct preferat și decodarea în Rig 1

- [x] Corectează accesul STUN pentru adresa publică verificată a proprietarului. Înainte, UDP 27049 era permis doar pentru egress-ul Rig 2. Păstrează verificarea candidatului ICE și regula temporară de media pentru un singur port negociat. Captura eno1 a confirmat SRTP direct către portul public negociat al MacBook-ului.
- [x] În pilotul privat, încearcă UDP direct implicit și treci automat la relay printr-o nouă generație dacă nu se încheie ICE. Confirmat în Chrome cu STUN direct indisponibil și cu o încercare directă fără răspuns. Continuă să limitezi atât STUN, cât și TURN la sursele aprobate. Pe unele încercări directul a eșuat după obținerea candidatului srflx, deci latența WAN direct sub 100 ms rămâne nevalidată.
- [x] Rezervă exclusiv GPU-ul Rig 1 de la 17:00.0 prin containerul minerului aferent, cu pornire automată programată și confirmare la final. Verifică driverul VA-API portabil pe renderD128. H.264 a fost disponibil la nivelul driverului, iar Chrome a raportat accelerare grafică NVIDIA activă. În gameplay, NVDEC a rămas la 0%, cu aproximativ 8,8–8,9 ms decodare medie. Probele nu califică decodarea hardware WebRTC.
- [ ] Compară Sunshine și Moonlight pe ruta LAN cu același receptor. Moonlight portabil a pornit pe Rig 1 într-un display QA. Rețeaua guest folosește QEMU user networking fără porturi de intrare pentru Sunshine. E necesară o cale autorizată de intrare înainte de pairing și de comparația de latență.
- [x] Pregătește Sunshine portabil verificat pe VM-ul Windows al pilotului, cu DDX, NVENC și audio dezactivat în configurația de referință. Confirmă pornirea procesului sub utilizatorul QA și oprește taskul temporar după verificare. Sunshine nu a avut client conectat în această probă.
