# Pilotul privat WebRTC cu RTX 5080

## Domeniu și autorizare

Pilotul este limitat la GPU-ul `0000:c1:00.0` de pe Rig 3 și la clientul Tailscale `100.103.226.64` al operatorului. Controllerul din `scripts/rig3-webrtc-controller.py` înregistrează o sesiune normală în PostgreSQL, cu rezervare exclusivă, verificarea soldului și timpii de sesiune existenți. Contul existent `paul` este operatorul acestui pilot, fără rol administrativ global adăugat. Sesiunea este vizibilă numai proprietarului după autentificare. Un marker local cu permisiuni 0600 schimbă gateway-ul privat în WebRTC pentru UUID-ul exact. Restul sesiunilor păstrează WebSocket.

Semnalizarea folosește gateway-ul HTTPS și relay-ul SSH/AF_VSOCK existent. Media poate folosi numai adresa Rig 3 și portul 52000/UDP, fără servere TURN configurate. TAP-ul nu este în bridge și nu există rută implicită în guest. Regulile permit pachete noi doar dinspre clientul autorizat. La închiderea sesiunii se revocă întâi media, apoi se oprește VM-ul și se recuperează GPU-ul. Deadline-ul local este 15 minute de la activarea TAP-ului. În cazul pierderii controllerului, acesta încearcă și oprirea anticipată prin canalul de control privat.

Bibliotecile GTA V Enhanced și Legacy sunt înregistrate doar pentru Rig 2. Acest pilot nu copiază biblioteca și nu montează date de joc ale unui utilizator. Guest-ul nu este deschis către internet pentru Steam. Testul acoperă desktopul, NVENC, input și audio când operatorul se conectează.

## Metrici

Panelul Conexiune poate raporta browserului FPS recepționat, cadre decodate și pierdute, bitrate, RTT al perechii ICE, jitter, pachete pierdute și timpul mediu de decodare. Transportul TURN și transportul Tailscale sunt straturi diferite. Tipul candidatului ICE indică TURN, iar starea peer-ului pe Rig 3 arată dacă Tailscale folosește direct sau DERP. Un ping sau RTT ICE nu reprezintă input-to-display. FPS-ul jocului, FPS-ul encoderului, latența encoderului și telemetria live a GPU-ului necesită integrare separată.

## Prima pornire și remediere

Prima încercare a respins argumentele launcherului înainte de orice modificare hardware. A doua a pregătit TAP-ul și placa, dar QEMU din namespace-ul libvirt nu a putut deschide `/dev/net/tun` prin argumentul brut. Cleanup-ul a eliminat regulile și interfața, a recuperat NVIDIA și a repornit Pearl. Configurația corectată atașează TAP-ul printr-o interfață libvirt `ethernet` cu `managed='no'`, astfel încât libvirt deschide descriptorul și îl transmite către QEMU. [Formatul XML libvirt](https://libvirt.org/formatdomain.html#generic-ethernet-connection)

## Replicare după acceptare

Păstrează integrarea oprită implicit. Înregistrează pentru fiecare rig interfața Tailscale, intervalul de porturi aprobat, subrețelele disponibile, modelul GPU și perechea agent/identitate. Alocă port, TAP și GPU în tranzacții și izolează fiecare sesiune cu reguli generate per identitate. Extinde reconcilierea pentru deadline local, acces anulat și cleanup după restart. Verifică pe fiecare rig RTC, browser, audio, input și revenirea la Pearl. Biblioteca de jocuri rămâne locală și se activează după validare separată. Accesul public necesită o probă și aprobare distincte.

## Rezultat în Chrome pe MacBook

Interfața TAP nativă a trecut întâi pe un domeniu libvirt temporar fără GPU. Sesiunea RTX 5080 a pornit apoi cu TAP-ul nativ, Ubuntu, Selkies și socketul UDP în guest. Staging-ul nu conținea relay-ul SSH la prima lansare a desktopului. A fost pornit relay-ul existent în aceeași sesiune și am adăugat în launcher verificarea fișierului și a socketului înainte de READY. Controllerul verifică acum și `/api/health` prin socketul complet.

Playerul pe HTTPS public nu a putut deschide pilotul privat. Pe ruta privată, operatorul s-a autentificat pe hostname-ul Tailscale, a deschis calculatorul și a confirmat conexiunea în Chrome pe MacBook. Oferta SDP conținea candidatul host UDP al Rig 3. Selkies a confirmat ICE completed și deschiderea canalului de input. Regula din Rig 3 a numărat 895 de pachete client–guest și 4.942 guest–client la un instantaneu. `tailscale status` a raportat peer-ul MacBook direct în timpul transferului. Configurația ICE nu include TURN.

Profilul testat este 1920×1080, 60 FPS, H.264 NVENC prin captură X11 DRI3 zero-copy, cu setarea de bitrate 15 Mbps. În timpul conexiunii, NVIDIA a raportat o sesiune encoder, 60 cadre/s, 1.772 microsecunde latență medie encoder, 3% utilizare GPU și 43 °C. Acesta este un eșantion de desktop, fără benchmark de joc. Captura audio a inițializat Opus stereo și s-a conectat la monitorul PulseAudio. Confirmarea ascultării la client, RTT și decodare raportate de browser, gameplay și profilurile 120 FPS / 1440p nu sunt incluse în aceste dovezi.

Pentru următorul test Steam, interfața media rămâne filtrată. Accesul la internet din guest se validează pe o interfață de egress distinctă. Aceasta trebuie să permită conexiuni inițiate de guest către internet și să blocheze destinațiile locale, LAN, Tailnet, Docker, metadata și orice adrese de administrare. Clientul public nu primește rută către această interfață. Testele de izolare trebuie să includă IPv4 și IPv6, DNS și tentative de acces la host. Propunerea de egress și rollback-ul necesită aprobare înainte de aplicare.

### Închiderea pilotului

Termenul local a oprit VM-ul și a revocat media. S-au verificat absența TAP-ului și a tabelului temporar, regulile DOCKER-USER identice înainte și după și zero permise rămase în PostgreSQL. Sesiunea este COMPLETED. GPU-ul `0000:c1:00.0` a revenit la NVIDIA, iar Pearl a înregistrat un share acceptat după restartul de la 18:17 UTC. Ceilalți patru mineri au păstrat timestampurile de pornire. SSH, Tailscale și gateway-ul HTTPS privat au rămas funcționale. Dovezi pe Rig 3 în `/var/tmp/pcg-remote-pci.uQqAbK9p`.

Tonul de test a fost redat cu FFmpeg în PulseAudio din guest. Nu avem confirmare independentă de ascultare în Chrome. Suita automată a rulat 29 de teste, cu 28 trecute și unul omis.
