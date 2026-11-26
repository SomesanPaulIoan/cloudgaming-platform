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
