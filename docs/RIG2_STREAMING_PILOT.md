# Pilot desktop, Sunshine și Moonlight pe rig-ul 2

## Pornire automată verificată

Domeniul transient a pornit cu jurnal serial în fișier, fără `virsh --console` și fără resume manual. Jurnalul `/var/tmp/private-cloud-gaming-pci.Cdjh91TY` conține RTX 4090, driver 580.178.04, Vulkan și `GAMING_PCI_PROBE_OK` după codarea NVENC, urmate de oprirea guestului din Ubuntu. Ambele funcții PCI au revenit la host și Pearl c1 a repornit. Editarea concurrentă a scriptului în timpul probei a întrerupt verificarea shell de după marker. Dovezile provin din serial și starea reală host. Rulările următoare folosesc un snapshot al scriptului.

## Rezultatul verificării FLR

Metoda de resetare este o configurație separată de declanșarea unui reset. Sysfs `reset_method` controlează metodele acceptate și ordinea lor. Scriptul selectează FLR doar pentru c1:00.0, dacă lista conține FLR. Prima restaurare a listei `flr bus` a întors EINVAL după revenirea din VFIO. Nu am identificat din jurnal cauza exactă pentru care kernelul a respins metoda bus. Kernelul raportează `flr`, iar a doua probă a pornit și a recuperat hardware-ul cu această setare. Nu este necesar să activăm resetul de bus sau să schimbăm driverul pentru a elimina avertismentul. [ABI kernel PCI](https://www.kernel.org/doc/Documentation/ABI/testing/sysfs-bus-pci)

## Topologia propusă pentru testul conectat

- Libvirt user networking cu SLIRP, fără bridge host, DHCP de host, publicare de porturi sau schimbări SSH/Tailscale pe rig. Domeniul primește un UID dedicat pentru QEMU. Generatorul produce XML și reguli nftables strict pentru UID-ul respectiv, care blochează adresele private, link-local, locale hostului și IPv6. Partea de rețea nu se aplică în timpul probei desktop offline. Domeniul trebuie să pornească numai după verificarea regulilor de egress și a UID-ului. Guestul are nevoie de DNS public, deoarece resolverul loopback al hostului rămâne inaccesibil. [Libvirt domain XML](https://www.libvirt.org/formatdomain.html#userspace-slirp-stack)
- `guest/prepare-tailnet.sh` instalează în guest pachetul Tailscale furnizat și verificat prin SHA-256. Daemonul stochează identitatea numai în memorie, folosind `--state=mem:`. Userul autorizează conectarea din browser, fără chei în imagine, seed sau Git. Firewall-ul guestului acceptă porturile Sunshine de streaming și administrare numai din IPv4-ul Tailscale al MacBook-ului și respinge conexiunile noi inițiate de guest prin tailscale0. La oprire, rulează logout și verifică eliminarea dispozitivului. [Tailscale ephemeral nodes](https://tailscale.com/docs/features/ephemeral-nodes)
- `guest/publish-sunshine.sh` mută listenerul doar pe IP-ul Tailscale al guestului, după verificarea interfeței și a filtrelor. Guestul pornește Sunshine local pe loopback înaintea autorizării rețelei. Interfața de administrare trebuie să aibă credențiale per sesiune, create de utilizator și eliminate odată cu overlay-ul.

## Pașii pe Mac după ce guestul este pregătit

1. Instalează aplicația Moonlight pentru macOS și conectează Mac-ul la tailnet. Notează IPv4 Tailscale din aplicație sau prin `tailscale ip -4`. [Descărcare Moonlight](https://moonlight-stream.org/)
2. Deschide în browser linkul de autentificare Tailscale al guestului și aprobă dispozitivul efemer, când linkul este furnizat pentru sesiunea curentă.
3. Deschide pagina Sunshine `https://<IPv4-Tailscale-guest>:47990` și creează credențiale temporare. În Moonlight adaugă manual același IP și apasă pe dispozitiv pentru a obține PIN-ul. Introdu acel PIN în pagina Sunshine, apoi selectează **Desktop**. [Sunshine pairing](https://docs.lizardbyte.dev/projects/sunshine/v2026.516.143833/md_docs_2getting__started.html)
4. Setează Moonlight la 1920×1080, 60 FPS. Confirmă imaginea desktopului, mișcarea cursorului, tastarea și sunetul. Rulează Steam, autentifică-te manual, activează Steam Play și selectează Proton stabil. Instalează GTA V Legacy din Steam și intră în Story Mode. Repetă măsurătoarea la 2560×1440/60 după validarea modului 1080p și confirmarea rezoluției Xorg reale.
5. După test, închide sesiunea. Revocă identitatea, oprește guestul, verifică driverele PCI și acceptarea unui nou share Pearl înainte să marchezi GPU-ul disponibil.

Conectarea Moonlight și FPS-ul jocului se confirmă din client. Codec-ul NVENC, captura X11 locală și conținutul afișat pe Mac sunt probe distincte.

## Test pe desktop headless

În al doilea guest hardware, GNOME a deschis o sesiune Xorg utilizabilă, iar Sunshine a pornit automat pe loopback și a detectat NVENC. Monitorul forțat fără EDID s-a oprit la 1024×768, iar NVIDIA a respins adăugarea modului 1080p prin RandR cu BadMatch. Un EDID local generat cu moduri explicite a deblocat 1920×1080 la 60,00 Hz și 2560×1440 la 59,95 Hz. OpenGL și Vulkan au raportat RTX 4090. Capturi reale X11 au fost codate prin NVENC la ambele rezoluții. PipeWire a raportat Dummy Output, iar utilizatorul desktop avea acces în scriere la /dev/uinput. Aceste verificări locale nu confirmă redarea audio sau controlul din Moonlight. Logul serial `/var/tmp/private-cloud-gaming-pci.LvAmCTKx` conține markerul desktop și oprirea controlată. Testul a necesitat instalarea EDID în guestul deja pornit. Scriptul de provisioning îl generează acum înainte de GDM.

## Izolarea rețelei verificată pe rig

Un guest fără GPU a pornit cu UID-ul dedicat, a obținut DHCP prin SLIRP și a primit HTTP 302 prin TLS de la login.tailscale.com. Conexiunile de probă la dashboard prin gateway-ul SLIRP și la IP-ul Tailscale al rig-ului au eșuat. După o eroare cloud-init, am aplicat pașii în guest prin agent, am verificat daemonul Tailscale activ cu `--state=mem:`, starea `NeedsLogin`, lipsa fișierului `tailscaled.state` și filtrele configurate în guest. Proba s-a închis, iar tabelul nft dedicat și utilizatorul temporar au fost eliminați. Nu s-a înrolat niciun dispozitiv. Cloud-init păstrează acum stdout/stderr în jurnal și trimite numai markerii în serial, pentru a evita dependența de tty în timpul configurării.

## Execuția pilotului conectat

Runnerul pregătit reutilizează filtrele de rețea și handoff-ul c1. Ramura care le combină cu Sunshine este pregătită pentru următoarea fereastră, fără validare hardware end-to-end. După confirmarea utilizatorului că are Mac-ul și Moonlight disponibile:

```bash
cd ~/private-cloud-gaming
seed=$(./scripts/build-stream-seed.sh 100.103.226.64)
sudo bash scripts/rig2-network-smoke.sh --stream "$seed"
```

Din a doua sesiune administrativă, folosește numele domeniului afișat. Deschide URL-ul one-time afișat de Tailscale în browser pentru a autoriza guestul.

```bash
sudo python3 scripts/guest_exec.py "$domain" -- /usr/bin/tailscale up --accept-routes=false --accept-dns=false --ssh=false --hostname=pcgaming-rig2-stream --timeout=15s
sudo python3 scripts/guest_exec.py "$domain" -- /usr/local/bin/publish-sunshine.sh --inside-disposable-guest
```

Runnerul expiră înrolarea după opt minute de la bootstrap și oprește guestul înainte de a reda GPU-ul către Pearl. După publicarea Sunshine, watchdog-ul pilotului este de patru ore. Oprirea voluntară trebuie făcută mai devreme pentru a elibera GPU-ul la terminarea sesiunii.

```bash
sudo python3 scripts/guest_exec.py "$domain" -- /usr/bin/tailscale logout
sudo virsh -c qemu:///system shutdown "$domain"
```

După pilotul desktop offline, s-au confirmat share-uri noi pentru toate cele cinci containere. Doar containerul c1 a fost repornit.

## Prima sesiune conectată

Guestul cu RTX a pornit cu rețeaua izolată și Tailscale efemer. Sunshine a publicat listenerii exclusiv pe IPv4-ul guestului din tailnet. Web UI a fost accesat din Mac după adăugarea originii HTTPS exacte `https://<guest-ip>:47990` în opțiunea CSRF. Configurarea de publicare aplică acum automat această origine. Asocierea și imaginea din Moonlight se confirmă separat de accesul la web UI.
