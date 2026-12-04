# CloudGaming.ro 2.0 · Stadiul implementării

## Acces QA

Branch `cloudgaming-v2`, worktree `~/cloudgaming-v2` pe Rig 2. Preview-ul catalogului este servit doar pe loopback, într-un proces separat și cu un cluster PostgreSQL dedicat. Sursa de producție și indexul Git inițial sunt în checkout-ul `~/private-cloud-gaming`. Commitul `a5a2e30` este snapshotul sursei înainte de 2.0. Nu conține `runtime/`, secrete din mediu sau date PostgreSQL.

De pe un dispozitiv cu acces SSH prin Tailscale:

```bash
ssh -N -L 18442:127.0.0.1:18442 paul-ioan-somesan-rig-ai-2@100.106.202.56
```

Deschide [preview-ul privat](http://127.0.0.1:18442/). Contul de preview este diferit de conturile de producție. Credențialele sunt în `~/cloudgaming-v2/runtime/v2-preview-login` pe Rig 2, cu permisiuni 0600. SSH rămâne conform politicii existente. Preview-ul este temporar și nu pornește după reboot.

### Steam pe un viitor ingress QA HTTPS

Flagul `PCG_V2_QA=1` permite pagina `/qa/catalog` numai administratorilor autentificați. Aplicați migrarea în PostgreSQL QA, configurați originea HTTPS exactă în `APP_ORIGIN` și permiteți callbackul `/auth/steam/callback` pe același origin. Omiteți query stringul acestui callback din access log-urile ingress înainte de activare. Un cont CloudGaming pornește fluxul din **Conectează contul Steam**. Steam verifică utilizatorul pe propriul domeniu. Callbackul întoarce o pagină care retransmite aserțiunea prin POST same-origin și șterge parametrii din bara de adrese. Provocarea este legată atât de cont, cât și de sesiunea CloudGaming inițială.

`PCG_STEAM_WEB_API_KEY` este opțională și se configurează doar în backend. Ea este necesară pentru biblioteca vizibilă, nu pentru OpenID. Cache-ul confirmă numai aplicațiile din catalogul propriu și expiră vizual după 24 de ore. `PCG_STEAM_AUTO_SYNC=1` activează reîmprospătarea controlată când proprietarul deschide catalogul; limita pentru cereri este de 5 minute per cont. Biblioteca privată sau indisponibilă este necunoscută. OpenID validează identitatea, iar clientul Steam Windows păstrează propria autentificare și verifică licența jocului. Utilizați butonul recomandat de Valve înainte de publicarea integrării. [Steam OpenID](https://steamcommunity.com/dev) · [GetOwnedGames](https://partner.steamgames.com/doc/webapi/IPlayerService) · [OpenID 2.0](https://openid.net/specs/openid-authentication-2_0.html)

## Milestones

| Etapă | Livrat | Rămas |
|---|---|---|
| 1 · Audit, branch și backup | Handoff, arhitectură Phase 20, planuri Windows și storage, sursă salvată local, Postgres QA separat | Backup DB live înainte de orice migrare live |
| 2 · Windows și joc nativ | Reutilizare installer Q35/OVMF/TPM și worker de staging; verificare QCOW2 și manifest; instalare cu hash și Authenticode; probe PowerShell pentru lansarea GTA prin URI oficial și observarea ferestrei | ISO aprobat și driver media, boot real, agent persistent, QA VFIO pe RTX 4090 |
| 3 · Windows în browser | Probă locală WGC per HWND → D3D11 NV12 → NVENC H.264 P3 | Proba pe Windows, audio WASAPI → Opus, signaling și WebRTC end-to-end, input, DTLS, reconectare |
| 4 · Steam | Asociere, unlink, deduplicare, anti-replay, verificare provider, cache controlat pentru bibliotecă | Round-trip real cu cont Steam autorizat și ingress HTTPS QA; API key pentru date reale |
| 5 · Catalog | Catalog PostgreSQL extensibil, favorite, căutare, filtrare, GTA Enhanced și Legacy cu drepturi în verificare, starea instalărilor per rig în schema QA | Imagini, pagini de detalii și lansare prin scheduler când există runtime calificat |
| 6 · Izolare | Reutilizare structură AppLocker, lansator local cere utilizator standard interactiv și acceptă doar două AppID-uri; captează o fereastră explicită în proba locală | Politica efectivă și audit pe Windows, shell restricționat, separarea loginului, testarea dialogurilor/launcherelor |
| 7 · Storage și salvări | Design QCOW2 imuabil cu overlay; manifest respinge imagini dependente, snapshoturi și fișiere externe | Discuri Steam Windows autorizate, NTFS fără scrieri comune, persistență selectivă Windows și teste A/B |
| 8 · Player | Player-ul fullscreen anterior rămâne calea preferată de reutilizare | SDP, playback, pointer lock, gamepad și revenire în catalog cu fluxul Windows live |
| 9 · Scheduler și credite | Politică de tranziții, timeout și gates pentru media și release; preview fără endpoint de sesiuni sau wallet | Conectare live la lease-uri, worker, readiness și sistemul de contorizare existent |
| 10 · Administrare | Catalog numai pentru QA administrativ și model de disponibilitate per rig | Dashboard runtime, stare imagine, health streaming, acțiuni autorizate și audit |
| 11 · Teste | Unit, integrare PostgreSQL izolată, test Chromium și regresii staging | Hardware, comparație Windows/Linux, redeploy, securitate guest și stres multi-VM |
| 12 · Distribuire | Preview privat pe Rig 2 | Pilot RTX 4090, apoi calificare Rig 1 și Rig 3. Fără extindere până la E2E Rig 2 |

## Factory Windows și pilot

Ediția candidată este Windows 11 Enterprise x64 pentru un pilot izolat, folosind media de evaluare Microsoft dacă licența aplicabilă și contul permit exact această utilizare, sau media furnizată printr-un contract de testare. Microsoft oferă o evaluare de 90 de zile cu înregistrare. Actualizarea și maturitatea driverele GeForce impun validare pe buildul exact pe care îl înregistrăm în manifest. Calea nu semnează în numele utilizatorului și nu achiziționează licențe. [Microsoft Evaluation Center](https://www.microsoft.com/en-us/evalcenter/evaluate-windows-11-enterprise)

1. Introduceți în workspace-ul QA media Microsoft și VirtIO din surse oficiale, cu SHA-256 verificat. Folosiți `windows_image.py` pentru builder izolat, cu disc privat, din [runbook-ul Windows existent](docs/WINDOWS11_STAGING.md). XML-ul are consolă pe loopback, OVMF Secure Boot, TPM 2.0 virtual și zero NIC la instalare. Nu utilizați console de producție. Confirmați mai întâi disponibilitatea swtpm pentru libvirt pe Rig 2.
2. În audit mode, integrați VirtIO și NVIDIA prin pachete autorizate. Manifestul pentru Install-QAGamingPackages are câmpul `packages` cu o listă ordonată de `file`, `sha256`, `signer` (amprenta certificatului) și `arguments`. Directorul de staging este administrat exclusiv de operator. Scriptul validează toate pachetele înainte de prima instalare și semnalează rebootul guest-ului. Instalați Steam și launcherul prin pachetele lor oficiale; nu conectați conturi personale în builder. Adaptați versiunea NVIDIA după suportul verificat pentru Ada și Blackwell. [Drivere în Windows Setup](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/add-device-drivers-to-windows-during-windows-setup) · [VirtIO Windows](https://github.com/virtio-win/kvm-guest-drivers-windows) · [NVIDIA Drivers](https://www.nvidia.com/en-us/drivers/)
3. Generalizați înaintea exportului QCOW2 read-only, păstrați manifestul pachetelor și validați cu `python windows_golden.py IMAGE SHA256 IMAGE_VERSION WINDOWS_BUILD PACKAGE_MANIFEST`. Un manifest produs este candidat QA, nu certificare de boot. Asigurați un profil standard local separat, fără autentificări, cache de credențiale sau date personale în golden. Versiunile coexistă până se eliberează toate overlay-urile dependente. [Microsoft Sysprep](https://learn.microsoft.com/windows-hardware/manufacture/desktop/sysprep--generalize--a-windows-installation?view=windows-11)
4. Pe Rig 2, mapați o singură placă prin schedulerul existent, verificați lease, rezervări și procesele GPU înainte de oprirea minerului asociat, apoi atribuiți placa și funcția audio VFIO. Porniți 8 vCPU / 16 GiB, fără acces de administrare prin rețea publică. Per sesiune, overlay, TPM/NVRAM și egress proprii. Aplicați AppLocker și eliberați GPU numai după oprirea și curățarea confirmate. Păstrați rollback la versiunea anterioară.
5. În guest, `Start-QAGame.ps1` cere cont neprivilegiat interactiv și lasă autentificarea oficială în Steam/Rockstar. Detectarea unei ferestre este o probă diagnostică. Calificați la nivel de proces, cale și publisher semnat, nu după titlul ferestrei. `Test-GameCapture.ps1` necesită GStreamer cu pluginurile D3D11/NVENC; probează local o fereastră de joc fără publicarea desktopului. Apoi integrați GStreamer WebRTC cu signalingul autentificat și validate endpointuri de intrare separate. Măsurați cadența cadrelor jocului, captură, encoder și egress/ingress, plus input-to-present. [GStreamer Windows capture](https://gstreamer.freedesktop.org/documentation/d3d11/d3d11screencapturesrc.html) · [NVENC D3D11](https://gstreamer.freedesktop.org/documentation/nvcodec/nvd3d11h264enc.html) · [GStreamer WebRTC](https://gstreamer.freedesktop.org/documentation/webrtc/)

## Distribuire și validare

- Rig 2: RTX 4090, 51000–51004, o singură placă pentru pilot. Comparație pe același GPU, scenă și setări între Linux/Selkies, Linux/Sunshine, Windows/Sunshine și Windows/WebRTC. Scenele se rulează și local în guest, fără stream. Corelați întârzierile deja observate după egress-ul software.
- Rig 1: RTX 4080/4080 SUPER, 50000–50999. Validați driverul, funcția audio și fiecare slot. Placa boot VGA rămâne în spatele gate-ului existent. Recalificați densitatea CPU/RAM/SSD și porturile.
- Rig 3: RTX 5080, 52000–52004. Confirmați driverul Windows cu Blackwell, NVENC, stocarea și resetul VFIO. Rollout pe fiecare rig sub flag după două sesiuni QA concurente, apoi capacitate graduală confirmată. Rig 4 exclus.
- Preîncălzire: pregătiți manifest, sursă locală și overlay înainte de rezervare. O VM fără GPU poate fi investigată separat pentru boot; niciun pool cu GPU rezervat permanent până la măsurarea câștigului și a costului Pearl.
- Verificați între două conturi autentificarea oficială, resetul complet, salvările pe alt rig, absența accesului la desktop, shutdown și restartul gateway/worker. Ecranele de login aprobate și fereastra jocului folosesc surse de captură separate. Depozitați exclusiv salvările și setările permise per joc. Nu reutilizați cache-urile Steam, Rockstar sau browser între clienți.

## Aprobări de obținut înainte de lansare

- **Microsoft**: regim commercial hosting, accesul remote al clienților externi pe Windows 11 virtualizat, ediția și drepturile de imagine/activare pentru fiecare utilizator/dispozitiv aplicabil. [Windows virtual desktops](https://www.microsoft.com/licensing/guidance/Windows-11-Licensing-for-Virtual-Desktops)
- **NVIDIA**: confirmare scrisă pentru hosting comercial cu driverul efectiv utilizat pe aceste RTX. Licența GeForce publică include restricții privind hostingul comercial și deploymentul în datacenter. Verificați separat drepturile SDK/NVENC, redistribuirea pachetelor și hardware-ul permis. [Acordul driverului GeForce](https://www.nvidia.com/en-us/drivers/geforce-license/)
- **Valve**: utilizarea Steam, API Terms, condiții OpenID și reproducerea clientului în imagine. Steam Cloud Play și opt-in-ul unui publisher pentru GeForce NOW nu transferă drepturile către CloudGaming.ro. [Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/) · [Cloud Play](https://partner.steamgames.com/doc/features/cloudgaming)
- **Rockstar și ceilalți publisheri**: drepturi de instalare/cache/replicare, utilizare prin streaming comercial și imagini de catalog, teritoriul și ediția. Autorizați QA per titlu cu cont legitim și verificați compatibilitatea anti-cheat pe configurația efectivă. [Rockstar Legal](https://www.rockstargames.com/legal)
- **Componente open source**: înainte de distribuire, inventar din versiunile și pluginurile efectiv instalate, licențele QEMU/libvirt, GStreamer și pluginurile Rust, Selkies, Sunshine și driverele virtuale de input. Verificați obligațiile copiilor modificate, ale redistribuirii și drepturile codec separat. Păstrați proveniența, hashurile și notices.
- **Privacy**: SteamID și semnalele de bibliotecă în politica de confidențialitate, scop, retenție, unlink, ștergere de cont și export. Evitați access logs pentru aserțiuni și nu stocați parolele sau tokenurile launcherelor.

## Teste, blocaje și rollback

- 7 teste noi trecute, inclusiv PostgreSQL real izolat și `qemu-img` real cu discuri sintetice. Providerul OpenID și biblioteca au fost dublate în testele de integrare. Endpointul public oficial Steam a răspuns HTTP 200; nu s-a efectuat login live. Migrarea, reaplicarea și rollback-ul au trecut într-o bază separată, cu tabela ledger păstrată.
- 18 teste de regresie relevante pentru planul multi-VM și workerul Ubuntu. Chromium a trecut loginul QA, catalogul, căutarea, favoritele, layoutul la 390 px și accesul blocat la API-ul administrativ al preview-ului.
- Nu a fost identificată o imagine Windows sau media VirtIO aprobată în directoarele QA verificate pe Rig 2. `swtpm` nu era în PATH. PowerShell și pipeline-ul nu au fost rulate în guest Windows. Lansarea GTA, WebRTC Windows, audio, input, salvările, load-testul și comparația Windows/Linux rămân deschise.
- Preview rollback pe Rig 2: `systemctl --user stop cloudgaming-v2-preview.service`. Clusterul PostgreSQL izolat a fost pornit cu `pg_ctl` și socket sub `runtime/`; poate fi oprit separat cu `pg_ctl -D "$HOME/cloudgaming-v2/runtime/db" stop -m fast`. Pentru un ingress viitor, dezactivați `PCG_V2_QA` și retrageți ruta. Păstrați datele QA; SQL-ul de rollback refuză ștergerea tabelelor cu asocieri, favorite sau catalog modificat.
- Nu a fost aplicată nicio migrare live. `https://cloudgaming.ro/health` a răspuns 200. Cei cinci mineri Pearl de pe Rig 2 erau activi. Nu s-a revendicat niciun GPU și nu s-au inițiat plăți.

## Pilot Windows și ingress HTTPS

Preview-ul administrativ este publicat la [https://cloudgaming.ro/qa/catalog](https://cloudgaming.ro/qa/catalog). Autentificarea CloudGaming existentă este verificată la fiecare cerere din QA pe ruta locală de profil. Intrarea unui cont fără rol administrativ este respinsă. Origin-ul QA persistă doar identificatorul contului și digestul sesiunii în PostgreSQL izolat. Rutele de sesiuni, billing și administrare generală nu sunt proxate către QA. Callback-ul OpenID real este `https://cloudgaming.ro/auth/steam/callback`. Browserul folosește Steam pentru autentificare. Callbackul este exclus din access log și are `no-store`, CSP și `no-referrer`.

Cheia opțională Valve se pune într-un fișier privat al utilizatorului de serviciu pe Rig 2:

```bash
umask 077
mkdir -p "$HOME/.config/cloudgaming-v2"
read -rsp 'Steam Web API Key: ' pcg_steam_key
printf '\n'
if [[ $pcg_steam_key =~ ^[[:xdigit:]]{32}$ ]]; then
    key_tmp=$(mktemp "$HOME/.config/cloudgaming-v2/.steam-key.XXXXXX")
    printf '%s\n' "$pcg_steam_key" > "$key_tmp"
    mv -T "$key_tmp" "$HOME/.config/cloudgaming-v2/steam-api-key"
fi
unset pcg_steam_key key_tmp
systemctl --user restart cloudgaming-v2-https-origin
```

Folosește [pagina Valve pentru Web API](https://steamcommunity.com/dev/apikey). Asocierea OpenID rămâne disponibilă fără această cheie. Timerul QA verifică la 30 de minute asocierile vechi de cel puțin 12 ore. Profilul public și avatarul sunt preluate prin GetPlayerSummaries și sunt vizibile numai în contul asociat. Nu transmite parola, codurile Steam Guard sau cheia prin chat.

Caddy a fost validat înainte de reload. Rutele existente au fost păstrate și doar lista explicită QA ajunge la noul relay cu surse fixate. Rollback imediat pe Hostinger: comparați configurația actuală cu `/root/pcg-v2-ingress.Ljijql5l/Caddyfile`. Dacă este aceeași, copiați conținutul din `Caddyfile.before` peste fișierul montat `/root/zecelaexamene-app/Caddyfile`, executați `docker exec zle-prod-caddy-1 caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile` și opriți `cloudgaming-v2-caddy-relay.service`. Opriți origin-ul și relay-ul cu `systemctl --user stop cloudgaming-v2-https-origin cloudgaming-v2-tailnet` pe Rig 2. Toate unitățile QA sunt tranzitorii.

### Izolarea instalatorului Windows

APT a arătat trei pachete noi, fără upgrade, dar ar fi executat și configurarea unui `nvidia-docker2` rămas într-o stare incompletă. Am descărcat prin APT pachetele oficiale `swtpm`, `swtpm-tools` și `libtpms0` și le-am extras în `runtime/tpm-root` pentru a folosi TPM fără modificări în baza dpkg sau în serviciile NVIDIA. swtpm 0.7.3 funcționează din acel director.

Builderul `scripts/boot-windows-qa-installer.py` folosește QEMU/KVM cu 8 vCPU, 16 GiB, OVMF Secure Boot, TPM 2.0 propriu, disc QCOW2 de 96 GiB și consola VNC pe socket Unix privat. Are instalatorul Microsoft și VirtIO montate read-only și pornește fără interfață de rețea sau hardware GPU. Etapa de instalare este separată de calificarea RTX 4090, astfel încât Pearl nu pierde GPU în timp ce Windows Setup așteaptă. Fișierele VirtIO trebuie să treacă verificarea de semnătură Windows înainte de a fi folosite ca drivere. Instalați în mediu QA; termenii/acordurile și autentificarea cerute efectiv de instalator rămân în sarcina utilizatorului autorizat.

Pachetele Steam, Rockstar, GStreamer 1.28.9 și Sunshine sunt pregătite în `runtime/windows-packages` pentru instalare, după verificarea semnăturilor native. Pipeline-ul privat din `guest/windows/Test-GameCapture.ps1 -PrivateWebRTC` captează doar HWND-ul jocului, encodează H.264 prin NVENC, captează audio prin WASAPI loopback doar pentru arborele procesului și transmite către GStreamer WebRTC. Signalingul se leagă exclusiv la loopback-ul guest-ului. Rămân de conectat gateway-ul per sesiune, ICE/porturi externe și inputul. Varianta cu encoder fix menține o singură encodare hardware și nu dovedește bitrate adaptiv. [GStreamer WebRTC](https://gstreamer.freedesktop.org/documentation/rswebrtc/webrtcsink.html) · [WASAPI](https://gstreamer.freedesktop.org/documentation/wasapi2/wasapi2src.html)

### Rezultatele probei reale din Rig 2

- Windows 11 Enterprise LTSC Evaluation, build 26100, a fost instalat de pe ISO Microsoft EN-US cu SHA-256 `67cec5865eaa037a72ddc633a717a10a2bed50778862267223ddb9c60ef5da68`. Secure Boot, TPM 2.0 și cerințele installerului au trecut la boot. OOBE a oferit opțiunea offline în interfața standard; contul local este dedicat QA, cu credențialele în fișierul privat al VM-ului. S-a ajuns la desktop. Nu s-a publicat desktopul, VNC sau QMP. [Microsoft Evaluation Center](https://www.microsoft.com/en-us/evalcenter/evaluate-windows-11-enterprise)
- Prima instalare a folosit disc SATA emulat și media VirtIO read-only. QGA are doar un canal Unix privat în profilul de reluare. Conferiți acces la canal numai după instalarea/verificarea driverului serial și agentului. Niciun GPU fizic nu a fost legat în etapa de instalare.
- GStreamer 1.28.9 a fost instalat în guest după verificarea SHA-256 upstream. Binarele au fost găsite pe discul Windows. Prima execuție a `gst-inspect` a indicat că lipsește VCRUNTIME140.dll. Redistributabilul Microsoft, Steam, Rockstar, driverul NVIDIA Windows 621.40 pentru RTX 4090 și Sunshine sunt în ISO-ul de pachete pregătit, la `runtime/windows-media/qa-packages.iso`. S-a verificat digestul Sunshine cu release-ul upstream. Pentru executabilele semnate, manifestul fixează certificatul semnatarului și scriptul guest cere validarea Authenticode.
- Inițial fără internet, `slmgr /xpr` a raportat Notification mode pentru EnterpriseSEval. Profilul de reluare ferește LAN/serviciile host prin namespace și lanțuri deținute de sesiune. Proba separată din namespace a accesat HTTPS public și a primit timeout către router. Fără porturi de intrare și fără reguli globale. Activarea și testarea hardware R4090/NVENC rămân condiții pentru publicarea unei sesiuni Windows.
- Steam QA verificat prin ingress real HTTPS. /qa/catalog respinge sesiunea absentă sau invalidă cu 401; autentificarea non-admin este respinsă în testul de integrare al origin-ului. Providerul Steam a redirecționat cererea OpenID reală către /openid/loginform/ pe steamcommunity.com. Aserțiunea semnată reală și datele bibliotecii cer o autentificare personală și cheia furnizorului. Nu s-a trimis cheia în cerere de test. Timerul QA rulează la 30 de minute, caută asocieri stale și a fost verificat fără cheie.
- 9 teste dedicate au trecut cu PostgreSQL izolat, inclusiv rolul de administrator, digestul sesiunii, unlink, identificarea profilului, filtrarea hostului avatarului și callback-ul legat de sesiunea originală. Sursa de producție și ledger-ul live nu au primit migrări.

### Verificare Steam cu providerul real

Cheia furnizată de administrator este configurată în fișierul privat `~/.config/cloudgaming-v2/steam-api-key`, cu permisiuni 0600. Valoarea rămâne în afara Git. Asociația OpenID reală exista deja în QA; problema catalogului gol era sincronizarea neefectuată. GetOwnedGames a răspuns pentru contul asociat cu GTA V Legacy (271590) și Enhanced (3240220), atât cu filtrul catalogului, cât și fără el. GetPlayerSummaries a furnizat profil și avatar. AppID 730 nu a fost returnat în răspunsul real al bibliotecii. Counter-Strike 2 este vizibil în secțiunea de jocuri gratuite QA, păstrând starea LICENSE_PENDING. Capturile și identitatea contului au rămas în workspace-ul privat.

## Pilot always-on cu Pearl

Pilotul este limitat la Rig 2, slot 01, RTX 4090. Catalogul administrativ [QA](https://cloudgaming.ro/qa/catalog) afișează `COLD_READY` cât timp placa rămâne cu minerul Ubuntu. Migrarea stărilor este aplicată exclusiv în baza QA.

Containerul activ este `pearlfortune/pearl-miner:v2.3.7`, cu proxy-ul `global.pearlfortune.org:443`. Release-ul Windows v2.4.2 de la același furnizor suportă conectarea nativă la același pool. Arhiva Windows corespunde digestului publicat în release, SHA-256 `997ce64d222e8249c38ba8bb498905f61d383f2cffb145706548e63cb680293f`. Doar miner.exe a fost extras și verificat; scriptul upstream de auto-restart rămâne în afara guest-ului. Nu a fost găsit asset Windows în release-ul Linux v2.3.7, deci comparația între v2.3.7 și v2.4.2 include și o schimbare de versiune. [Pearl Fortune](https://github.com/pearlfortune/pearl-miner)

Address și pool identice cu configurația operatorului au fost copiate într-un ISO privat. Workerul Windows primește sufix QA. ISO-ul a fost montat read-only și apoi detașat din guest. Installerul a confirmat `PEARL_STAGED_DISABLED` în Windows. Taskul administrativ rulează binarul direct ca Local Service și nu are trigger sau restart automat. Un operator poate verifica proprietatea executabilului și revizia comenzii înainte de schimbarea stării. Controllerul persistă tranzițiile și păstrează lease-ul dacă operația eșuează. Pentru resume, observarea procesului este doar primul pas; disponibilitatea economică cere un share acceptat nou. Ordinea este lease → quiesce → verificarea VRAM → profil privat și media → revoke/save/cleanup → reluare → confirmare pool. Modul de gaming nu poate fi declarat doar după oprirea taskului.

| Măsurătoare | Linux nativ, RTX 4090 | Windows VFIO |
|---|---:|---|
| Hashrate median, 70 eșantioane miner | 270,23 TH/s | Neexecutat |
| Accepări / respingeri per pool, fereastra minerului de ~11 min | 8 / 0 | Neexecutat |
| Putere GPU medie, 56,4 secunde | 272,15 W | Neexecutat |
| Temperatură GPU medie | 69,25 °C | Neexecutat |
| Memorie GPU medie | 772 MiB | Neexecutat |
| CPU / RAM container, ultimul eșantion | 1,08% / 165,6 MiB | Neexecutat |

Puterea este telemetrie GPU și nu include consumul întregului rig. Confirmările sunt ACK-urile pool-ului din logurile minerului. Nu s-au schimbat walletul, versiunea Linux sau parametrii de mining. Compararea timpilor cold/warm/reutilizare cere browserul Windows calificat și două profiluri izolate.

Windows a pornit offline după un shutdown controlat. Au fost adăugate driverele VirtIO NetKVM și vioserial cu PnPUtil. Serviciul QEMU-GA a fost observat RUNNING. Bootul cu VirtIO și egress izolat a funcționat. Activarea Windows Enterprise Evaluation a reușit și guestul a raportat expirarea la 24 februarie 2027. Instalatorul oficial Steam a returnat codul 0 și executabilul Steam a fost găsit în guest. Autentificarea în Steam, Rockstar și lansarea GTA nu au fost executate. Handoff-ul fizic are nevoie de un lease per GPU recunoscut de toate căile de alocare live, plus criteriile de reset și de refacere a minerului Ubuntu. În lipsa acelor confirmări, schedulerul comercial și ceilalți mineri rămân în configurația existentă.

Rollback de pilot: opriți doar unitatea QA Windows și verificați ștergerea namespace-ului. Odată ce un GPU va fi detașat în pilot, reutilizați jurnalul VFIO și verificați oprirea QEMU, reparcarea audio și video în driverul host, restaurarea Pearl și un ACK nou. Păstrați GPU în maintenance la orice rezultat ambiguu.

Verificarea finală a găsit unitatea QA oprită cu succes, RTX 4090 din slotul 01 rămasă sub driverul NVIDIA al hostului și toate cele cinci containere Pearl de pe Rig 2 pornite. Endpointul comercial de sănătate a răspuns HTTP 200, iar catalogul QA a respins accesul anonim cu HTTP 401. Tranzițiile seat au trecut 2 teste, inclusiv pe PostgreSQL, iar regresia V2 a trecut 9 teste.

## Rezervare exclusivă și pilot VFIO Windows

Migrarea `gpu-maintenance.sql` a fost aplicată în QA și pe control plane-ul comercial după backup de schemă. Dreptul de mentenanță este persistent, fără expirare automată, și aparține unui identificator de operațiune. PostgreSQL respinge atât inserarea sau realocarea unei rezervări, cât și atribuirea unei sesiuni către un slot ocupat pentru mentenanță. Pentru o sesiune fără GPU explicit, o mentenanță pe oricare dintre sloturile rigului blochează alocarea la nivel de rig. Heartbeat-ul păstrează placa indisponibilă. Slotul 01 a fost retras cu zero sesiuni și zero rezervări viitoare, iar celelalte patru GPU-uri au rămas disponibile.

Același mecanism blochează concurența în ambele sensuri, testată cu tranzacții PostgreSQL independente. A fost verificată și respingerea unei mutări de rezervare pe placa în mentenanță, inclusiv când heartbeat-ul o anunță ca disponibilă. Schimbările de afișare a stării și ale politicii Pearl sunt pe branch-ul V2. Protecția la scriere rulează deja în baza comercială, fără restart al serviciilor.

Pilotul folosește lockurile existente pentru rig, grupul IOMMU și slotul fizic. Workerul pornește wrapperul controlat cu un runtime limitat. Transferul este jurnalizat. Am confirmat revenirea GPU-ului la driverul NVIDIA și restaurarea containerului Pearl după două încercări de boot. Prima a întâlnit pragul de spațiu rezervat pentru o imagine nouă, a doua limita memlock a contextului QEMU. Launcherul calculează spațiul rămas pentru imaginea existentă și aplică acum doar procesului QEMU din pilot o limită memlock de 18 GiB înainte de a renunța la privilegii. Niciuna dintre corecții nu schimbă setările globale.

Rollback hardware: opriți unitatea tranzitorie; wrapperul așteaptă terminarea guestului și restaurează singur driverul și minerul, folosind helperul CDI deja folosit pentru sloturile Ubuntu. Dacă jurnalul persistă, reluați reconcilierea cu `sudo -n /usr/bin/python3 -B scripts/run-windows-vfio-pilot.py --restore`. Reintroduceți slotul în alocare cu `sudo -n /usr/bin/python3 -B scripts/run-windows-vfio-pilot.py --release` după verificarea unui ACK nou din pool. Migrarea de rollback refuză să elimine schema cât timp există vreun hold.

A treia pornire a atașat ambele funcții PCI ale plăcii în guest, confirmate de QEMU prin grupul VFIO 49 și de Windows prin UUID-ul fizic și driverul NVIDIA 621.40. Au fost observate două erori separate în conectarea minerului: DNS-ul libslirp folosea resolverul implicit și ceasul guestului avea un decalaj de aproximativ opt ore, raportat de pool ca `E_TLS_ENROLL_CLOCK_SKEW`. S-a configurat DNS explicit pe adaptorul QA, fără a deschide acces intern, și s-au sincronizat ora și fusul Windows prin QEMU Guest Agent. Proba a confirmat DNS pentru pool, TCP 443 și abatere de 6 ms imediat după sincronizare.

Controllerul Windows a trecut ciclul real Resume → Quiesce după corectarea înlocuirii atomice a fișierului de revizie în PowerShell. Pornirea procesului a fost observată după 3.291 ms. Quiesce a confirmat lipsa procesului, task dezactivat și VRAM de 11 MiB după 11.890 ms. Această probă validează comanda de slot, fără sesiune de joc.

| Probă reală | Rezultat |
|---|---|
| Windows și RTX 4090 | Windows a enumerat UUID-ul fizic al slotului 01, driver NVIDIA 621.40 |
| NVENC D3D11 H.264 P3 | Sursă de test de 120 cadre la 1080p60, 68.298 octeți H.264 produși în 3,907 s. Pluginul GStreamer `webrtcsink` a fost detectat. |
| Pearl Windows 2.4.2, VFIO | 91,4 s, 8 eșantioane de hashrate între 277,55 și 288,03 TH/s, mediană 281,405 TH/s. Media a 25 de eșantioane după pornire a fost 271,75 W și 69,49 °C. Zero ACK-uri de acceptare sau respingere în fereastră. |
| Pearl Ubuntu 2.3.7, aceeași placă | 270,23 TH/s median local, 272,15 W, 69,25 °C, 8 acceptări și 0 respingeri în circa 11 minute. |

Probele diferă ca durată și versiune a minerului. Ele demonstrează computație CUDA în Windows și controlul taskului, dar nu confirmă echivalență economică, temperaturi stabile pe termen lung sau eligibilitate pentru `IDLE_MINING`. La finalul probei, taskul Windows a fost confirmat dezactivat, cu zero procese miner rămase. Proba NVENC a folosit o sursă de test, nu captură GTA. WebRTC în Chrome extern, input, audio, izolare la schimbarea utilizatorului, jocurile Ready-to-Play și timpii până în joc rămân nevalidate. Pilotul nu a fost oferit utilizatorilor sau extins la alte GPU-uri.

Guestul a fost oprit controlat. Unitatea pilot a înregistrat un vârf de memorie de 16,1 GiB și zero swap. Driverul NVIDIA Ubuntu și minerul slotului 01 au fost restaurate. Primul share acceptat după restart a fost confirmat în logurile minerului; abia apoi a fost eliberat holdul. La verificarea finală, control plane-ul a raportat zero holduri active și cinci GPU-uri disponibile pe Rig 2. Celelalte patru containere au păstrat timestampurile de pornire, jurnalul VFIO și namespace-ul QA au fost curățate, iar endpointul de sănătate comercial a rămas disponibil.

## Migrare completă V2. Probe Windows–Chrome și backup verificat

Backupul anterior migrării a fost salvat în directorul privat `runtime/v2-migration-backup.9woPEPmW`. Include dump PostgreSQL complet, inventarul dumpului, codul comercial din directorul de lucru, bundle V2, unitățile CloudGaming și SHA-256. Restaurarea dumpului a reușit într-o bază temporară separată pe clusterul QA. Au fost verificate tabelele de conturi, solduri și tranzacții, rezervări și sesiuni. Traficul public a rămas pe versiunea comercială în timpul acestei probe.

Am construit un broker WHIP de unică folosință în namespace-ul VM, cu capabilitate aleatorie, limită de SDP, semnalizare separată pentru ofertă și răspuns și expirări. Browserul real Chrome a decodat **85 de cadre H.264, 1920×1080** și a primit **74 de pachete audio**, cu ICE **host → peer-reflexive**, pereche UDP nominalizată și conexiune `connected`. Sursa era un model generat în Windows, encodat prin NVENC, plus un ton. Chromium headless fără suport H.264 a respins linia video din SDP. Verificarea codec-ului în browser este acum explicită. Această probă s-a desfășurat integral în namespace-ul QA. Nu constituie o validare a accesului public sau a capturii GTA.

A doua probă Pearl Windows VFIO a rulat 301,4 s. Pool-ul a confirmat **6 shares acceptate și 0 respinse**. Hashrate-ul median a fost **276,63 TH/s** din 27 de eșantioane. În 93 de eșantioane cu utilizare GPU de minimum 90%, media a fost **267,70 W** și **69,66°C**. Rămâne diferența de versiune față de baseline-ul Ubuntu, v2.4.2 în Windows versus v2.3.7 pe Ubuntu. Proba a folosit minerul nativ direct cu taskul dezactivat, separat de ciclul real al taskului validat anterior. Nu a existat gaming simultan.

Proba externă a rulat Chrome într-un container temporar fără privilegii pe VPS-ul Hostinger. Ofertele și răspunsurile SDP au traversat controlul SSH autentificat între două endpointuri WHIP pe loopback. Traficul media a circulat separat din guest către candidatul UDP unic al Chrome. Regula temporară a permis doar acel destinatar și port pe interfața și tabela deținute de sesiunea QA. Chrome a raportat **67 cadre H.264 decodate, 1920×1080, 85 pachete audio, conexiune `connected`, candidate `host/prflx`, UDP nominalizat**. Semnalizarea din această probă aparține operatorului QA. Nu este gateway-ul de acces al clienților. Nu s-au deschis porturi publice de administrare și nu s-a modificat routerul.

Proba WAN nu a necesitat forwarding SSH. S-a folosit execuție SSH pentru transferul strict al ofertelor și răspunsurilor SDP între două procese loopback, compatibilă cu privilegiile cheii existente. Containerul Chrome a fost limitat la 0,50 CPU și 768 MiB RAM pe VPS. Media a rămas pe conexiunea UDP directă. Limita receptorului și fereastra sintetică restrâng interpretarea măsurătorii de fluiditate.

Pentru reluare, scriptul `scripts/run-windows-webrtc-wan-probe.sh` utilizează artifactele private ale fixture-ului Chrome și inspectează procesul QEMU deținător al grupului VFIO 49. Modul `webrtc` trimite model generat și tonul. Modul `wgc` cere o sesiune Windows interactivă a operatorului QA, captează fereastra fixture-ului și cere verificarea culorilor din cadrele decodate. Browserul verifică prezența codecului H.264, rezoluția, audio și perechea ICE.

Înainte de cutover, rămân obligatorii asocierea tokenului de sesiune autentic cu semnalizarea Windows, autorizarea canalului de input strict pentru aplicația selectată, instalarea autorizată a unui joc și testarea jocului completă, izolarea între două profiluri și o imagine Windows pregătită pentru utilizarea comercială. Windows Evaluation rămâne în pilot. Activarea catalogului V2 comercial este închisă pentru titluri fără drepturi și validare.

Proba externă WGC a reușit cu fereastra locală de diagnostic care afișează un cronometru animat. Chrome a confirmat 61 cadre H.264 decodate la 1920×1080 și 121 pachete audio de diagnostic prin UDP. 91,5% dintre punctele eșantionate au corespuns culorii ferestrei QA. Desktopul nu a fost sursa. Oferta inițială din WGC a fost lentă în această probă, cu inițializarea raportată la circa 31 s. Fereastra de așteptare QA a fost extinsă doar pentru diagnostic. Timpii de lansare GTA și audio din joc nu au fost măsurați.

Repetarea externă WGC a decodat 252 de cadre H.264 la 1920×1080, 446 pachete audio Opus și a confirmat intrarea și ieșirea din fullscreen prin interacțiune reală în Chrome. În 226 intervale succesive măsurate de `requestVideoFrameCallback`, P99 a fost 66,7 ms, cu 29 peste 50 ms. Chrome raporta 30 FPS la eșantionare și RTT ICE 59 ms. Proba este scurtă, cu renderer automatizat și fereastră animată de diagnostic, fără o măsurătoare de la input până la afișare. Ea confirmă transportul și captura ferestrei, iar obiectivul de fluiditate la 60 FPS rămâne deschis.

Repetiția migrării a pornit de la încă o restaurare completă a producției în PostgreSQL QA. S-au aplicat `cloudgaming-v2.sql`, `cloudgaming-v2-steam-profile.sql`, `cloudgaming-v2-cs2.sql` și `cloudgaming-v2-windows-seats.sql`. Numărul și amprentele rândurilor din conturi, registrul de tranzacții, rezervări și sesiuni au rămas identice. Baza temporară a fost eliminată după verificare. Migrările V2 și ruta principală de producție rămân neatinse de această repetiție.

Steam a fost pornit printr-un task interactiv cu privilegii limitate pentru utilizatorul QA. S-au confirmat handlerul oficial Steam și activitatea bootstrapperului, fără erori de rețea observate în fragmentul verificat. În fereastra de 60,74 s nu s-a confirmat dialogul de autentificare și nu a fost folosit un cont Steam. Manifestul GTA V Enhanced lipsește din VM, iar discul sistemului avea 59,2 GiB disponibili. Rămân pregătirea unui volum de joc cu rezervă verificată și instalarea oficială autorizată. Nu s-au reutilizat date de autentificare din conturi personale.

### Punctul de migrare

Înaintea înlocuirii rutei principale, se va rula un test autentificat al întregului flux pentru un singur slot. Testul trebuie să acopere selecția jocului, alocarea, oprirea Pearl, pornirea jocului, controlul aplicației, reconectarea, revocarea și restaurarea miningului. Pentru două conturi QA trebuie demonstrat că a doua sesiune nu poate recupera date rămase din prima. Trecerea la o imagine autorizată comercial și verificarea drepturilor titlurilor rămân condiții de publicare.

Pentru cutover se repetă dumpul PostgreSQL, se verifică rezervările și se salvează configurația efectivă de ingress. Se activează mentenanța doar pe CloudGaming.ro, se aplică migrările în ordinea repetată și se comută ruta doar după smoke testele autentificate. La rollback se repune ruta și versiunea aplicației din backup. O restaurare a bazei trebuie întâi verificată într-o instanță separată. Restaurarea peste baza live ar putea pierde operațiuni înregistrate după backup și nu este procedura implicită.

La final, Windows a fost oprit controlat. GPU-ul a revenit la driverul NVIDIA Ubuntu și la containerul Pearl nativ. După o confirmare nouă a pool-ului a fost eliberată rezervarea exclusivă. Celelalte patru containere au păstrat timestampurile inițiale. Procesele de signaling, containerul Chrome și regula UDP temporară au fost retrase. Producția răspunde HTTP 200 la health check, iar catalogul QA respinge accesul anonim. Migrarea domeniului principal nu a fost efectuată.

## Catalog public și Windows menținut în QA

Pagina principală de pe `https://cloudgaming.ro/` afișează acum catalogul imediat sub antetul principal. Acțiunea principală duce la catalog, iar legătura spre cont, pachetele și plata folosesc implementarea existentă. A fost modificat numai template-ul public, după verificarea Jinja. Backupul pentru rollback se află în `runtime/catalog-landing-deploy.IAzY9fDi/landing.before.html`. Biblioteca Steam V2 rămâne limitată la administratori în `/qa/catalog`.

Rig 2 are un NVMe de 1,8 TiB și 455 GiB liberi pe filesystem-ul rădăcină la audit. Volumul Docker este un loop sparse de aproape 1 TiB, iar fișierul de backing nu este prealocat. Spațiul raportat în interior nu este un al doilea disc fizic. După rezerva de host de 20% și creșterea maximă deja rezervată discului Windows, calculul a permis 15,79 GiB. Verificarea a respins în mod explicit un volum de 260 GiB. Am creat o bază QCOW2 read-only și un overlay separat de 8 GiB, montat și formatat NTFS în guest ca `F:` cu director `SteamLibrary`. Nu este un volum suficient pentru GTA. Bazele GTA Linux existente folosesc ext4 read-only și rămân neatinse. [Cerințele GTA V Enhanced pe Steam](https://store.steampowered.com/app/3240220/Grand_Theft_Auto_VEnhanced/)

Instanța Windows rămâne pornită, cu hold exclusiv pe RTX 4090 slot 01 și unitate systemd fără termen automat de oprire. Imediat după boot, agentul a observat procesul Pearl în 10,944 s. Defender l-a carantinat ulterior cu detecția `Trojan:Win32/Bearfoos.B!ml`, severitate ridicată, eveniment 1117 confirmat. Verificarea finală a confirmat că taskul Pearl lipsește și că nu există proces miner. Evenimentul Defender include atât binarul, cât și taskul printre obiectele afectate. Slotul este afișat în `MAINTENANCE`. Nu s-au adăugat excluderi Defender și nu s-a restaurat binarul din carantină.

Instrumentarea nouă a separat evenimentele de prezentare WPF, cadența GStreamer înainte și după NVENC și intervalele dintre cadrele consecutive din Chrome. În prima probă cu sursa WPF, aplicația a generat **40,68 FPS** din 2.166 intervale, cu P99 **46,88 ms** și 18 intervale peste 50 ms înainte de streaming. Chrome a raportat **38 FPS** la eșantionarea finală. În repetarea instrumentată, Chrome extern a decodat 248 cadre H.264 la 1920×1080, cu fullscreen și audio Opus. În 227 intervale consecutive, P99 a fost **54,6 ms**, cu 5 intervale peste 50 ms. Aceste rezultate dovedesc că o parte din intervalele neregulate apare deja în sursa grafică Windows. Fluiditatea la 60 FPS rămâne nevalidată pentru captura ferestrei.

Proba instrumentată WGC a observat **41,58 FPS** la aplicația Windows, **37,29 FPS** după captură/conversie și **37,30 FPS** după encoder, cu zero cadre dropped raportate de cele două contoare de diagnostic GStreamer. P99 la sursă a fost 46,88 ms, cu 27 intervale peste 50 ms. Pe aceeași rută, proba de control cu sursa GStreamer animată la 60 FPS a livrat **261 cadre**, **61 FPS** raportați la eșantionarea Chrome, P99 **33,4 ms** și **un interval peste 50 ms** în 188 de intervale între cadre consecutive. Nu s-a măsurat input-to-display. Datele localizează reducerea de cadență în amonte de NVENC pentru acest fixture WGC. Nu identifică singure configurația exactă a compositorului sau a displayului virtual care limitează aplicația.

Consola Windows și agentul rămân pe socketuri Unix private. Unitățile `pcg-v2-windows-seat01.service` și `pcg-v2-windows-seat01-health.timer` mențin și verifică pilotul pe Rig 2. Monitorul verifică procesul QEMU, ambele funcții VFIO, holdul din control plane și oprirea minerului Ubuntu. Termenul de oprire automată al VM-ului este dezactivat pentru această pornire. Politica nu pornește automat un guest după reboot fizic. Rollback-ul este oprirea monitorului, oprirea controlată a unității VM, restaurarea hardware sub lock și eliberarea holdului după o confirmare nouă a pool-ului pe Ubuntu.

Pe sursa de control, contoarele GStreamer au dat 59,94 FPS înainte de encoder și 60,15 FPS după encoder. Windows a enumerat Microsoft Basic Display Adapter cu rezoluție activă 1280×800, iar RTX 4090 fără mod de afișare activ raportat. Această topologie este o ipoteză pentru următoarea probă WGC. Cifra de refresh 1 a providerului WMI nu este o măsurare validată a frecvenței de prezentare.

## Migrarea bibliotecii Linux către Windows

Inventarul read-only a confirmat pe Rig 1, Rig 2 și Rig 3 bazele GTA V Enhanced `3240220/25971420` și Legacy `271590/24129523`. Inventarul nu a identificat o a treia bază publicată pe aceste riguri. Spațiul liber observat la audit a fost 770 GiB pe Rig 1, 451 GiB pe Rig 2 și 476 GiB pe Rig 3. Pe Rig 2, cele două baze ocupă în total 232.059.056.128 octeți fizici. Discul personal `machines/1.qcow2` este persistent și poate conține date unice. Imaginile vechi de rețea, golden și volumele Docker cu proveniență insuficient documentată rămân în inventar. PCAP-ul încărcat de utilizator, salvările și backupurile sunt separate și păstrate. Nicio operațiune globală de prune nu a fost executată.

Am comparat conținutul pachetelor dintre ISO-ul Windows vechi și varianta mai nouă cu rsync read-only și verificarea conținutului. S-a eliminat numai ISO-ul redundant, fără descriptori deschiși. Spațiu fizic eliberat 1.745.457.152 octeți. Imaginile Docker active, fallbackul Pearl, volumele vechi de workload și artefactele Vast.ai au rămas intacte.

Pe Rig 1, `scripts/build-windows-library.sh` construiește baza NTFS GPT de 250 GiB în `/var/lib/libvirt/images/pcg-windows-library.rarR0rB9`. Montează sursele ext4 read-only, copiază numai depourile de joc și manifestele sanitizate publicate anterior, verifică conținutul prin rsync checksum și publică SHA-256 numai după verificarea QCOW2. Folosește namespace de mount, lock și două dispozitive NBD libere. Steam Windows trebuie ulterior să valideze buildul și drepturile prin launcherul oficial. Nicio bază Linux nu a fost eliminată pe durata conversiei. Pentru un volum Windows complet provisionat de 250 GiB, Rig 2 are nevoie de aproximativ 232,65 GiB liberi suplimentar la fotografia curentă. După recuperarea fizică a ambelor baze duplicate locale, deficitul calculat rămâne de aproximativ 16,53 GiB. Calculul include rezerva hostului și creșterea rezervată discului de sistem.

Raportul Defender și textul pentru analiza furnizorului sunt în `docs/PEARL_WINDOWS_REVIEW.md`. Nu s-a trimis nicio mostră în afara infrastructurii. Cuarantina și controlul per-slot rămân în vigoare. Pilotul de gaming nu pornește minerul.

SHA-256 pentru ambele copii Linux de rollback de pe Rig 3 a fost recalculat pe fișierele efective și corespunde manifestelor de pe toate cele trei riguri. Au fost identificate 17 imagini diferențiale de joc pe Rig 2 și cel puțin o cale de backing confirmată către baza Enhanced. Depublicarea rigului, îndepărtarea copiilor locale și transferul bazei Windows trebuie ordonate după validarea payloadului NTFS pentru a păstra recuperabilitatea. Au fost identificate și două golden-uri cu același SHA-256, dar proprietari diferiți. Au fost păstrate metadatele și căile în locul unei deduplicări care ar schimba izolarea.

Pentru proba de captură am adăugat un renderer interactiv Direct3D11 GStreamer la 1080p60 și două moduri de observare. WGC este restricționat la fereastra verificată a fixture-ului. DXGI este local, cu cadrele eliminate într-un fakesink. Rendererul nu a susținut 60 de prezentări distincte pe configurația de afișare curentă. Într-o fereastră timpurie a raportat 329 cadre randate și 517 dropuri, cu medie de 23,30 FPS. În proba DXGI, captura pe Microsoft Basic Render Driver a livrat 180 buffere în 2,988 s, cu 60,34 FPS la eșantion. Imediat înainte, rendererul înregistrase numai 52 cadre prezentate față de 249 dropuri. Numărul de buffere DXGI nu constituie dovada cadrelor distincte. Cu rendererul și WGC simultan, probele nu au stabilit streamul din nou în Chrome. Calea de afișare cu ieșire accelerată și cadența efectivă a rendererului rămân blocaje de validare.

Regresiile PostgreSQL pentru V2, mentenanța GPU, stările seat și brokerul de diagnostic au trecut 13 teste. Defender rămâne activ, iar pilotul Windows nu rulează Pearl.

### Verificarea GPU-ului și a bibliotecii Windows

Proba interactivă sub contul limitat QA a enumerat RTX 4090 cu vendor PCI 0x10DE și a creat cu succes dispozitive D3D11 și D3D12 direct pe acel adaptor. DXGI a raportat zero ieșiri pentru RTX 4090. Singura ieșire atașată a fost pe adaptorul Microsoft, la 1280×800. Într-o probă cu rendererul și encoderul fixate pe NVIDIA, logurile au confirmat același LUID pentru ambele. Captura WGC și ieșirea NVENC au avut aproximativ 1,75 FPS, iar browserul extern nu a primit media utilizabilă, deși ICE a stabilit conexiunea. Configurația 1080p60 rămâne nevalidată. Pachetul de display virtual candidat avea digest conform release-ului și catalog Authenticode valid, dar PnPUtil a refuzat înrolarea publisherului. Nu s-a schimbat politica de încredere.

Pe Rig 2 s-au recuperat 28.868.808.704 octeți, adică 26,89 GiB. Două imagini refresh temporare au fost eliminate după comparația QEMU și verificarea dependențelor. O imagine ready redundantă a fost mutată pe Rig 3 și verificată SHA-256 înainte de eliminarea copiei locale. Rig 2 raporta 478 GiB disponibili în filesystem după curățare. Conversia pe Rig 1 continuă și biblioteca finală NTFS nu are încă manifestul SHA-256. Bazele de joc Linux, discurile diferențiale și salvările au fost păstrate. Builderul are acum o variantă doar pentru Enhanced și publică manifestul atomic după verificarea de bază a NTFS și a containerului QCOW2. Această modificare se aplică construirilor viitoare.

Agentul QA verifică semnătura Valve și lansează prin Steam AppID. Steam a pornit sub utilizatorul limitat, iar fereastra oficială de autentificare nu a fost confirmată de probă. Verificarea în guest a raportat că volumul bibliotecii Ready-to-Play nu este montat. Verificarea prin Steam, autentificarea în browser, lansarea GTA, capturarea jocului, inputul și cleanup-ul rămân de validat ca flux integrat. 13 teste automate au trecut. Endpointul de sănătate public și holdul QA de pe Rig 2 au răspuns la verificare. Defender rămâne activ, iar alternativa Pearl pe Ubuntu a fost păstrată.

### Stocarea comună pentru sloturile Windows

Managerul `windows_seat_storage.py` publică imagini QCOW2 independente, verificate prin SHA-256 și qemu-img check. Păstrează bazele imutabile în `golden/<versiune>/windows.qcow2` și `games/<versiune>/library.qcow2`. Pentru fiecare slot creează atomic o pereche de overlay-uri sub `seats/<slot>/<sesiune>/`. Fiecare pereche rămâne legată de versiunile din momentul alocării. Directorul `profiles/<uuid>/` are permisiuni private și este separat de resetarea overlay-urilor. Exportul efectiv al salvărilor din Windows rămâne o condiție de integrare, iar operațiunea de resetare cere confirmarea opririi și exportului.

Actualizările bibliotecii se pregătesc într-un QCOW2 independent sub `updates/<versiune>/`. Managerul poate publica acel fișier offline prin redenumire atomică după verificare. Sloturile existente continuă să citească baza precedentă. Aprobarea buildului în Steam și instalarea prin launcher rămân operațiuni ale mediului de pregătire Windows. Pentru pilotul de pe Rig 2, opțiunea explicită `--seat-release ROOT SESSION WINDOWS GAMES` folosește cele două overlay-uri. Serviciul QA activ nu a fost comutat.

Managerul raportează blocurile fizice și rezervă separat creșterea posibilă a overlay-urilor și a unei actualizări. În absența unor cote fizice per slot validate, admiterea rezervă cazul maxim. Rezerva poate bloca alocarea mai multor sloturi chiar dacă overlay-urile noi consumă puțin. Nu s-a stabilit încă o capacitate simultană pentru jocuri pe baza acestui test.

În proba locală QEMU I/O, cele patru overlay-uri au ocupat 802.816 octeți la început. După câte o scriere de 4 KiB din două procese concurente, totalul a fost 1.064.960 octeți. Fiecare overlay a păstrat valoarea sa, iar baza a păstrat valoarea inițială. Testele au verificat și publicarea unei versiuni noi fără schimbarea backing-ului sesiunii a doua, apoi regenerarea unui slot fără pierderea fișierului din directorul de profil. Aceste probe nu măsoară performanța SSD cu două jocuri active și nu validează exportul salvărilor din guest.

Conversia GTA pe Rig 1 a depășit 160 GiB fizici și rula încă la ultima verificare. Bazele Linux, salvările și lanțurile de rollback rămân păstrate. Pilotul RTX 4090 rămâne activ și izolat, iar politica Defender nu a fost modificată.

### Acces administrator pentru prima instalare GTA Enhanced

Consola Windows de pe slotul 01 este disponibilă temporar prin Tailscale. Relayul ascultă doar pe IPv4-ul Tailscale al Rigului 2, acceptă doar IPv4-ul Tailscale al MacBook-ului autorizat și expiră automat după două ore. Am verificat protocolul RFB pe socketul guestului, listenerul și conectivitatea Tailscale către MacBook.

Am atașat la cald un disc QCOW2 separat de 125 GiB și am verificat în Windows volumul NTFS `G:\SteamLibrary`, cu 134.098.214.912 octeți disponibili după formatare. Limitarea de capacitate a fost evaluată separat pentru acest pilot și lasă aproximativ 285 GiB liberi pe host chiar la creșterea maximă estimată a celor două discuri. Configurația comercială de admitere rămâne la pragul anterior. Atașarea este valabilă pentru QEMU curent și trebuie reconciliată explicit dacă guestul este oprit. Conversia de pe Rig 1 rămâne în desfășurare și nu a fost folosită ca dovadă a instalării. Steam trebuie să înregistreze biblioteca G: la instalare.

Pe pilotul izolat, pachetul de evaluare Virtual Display Studio 0.1.2 a fost verificat cu digestul publicat. Setup a instalat driverul semnat Microsoft. Executabilele user-mode ale pachetului nu au semnătură Authenticode. S-a folosit exclusiv pentru evaluare conform condițiilor pachetului. O conexiune de probă temporară la monitor a fost raportată de controller la 1920×1080 și 60 Hz. Proba interactivă DXGI a găsit o ieșire atașată 1920×1080 pe RTX 4090, iar D3D11 și D3D12 au returnat succes. Monitorul de probă are termen local, iar cadența capturii și streamingul GTA rămân de măsurat după autentificarea administratorului.

### Prima lansare GTA V Enhanced din Steam

Pe Rig 2, Steam raportează AppID 3240220 cu StateFlags 4 și build 25971420 în biblioteca G:. Executabilul GTA a trecut verificarea Authenticode, iar agentul QA a cerut lansarea prin clientul Valve verificat, din contul interactiv cu privilegii limitate. Rockstar Launcher și Social Club au pornit, cu fereastră Rockstar observată. Fereastra jocului nu a apărut la verificare. Nu am dedus din acest rezultat că parola este cerută sau că jocul a rulat. Controlul temporar al afișajului a confirmat 1080p60, fără validarea cadenței GTA.

Proba WebRTC externă are acum un mod GTA explicit, care verifică executabilul, caută o ieșire Nvidia 1080p, capturează doar HWND-ul jocului și selectează audio din arborele procesului GTA. Pluginul WASAPI a confirmat disponibilitatea proprietăților de loopback per proces. Pipeline-ul închide captura dacă dispare fereastra sau devine minimizată. Acest mod este pregătit pentru QA, fără dovadă de cadre GTA până la apariția ferestrei jocului. Zece teste automate au trecut. Nu s-a activat lansarea comercială sau expunerea desktopului din catalog.

După eroarea de redare la pornirea GTA, Windows avea serviciile audio active și zero endpointuri audio. Motorul QA pornește acum cu Intel HDA și codec output virtual. După repornirea controlată a VM-ului, Windows a raportat un endpoint activ, Speakers (High Definition Audio Device). Discul dedicat GTA a fost reatașat cu același serial și executabilul a fost găsit din nou pe G:. Audio în stream rămâne de măsurat în joc.

GTA V Enhanced a ajuns la o fereastră activă pe Rig 2. Am corectat selecția adaptorului în PowerShell 5 și am rulat proba WGC pe fereastra efectivă. Captura și ieșirea NVENC au numărat fiecare 502 cadre, cu medie aproximativ 5,79 FPS. Chrome extern a stabilit ICE, fără media utilizabilă. Cadența mică este observată înainte de NVENC. FPS-ul nativ al jocului încă nu a fost măsurat separat, deci cauza dintre randare și captura WGC rămâne deschisă.

Relansarea GTA a confirmat un blocaj separat de autentificare. Executabilul Rockstar semnat a deschis instalatorul oficial BattlEye și pagina EULA a rămas în așteptare. Consola privată este disponibilă administratorului pentru citire și decizie. Acordul nu a fost acceptat automat. Textul afișat limitează licența la scopuri necomerciale, deci această probă QA nu soluționează drepturile comerciale. Agentul poate semnala separat prezența instalatorului semnat.

Pentru performanță, fereastra GTA anterioară era pe DISPLAY1 la 1280×800, în timp ce ieșirea NVIDIA 1080p60 era DISPLAY6. Mutarea ferestrei nu a reușit; schimbarea la afișaj extern a închis GTA, iar configurația extinsă a fost restaurată. Proba ETW inițială PresentMon nu a produs evenimente exportabile, astfel că nu există încă FPS nativ măsurat. S-au adăugat raportarea contoarelor browserului când pragul de recepție nu este atins și varianta QA de captură WGC cu selecția automată a adaptorului. Nicio rută comercială nu a fost activată.

După acceptarea BattlEye în QA, GTA a pornit din nou. Proprietatea Process.Path a rămas indisponibilă pentru procesul jocului. API-ul Windows QueryFullProcessImageName, cu PROCESS_QUERY_LIMITED_INFORMATION, a confirmat calea exactă a executabilului. Proba păstrează verificarea semnăturii și limitează captura la fereastra verificată, fără acces la memoria procesului. Chrome extern a numărat 174 cadre primite, 173 decodate și 1.498 pachete audio, cu aproximativ 6 FPS la ultimul eșantion și ICE conectat. Proba a ratat pragul de 240 cadre. PresentMon nu a produs CSV, astfel că FPS-ul nativ rămâne nemăsurat. Consola privată din Tailscale a fost actualizată în runtime cu reconectare automată și termen de expirare.

După reconectarea personală în Rockstar Games Launcher, GTA a fost relansat prin Steam pe Rig 2. A doua probă Chrome externă a stabilit ICE și a recepționat și decodat 173 cadre, plus 1.493 pachete audio. Ultimul eșantion a raportat 6 FPS, deci proba a ratat pragul de fluiditate. Agentul de lansare folosește acum aceeași verificare read-only a imaginii procesului pe care o folosește captura, inclusiv pentru procesele pornite sub BattlEye.

Proba locală a capturat exclusiv fereastra GTA prin WGC și, separat, monitorul ferestrei prin DXGI. Cadrele DXGI au fost aruncate local. În scena activă GTA, WGC a măsurat 5,79 FPS, iar DXGI 60,24 buffere/s. Din 360 de buffere DXGI eșantionate prin SHA-1 după scalare, doar 63 aveau conținut diferit de predecesor. Contoarele GPU ale procesului au avut sarcina 3D dominantă pe LUID 0x7514, adaptorul Microsoft software, și copieri pe RTX 4090. NVIDIA a raportat un eșantion P8 la 210 MHz. Așadar, fluxul local de cadre este degradat înainte de encoder și mutarea la DXGI nu repară lipsa de cadre distincte.

Am setat preferința Windows High performance pentru executabilul GTA în profilul QA. Valoarea veche este salvată pentru rollback. Această setare trebuie verificată după relansare. Dialogul de închidere avertiza despre progresul nesalvat, așa că închiderea a fost anulată pentru protejarea sesiunii. Proba necesită închiderea normală după salvarea progresului.

Relansarea autorizată cu Windows High Performance a păstrat sarcina 3D pe Microsoft software, demonstrată prin LUID 0x7514. RTX 4090 a avut în acel eșantion 2% utilizare GPU și motor copy, iar WGC a măsurat 5,62 FPS. Profilul GTA explicit la 1920×1080, 60 Hz și AdapterIndex 1 a păstrat același LUID software, cu RTX la 3%. Probele de afișaj extern au raportat instabilitatea ieșirii virtuale. Win32_VideoController a raportat display virtual 1920×1080 la 60 Hz și nicio rezoluție curentă pe adaptorul RTX fizic. Dezactivarea temporară a VGA-ului emulat nu a produs o captură validă și a lăsat RTX la 0% în eșantionul de pornire. VGA-ul a fost reactivat și starea OK confirmată. Slotul rămâne în hold QA. Următoarea probă care izolează ieșirea virtuală este un monitor fizic sau un emulator EDID existent, conectat la RTX 4090 din slotul 01. Acest test nu este o garanție de remediere, iar activarea comercială rămâne oprită.

### Randare RTX 4090 headless confirmată în GTA Windows

Rig 2 folosește QEMU q35/KVM, OVMF Secure Boot și VFIO pentru ambele funcții ale GPU-ului din slotul 01. Windows a raportat NVIDIA 621.40 în modul WDDM și GTA rulat în sesiunea consolei interactive, fără RDP. Sunt prezente placa VGA emulată, driverul Titan Virtual Display Studio 0.1.1.0 cu mod virtual 1080p60 și RTX 4090. Nu există monitor fizic conectat la RTX pentru această probă. Configurația curentă include preferința High Performance, profilul GTA modificat anterior și reinstanțierea afișajului virtual înainte de prima pornire după testul controlat VGA. VGA-ul emulat a fost reactivat după acel test. Nu s-a izolat încă una dintre modificări drept factor unic.

După intrarea în Story Mode pe procesul real GTA5_Enhanced, Windows a raportat motorul 3D pe LUID 0x00000000_0x000075FF, corespunzător RTX 4090. Un eșantion în scenă a raportat 36% pe motorul 3D al procesului. În opt eșantioane ulterioare, toate au raportat activitate 3D a procesului exclusiv pe LUID-ul RTX, între 16% și 21%. NVIDIA-SMI a raportat între 24% și 39% utilizare generală GPU în aceleași eșantioane. Nu a fost observată activitate 3D GTA pe LUID-ul WARP în cele opt probe. Nu a fost necesar un HDMI dummy plug pentru demonstrarea randării hardware. Nu s-au modificat protecțiile Windows, BattlEye, jocul instalat sau site-ul.

Proba efectuată local a dat 22,44 FPS în WGC, 197 cadre eșantionate, dintre care 196 schimbări consecutive. DXGI a livrat aproximativ 60,65 buffere/s, dar 241 schimbări în 524 de cadre eșantionate. Contorul WGC nu dovedește FPS-ul nativ; PresentMon nu a produs CSV. Nu s-a rulat WebRTC în această rundă. Consistența la relansări și 60 FPS reale rămân deschise.

### Benchmark nativ și captură separat pentru GTA

Configurația de referință care a rulat pe RTX a fost salvată în Windows în directorul QA privat headless-rtx4090. SHA-256 al settings.xml este 6F65CD6BD90C5741E256F00FA4A134B04DC844D4F40F12596A99C6325D09AAA2. Backupul include profilul grafic, preferința High Performance și inventarul displayurilor, fără autentificări.

Benchmarkul integrat afișa 5,5 FPS la profilul Maximum RT în momentul în care contorul 3D a confirmat WARP. Pe profilul de probă 1920×1080, ray tracing și VSync dezactivate, cu VGA emulat dezactivat temporar și display virtual activ, cinci scene au raportat medii native de 77,62, 70,29, 82,98, 74,32 și 65,16 FPS. Minimele pe scene au fost între 9,10 și 24,56 FPS. Monitorul a avut limite de render 1920×1080 în proba locală. Opt eșantioane per proces au raportat motorul 3D exclusiv pe LUID NVIDIA, la 26–43%, și NVIDIA-SMI a indicat P3. WGC a livrat 37,05 cadre/s în proba scurtă, cu 304 schimbări în 308 cadre eșantionate. DXGI a livrat 58,76 buffere/s, dar doar 151 schimbări în 517 eșantioane.

Am restaurat commandline.txt după benchmark. Pornirea normală ulterioară cu profilul raster a revenit la WARP, confirmat în opt eșantioane, iar proba Chrome nu a primit ofertă de la sender în fereastra de test. Nu există un flux de joc validat. Senderul QA cere acum activitate 3D pe NVIDIA înainte de a porni WebRTC și refuză dacă vede activitate 3D pe WARP. Nu s-au modificat site-ul, arhitectura, stocarea sau miningul.

### Relansare GTA cu verificarea adaptorului în sesiunea interactivă

Jurnalele Rockstar pentru benchmarkul cu RTX și pornirea normală care a folosit WARP arată același AppID Steam (3240220), același executabil BattlEye și aceleași argumente înregistrate de launcher. Diferența cunoscută în argumente era fișierul temporar `commandline.txt` cu opțiunile benchmarkului. Lansările RTX ulterioare au folosit `Steam -applaunch 3240220` cu `commandline.txt` și `args.txt` absente. BattlEye a făcut indisponibilă linia completă a procesului prin Win32_Process. Nici comparația retrospectivă a tokenurilor nu este posibilă din acele jurnale.

În cazul WARP, inventarul Windows raporta monitorul virtual la 1080p60, dar proba DXGI nu confirma ieșirea NVIDIA atașată cerută. La relansările controlate, am verificat mai întâi ieșirea virtuală atașată ca unic display DXGI, pe RTX 4090, cu D3D12 disponibil. Steam, Rockstar și GTA au fost observate în aceeași sesiune interactivă Windows, cu tokenuri fără elevare. Profilul grafic raster (AdapterIndex 1, OutputIndex 0, 1920×1080 la 60 Hz, RT și VSync dezactivate) a rămas identic înainte și după lansare și după restart, cu SHA-256 `109D515667DCB19333D385E63C992159831D1E7818FEA7B4C2A57A0912E5F565`. LUID-ul RTX a fost citit din sesiunea curentă deoarece s-a schimbat după restart.

Operatorul QA `python3 scripts/windows-seat-probe.py gta-launch` pornește jocul prin Steam din sesiunea consolei fără elevare, după verificarea DXGI și a semnăturii executabilului. Un display neverificat oprește lansarea cu `NVIDIA_OUTPUT_NOT_READY`. Fereastra BattlEye este consemnată separat de expirarea lansării. Procedura de probă după restart cere intrarea în contul QA, pornirea launcherelor oficiale și refacerea ieșirii virtuale NVIDIA înainte de lansare. Pornirea Windows nu execută automat acești pași. Nu au fost necesare modificări ale site-ului, jocului instalat sau arhitecturii.

Rezultat hardware pe Rig 2, slot 01, 26 noiembrie 2026: cinci lansări normale consecutive au avut motorul 3D al GTA exclusiv pe RTX 4090. Patru din cinci au urmat unui restart al invitatului. Ultimele trei lansări au măsurat 8/8 eșantioane 3D pe NVIDIA și au prezentat fereastra GTA după 88,555 s, 90,130 s și respectiv 88,686 s de la începutul probei. La pornirea a patra, driverul virtual s-a declarat pregătit înainte de conectarea monitorului. Secvența a așteptat ca monitorul să fie atașat înainte de a porni jocul. Ramura QA nu interpretează o fereastră GTA drept dovadă a randării hardware. Contorul 3D a fost evaluat separat pentru procesul jocului.

Profilul raster și inventarul DXGI au fost copiate în directorul privat Windows `headless-raster-validated`. Datele de autentificare nu fac parte din backup. Reaplicarea după restart a fost validată. Sarcinile QA pentru display și recuperarea VGA au termen de expirare, iar pornirea automată persistentă la boot rămâne nevalidată. Secvența testată confirmă condiția DXGI pentru lansare și nu izolează individual efectul comutării VGA de efectul inițializării monitorului virtual în vechea pornire WARP. Nu s-au efectuat teste de streaming în această rundă.

Proba de captură locală după lansarea a cincea a rulat pe DISPLAY6, la 1920×1080, cu o singură ieșire activă. WGC pe fereastră a furnizat aproximativ 38,73 buffere/s, WGC pe monitor 38,90, iar DXGI 60,14. Conținutul eșantionat a rămas practic static (0, 0, respectiv 1 schimbare consecutivă). Proba nu a atestat o scenă de gameplay activă, FPS-ul nativ sau 60 de cadre distincte/s. Randarea pe RTX este verificată, iar validarea fluidității în joc și WebRTC în Chrome rămâne deschisă.

### Publicare interfață și probă Windows în Chrome extern

Am publicat un hero game-first pe domeniul principal, cu prețurile și componentele comerciale existente. Contul de administrator are link către Biblioteca Steam în meniul de cont. Catalogul cu Steam, profil, favorite, căutare și detalii GTA este disponibil pe `/qa/catalog` prin același domeniu. Soldul afișat este preluat din API-ul contului comercial. Fără autentificare, ruta catalogului răspunde cu HTTP 401. Pagina GTA indică pilotul în validare și nu expune o pornire în sesiunea Windows privată a proprietarului.

Am verificat în Chromium pagina HTTPS la 390 și 1440 pixeli, cu imaginea încărcată și fără depășirea lățimii viewportului. Previzualizarea locală a verificat autentificarea QA, căutarea, filtrarea bibliotecii, salvarea favoritelor, layout-ul mobil și izolarea rutelor. PostgreSQL QA: 9 teste V2 și 2 de tranziții GPU. O bază temporară separată a trecut 9 teste comerciale, inclusiv duplicate Revolut și facturare simulată. Brokerul a trecut testul de semnalizare local. Nu au fost efectuate plăți reale.

Proba Windows pe un receptor Chrome extern a negociat ICE UDP direct, H.264 cu video 1920×1080 și Opus. Browserul a decodat 249 de cadre și a recepționat 456 de pachete audio. Ultimul eșantion a indicat 41 FPS și RTT de 51 ms. Fullscreen a fost observat. Au existat 19 intervale peste 50 ms în 178 de intervale consecutive raportate de callback și P99 de 300 ms. Pe sender, ultimele contoare WGC și NVENC au indicat 38,92 și 38,93 buffere/s în medie, respectiv 3.392 de buffere. Această probă arată un deficit prezent la captură, înainte de encoder, și nu izolează cauzele tuturor pauzelor de prezentare. Sunetul a fost recepționat ca pachete și proba nu validează redarea auditivă, inputul Windows, reconectarea sau fluiditatea în gameplay. Brokerul QA colectează acum separat callback-urile omise, timpul până la primul callback de prezentare și contoarele de recepție. Nu tratează callback-urile omise drept pierderi de cadre.

Înainte de publicarea interfeței am salvat dump-uri separate pentru producție și QA și am verificat inventarele cu pg_restore. Directorul privat este `runtime/v2-interface-backup.T8DrjKz1`. Rollback-ul interfeței publice restaurează `landing-before.html`, `index-before.html` și `main-before.js` în checkout-ul de producție și reîncarcă procesele Gunicorn CloudGaming. Rollback-ul catalogului revine la revizia Git anterioară și repornește origin-ul QA. Nu este necesară restaurarea datelor pentru rollback-ul interfeței.

Catalogul QA permite adăugarea și editarea metadatelor unui joc prin AppID. Titlurile noi rămân `LICENSE_PENDING`; ruta nu poate publica jocuri sau modifica licențierea, starea instalării ori profilul unui titlu publicat. Testul PostgreSQL a verificat respingerea unei origini externe, persistența editării și imposibilitatea publicării din payload. Suita V2 are acum 10 teste trecute. Ruta HTTPS de administrare refuză solicitările fără autentificare.

Pe pilotul Windows, `gta-launch` pregătește monitorul virtual înainte de lansarea neprivilegiată și păstrează verificarea unicei ieșiri NVIDIA în DXGI. Scriptul verifică integritatea controllerului instalat, așteaptă 1080p60 și rezervă o revenire temporizată la VGA. După un restart al VM-ului, lansarea automată a afișat fereastra GTA în 94,034 s măsurate de agent și a confirmat motorul RTX 4090 în 8/8 eșantioane. Modul 1080p60 și ieșirea DISPLAY6 au fost reconfirmate. Varianta cu verificarea SHA-256 a refuzat să schimbe display-ul cu GTA deja pornit, conform politicii QA. Cronometrul agentului nu include inițializarea Windows, autentificarea sau timpul până la primul cadru utilizabil. Probe separate cu PresentMon au pornit și oprit sesiunea ETW, dar nu au furnizat CSV. Cadența nativă GTA rămâne nemăsurată în această rundă.

Rămân deschise integrarea Joacă cu un lease Windows per utilizator, fluxul de autentificare restricționat Steam/Rockstar, izolarea și cleanup-ul între două profiluri, inputul și reconectarea din browser. Slotul pilot rămâne în mentenanță, iar controlul privat al pilotului nu a fost expus public. Nu au fost schimbate prețurile sau configurațiile Rig 1, Rig 3 și Rig 4.

### Expirarea monitorului virtual și relansarea

Inspecția din 26 noiembrie, 20:31 UTC, a găsit driverul Titan pregătit, monitorul deconectat, VGA emulat reactivat și profilul GTA cu același SHA-256. Citirea DXGI din fișierul QA de stare era o captură mai veche de la lansarea precedentă. Doar inventarierea DXGI executată în sesiunea interactivă în momentul lansării este folosită ca dovadă de atașare.

Înainte de o nouă lansare prin operatorul QA, sarcina proprie pentru monitor este reînnoită și se așteaptă eliberarea instanței anterioare. Altfel, o verificare `Monitor: connected` putea accepta monitorul chiar înainte de expirarea sarcinii dintr-o probă veche. Resetarea se face numai dacă GTA este oprit. Verificarea DXGI a ieșirii unice rămâne obligatorie, iar recuperarea VGA rămâne temporizată. Nu s-au modificat fișierele GTA, site-ul sau arhitectura.

Proba hardware de reînnoire a trecut după restartul VM-ului. Am pregătit întâi monitorul, apoi am apelat lansatorul QA cât timp taskul precedent rula, pentru a exercita ramura de reînnoire. GTA a deschis o fereastră nouă, în 96,014 s măsurate de agent, iar toate cele opt eșantioane 3D ale procesului au fost atribuite RTX 4090. Setările GTA au păstrat hashul de referință. Această probă completează seria precedentă de cinci lansări verificate. Nu au fost reluate probele WebRTC.

### Monitor Windows fără expirare și player media QA

Slotul 01 de pe Rig 2 folosește sarcina QA de display cu trigger la pornirea invitatului, fără limită de execuție. Controllerul este verificat prin SHA-256 și rulează cu recuperare limitată prin Task Scheduler. Lansatorul păstrează monitorul existent dacă sarcina persistentă este deja activă, așteaptă modul 1080p60 și verifică din nou DXGI înainte de a porni Steam. Vechiul timer de reactivare VGA este eliminat. Operatorul poate rula `python3 scripts/windows-seat-probe.py gta-display-restore` cu GTA oprit pentru a readuce consola emulată și apoi a dezactiva pornirea persistentă a display-ului.

GTA a deschis fereastra după 92,991 s măsurate de agent într-o probă pe VM repornită, cu noua sarcină instalată înainte de lansare. Senderul QA reface inventarul DXGI în sesiunea interactivă și refuză streamul dacă vede activitate 3D pe un adaptor neaprobat. Captura rămâne limitată la fereastra GTA verificată și audio la arborele de procese. Playerul diagnosticului ocupă viewportul, rămâne în fullscreen până la ieșirea utilizatorului și permite activarea sunetului.

Nu există încă semnalizare integrată cu lease-ul utilizatorului din catalog. Brokerul folosit de proba externă este single-use și politica de egress o limitează la receptorul QA de pe VPS. Fluxul oficial Steam/Rockstar inițiat din player, tastatura și mouse-ul pe Windows, controllerul, reconectarea, salvarea și cleanup-ul per utilizator rămân deschise. Păstrarea pilotului în mentenanță ține această sesiune privată separată de utilizatorii comerciali. Nu se aplică un prag de FPS pentru această restricție de acces.

Verificare live după închiderea probei media: sarcina display a rămas Running, limita raportată a fost PT0S, triggerul de boot a fost prezent, timerul vechi a lipsit, iar monitorul era conectat la 1920×1080 la 60 Hz. Nu am efectuat un al doilea restart după înregistrarea sarcinii pentru a verifica execuția automată la boot.

Chrome extern a decodat 250 de cadre H.264 1080p și a primit 591 pachete Opus prin perechea ICE UDP nominalizată. Fullscreen a rămas activ, iar controlul a schimbat efectiv proprietatea muted a elementului video. FPS-ul receptorului a fost 41 la ultimul eșantion. Din 157 de intervale între cadre consecutive, 16 au depășit 50 ms, cu P99 de 300,10 ms. Browserul a raportat separat 29 de callback-uri omise. Proba nu atestă gameplay susținut la 60 FPS sau redarea audibilă verificată de o persoană. Au trecut 10 teste V2, 2 teste de tranziții ale slotului și testul brokerului. Pagina de catalog existentă returnează 401 fără autentificare.

### Control autentificat de semnalizare și expirarea accesului UDP

Am adăugat un slot persistent de semnalizare pentru pilotul Windows cu proprietar, expirare, generație și revocare. PostgreSQL serializează alocarea. O renegociere aruncă SDP-ul precedent și impune publicarea unei oferte proaspete. Starea revocată sau expirată blochează accesul la SDP, iar slotul poate fi realocat numai după confirmarea explicită de cleanup de către controller. Gateway-ul de control este limitat la contul configurat explicit și utilizează autentificarea și validarea Origin existente. Ruta a fost testată în QA și nu este activată în ingress-ul public.

Brokerul WHIP de diagnostic revocă SDP-ul la DELETE și nu admite un răspuns întârziat după timeout. Helperul de egress validează namespace-ul slotului și deschide un singur endpoint UDP IPv4 public cu TTL de 90 s în kernel. Fluxurile media sunt marcate, iar restul regulilor namespace-ului nu pot accepta pachete de răspuns ale unui flux marcat după expirare. Testele de nftables s-au executat într-un namespace separat. Autorizarea endpointului din SDP trebuie legată în continuare de adresa clientului confirmată de gateway și de controllerul privilegiat. Parametrul de operator al helperului nu este o rută client.

Au trecut testele PostgreSQL pentru proprietar, administrator diferit, Origin, revocare, eliberarea slotului și izolarea generației precedente, precum și testul HTTP al brokerului. Sesiunea din catalog încă nu execută efectiv pornirea Windows sau aplicarea și revocarea permisiunii media. Negocierea reală de la client, controlul Windows, Game-Only Mode complet, reconectarea media și cleanup-ul cu salvări rămân necesare înainte de activarea butonului Joacă.

Regresie media după schimbarea egress: browserul extern de probă a decodat 244 cadre H.264 la 1080p, a recepționat 553 de pachete Opus, a selectat UDP și a activat fullscreen. Ultimul eșantion a indicat 37 FPS. P99 al intervalelor consecutive a fost de aproximativ 1.233 ms, cu 20 de intervale peste 50 ms. Rezultatul confirmă transmisia reală prin regula temporară pentru receptorul QA. Nu reprezintă o sesiune autentificată a clientului sau validarea fluidității.

### Legarea gateway-ului autentificat de senderul Windows

Brokerul WHIP are mod privat pentru o singură generație a sesiunii autentificate. Publică oferta în PostgreSQL, preia răspunsul validat de gateway și îl livrează senderului numai după ce helperul privilegiat confirmă regula UDP temporară. Controllerul verifică expirarea, revocarea și schimbarea generației și oprește permisiunea media. Revocarea dintr-un controller rămas în urmă este condiționată de generația sa. Slotul rămâne ocupat până când un controller confirmă cleanup-ul complet. Scriptul `scripts/windows-pilot-bridge.py` implementează adaptorul operațional pentru o generație în namespace-ul QA existent, folosind un IPv4 public configurat de operator și o cheie WHIP efemeră pentru sender. Regula media rămâne temporară și nu este reînnoită în această implementare.

Testul local a transmis o ofertă HTTP reală prin broker și PostgreSQL, a acceptat răspunsul generației autorizate, a verificat apelarea helperului media simulat și a confirmat închiderea permisiunii la revocare. Suita de broker existentă și cele patru teste ale semnalizării pilot au trecut. Scriptul nou a trecut compilarea Python. Nu s-a publicat ruta pilotului și nu s-a efectuat un benchmark extern repetitiv.

Starea rămasă: controllerul unei generații poate porni senderul GTA pe VM-ul pregătit, dar nu există încă supervisorul care pornește automat generațiile din Joacă și verifică efectiv cleanup-ul Windows. IPv4-ul clientului este încă aprobat prin configurare, fără derivare live din ingress. Intrarea GTA prin Steam, autorizarea inputului, Game-Only Mode, salvarea, reconectarea și proba externă cu un browser autentificat nu sunt validate prin noul flux. Catalogul și accesul comercial nu au fost modificate.

### Supervisorul și playerul privat

Am conectat cererea PostgreSQL a unui singur administrator la un supervisor local cu blocare exclusivă. Supervisorul pornește bridge-ul în namespace-ul pilotului. Bridge-ul verifică GTA în Windows, inclusiv identitatea de consolă, calea executabilului și proprietarul procesului. Dacă GTA lipsește, poate apela lansarea existentă prin AppID. Playerul proprietarului are rută protejată, schimb SDP, ICE către IPv4 configurat administrativ, comenzi de fullscreen și sunet, renegociere prin generație nouă și revocare la încheiere. Nu folosește API-ul comercial de debitare.

Proba a folosit controllerul și senderul Windows reale. Supervisorul a pornit bridge-ul, procesul GTA existent a publicat oferta WHIP în PostgreSQL, apoi revocarea a închis accesul la generație. Proba nu a trimis un răspuns ICE și nu a verificat video sau input după integrarea nouă. Testele de control din PostgreSQL și verificarea JavaScript au trecut.

Publicarea rămâne oprită. Intrarea completă prin catalog a browserului extern al proprietarului, IPv4-ul lui autorizat, inputul Windows, Game-Only Mode și cleanup-ul Windows cu confirmarea salvării sunt încă deschise. Durata curentă a permisiunii media este cea a helperului de diagnostic. Lista persistentă este `WINDOWS_PILOT_CHECKLIST.md`.

### Probă externă a playerului autentificat

Proba precedentă se oprea înainte de ICE deoarece harnessul revoca explicit sesiunea imediat ce vedea oferta WHIP. Noua probă a folosit un Chrome extern, un cont administrator de test efemer cu token real din PostgreSQL, aplicația Flask și supervisorul din repository, senderul Windows GTA real și politica UDP a pilotului. Ruta de test a fost accesibilă exclusiv printr-un proxy loopback temporar. Forwarding-ul SSH clasic a fost respins, așa că traficul HTTP a fost transportat prin canalul SSH existent, fără modificări de infrastructură. Media a rămas UDP direct.

Browserul a primit HTTP 200 pentru player și HTTP 204 pentru răspunsul SDP. A redat video 1920×1080 cu un track audio și a intrat efectiv în fullscreen. Încheierea din player a primit HTTP 204 și a readus browserul în catalog. După test nu exista niciun set de permisiune UDP activ. Nu s-a măsurat performanța.

Următoarea probă a găsit o sarcină Windows de sender abandonată după terminarea procesului gazdă. Am eliminat taskul diagnostic vechi și am adăugat oprirea taskului exact al generației după revocare, verificată prin cheia WHIP, cu protecție împotriva ștergerii unei sarcini noi de către cleanup-ul generației vechi. Comanda Windows `gta-stop` poate solicita închiderea normală a procesului GTA din sesiunea interactivă. Închiderea, sincronizarea salvărilor și eliberarea slotului trebuie verificate separat.

Proba de reconectare din Chrome extern a trecut după corectarea cleanup-ului taskului Windows. După video funcțional și fullscreen, testul a declanșat comanda Reconectează în player. Generația nouă a transmis un răspuns SDP HTTP 204 și browserul a confirmat reluarea redării. Apoi Încheie sesiunea a returnat HTTP 204 și browserul a revenit în catalog. Acoperirea este pentru comanda explicită de renegociere, nu pentru toate tipurile de întrerupere de rețea sau repornire a serviciului.

În proba Windows de închidere, GTA a acceptat solicitarea de închidere, dar procesul nu a ieșit în intervalul de 20 de secunde. Supervisorul solicită acum închiderea normală după revocare, iar slotul rămâne blocat în lipsa confirmării de cleanup și salvare. Testul a confirmat separat 0 seturi media active după revocare. Senderul a primit o verificare suplimentară a proprietarului HWND pentru a refuza ferestre reutilizate. Politicile de input și Game-Only Mode complet nu au fost validate.

### Input din Chrome către GTA

Inputul QA folosește o rută separată, protejată de administratorul exact, Origin, ID-ul sesiunii și generația de semnalizare activă. Starea tastelor și a mouse-ului expiră după 350 ms fără heartbeat. Clientul Windows este pornit în aceeași sesiune interactivă, verifică procesul și HWND-ul GTA și refuză injecția fără focus verificat. Eliberează starea la expirare, pierdere de focus, eroare HTTP sau revocare. Tastele Windows, Alt, Ctrl și combinațiile sistemului au fost excluse. Backspace trimite Escape către GTA cât timp pointer lock este activ.

Chrome extern QA a confirmat pointer lock și a trimis input autorizat prin gateway către controllerul Windows. Inițial agentul a primit starea, dar a refuzat injecția deoarece GTA nu avea focus. După activarea unică a ferestrei verificate și reconfirmarea focusului, Backspace a închis dialogul Quit și GTA a revenit la meniul principal. Într-o probă separată, deplasarea relativă a mutat selecția în meniul GTA+ de pe panoul din stânga pe cel central. Starea clickurilor stânga și dreapta este implementată. Efectul vizual al fiecărui click și camera în gameplay activ nu au fost validate. Nu a fost identificat un dispozitiv ViGEm sau Virtual Gamepad activ în guest. Nu s-a cumpărat și nu s-a instalat un driver.

Probele au folosit un cont administrator QA efemer și un IPv4 al receptorului QA. Activarea pentru proprietar cere un IPv4 public actual al conexiunii sale și verificarea ingress-ului. Funcția de input este dezactivată implicit. Nu s-au modificat negocierea WebRTC, encoderul, capturarea video sau reconectarea. Nicio probă nu a debitat credite. Salvarea jocului și cleanup-ul rămân neconfirmate.

### Acces privat activat pentru proprietar

Ruta HTTPS `/qa/windows-pilot`, semnalizarea și inputul au fost adăugate exclusiv la ingress-ul QA existent. Rutele au răspuns 401 fără sesiune. Contul a fost identificat în baza comercială, verificat administrator, iar asocierea QA existentă a fost confirmată. IPv4-ul comunicat de proprietar este configurat în runtime și nu este păstrat în Git. Supervisorul `pcg-private-gta-pilot` este activ în namespace-ul RTX 4090 al Rigului 2. Fereastra de acces este de trei ore. Conexiunile media au o limită de zece minute și se revocă explicit prin player. Profilul proprietarului rămâne în VM pentru încălzire și reutilizare privată. Nu se declară salvarea progresului.

O probă separată în Chrome extern a selectat fila Story, a apăsat Enter prin inputul browserului și a confirmat ecranul «Entering Story Mode». Jocul a fost lăsat pornit. Verificarea efectivă de pe conexiunea proprietarului urmează la prima lui pornire. Accesul public plătit nu a fost activat și pilotul nu a utilizat fluxul de creditare. Rollback ingress: restaurați configurația din `/root/pcg-private-pilot.wLfkMlDS/Caddyfile.before` și reîncărcați Caddy. Oprire acces imediată: opriți `pcg-private-gta-pilot`, dezactivați flagul de pilot și reporniți origin-ul QA.

### Conectarea directă a pilotului din rețeaua proprietarului

Sesiunea proprietarului a trecut autentificarea, oferta și răspunsul SDP, iar regula UDP a autorizat portul ales. Pe ieșirea fizică a Rigului 2 s-au observat trei datagrame către adresa și portul negociate, fără răspuns în fereastra de captură. S-a exclus cazul în care conexiunea proprietarului și Rig 2 împart același IPv4 public. Nu s-a demonstrat unde se opresc pachetele.

Am pornit un container Coturn temporar în mod STUN-only pe VPS-ul existent și l-am restricționat prin firewall la sursa publică Rig 2. Prima pornire a containerului cu capabilități eliminate a eșuat din cauza atributelor binarului. Instanța activă rulează neprivilegiat, cu o copie fără capabilități în tmpfs. Regula de egress QA permite exclusiv IPv4-ul VPS și portul STUN și are o sarcină de eliminare la expirare. Un Binding Response STUN valid a fost confirmat din namespace-ul Windows. GStreamer Windows expune proprietatea stun-server. Supervisorul `pcg-private-gta-pilot-stun` este activ cu configurarea senderului. Audio/video continuă pe traseul direct. Aceasta este descoperire de candidați, fără relay de media. Retestarea completă de pe conexiunea utilizatorului rămâne necesară.

### Cadența media în sesiunea proprietarului

Pe interfața fizică Rig 2 am capturat numai antete UDP ale perechii active. În proba de aproximativ 11 secunde, fluxul video RED/H.264 a avut 444 timestampuri RTP distincte, aproximativ 39,5 cadre/s. Pentru intervalele dintre ultimele pachete ale cadrelor, P50 a fost 24,55 ms, P95 49,55 ms, P99 59,19 ms și maximul 75,77 ms. Au fost 22 de intervale peste 50 ms. Audio Opus a avut aproximativ 50 pachete/s, cu maxim 46,36 ms între pachete. Acestea sunt timestampuri software pe server, fără date de recepție sau prezentare din Chrome. Numărul cadrelor este calculat din timestampuri RTP și nu confirmă conținutul vizual distinct. Cadența video este neregulată deja la ieșirea din rig, în concordanță cu probele WGC precedente.

Playerul include o citire opțională a FPS-ului decodat, RTT, jitter și a bufferului efectiv și țintă din diferențele contoarelor WebRTC. Opțiunea de probă 75 ms se aplică doar receptoarelor care expun jitterBufferTarget. Valoarea implicită rămâne Auto. Sesiunea activă nu a fost reprovisionată pentru această modificare. Proba de buffer și măsurarea completă end-to-end rămân deschise.

Într-o fereastră ulterioară de aproximativ cinci secunde, fluxul UDP al proprietarului a trimis circa 14 MB, adică aproximativ 22 Mb/s agregat, în ciuda țintei de encodare de 15 Mb/s. S-au observat și pachete de retur, deci testul nu echivalează cu deconectarea ICE. Datele nu măsoară latența până la afișare. Ca probă privată cu latență redusă, următoarea generație folosește CBR 10 Mb/s, VBV 350 kbit, coadă de două cadre brute cu eliminarea celor vechi și o coadă video encodată limitată care aplică backpressure. Encoderul Windows instalat a confirmat opțiunile. Origin-ul QA a fost repornit doar după ce sesiunea precedentă era revocată și slotul eliberat. Jocul și supervisorul au rămas pornite. Rezultatul vizual al profilului nou rămâne de măsurat.

### Separarea recepției video de întârzierea comenzilor

Din proba utilizatorului, ultimele contoare Windows au înregistrat aproximativ 39,3 buffere/s la WGC, cu același număr de buffere la NVENC. Playerul QA poate acum exporta local timpii de recepție, decodare și prezentare estimată pe cadru, intervalele dintre cadre consecutive, numărul de callback-uri omise, statisticile WebRTC și durata cererilor HTTP de input. Colectarea browserului rulează doar cu panoul de diagnostic deschis. Cererea HTTP nu măsoară injectarea sau latența până la afișarea rezultatului. Agentul Windows a primit și contoare pentru vârsta stării inputului la citirea din coadă.

Pe o probă cu Chrome extern pe infrastructura VPS existentă și profilul privat activ am colectat 312 cadre. Recepție completă către prezentare estimată P50/P95/P99 a fost 81,3/136,6/150,3 ms. Intervalele consecutive la recepție au avut P50/P95/P99 de 25,3/52,2/61,4 ms. Chrome a raportat aproximativ 37,3 FPS, RTT 67 ms, jitter 9 ms și buffer mediu local interval de 70,1 ms. Browserul nu a furnizat captureTime în această probă, deci partea anterioară recepției nu este măsurată complet. Întârzierile de ordinul secundelor semnalate de utilizator nu au fost reproduse în această probă de transport alternativ. Nu s-au tras concluzii despre cauză pe conexiunea proprietarului.

Proba a folosit o bază PostgreSQL de test separată, eliminată ulterior. Unitatea supervisor tranzitorie a fost recreată după probă, deoarece unitatea oprită nu mai era înregistrată. Playerul QA instrumentat este publicat în spatele autentificării. Laptopul de referință răspunde prin Tailscale, dar portul de administrare SSH nu este încă disponibil. Nu s-a modificat rețeaua laptopului.

### Corelarea RTP cu recepția Chrome pe MacBook

Accesul SSH temporar prin Tailscale a funcționat. Proba a folosit un profil Chrome headless separat pe MacBook, un cont de test într-o bază izolată și traseul media UDP direct. Am confirmat decodarea video 1920 × 1080 și prezența unei piste Opus. Redarea audibilă și latența input-to-display nu au fost verificate. Am adăugat în export timpii browserului pentru recepția completă și prezentarea estimată a fiecărui cadru, alături de timestampul RTP.

| Măsurătoare | P50 | P95 | P99 |
|---|---:|---:|---:|
| Interval între cadre la captura software de ieșire Rig 2 | 25,7 ms | 56,7 ms | 84,8 ms |
| Interval între cadre complete în Chrome | 24,6 ms | 102,1 ms | 115,9 ms |
| Interval între prezentările estimate de Chrome | 16,7 ms | 66,6 ms | 99,9 ms |
| Recepție completă până la prezentarea estimată | 42,9 ms | 84,9 ms | 97,8 ms |

Am potrivit 373 de cadre RTP și am analizat 302 de intervale consecutive potrivite. Din cele 34 de intervale de recepție peste 50 ms, 24 depășiseră pragul deja la captura de ieșire. Din cele 21 peste 100 ms, 20 au trecut pragul ulterior. RTT-ul Chrome a fost 20 ms, iar FPS-ul decodat a fost aproximativ 41. Timestampul de ieșire este software, iar punctul de recepție măsurat este în Chrome. Aceste două măsurători delimitează segmentul unde a crescut întârzierea, însă nu localizează separat NIC-ul, routerele și recepția pe Mac. Contul SSH disponibil nu are acces la captura BPF pe Mac.

Proba cu buffer de 100 ms nu a produs o comparație validată. Un GOP de 30 de cadre cu retransmiterea parametrilor H.264 a fost folosit în proba reușită, însă fără o comparație care să demonstreze beneficiul. Configurația encoderului din repository a rămas cea inițială. Supervisorul pilotului privat a fost restaurat după probe. Întârzierile de ordinul secundelor semnalate în gameplay nu au fost reproduse. Nu există o remediere a sacadărilor validată în această rundă.

### Protecția împotriva comenzilor întârziate

Inputul pilotului trece prin POST HTTPS, actualizează un singur rând de stare cu secvență monotonă și este citit de agentul Windows prin HTTP local. Nu există o coadă PostgreSQL de comenzi. Browserul permite un singur POST în zbor, dar putea agrega deplasările relative ale mouse-ului cât timp aștepta răspunsul, apoi le trimitea ca o mișcare nouă. Browserul expiră acum lotul de mișcare după 75 ms. Starea tastelor, butoanelor și eliberarea la deconectare rămân independente de expirarea deplasării. Agentul Windows adaugă timpul cererii locale la vârsta raportată de gateway și refuză mișcările vechi, respectiv eliberează controalele dacă a expirat întreaga stare. Vârsta calculată la agent este o limită superioară pentru segmentul gateway–agent, nu o măsurătoare input-to-presentation.

Testul controlat cu un POST blocat a verificat că deplasarea veche este aruncată, deplasarea proaspătă este transmisă și tastele se eliberează la pierderea focusului. Testele existente pentru autorizarea generației și restricțiile tastelor au trecut. Aceste rezultate demonstrează mecanismul de expirare, dar nu atribuie întârzierile raportate de ordinul secundelor acestei cauze.

Proba live pe MacBook a deschis playerul autentificat, dar generația a fost revocată înainte ca senderul să publice oferta SDP. Cererea de semnalizare a primit 404 și Chrome nu a primit video în această probă. Testul nu a ajuns la injectarea în GTA. Supervisorul privat a fost restaurat și verificat activ după probă. Nu s-au comparat capturile WGC/DXGI, valorile bufferului sau o rută alternativă în această rundă.

### 27 noiembrie · P0 GTA pe Rig 2 și verificare pe MacBook

Origin-ul QA a fost restaurat ca unitate systemd de utilizator cu configurare privată. Pilotul proprietarului folosește relay UDP pe VPS-ul existent, cu acreditări temporare și porturi restrânse. Două probe ICE directe au eșuat, iar relay-ul a redat GTA la 1920×1080 cu pistă Opus. Rutele publice de pilot și input au răspuns 401 fără autentificare. Pilotul rulează în schema QA, în afara ledgerului comercial.

Proba DataChannel în Story Mode pe MacBook a intrat în fullscreen, a schimbat camera cu mouse-ul și a revenit în catalog după încheiere. Chrome a decodat ~39 FPS. P99 între cadre a fost 75 ms la ieșirea Rig 2, 81 ms între cadre complete în Chrome și 67 ms între prezentările estimate. RTT-ul traseului relay era 120 ms. Din 37 de pauze de recepție peste 50 ms, 35 au fost observate deja la ieșirea Rig 2. Traseul direct din măsurătorile istorice a avut RTT de aproximativ 20 ms, în altă probă. Aceasta nu este o comparație simultană a rutelor.

În Windows, comparația locală cu mișcare controlată a livrat 36,6 cadre distincte/s prin WGC D3D11, 35,2 prin WGC D3D12 și 52,1 prin DXGI. D3D12 și DXGI au produs aproximativ 60 de buffere/s cu duplicate. Captura DXGI a rămas locală, iar playerul a continuat să capteze HWND-ul verificat. 120 FPS ceruți sursei WGC și rezoluția de timer de 1 ms nu au deblocat captura.

În eșantionul Story Mode, 51 de evenimente asociate au avut injecție acceptată. P99 eveniment–trimitere a fost 27 ms, iar P99 recepție–injecție în Windows 32 ms. Diferențele dintre ceasurile folosite au invalidat latența absolută. Senderul experimental a avut un panic în pluginul GStreamer după pierderea SCTP la încheiere. DataChannel rămâne sub flag. Ruta HTTP folosită de pilot include acum timpul de autorizare și de așteptare în baza de date în vechimea stării. Planul și criteriile rămase sunt în `WINDOWS_PILOT_CHECKLIST.md`.

Receptorul DataChannel acceptă numai comenzi legate de un reper de prospețime emis în ultimele 300 ms pe ceasul Windows. Testul receptorului în guest a respins reperul expirat și a acceptat unul proaspăt pentru aceeași secvență. Proba de transport cu acest mecanism este încă deschisă. În PostgreSQL izolat am confirmat că vechimea în gateway este conservată și că un POST întârziat nu înlocuiește ultima stare. PresentMon nu a generat CSV nici în proba fără filtru de proces. FPS-ul nativ GTA rămâne nemăsurat.

### 27 noiembrie · DXGI și DataChannel pe MacBook

DXGI este disponibil sub flagul supervisorului privat. Senderul verifică unicul monitor NVIDIA atașat și HWND-ul GTA. Captura, conversia NV12 și encoderul negociază memorie D3D11. Coada de două cadre stă înaintea conversiei, astfel încât cadrele eliminate acolo nu mai trec prin convertor. În comparația locală cu mișcare, citirea DXGI la 60 a livrat 41,96 cadre distincte/s. Citirea la 120, urmată de selecție `videorate drop-only` la 60, a livrat 58,86 distincte/s. ETW a măsurat separat 146,51 apeluri Present/s ale GTA, P99 de 17,0 ms, pe un singur swap chain. Setările GTA au rămas identice pentru comparații.

| MacBook, relay UDP, Story Mode | FPS decodat, ultimul interval | P99 între prezentări | Comandă până la tranziția vizibilă a meniului |
|---|---:|---:|---:|
| WGC + HTTP | 35,3 | 66,7 ms | 577 / 652 ms |
| DXGI 120→60 + HTTP | 60,0 | 33,5 ms | 891 / 820 ms |
| DXGI 120→60 + DataChannel | 59,9 | 66,6 ms | 651 / 729 ms |

DataChannel folosește un flux ordonat și fiabil pentru tastatură și butoane și un flux neordonat cu durată de retransmisie limitată pentru mouse relativ. Stările de control au coadă de opt instantanee în Windows și expiră înainte de injecție. Mouse-ul păstrează ultima deplasare. Semnalizarea și revocarea rămân pe sesiune. În proba Story Mode s-au înregistrat zero POST-uri de input și P99 de 8,7 ms eveniment–trimitere. O mișcare de cameră a avut o reacție vizibilă la 832 ms în Chrome. Măsurătoarea este până la primul cadru estimat care a depășit pragul vizual confirmat, incluzând jocul și bufferul receptorului. Închiderea explicită a închis canalele înainte de conexiunea media și a revenit în catalog fără panic SCTP în proba finală pe relay. Căderile bruște ale conexiunii rămân de calificat.

În proba UDP direct, Chrome nu a terminat negocierea ICE. Relay-ul rămâne traseul activ. În eșantionul separat cu citirea pixelilor pe Mac, 193 din 208 callbackuri au arătat conținut schimbat în 5,5 secunde, aproximativ 35 cadre schimbate/s. Chrome a raportat ~42 FPS în acea rundă. Proba instrumentată nu confirmă încă 60 de cadre distincte până la prezentare.

Pilotul administratorului a fost comutat pe DXGI 120→60 și DataChannel. Supervisorul și origin-ul QA au raportat flagurile active, endpointul anonim a răspuns 401, iar verificarea kernelului a confirmat revocarea portului media după test. Drop-in-ul supervisorului este `dxgi-control.conf` în systemd runtime. Rollback-ul modului de input restaurează configurația origin-ului și elimină drop-in-ul, apoi repornește numai serviciile pilotului.

### 27 noiembrie · Latența camerei și traseul UDP direct

În Story Mode pe MacBook, primul răspuns vizibil la mișcarea camerei a fost 305–371 ms în prima fereastră relay cu jitter buffer pe Auto. O fereastră ulterioară din aceeași sesiune a dat 417–472 ms. Pentru fiecare impuls din aceste ferestre, două praguri de detecție pe pixeli au indicat același cadru. Valoarea istorică de 832 ms nu s-a repetat aici. Prezentarea folosește estimarea browserului, fără măsurare optică a panoului.

Trasa QA asociază secvența inputului cu injecția Windows și PTS-ul cu markerul RTP. Schimbul de repere monotone delimitează întârzierea între sisteme cu intervale. În această probă intervalele au avut lățime de circa 108 ms, insuficientă pentru a împărți precis întârzierea unidirecțională. În Windows, selecția DXGI până la intrare NVENC a avut mediană de 0,47 ms, NVENC 5,07 ms și ieșirea NVENC până la intrarea WHIP 37,27 ms (P99 55,75 ms). Injecția până la primul cadru local cu reacția camerei a fost 38–80 ms. Pe VPS, P99 între intrarea și ieșirea relay-ului a fost 1,44 ms într-o fereastră (183 markeri RTP) și 5,29 ms în trasa de bază (198 markeri). Pe Mac, recepția completă până la prezentarea estimată a avut P95 de 64 ms în trasa de bază. Eșantioane din aceeași sesiune au arătat buffer video efectiv între aproximativ 25 și 177 ms.

Eliminarea parserului H.264 exterior a lăsat aproape neschimbată întârzierea până la WHIP. Reducerea cozii după encoder la o unitate de acces a redus mediana acelui segment cu circa 9 ms, dar P99 al intervalului la encoder a urcat de la aproximativ 11 la 35 ms și reacția vizibilă a rămas 396–435 ms. Configurația păstrată folosește coada de patru unități, fără lookahead sau B-frames. Schimbarea țintei de jitter buffer și proba video fără pista audio n-au dat câștig repetabil. Playerul păstrează audio și bufferul pe Auto. Agentul Windows este trezit de recepția DataChannel și reverifică vârsta comenzii înainte de injecție. După schimbare, opt impulsuri de cameră corelate au ajuns de la recepția Windows la injecție în cel mult 3,1 ms. În trasa inițială, patru impulsuri au inclus un caz de 184 ms. Ferestrele nu au fost o comparație izolată a mecanismului de trezire.

Conexiunea directă a pornit prin publicarea imediată a primului candidat UDP IPv4 autorizat și prin STUN pe VPS. Comparația inițială a dat 289–339 ms până la răspunsul camerei pe direct și 305–371 ms prin relay. În ferestrele ulterioare intervalele s-au suprapus, deci n-am schimbat ruta implicită. Semnalizarea acceptă o singură adresă și un singur port UDP aprobate per generație. Comutarea rutei renegociază generația.

În două ferestre cu mișcare continuă, Chrome a raportat aproximativ 58–60 FPS decodate, dar numai aproximativ 41–43 callbackuri de prezentare/s cu citire de pixeli, dintre care aproximativ 26–27 schimbări/s la pragul probei. În subferestrele comune de aproximativ 0,9 s au fost 45–48 schimbări/s la DXGI. Costul citirii pixelilor în Chrome și efectul pragului de detecție rămân de separat de pierderea efectivă între decodare și prezentare. 60 de cadre distincte până la prezentare și sub 100 ms până la reacție rămân deschise.

Comutarea relay → direct din player a trecut prin generația nouă, dar într-o probă Windows a întrerupt cererea WHIP înainte de ICE. Selectorul rămâne opțional și neactivat în origin-ul administratorului. Bridge-ul lasă acum endpointul de revocare deschis cât timp vechiul sender eliberează inputul și Windows curăță taskul programat, apoi folosește oprirea de rezervă dacă expiră fereastra. Eliberarea după o cădere SCTP bruscă nu este încă validată complet.

Repetarea comparației cu și fără citire de pixeli s-a întrerupt în automatizarea Chrome. Pe direct, Chrome a deschis 1080p cu pistă audio, dar colectarea ferestrei pereche nu s-a încheiat. Origin-ul și supervisorul privat sunt active, ruta anonimă răspunde 401, iar lease-urile de test au fost eliberate.

### 27 noiembrie · Audit nativ și coada de ieșire Windows

În modul privat DXGI + DataChannel, senderul rulează în procesul PowerShell care încarcă `PilotGst.cs` prin CLR. C# configurează GStreamer prin P/Invoke. Elementele GStreamer procesează media în același spațiu de adrese, pe firele lor native. Procesul PowerShell părinte pornește senderul, verifică monitorul și fereastra GTA și preia logurile. Descrierea pipeline-ului este transmisă o dată la lansare, ca argument Base64. Nu există pipe de cadre către C#, PowerShell sau Python.

| Segment | Implementarea din pilot |
|---|---|
| Captură și conversie | Pluginurile C++ `d3d11screencapturesrc` și `d3d11convert`, DXGI Desktop Duplication pe monitorul dedicat. Cadre BGRA D3D11 până la conversia GPU în NV12 D3D11. Această negociere elimină descărcarea în RAM din traseul video, dar nu demonstrează absența tuturor copiilor interne pe GPU. |
| Selecție și cadență | `videorate` în C selectează 60 din fluxul solicitat la 120 Hz. Coada C de intrare păstrează cel mult două cadre brute și elimină cele vechi sub presiune. Ramurile FPS și pixeli au cozi proprii. Numai trasarea descarcă o imagine redusă 64×36 în RAM. |
| Encoder și predare | `nvd3d11h264enc` în C++ predă suprafețele către NVIDIA NVENC hardware. H.264 trece ca `GstBuffer` prin parserul C și prin coada nativă de patru unități de acces. Coada blochează producătorul când e plină și păstrează dependențele H.264. |
| WHIP, RTP și WebRTC | `whipclientsink` și semnalizatorul sunt deja Rust. Sink-ul folosește `clocksync` și o predare `appsink`/`appsrc` între pipeline-uri GStreamer din același proces. `rtph264pay` și `webrtcbin` sunt în C, inclusiv integrarea cu transporturile native. Gateway-ul Python schimbă SDP și autorizează endpointul UDP, iar pachetele media circulă direct sau prin TURN. |
| DataChannel și input | JavaScript trimite instantanee JSON pe două canale SCTP. GStreamer livrează șirul către C# în același proces. C# validează secvența și dovada de prospețime, trezește agentul și păstrează ultima mișcare sau cel mult opt stări de control. PowerShell decodează JSON și aplică politica de focus și expirare. C# apelează Win32 `SendInput` pentru injectare. Chrome agregă mișcarea pe intervalul de 8 ms. Așteptarea agentului este trezită de date și expiră după cel mult 8 ms pentru verificări. |
| Audio | `wasapi2src` C++ capturează prin WASAPI loopback filtrat după arborele GTA. `audioconvert`, `audioresample` și `opusenc` sunt elemente native în C, cu libopus. Audio intră în același sink WebRTC. |
| Controlul hostului | Python, PostgreSQL și QEMU Guest Agent gestionează lansarea, oferta și revocarea. Pipe-ul citit de bridge confirmă instalarea regulii UDP. Agentul Windows verifică autorizația prin HTTP local la 200 ms pe un fir separat. Fallback-ul HTTP de input folosește polling și JSON și este separat de modul DataChannel. |

Au fost adăugate două sonde numai în modul privat de trasare. Prima citește ocuparea cozii H.264 înainte de predarea următorului buffer. A doua măsoară trecerea prin `clocksync` intern fără a schimba proprietățile sale. În prima probă GTA, 57 din 80 de eșantioane aveau unu sau două buffere în coadă, iar opt eșantioane aveau patru. Parserul a avut 0,20 ms mediană, parser–intrare WHIP 36,55 ms mediană și 56,11 ms P99. Traversarea `clocksync` a avut 0,08 ms mediană și 0,59 ms P95, în fereastra scurtă de pornire înainte de negocierea completă. Senderul a ieșit cu eroarea `Old Canceller should not exist` din semnalizatorul Rust.

Recalculul pe PTS identic din rundele GTA anterioare confirmă că așteptarea se mută când coada este micșorată. Selecție → WHIP a fost 43,22 / 58,34 / 63,90 ms P50/P95/P99 în configurația de bază, 43,30 / 58,83 / 63,41 ms fără parserul exterior și 43,87 / 59,02 / 64,32 ms cu o unitate în coadă. Înlocuirea procesului gazdă cu un executabil Rust peste aceleași elemente ar păstra acest mecanism de backpressure. Un executabil Rust cu bindings GStreamer are sens dacă se izolează costul politicii de input PowerShell sau dacă se demonstrează un avantaj din schimbarea predării media în sink. Traseul video păstrează DXGI, D3D11, NVENC și bibliotecile WebRTC existente.

Surse upstream pentru implementări. [DXGI](https://gstreamer.freedesktop.org/documentation/d3d11/d3d11screencapturesrc.html) · [NVENC](https://gstreamer.freedesktop.org/documentation/nvcodec/nvd3d11h264enc.html) · [videorate](https://github.com/GStreamer/gstreamer/blob/main/subprojects/gst-plugins-base/gst/videorate/gstvideorate.c) · [sink și StreamProducer](https://github.com/GStreamer/gst-plugins-rs/blob/main/net/webrtc/src/webrtcsink/imp.rs) · [RTP H.264](https://github.com/GStreamer/gstreamer/blob/main/subprojects/gst-plugins-good/gst/rtp/gstrtph264pay.c) · [WebRTC bin](https://github.com/GStreamer/gstreamer/blob/main/subprojects/gst-plugins-bad/ext/webrtc/gstwebrtcbin.c)

Proba conectată pe MacBook a încheiat sesiunea și a revenit în catalog. În 764 de cadre potrivite, ieșire NVENC → intrare WHIP a fost 38,31 / 51,26 / 57,94 ms P50/P95/P99. `clocksync` a fost 0,09 / 0,71 / 1,85 ms. Coada avea unu sau două buffere la 654 din 768 de eșantioane.

O probă A/B pe aceeași rută relay, cu același GTA și MacBook, a dezactivat doar proprietatea `sync` a `appsink`-ului video intern după `clocksync`. A păstrat sincronizarea audio, coada de patru unități și toate cadrele H.264. Mediana ieșire NVENC → intrare WHIP a scăzut de la 38,31 la 0,43 ms și P99 de la 57,94 la 4,86 ms. Coada a fost goală la 763 din 768 eșantioane. Acest rezultat izolează sincronizarea appsink-ului video drept sursă a acumulării în sender. Răspunsul vizibil a fost 360/454/394 ms în configurația de bază și 473/105/500 ms în variantă. P99 între prezentări a fost 100 versus 50 ms în ferestrele exportate, în timp ce P95 de la recepția completă până la prezentarea estimată a crescut de la 38 la 250 ms. Schimbarea nu a demonstrat un câștig end-to-end repetabil.

Experimentul rămâne disponibil în QA prin `PCG_V2_WINDOWS_PILOT_WHIP_VIDEO_UNSYNCED=1` împreună cu trasarea privată. Flagul este dezactivat în configurația utilizatorului. O nouă gazdă Rust peste aceleași biblioteci ar fi păstrat sincronizarea responsabilă de coadă. Modificarea punctuală o scoate din așteptare fără rescrierea motorului.

Repetarea prin flagul QA a confirmat rezultatul local. Ieșire NVENC → intrare WHIP a măsurat 0,42 / 1,51 / 2,70 ms P50/P95/P99, iar coada a fost goală înaintea tuturor celor 768 de predări observate. Trei impulsuri cu corelare cauzală au dat 261–290 ms până la reacția vizibilă. Un candidat de 56 ms a fost respins fiindcă RTP-ul cadrului fusese produs înaintea injecției Windows. P99 între prezentări a revenit la 100 ms, iar bufferul video Chrome a fost 17–19 ms în ferestrele măsurate, față de 47–191 ms în prima probă a variantei. Câștigul local este repetabil. Câștigul final rămâne necalificat.

### 27 noiembrie · Sesiune continuă de playout și corelarea inputului

Profilul privat cu trasare poate ține senderul 750 s pentru o fereastră completă de 610 s măsurate după conectare. Durata celorlalte sesiuni rămâne 600 s. Colectorul Chrome ia un eșantion WebRTC la cinci secunde și un callback de cadru pe eșantion. Proba alternează diagnostice închise, deschise și închise, fără citire de pixeli în Chrome. Statisticile de buffer și de decodare folosesc diferențe între contoarele aceluiași flux. Reperele RTP audio/video se compară pe intervale, iar rapoartele RTCP se compară pe ceasul senderului.

Trasa Windows include separat primirea, extragerea din coadă, decodarea JSON, începutul injecției, timestampul PTS al primului cadru local cu schimbare vizibilă și markerul RTP derivat din PTS. Analizorul caută exact acest marker în Chrome și verifică ordinea cauzală pe ceasul Windows. Latența între sisteme se exprimă prin intervale obținute din schimbul de repere monotone. Pentru recepție, `receiveTime` este timpul cadrului complet raportat de Chrome, iar prezentarea rămâne estimată. Receptele Windows sunt citite în blocuri pentru a evita trunchierea răspunsurilor QEMU Guest Agent.

Runda pe MacBook, relay UDP, a înregistrat 600 s conectate, apoi permisiunea kernel de 600 s a expirat. Profilul de trasare acordă acum același termen de 750 s senderului și endpointului media autorizat, cu revocarea generației neschimbată. Configurația implicită păstrează termenul de 600 s.

Bufferul video efectiv s-a modificat de la 18 ms mediană în primul minut la 201 ms în al doilea, apoi a stat în jur de 213–249 ms și a încheiat la aproximativ 222 ms. Minimul video a rămas 22–26 ms și decodarea 2,3–2,5 ms. Audio a avut aproximativ 200–216 ms în buffer. Cele 27 de perechi de rapoarte RTCP au folosit același timestamp de sender. Estimarea cadenței RTP față de ceasul browserului a dat +3,6 ms pentru audio și −19,7 ms pentru video în aproximativ 520 s. Aceste diferențe includ eroarea de eșantionare și nu explică singure saltul de aproximativ 180 ms. Pe VPS, markerii asociați au traversat relay-ul în sub 2 ms la P99 pentru video și audio.

Cu diagnosticele închise, deschise și din nou închise, mediana de prezentări raportată a fost 53,8 / 54,0 / 52,4 FPS, iar decodarea aproximativ 60 FPS în toate cele trei perioade. Creșterea bufferului a precedat deschiderea diagnosticelor și a persistat după închidere. Ferestrele sunt succesive și nu permit atribuirea diferențelor mici de FPS modului de diagnosticare.

În coada ultimelor 300 de pachete input din runda de zece minute, decodarea JSON a avut P50/P95/P99 de 0,30/0,56/0,84 ms. Extragerea din inbox până la începutul injecției a avut 0,64/1,02/1,34 ms, iar primirea până la terminarea pasului de injecție 1,23/2,47/3,68 ms. Trasa include stări periodice de control. Acest eșantion nu justifică mutarea imediată a procesării PowerShell în C#. Ieșire NVENC → WHIP a rămas 0,34 ms mediană și 1,60 ms P99 în cele 768 de cadre din coada de trasare.

Cauza măsurată a creșterii țintei video este sincronizarea audio-video a grupului RTP din Chrome. În proba A/B de 210 s pe același MacBook și relay, am modificat doar grupul audio din oferta recepționată de profilul QA. Audio a rămas în flux, cu aproximativ 202–221 ms de buffer, iar bufferul video a rămas la aproximativ 15–20 ms și ținta a fost egală cu minimul de 23–29 ms. Cu grupul comun, pragul de 200 ms a fost depășit încă din al doilea minut. Varianta cu grupuri separate a prezentat aproximativ 44–46 cadre/s și nu are validată sincronizarea audibilă, deci a rămas la nivel de probă izolată. Am măsurat 16 ms mediană și 34 ms P99 între Opus și RTP audio în Windows. Cauza completă a bufferului audio de aproximativ 200 ms rămâne deschisă.

Contoarele și mecanismul de sincronizare sunt documentate separat. [WebRTC Stats](https://www.w3.org/TR/webrtc-stats/#dom-rtcinboundrtpstreamstats-jitterbufferminimumdelay) · [Grupul de sincronizare din libwebrtc](https://webrtc.googlesource.com/src.git/+/845e87877ea2742e071c9c9e7e732b11d193455c%5E%21/)

Ferestrele de playout au folosit sesiunea GTA a pilotului, iar ferestrele Windows disponibile la final au avut conținut vizual static. Valorile califică comportamentul jitter bufferului și comparația minimal versus diagnostic. Cadrele distincte în gameplay activ necesită un eșantion separat. O comandă injectată într-o fereastră statică a avut 65 ms până la întoarcerea din pasul de injecție, din care doar 0,42 ms au fost decodare JSON și 1,20 ms întregul segment de la extragere până la începutul injecției. Trasa conține acum și timpi separați pentru observarea cadrului și apelul de injectare a mouse-ului.

În proba punctuală Story Mode, markerul PTS/RTP al primei reacții locale la o mișcare de cameră a fost identificat în Chrome și la relay. Evenimentul până la prezentarea estimată a aceluiași cadru a durat 531,5 ms. Distribuția pe traseu a fost 7,5 ms eveniment–trimitere, 38,2 ms recepție Windows–sfârșit injecție, 50,9 ms de acolo până la selecția DXGI, 5,7 ms selecție–WHIP, 52,2 ms WHIP–marker RTP, 213,5 ms segmentul de transport cumulat în ambele direcții, 163,5 ms recepție completă–prezentare Chrome. Timpul cumulat de transport provine din diferența dintre două durate pe ceasuri monotone locale. Traversarea aceluiași pachet prin VPS a fost 0,28 ms. Pe această comandă, decodarea JSON a fost 0,22 ms, segmentul de la extragere la începutul injecției 0,55 ms, iar apelul de injectare a mouse-ului 16,30 ms. Eșantionul identifică următoarele așteptări de măsurat și nu stabilește percentile end-to-end.

### 27 noiembrie · Profiluri QA și separarea etapelor RTP

Selectorul privat folosește aceeași autorizare pe administrator și păstrează profilul în generația semnalizării. A omite ramura WASAPI/Opus și refuză la gateway o ofertă cu secțiune audio. B modifică grupul de sincronizare al pistei audio în Chrome. C folosește grupul comun și probează Opus de 10 ms. Referința sincronizată rămâne implicită. Nu s-au schimbat setările encoderului video.

În proba C pe MacBook, Chrome a negociat o pistă audio și ambele DataChannel-uri. WASAPI a raportat o capacitate de 500 ms și o perioadă de citire de 20 ms. Vechimea PTS la ieșirea din sursă a fost 40 ms la mediană și la P99. Interogarea pipeline-ului a indicat minim 50 ms și maxim 510 ms. Capacitățile declarate nu sunt așteptări observate per pachet. Timestampurile RTP audio au avansat la 10 ms, dar intervalele de ieșire ale packetizerului au avut P99 de 32,4 ms. Opus → RTP audio a avut P50/P99 de 15,6/53,4 ms. Audio în Chrome a avut mediane pe minute de 247 și 562 ms, chiar cu senderul local mult sub aceste valori. Cadența opus de 10 ms nu a îmbunătățit receptorul în această probă, astfel încât nu a înlocuit referința.

În aceeași probă C, WHIP → intrare packetizer a avut 53,1 ms mediană și 129,7 ms P99. Intrare packetizer → marker RTP a avut 0,65 ms mediană și 35,4 ms P99. Pacer-ul GCC a avut separat 31,1 ms mediană și 90,4 ms P99 pentru markerii potriviți. Măsurarea markerului în packetizer precede pacer-ul și nu reprezintă trimiterea prin NIC. Cele 23 de perechi RTCP raportate în Chrome au folosit același timestamp audio și video al senderului.

În prima rundă A, browserul a avut zero piste audio și cele două canale de input deschise. Procesul de probă a fost oprit înainte de terminare. Fereastra verificată de mișcare a măsurat aproximativ 458 s, bufferul video median fiind 36 ms, FPS-ul prezentat aproximativ 42 și pauzele P99 dintre callbackuri 100 ms. Runda scurtată nu se folosește drept confirmare de zece minute.

Pe trei mișcări din proba anterioară cu relay, cadrul schimbat în Chrome a fost asociat cu markerul RTP din Windows și verificat ulterior injecției. Transportul cumulat a fost 123/138/144 ms. Pentru fiecare mișcare, schimbul de repere monotone delimitează intervale posibile pentru fiecare sens. Incertitudinea offsetului a fost aproximativ 103–108 ms. Limitele pentru DataChannel au variat între 0 și 117 ms, iar pentru marker RTP → cadru complet în Chrome între 19 și 134 ms. Segmentul media include pacing după packetizer, SRT(P), rețeaua și asamblarea cadrului în receptor. Aceste intervale completează eșantionul de 213,5 ms și nu sunt o măsurătoare exclusivă a WAN-ului.

Runda lungă A a verificat mișcarea timp de aproximativ 458 s înainte ca procesul de test să fie terminat. Relansările prin selector au întâmpinat eșecuri la semnalizarea WHIP sau la validarea scenei de joc. C a trecut prin selector și a revenit în catalog. B folosește aceeași mapare de grup audio verificată în runda izolată anterioară și runda nouă de gameplay pe cele trei profiluri rămâne incompletă. Selectorul este disponibil în pilotul administratorului. Profilurile experimentale cer DXGI și DataChannel, iar referința rămâne implicită.

### 27 noiembrie · Profil A și separarea cozii interne de GCC

Pluginul instalat WHIP este `0.15.4-5d373ca68`. Valoarea lui implicită `max-bitrate` este 8,192 Mbps, iar NVENC-ul extern era configurat independent la 10 Mbps. Testele 8/12/15 folosesc același plafon GCC de 17 Mbps. Modului QA `PCG_V2_WINDOWS_PILOT_GCC_FOLLOW=1` îi este permis să actualizeze bitrate-ul NVENC în PLAYING după estimarea GCC, cu rezervă de 15% și plafonul probei. Este dezactivat implicit și comparația end-to-end rămâne deschisă.

A la 8 Mbps a redat 30 s în Story Mode pe MacBook, cu audio absent. NVENC a produs 7,13 Mbps în coada de trasă, iar GCC a estimat 12,34–17 Mbps. WHIP → ieșire `appsrc` a avut mediană 2,31 ms și P99 20,88 ms. După 507 din 549 de extrageri, coada era goală. `appsrc` → intrare packetizer a avut mediană 0,09 ms. WHIP → marker RTP a măsurat 16,0 ms la mediană și 32,9 ms la P99, iar pacer-ul a adăugat separat 23,8 ms la mediană și 60,9 ms P99. Chrome a decodat aproximativ 60 FPS, a prezentat 46,6 FPS și a avut 100 ms P99 între callbackurile de prezentare. Această probă nu reproduce așteptarea de 53 ms din vechea probă cu audio. Nu am modificat plafonul cozii de cadre encodate.

Lansarea verifică acum endpointul local de lease înainte de WHIP, exclude proxy-ul doar pentru adresa locală a bridge-ului și numește taskul Windows după capabilitatea generației. Proba din VM a compilat codul C# și a primit 204 de la endpointul local. Relansarea completă după aceste schimbări și comparațiile 12/15/follow au rămas nevalidate după erorile de sesiune și pierderea accesului SSH/Tailscale la MacBook. Pilotul și referința implicită rămân active.

### 27 noiembrie · Referința LAN Sunshine / Moonlight

Am verificat pairing-ul și GTA V Enhanced în aceeași scenă Story Mode pe RTX 4090. Ambele trasee au folosit Rig 1, un Xorg privat, H.264 1080p60, ținta de 5 Mbps și video fără audio. Porturile Sunshine au fost redirecționate dinamic către VM, cu potrivire pe interfața LAN, IPv4 și MAC-ul Rig 1. Administrarea pairing-ului a rămas în Windows. Am retras redirecționările, regulile și credențialele de probă după sesiune.

| Măsurătoare | Sunshine / Moonlight | CloudGaming WebRTC |
| --- | ---: | ---: |
| Reacție la mouse măsurată în imaginea X11 | 62,7 ms mediană, 28/32 detectări | 169,5 ms mediană, 32/32 detectări |
| FPS decodat / ieșire software | 59,27 / 59,27 | 59,9 / 52,8 |
| Timp de decodare | 0,24 ms medie, NVIDIA VDPAU verificat | 8,76 ms mediană pe intervale, NVDEC inactiv |
| RTT | 1 ms | 1 ms |
| Pierderi și pauze | 0,01% cadre pierdute în rețea, 0% abandonate de pacer | 140 cadre abandonate de elementul video în 20 s, zero freeze-uri raportate |

Metoda X11 detectează schimbarea imaginii pe același ceas monoton. Animațiile scenei pot produce detectări târzii, iar afișarea fizică nu este măsurată. Instrumentarea WebRTC a raportat independent 169,2 ms mediană pentru nouă comenzi asociate cu cadrul de reacție. Sunshine a raportat 5,0 ms medie pentru procesarea cadrelor pe host, ca metrică agregată. Separarea capturii, encodării și eventualelor înghețări Sunshine nu a fost validată. Chrome a rulat vizibil în Xorg, cu fullscreen cerut prin player. Decodarea hardware Chrome rămâne deschisă.

În Windows WebRTC, selecția → NVENC a avut 0,83 ms mediană, encodarea 5,41 ms, NVENC → WHIP 0,35 ms, WHIP → marker RTP 17,64 ms și markerul prin pacer 16,69 ms. Bufferul efectiv Chrome a avut 27,74 ms mediană între intervale. Noua opțiune `--video-payload-type 97` din `scripts/analyze-windows-pilot-wire.py` a măsurat 49,25 ms P99 între markerii de pe interfața fizică și 28,88 ms P99 între primul pachet și marker. Chrome a avut 50 ms P99 între prezentările estimate. Neregularitatea este vizibilă deja la egress. Configurația video activă a fost păstrată.

### 27 noiembrie · Optimizări izolate față de referința Sunshine

Versiunea Sunshine folosită în probă reinițializează cadența DXGI după un termen ratat și folosește timestamp-ul capturii. NVENC are interval P de 1, reordonare și lookahead dezactivate, iar varianta asincronă depinde de suportul encoderului. Trimiterea împarte pachetele în loturi cu termene calculate în interiorul cadrului și între cadre. Inputul intră imediat în coada de lucru și poate grupa mișcările deja sosite. Moonlight limitează coada de randare și recuperează întârzierea prin abandonarea cadrelor deja decodate. Aceste mecanisme au fost studiate fără copiere de cod în CloudGaming. [DXGI Sunshine](https://github.com/LizardByte/Sunshine/blob/v2026.914.233613/src/platform/windows/display_base.cpp) · [NVENC](https://github.com/LizardByte/Sunshine/blob/v2026.914.233613/src/nvenc/nvenc_base.cpp) · [Transport](https://github.com/LizardByte/Sunshine/blob/v2026.914.233613/src/stream.cpp) · [Input](https://github.com/LizardByte/Sunshine/blob/v2026.914.233613/src/input.cpp) · [Pacer Moonlight](https://github.com/moonlight-stream/moonlight-qt/blob/v6.2.0/app/streaming/video/ffmpeg-renderers/pacer/pacer.cpp)

Analizorul de latență urmărește acum intervalele adiacente pentru aceeași comandă și același marker. Cele nouă reacții de referință au avut 1,95 ms mediană pentru cele două traversări LAN după excluderea pacerului. Recepție Windows → selecția cadrului de reacție a avut 52,41 ms, selecție → marker RTP 29,00 ms, marker → ieșire pacer 26,93 ms și recepția completă Chrome → prezentare estimată 46,30 ms. Medianele pe segmente descriu distribuțiile separate și nu se adună pentru a calcula latența totală. `clocksync` a avut 0,10 ms mediană, iar 4.209 din 4.321 de extrageri au lăsat `appsrc` gol.

Experimentul fără agregarea NAL a păstrat GCC, MTU și SPS/PPS. P99 fizic între markerii RTP a variat de la 49,25 la 47,98 ms, WHIP → marker a crescut de la 17,64 la 20,52 ms mediană, iar prezentarea a coborât de la 52,8 la 51,6 FPS. Modificarea a fost retrasă.

Playerul privat trimite acum imediat prima mișcare dintr-o rafală prin DataChannel. Mișcările apropiate continuă să fie grupate, expiră la pragul existent și respectă backpressure-ul canalului. Referința de 8,0 ms eveniment → send a coborât la 0,1 ms în proba de 16 comenzi. Reacția X11 a coborât de la 169,5 ms la 158,6 ms mediană, cu 31/32 mișcări detectate în varianta nouă. Proba cu marker corelat a coborât de la 169,2 la 140,2 ms, cu câte nouă potriviri. Contribuția izolată măsurată a expedierii imediate este de aproximativ 8 ms. Chrome a prezentat 52,5 FPS, cu 140 de cadre abandonate în 20 s și fără freeze-uri sau pierderi de pachete raportate.

Chrome vizibil pe Xorg, cu backendul ANGLE OpenGL selectat explicit, a raportat video decode activat ca funcție generală, lista de profiluri accelerate goală și NVDEC 0% în timpul GTA. A decodat 60 FPS la 8,78 ms pe interval, practic identic cu referința. Această variantă nu a activat decodarea hardware pentru fluxul H.264.

Proba de prezentare cu `MediaStreamTrackProcessor` și canvas a efectuat 3.775 desenări în 62,9 s, la 60/s și P99 de 38,2 ms între apeluri. Desenarea măsurată aici precede compoziția și afișarea. Detectorul X11 a găsit o singură reacție la pragul comun în această scenă, deci varianta nu are o comparație validă pentru latența de prezentare și nu a intrat în player.

### 27 noiembrie · Sender WebRTC direct în LAN

Opțiunea QA `PCG_V2_WINDOWS_PILOT_DIRECT_SENDER=1` înlocuiește `whipclientsink` cu legătura nativă NVENC → parser → `rtph264pay` → `webrtcbin`. Elimină coada externă H.264 și puntea internă a sink-ului. Pad-urile RTP, DTLS/SRTP și SCTP rămân în GStreamer. Agentul Windows schimbă o singură ofertă SDP prin endpointul existent al lease-ului și așteaptă răspunsul validat de controller. Derivarea permisiunii UDP și revocarea folosesc aceleași verificări. Varianta este limitată la DXGI video-only prin LAN, 5 Mbps și FEC 10%. `rtpgccbwe` și TWCC rămân active, iar probele nu aruncă cadre H.264 encodate. Senderul WHIP rămâne implicit. [API GStreamer webrtcbin](https://gstreamer.freedesktop.org/documentation/webrtc/)

În testul Chrome vizibil pe Rig 1, senderul direct a livrat 59,8 FPS la decodor și 48,7 FPS la prezentare estimată. Detectorul X11 a asociat 30/32 mișcări, cu mediană 147,0 ms și P95 169,1 ms. Traseul intern a corelat 16 comenzi cu cadrul de reacție și a măsurat 123,6 ms mediană. Vechimea cadrului de la selecție la ieșirea markerului din pacer a fost 22,9 ms mediană și 40,6 ms P95. GCC a estimat până la plafonul de 6,25 Mbps, iar FEC înainte de RED a reprezentat 9,09% din pachete.

În fereastra separată de trasare a referinței WHIP, Chrome a înregistrat 301 cadre ajunse la coada de prezentare, 267 schimbări ale cadrului curent și 266 notificări de prezentare. Contorul de decodare WebRTC a rămas în jur de 60 FPS. Trasa localizează pierderea după decodare, în selecția de prezentare, pentru receptorul Xorg QA. Niciunul dintre cele 600 de eșantioane NVDEC nu a avut activitate. Contorul grafic `video_decode=enabled` și evenimentele de resurse grafice nu certifică decodare pe GPU. [Compositorul Chromium](https://chromium.googlesource.com/chromium/src/%2B/23b92a575911f17bd3f6725c1263200226587d01/third_party/blink/renderer/modules/mediastream/web_media_player_ms_compositor.cc)

| Măsurătoare LAN | Sunshine / Moonlight | WHIP | webrtcbin direct |
| --- | ---: | ---: | ---: |
| Reacție X11 mediană / P95, ms | 62,7 / 255,2 | 178,9 / 194,9 | 147,0 / 169,1 |
| Reacții detectate din 32 | 28 | 31 | 30 |
| Reacție corelată în Chrome mediană / P95, ms | — | 148,4 / 168,1 | 123,6 / 147,5 |
| Decodare / prezentare estimată, FPS | 59,3 / 59,3 | 59,8 / 51,7 | 59,8 / 48,7 |
| Abandonuri ale elementului video în 20 s | — | 169 | 216 |
| Selecție → marker la ieșirea pacerului, mediană / P95, ms | — | 45,7 / 61,5 | 22,9 / 40,6 |
| Interval între markerii la egress fizic, P99, ms | — | 48,5 | 45,4 |

Tabelul Sunshine folosește proba cu reacții detectabile. Relansarea ulterioară a confirmat VDPAU și 58,3 FPS decodate și randate, dar mișcările nu au produs reacții detectabile în zona urmărită. P95 X11 al referinței este sensibil la animațiile scenei și la pragul detectorului. Cele 16 perechi asociate individual în fiecare variantă WebRTC folosesc un estimator diferit de X11 și sunt analizate separat. Probele WebRTC de 20 s au raportat zero freeze-uri. Stabilitatea pe sesiuni lungi și ținta sub 100 ms rămân deschise.

O probă separată a folosit `WebRTC-ForcePlayoutDelay` exclusiv în profilul Chrome QA, cu interval cerut de 0–30 ms și același sender direct. A obținut 117,2 ms mediană și 132,8 ms P95 pe 16 cadre de reacție asociate, 54,4 FPS prezentați și 112 abandonuri într-o fereastră de 20 s. Recepție completă → prezentare a scăzut de la 44,1 la 36,9 ms pe cadrele de reacție. Detectorul X11 a validat numai două mișcări în această probă. Flagul este o probă pentru politica de prezentare și nu este activat în pilot. [Implementarea experimentului în libwebrtc](https://webrtc.googlesource.com/src.git/+/refs/heads/main/video/rtp_video_stream_receiver2.cc)

### 27 noiembrie · Receptor LAN nativ cu NVDEC

Receptorul de diagnostic folosește semnalizarea autentificată și aceeași permisiune UDP per generație. Pe Rig 1, GStreamer 1.24 negociază H.264, RED/RTX, transport-cc și DataChannel. Receptorul păstrează heartbeat-ul canalului fiabil necesar acceptării mișcărilor. Pipeline-ul NVDEC → GLMemory → OpenGL are o coadă de un cadru după decodare. Pachetele H.264 și cadrele de referință rămân în pipeline-ul decodorului. Nu s-au instalat pachete la nivel de sistem. [Receptorul de diagnostic](scripts/qa-native-webrtc-receiver.py)

Transferul CUDA → CPU → X11 din prima implementare a produs backpressure și a redus ieșirea la aproximativ 20 FPS. Traseul OpenGL a livrat 58,95 FPS la sink, cu 5.076 cadre randate și zero abandonuri raportate în proba de 86 s. NVDEC a arătat activitate și caps-ul a confirmat GLMemory 1920×1080. Intrare → ieșire NVDEC a avut 2,69 ms mediană și 6,33 ms P95. Cadrul RTP asamblat → sink a avut 2,95 ms mediană și 6,51 ms P95. A fost emis feedback TWCC efectiv.

În proba Chrome standard cu același sender, 900 cadre raportate au avut 29,75 ms mediană de la ultimul pachet la trimiterea către compositor și 16 ms de acolo la prezentarea estimată. Procesarea decodorului a avut 8,1 ms pe acele cadre. Pasul RTP median între cadrele prezentate a fost 16,89 ms, cu P95 de 38,3 ms. Setarea Web API `jitterBufferTarget=0` a fost acceptată, iar durata efectivă pe interval a rămas 23,87 ms, față de 22,74 ms în fereastra Auto. Un target JavaScript rămâne limitat de politica internă a browserului. [Specificația WebRTC](https://www.w3.org/TR/webrtc/)

Varianta RTP de playout 0–30 ms a negociat extensia cu Chrome standard. Proba a raportat 56.610 scrieri la ieșirea packetizerului și a găsit zero valori ale extensiei pe interfața fizică între pachetele media / RED analizate. Scrierea la acea graniță nu a rezistat până la egress. Varianta a fost retrasă și setarea din browser a rămas Auto. [Extensia RTP de playout din libwebrtc](https://webrtc.googlesource.com/src/%2B/fd6f4b4e51a2ccb70751e29291a310fb29b228a4/docs/native-code/rtp-hdrext/playout-delay/README.md)

| Traseu | Reacție X11 mediană / P95, ms | Reacție corelată mediană / P95, ms | FPS prezentați sau randări la sink |
| --- | ---: | ---: | ---: |
| Sunshine + Moonlight | 62,7 / 255,2 (28/32) | — | 59,3 |
| Sender direct + GStreamer NVDEC/OpenGL | 115,2 / 380,6 (13/32) | 92,7 / 113,6 (24/24) | 59,0 |
| Sender direct + Chrome standard | 147,0 / 169,1 (30/32) | 123,6 / 147,5 (16/24) | 48,7 |
| Sender direct + Chrome cu playout 0–30 ms în QA | Seria X11 a avut două detectări | 117,2 / 132,8 (16/24) | 54,4 |

Reacția corelată nativă se oprește la intrarea în sink. Chrome raportează timpul estimat de prezentare. Proba X11 comună este sensibilă la animații și la contrastul scenei, în special la P95. Receptorul nativ a emis 5.297 rapoarte TWCC, a randat 5.049 cadre și a raportat zero abandonuri la sink. NVDEC pe GPU-ul QA a fost activ în 86 de eșantioane, cu maximum 11%. Pe cele 24 cadre de reacție, recepția completă → sink a avut 2,96 ms mediană. Recepția inputului în Windows → selecția cadrului a avut 52,38 ms și marker RTP → ieșire din pacer 22,14 ms pe aceleași cadre. Ambele intervale rămân relevante și cu un receptor rapid.

Senderul direct a fost validat și în Chrome standard vizibil pe MacBook, cu profil QA separat, fără flag de playout. ICE a selectat un candidat `srflx`, iar captura fizică a confirmat SRTP către portul UDP negociat, fără relay în această probă. Fereastra de 20 s a avut 59,91 FPS decodați, 52,98 FPS prezentați estimativ, 162 abandonuri ale elementului video și zero freeze-uri. RTT-ul median a fost de 9 ms. Decodarea raportată a durat 2,41 ms și trasa a confirmat decoderul prin serviciul Mojo. Telemetria accesibilă nu a identificat numele decoderului platformei și nu dovedește activitatea hardware VideoToolbox. Cele patru comenzi din proba Mac nu au produs o potrivire completă a cadrului de reacție. Ținta WAN sub 100 ms rămâne nevalidată. Ruta directă pentru acest sender cere opt-in QA și STUN explicit. Profilul implicit al pilotului și fallback-ul UDP relay rămân disponibile.

### 27 noiembrie · Separarea reacției Windows și a așteptării în pacer

Analizorul asociază acum recepția DataChannel, apelul de pointer, cadrul DXGI, selecția și markerul RTP pe aceeași comandă. Pentru cele 24 de comenzi LAN cu receptorul nativ, recepție → dequeue a avut 0,93 ms mediană și 4,12 ms P95. Dequeue → începutul etapei de injectare a avut 0,80 / 4,63 ms, iar parsarea JSON din acest interval 0,28 / 0,75 ms. Apelul de pointer care include SendInput a avut 1,42 / 4,57 ms. Recepție → finalul etapei de injectare a avut 5,75 / 15,45 ms.

Finalul injectării → livrarea cadrului de reacție de către DXGI a avut 44,13 ms mediană și 58,18 ms P95. Acest interval include reacția jocului, livrarea prin captură și pragul detectorului. Proba nu vede independent primul cadru randat de GTA sau o reacție capturată la 120 Hz și omisă de selecție. Pe cadrul care a trecut selecția, livrare DXGI → ieșire videorate a avut 0,09 / 0,46 ms. Referința Sunshine de 62,7 ms folosește detectorul X11. Lipsesc timestamp-uri de reacție Windows comparabile pentru aceeași comandă.

Pe aceleași 24 de cadre, packetizer → intrare GCC a avut 3,44 ms mediană și 6,88 ms P95, iar intrare → ieșire GCC a avut 18,12 / 28,04 ms. Selecție → marker la ieșirea pacerului a avut 20,78 ms mediană și 40,28 ms P95 pe 5.191 cadre. Sunshine calculează momentele de expedire pornind de la cadrul curent și păstrează ritmul la trecerea dintre cadre. [Sunshine, stream.cpp](https://github.com/LizardByte/Sunshine/blob/v2026.914.233613/src/stream.cpp)

Patch-ul QA [gcc-pacing-1ms.patch](guest/windows/qa-patches/gcc-pacing-1ms.patch) se aplică la gst-plugins-rs `5d373ca68`. Într-o copie de test a pluginului `gst-plugin-rtp`, variabila de proces `PCG_QA_GCC_PACING_1MS=1` selectează tick-uri de 1 ms pe un program monoton și limitează creditul acumulat la un MTU RTP. Estimarea GCC, gruparea TWCC, ordinea FIFO și mecanismul de recuperare a cozii rămân cele existente. Programarea este la nivel de pacer, cu timpi mai fini pentru pachetele cadrului, fără prioritizare după termenul individual al cadrului. Patch-ul a trecut verificarea de aplicare pe sursa fixată. Compilarea pentru Windows și comparația live rămân deschise. [Sursa GCC](https://github.com/GStreamer/gst-plugins-rs/blob/5d373ca68/net/rtp/src/gcc/imp.rs)

### 27 noiembrie · MacBook Chrome standard, 620 s prin UDP direct

Profilul privat video-only la 1080p60 a rulat 620,02 s în Chrome vizibil și fullscreen, cu mișcarea camerei în GTA. Toate cele 125 de eșantioane au menținut aceeași pereche ICE și aceeași rută directă. Mediana intervalelor de 5 s a fost 59,98 FPS decodate și 55,00 FPS predate pentru prezentare estimată. Chrome a raportat 3.525 abandonuri la nivelul elementului video și 11 freeze-uri, cu 4,53 s cumulate. RTT a fost 11 ms mediană și 82 ms P95. Recepție completă → prezentare estimată a avut 42,9 ms mediană și 69,2 ms P95 pe eșantionarea rară. Jitter buffer video a avut 23,59 ms mediană din diferențele contoarelor, cu mediana pe minut de 35,10 ms la început și 24,47 ms în ultimul minut complet.

Pe interfața Rig 2, 147,7 s ale fluxului fizic au avut 5,52 Mbps IPv4 și 8.827 markeri video. Primul pachet → marker a avut 3,70 / 15,71 / 27,01 ms la P50/P95/P99. Intervalul dintre markeri a avut 16,52 / 34,25 / 41,11 ms. Aceste intervale sunt măsurate înaintea clientului și diferă de timpul de rezidență din pacer.

Comparația în Chrome standard Auto → `jitterBufferTarget=0` → Auto a dat 54,20 → 52,63 → 55,09 FPS la prezentare estimată și 41,90 → 42,25 → 39,15 ms de la recepție la prezentare estimată. RTT-ul median pe ferestre a variat între 8 și 13 ms. Beneficiul nu s-a confirmat și setarea a revenit la Auto. [Contoare WebRTC și limitele jitter buffer-ului](https://chromium.googlesource.com/external/webrtc/+/master/video/g3doc/stats.md)

Contoarele au trecut de zece minute, iar playerul a închis sesiunea și a revenit în catalog. Bufferul de trasare Windows a păstrat 300 recepții, toate ulterioare celor 24 de comenzi de la sfârșitul probei, așa că latența inputului nu a putut fi extrasă din această rulare. Instrumentarea păstrează de acum 2.048 recepții și 65.536 evenimente media pentru senderul direct QA. Adaugă timestamp-uri monotone la intrarea în mailbox și în jurul apelului SendInput pentru gesturile corelate.

Reluarea WAN pe același MacBook, cu retenția mărită și instrumentarea nouă, a corelat toate cele 24 de comenzi cu cadre de reacție locale. Chrome a predat 21 dintre aceste cadre pentru prezentare. Eveniment → prezentare estimată a avut 144,4 ms mediană, 222,8 ms P95 și 237,5 ms maxim. Pentru cele 21 de cadre, recepție input → selecție Windows a avut 50,31 ms mediană, marker RTP → ieșire GCC 24,10 ms, recepție completă → prezentare Chrome 41,20 ms. Intervalul browser → Windows a avut o mediană între limitele monotone de 2,65 și 8,18 ms, iar ieșire GCC → recepție completă între 1,52 și 7,48 ms pe cadrele cu timestamp browser. Medianele etapelor sunt calculate separat.

Pe cele 24 de evenimente, recepție DataChannel → mailbox a avut 0,02 / 0,04 ms la mediană/P95, mailbox → dequeue 0,85 / 10,87 ms și apelul SendInput 1,64 / 3,54 ms. SendInput return → reacție capturată a avut 41,72 / 53,33 ms, iar DXGI → selecție pe cadrul detectat 0,07 / 0,27 ms. Marker → intrare GCC a avut 3,05 / 6,71 ms și rezidența markerului în GCC 18,69 / 33,65 ms. Rezultatul WAN de sub 100 ms și validarea comparativă a noului pacer rămân deschise.

### 27 noiembrie · Pacer GCC de 1 ms, build Windows și comparație LAN

Pluginul `rtpgccbwe` instalat declară `0.15.4-5d373ca68`. Am aplicat patch-ul pe sursa arhivată pentru acel commit și am compilat `gstrsrtp.dll` pentru Windows x64 cu Rust 1.92 și bibliotecile de import din instalarea GStreamer 1.28.9 a VM-ului. Hash-ul DLL QA este `04781570df91210e4b2179518a7e736f8e92e3c8cbe59e012f519a5aa3d9738b`. Windows a confirmat încărcarea din directorul QA separat. Opțiunea QA verifică numele fișierului încărcat folosind o înregistrare GStreamer per proces. Pilotul implicit folosește în continuare fișierul original.

Comparația LAN pe Rig 1 a păstrat 1080p60, 5 Mbps, FEC 10%, DataChannel și plafonul GCC de 6,25 Mbps. Vechimea fizică a fost estimată prin legarea markerului RTP la cadrul selectat și calibrarea ceasului Rig 2 în intervalul cerere/răspuns al lease-ului. Timpii CPU exprimă procentul echivalent pe un singur nucleu.

| LAN | Original | Patch de 1 ms |
| --- | ---: | ---: |
| Rezidență marker în GCC, mediană / P95 | 19,86 / 29,91 ms | 53,90 / 102,84 ms |
| Cadrul selectat → marker pe interfața fizică, mediană încadrată | 20,68–23,28 ms | 52,61–55,17 ms |
| Interval între markeri fizici, P99 | 42,81 ms | 59,75 ms |
| Coada GCC eșantionată, mediană | 8.330 B | 25.168 B |
| Trafic IPv4 la interfață | 5,06 Mbps | 5,17 Mbps |
| CPU sender | 75,75% | 77,14% |
| FPS predate spre prezentare, mediană | 50,2 | 50,8 |
| Pierderi și freeze-uri în fereastra de 25 s | 0 / 0 | 0 / 0 |

Fiecare variantă a asociat în Windows 40 din 40 de comenzi cu un cadru de reacție. Pentru primul cadru local exact, Chrome a confirmat 15 prezentări pe original și 21 cu patch-ul. Pe acele submulțimi, medianele au fost 142,8 și 176,2 ms. Diferența de vechime și de rezidență în pacer apare înainte de Chrome și se măsoară pe mii de markeri. Patch-ul de 1 ms rămâne dezactivat.

În seria LAN, de la recepția completă până la predarea către compositor au trecut median 33,3 ms cu originalul și 32,8 ms cu patch-ul. Predare → prezentare estimată a mai durat aproximativ 16 ms. Am observat și callbackuri lipsă față de contorul Chrome: 71 și 91 în ferestrele comparate. Absența unui callback pentru un RTP timestamp nu dovedește singură că acel cadru a fost abandonat. Pierderea de cadre între decodare și prezentare rămâne vizibilă și în contoarele elementului video.

Pe MacBook, proba WAN scurtă cu originalul a corelat 40 de comenzi în Windows, 35 inclusiv cu prezentarea primului cadru local. Mediana și P95 au fost 167,1 și 231,4 ms. Dacă primul cadru lipsea, trasarea unui cadru ulterior care îndeplinea același prag vizual a asociat încă patru comenzi, cu 171,3 ms mediană și 238,9 ms P95 pentru 39 de reacții. Cele două probe WAN cu DLL-ul QA au eșuat înaintea unei sesiuni media. Prima a rămas în ICE checking, iar relansarea a înregistrat timeout la verificarea lease-ului local. Aceste erori nu sunt măsurători ale performanței pacerului.

Citirea configurației active a confirmat Titan Virtual Display Studio la 1920×1080 și **60 Hz**. 120/1 este rata solicitată sursei DXGI în pipeline. Setările GTA au avut VSync 0, FrameLimit 0 și ReflexMode 0. În captura WAN originală, intervalele între bufferele sondei DXGI au avut 7,51 ms mediană și 25,48 ms P99, iar după selecție 16,63 și 34,48 ms. O reanaliză pe aceleași 40 de impulsuri a găsit același prim cadru de schimbare la pragurile 1, 2 și 3 între cadre consecutive, cu 46,96 ms mediană de la returul SendInput până la eșantion. Pragurile nu au fost depășite în ferestrele de control imediat înaintea injectării. Testul separă efectul pragului la rezoluția sondei existente. Nu separă momentul randării GTA de timpul până la livrarea acelui cadru prin DXGI și nu produce o măsurătoare Sunshine cu același detector.

În fereastra Chrome MacBook de 4,5 s, trasa a numărat 271 de ieșiri ale decodorului Mojo, 271 intrări în compositor și 250 notificări de prezentare. Codul Chromium folosește intervale de deadline pentru alegerea cadrelor. Lipsa unui callback pentru un anumit RTP timestamp nu dovedește singură un deadline ratat, iar datele actuale nu identifică motivul individual al fiecărei eliminări. [Selecția cadrelor în Chromium](https://chromium.googlesource.com/chromium/src/+/d9d917c05c2a781d58ec15e3182e1dbd24c6530c/third_party/blink/renderer/modules/mediastream/webmediaplayer_ms_compositor.cc)

Proba de stabilitate cu binarul original a transmis 620,01 s în Chrome vizibil prin aceeași pereche ICE directă. Mediana pe intervalele de 5 s a fost 57,9 FPS decodate și 54,06 FPS estimate la prezentare. Chrome a raportat 599 pachete pierdute, 158 NACK și 32 freeze-uri (9,275 s). În al cincilea minut, jitter buffer-ul efectiv a crescut de la 29,04 la 88,93 ms, ținta de la 32,29 la 41,34 ms, timpul raportat de decodare de la 3,58 la 14,16 ms și recepție → prezentare estimată de la 45,10 la 154,35 ms. Nu s-a schimbat perechea ICE. În ferestrele fizice capturate la început și spre final, P99 între markeri a fost 47,29 și 44,82 ms. Captura fizică nu acoperă exact momentul tranziției. Datele arată că degradarea a persistat la receptor chiar și când cadența fizică nu era mai slabă. Chrome nu a raportat identitatea decodorului, astfel că o schimbare hardware → software rămâne neconfirmată.

Sesiunea media a depășit zece minute. Seria de comenzi de la final a fost întreruptă de pierderea pointer lock și nu este folosită pentru statistici E2E. Proba WAN scurtă rămâne referința de 35 de potriviri exacte și 39 de reacții prezentate cu continuarea vizuală verificată.

În captura fizică târzie, 5.301 markeri au fost asociați cu selecția Windows. Vechimea mediană până la ieșirea pe Rig 2 a fost încadrată la 19,56–22,18 ms, iar P95 la 36,70–39,38 ms. DLL-ul experimental a fost retras din directorul de activare QA. `gst-inspect` a confirmat din nou fișierul original și versiunea `0.15.4-5d373ca68`.

### 28 noiembrie · GOLDEN PERFORMANCE și revenirea controlului

Am fixat senderul direct video-only și opțiunile din referința WAN în profilul privat [GOLDEN PERFORMANCE](docs/WINDOWS_PILOT_GOLDEN_PERFORMANCE.md). Snapshotul este `17f23770b3a11ad654333647334eda3e86d53d22`. Sunetul sincronizat rămâne pe profil separat. Confirmarea primului input neutru procesat în Windows a permis reluarea Story Mode prin Backspace și mișcarea camerei prin mouse relativ, pe Rig 1.

Proba LAN de 633,261 s în prolog a măsurat 36,75 FPS decodate, 30,69 FPS estimate la prezentare și 40 freeze-uri noi. Diferența față de rezultatele de pe MacBook din 27 noiembrie rămâne deschisă. Trasa a identificat o cădere de la 59,99 buffere/s după selecție la 36,93/s înainte de NVENC, plus timp ridicat între markerii de intrare și ieșire ai pacerului. Continuăm recuperarea pe aceeași referință. Autentificarea SSH QA pe MacBook nu a reușit.

### 28 noiembrie · Recuperarea cadenței native a GTA

Pe aceeași VM, GTA a repetat 44–47 Present/s înainte de intervenție. Profilarea KVM a localizat cele mai multe fault-uri de virtualizare pe pagina HPET. Cu HPET păstrat pentru boot și ceasurile sintetice Hyper-V active, Windows a trecut de la QPC 100 la 10 MHz. Prologul a măsurat 156,81 Present/s nativ și captura 59,22 cadre distincte/s. Într-o sesiune browser de 635,62 s cu mișcare în Story Mode, Rig 1 a măsurat 59,98 FPS decodate, 56,29 FPS estimate la prezentare și zero freeze-uri. Schimbarea este salvată numai pentru seat-ul Windows QA pe Rig 2. [Auditul nativ și validarea LAN](docs/WINDOWS_PILOT_ENGINEERING_AUDIT.md)

## 3 decembrie · CS2 pe toate plăcile Rig 2

CS2 poate fi ales acum pe `01`, `81`, `82`, `c1` și `c2`. S-a păstrat
allowlistul de cont existent, dar s-a eliminat constrângerea exclusivă pe C2 din
catalog, worker și gardul PostgreSQL. Alegerea automată distribuie cererea între
sloturile eligibile; alegerea explicită acceptă oricare dintre cele cinci.

Toate worker-ele rulează pachetul `/opt/cloudgaming-rig2-cs2-current`, montarea
read-only `cs2-27045800.qcow2` și același profil criptat per cont ca GTA.
`profiles/<account>/session.qcow2`, TPM, bibliotecile GTA/CS2 și discul Windows
nu au fost recreate. Workerii tolerează acum un HTTP 502 tranzitoriu fără să se
oprească, iar systemd îi repornește la eșec. Backupul complet este în
`/var/backups/pcg-cs2-all-rig2.20261203`.

Nouă teste CS2, două teste de integrare Windows pe PostgreSQL izolat și 14 teste
Node au trecut. Proba rămasă este din browserul real, pe o placă diferită de C2,
cu autentificarea Steam existentă și input în meci.

## 3 decembrie · Reparația pornirii CS2

Pornirea CS2 consuma aproximativ 122 s în `RunningInstallScript` deoarece
Steam cerea elevare pentru Visual C++ 2019 și DirectX Jun2010. Captura
Process Monitor a confirmat că serviciul Steam funcționa, dar Steam genera
`runasadmin.vdf` pentru aceste precondiții lipsă. Instalarea lor ca SYSTEM și
înregistrarea cheilor de finalizare în ambele view-uri de registry au eliminat
promptul UAC.

`Prepare-SteamCommonRedist.ps1` validează semnăturile Microsoft, rulează
instalerele silențios și scrie cheile numai după reușită. Pe VM-ul QA,
`RunningInstallScript` a scăzut sub o secundă, iar procesul CS2 a apărut în
1,7–5,6 s fără `consent.exe`. Zece relansări consecutive au trecut în
1,9–2,8 s, inclusiv după reboot. Suita Windows a avut 55 teste trecute, zero
eșecuri și opt omise fără PostgreSQL izolat.

Release-ul live este `/opt/cloudgaming-rig2-cs2-redist-20261203T2045Z`; ambele
symlink-uri CS2 indică acum această versiune. Cele cinci worker-e sunt active,
`ready` și fără restarturi. Rollback: repointarea symlink-urilor către
`/opt/cloudgaming-rig2-cs2-all-gpus-20261203` și restarea celor cinci unități.

## 3 decembrie · Cinci VM-uri Windows permanente pe Rig 2

Sloturile `01`, `81`, `82`, `c1` și `c2` rulează acum câte o VM Windows
permanentă, fiecare cu GPU-ul ei trecut prin VFIO. Unitățile
`pcg-v2-windows-catalog@warm{01,81,82,c1,c2}.service` sunt active și activate la
boot. Unitățile on-demand corespunzătoare au fost oprite și dezactivate, astfel
încât după reboot nu mai pornesc două worker-e pentru aceeași placă.

Configurațiile sunt generate de
[`scripts/install-warm-catalog-configs.py`](scripts/install-warm-catalog-configs.py)
în `/etc/pcg-windows-catalog-warm*.json`, cu permisiuni `0600`. Fiecare VM are
identitate de mașină stabilă, un cont Windows separat pentru miner și atașează
profilul portabil numai în timpul lease-ului clientului. La eliberare, jocul și
Steam se închid, profilul și discul jocului se detașează, iar minerul revine în
contul idle.

Toate cele cinci profiluri de disc au trecut proba directă în guest:

- CS2: disc USB, GPT, două partiții și volum `CS2-Library` NTFS, inclusiv prin
  overlay-ul privat scriibil;
- GTA Enhanced: disc USB read-only, GPT, două partiții, pe toate cele cinci
  plăci;
- Pearl: câte un share proaspăt acceptat în fiecare guest înainte ca worker-ul
  să se declare `ready`.

Release-ul warm este `/opt/cloudgaming-rig2-cs2-warm-20261204T090137Z`, expus
prin `/opt/cloudgaming-rig2-cs2-warm-current`. Suita Windows a avut 58 teste
trecute, zero eșecuri și opt omise fără PostgreSQL izolat. `git diff --check`
este curat.

Consumul măsurat cu toate cele cinci VM-uri pornite a fost de aproximativ
86 GiB RAM utilizată și 39 GiB disponibilă. Fiecare VM are 16 GiB. Cele cinci
overlay-uri Windows active ocupă aproximativ 2,4 GB; profilele portabile pentru
conturile 1 și 157 ocupă aproximativ 6,3 GB. Imaginile golden și jocurile sunt
partajate read-only, nu copiate per VM.

Două defecte au fost găsite și reparate în timpul rollout-ului:

1. Windows nu expune serialul USB configurat; librăria CS2 se identifică acum
   prin model, magistrală USB și eticheta `CS2-Library`, nu prin serial;
2. `blockdev-add` trimitea `backing: null` pentru overlay-ul CS2, ceea ce făcea
   discul să apară `RAW` în Windows. Lanțul de backing este păstrat și un test
   de regresie îl protejează.

Configurațiile Pearl foloseau inițial același worker pentru toate cele cinci
guest-uri. Pool-ul poate reasigna taskul între conexiuni cu aceeași identitate,
iar `c2` nu a primit share în fereastra de admitere. Fiecare config are acum
workerul propriu: `rig2-01-windows`, `rig2-81-windows`, `rig2-82-windows`,
`rig2-c1-windows` și `rig2-c2-windows`. Toate cele cinci au confirmat din nou
`MINER_SHARE_ACCEPTED`. Backupul configurărilor Pearl este în
`/var/backups/pcg-warm-miner-configs-20261203T2352Z`.

Pentru reluările aceluiași VM, scripturile oaspete sunt încărcate o singură dată
și identificate printr-un manifest SHA-256. Precondițiile Steam sunt marcate
după prima verificare în overlay-ul de sistem. Discurile USB hotplug folosesc
politica Windows `OnlineAll`; ejectarea încearcă offline, apoi confirmă prin QMP
și printr-o citire ulterioară în guest că discul a dispărut. Aceste măsuri reduc
șansa unui cleanup blocat și evită rescanarea acelorași scripturi.

Până la o autentificare Steam reușită, sesiunea CS2 se oprește controlat după
fereastra oficială de login. Profilul portabil conține `loginusers.vdf`, dar nu
conține niciun fișier `ssfn*`; Steam raportează `U:1:0`. Este necesară o singură
autentificare prin fluxul existent **Conectează Steam**, după care tokenul
persistent intră în profilul contului. Din acest motiv nu se poate încă afirma
că intrarea completă în CS2 este sub 90 s. Pe canary, request →
`PREPARING_STREAM` a durat 91,7 s la prima sesiune după reboot și 66,0 s la
reluare. A doua rulare a avut `guest=22,36 s` din care montarea CS2 a fost
10,64 s și pornirea Steam 6,30 s. Autentificarea a oprit sesiunea înainte de
lansarea jocului; după login, cei aproximativ 24 s rămași până la 90 s trebuie
confirmați cu primul cadru real în browser.

Prima probă reală din 4 decembrie a găsit o eroare de rutare după
autentificare: lease-ul CS2 a lansat CS2, dar senderul returnat către observator
își pierdea `app_id=730` și revenea implicit la GTA. Worker-ul a așteptat apoi
fereastra GTA până la timeout. `WindowsWarmLease.prepare()` păstrează acum
AppID-ul, iar testul de regresie îl verifică. După rollout, toate cele cinci
sloturi rulează release-ul corectat, sunt `ready` și au profilurile detachate în
starea `idle`.

Aceeași probă a scos în evidență două probleme de input. Intrarea în fullscreen
era cerută după pointer lock, iar unele browsere abandonau lock-ul în timpul
tranziției; fullscreen-ul este acum solicitat primul, iar pointer lock-ul este
reîncercat după tranziție. Clickurile de gameplay nu mai sunt aruncate când
DataChannel-ul de control are câteva sute de octeți în buffer. În guest,
apăsarea și eliberarea sunt separate de cel puțin 35 ms, ca CEF-ul Steam și
meniurile CS2 să proceseze clickul. Testele playerului au trecut 13/13, iar
suita Windows a trecut 58/58, cu opt teste omise fără PostgreSQL izolat.

Autentificarea Steam s-a finalizat în profilul portabil al contului 1.
`loginusers.vdf` are `AutoLogin=1`, `config.vdf` conține contul, iar fișierul
Windows Credentials din profil a fost actualizat în timpul loginului. Steam
modern nu păstrează neapărat credentiala în fișiere `ssfn*`; absența lor nu
înseamnă pierderea sesiunii. Profilul complet este detașat după oprirea Steam,
deci tokenul rămâne în același volum criptat per cont.

Probele următoare au arătat că Steam primea `cached creds not available`.
Cauza era rotirea parolei Windows a lui `pcg-client` la fiecare înrolare:
credentiala Steam este protejată prin Windows Credential Manager/DPAPI cu acea
parolă. Fiecare VM crea astfel o cheie diferită, iar mutarea profilului între
plăci sau următorul lease invalida tokenul. Parola tehnică este acum stabilă per
cont și păstrată root-only lângă profilul portabil. Înainte de atașarea
profilului, toate VM-urile primesc aceeași parolă și secretul portabil LSA;
Steam pornește apoi cu JWT-ul persistent. Sincronizarea a fost verificată pe
toate cele cinci VM-uri, cu același hash al secretului LSA. Backupul credentialei
tehnice este în `/var/backups/pcg-portable-credentials-20261204T0915Z`.

Rollback: oprirea unităților `warm*`, reactivarea și pornirea unităților
on-demand, care folosesc `/opt/cloudgaming-rig2-cs2-current`. Release-ul warm
`20261203T2130Z` rămâne numai pentru diagnostic și nu este o revenire funcțională,
deoarece nu conține cele două reparații de storage. Backupurile configurărilor și
stării de recuperare sunt în `/var/backups/pcg-warm-configs-20261203T2335Z` și
`/var/backups/pcg-warm-c2-20261203T2315Z`. După un restart simultan care a lăsat
jurnale VFIO fără QEMU activ, cele patru plăci au fost recuperate și CDI a fost
regenerat; backupurile acelei operații sunt în
`/var/backups/pcg-warm-recovery-20261204T0053Z`.

## 4 decembrie · rollout final Windows pe 19 plăci

Cele patru riguri expun acum simultan toate cele 19 GPU-uri Windows. Catalogul
autentificat a returnat 19 sloturi `READY` pentru GTA V Enhanced
(`3240220/25971420`) și aceleași 19 sloturi `READY` pentru CS2
(`730/27045800`). Toate cele 19 rânduri din `windows_catalog_slots` erau `idle`,
cu ambele AppID-uri, heartbeat de 0-2 secunde și zero sesiuni active.

Release-ul comun curent pe Rig 1-4 este
`/opt/cloudgaming-windows-all-20261204T1441Z`. Worker-ele au pornit cele 19 VM-uri
permanente: 4 pe Rig 1, câte 5 pe Rig 2, Rig 3 și Rig 4. Pe fiecare guest,
verificarea Pearl a raportat `MINER_SHARE_ACCEPTED`, iar cheile Valve pentru
VC++ 2019 x86/x64 și DirectX Jun2010 au fost confirmate în ambele view-uri ale
registry-ului.

CS2 a fost probat end-to-end în Chrome cu H.264 pe Rig 4, placa `41`: sesiunea
`3e64099f-8b8a-49bf-b0ca-2fde9850e23b` a ajuns `READY`, cu ofertă și răspuns
WebRTC și `observed_frame=true`. GTA a fost retestat pe Rig 1, placa `17`:
sesiunea `60794a9d-8bf9-46a4-96b8-9ee348cd8b66` a livrat primul cadru în
browser după 35,7 secunde în generația de joc. Ambele sesiuni au revenit la
cleanup, iar sloturile au fost re-admise numai după un share Pearl nou.

Pachetul runtime include copiile oficiale verificate ale
`VC_redist.x86.exe`, `VC_redist.x64.exe` și `directx_Jun2010_redist.exe` sub
`windows-redist/` și le instalează în bootstrap-ul Windows. Scriptul Pearl
limitează verificarea share-ului la coada logului și memorează ACK-ul pozitiv,
astfel încât logurile mari să nu mai blocheze QGA. Testele Windows și CS2 au
trecut 28/28, cu un test PostgreSQL omis în absența bazei izolate.

Pe Rig 1, Rig 3 și Rig 4, inventarul activ conține numai
`windows-client-26100.qcow2`, `gta-enhanced-25971420-native.qcow2` și
`cs2-27045800.qcow2`; directoarele vechilor jocuri Linux nu mai există.
Rig 4 are cinci servicii active, cinci QEMU-uri, zero restarturi și zero unități
Windows eșuate; cu toate cele cinci VM-uri pornite avea aproximativ 44 GiB RAM
și 1,53 TB spațiu liber. Release-urile anterioare rămân în `/opt` pentru rollback.
