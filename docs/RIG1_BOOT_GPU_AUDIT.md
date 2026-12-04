# Rig 1 · Audit GPU de boot

Faza A, 21 noiembrie 2026. Audit read-only prin SSH/Tailscale. Faza B așteaptă aprobarea operatorului și o cale de recuperare verificată local.

| Element | Observat pe host |
|---|---|
| Host | ASUS WS X299 PRO, Intel Core i9-10980XE, UEFI AMI 4803, Linux 6.8.0-147-generic |
| GPU de boot | RTX 4080 SUPER, `0000:65:00.0`, `10de:2702`, UUID `GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd`, `boot_vga=1`, driver `nvidia` |
| Funcție audio | `0000:65:00.1`, `10de:22bb`, driver `snd_hda_intel` |
| Grup IOMMU | 5, conține exact cele două funcții. IRQ remapping Intel DMAR activ. Ambele funcții au `driver_override=(null)`. |
| Reset | Funcția VGA expune `flr bus`. Funcția audio nu expune o metodă individuală în sysfs. Nu s-a executat reset. |
| Sibling GPUs | `17:00.0`, `b3:00.0`, `b4:00.0` au mineri individuali în execuție, la fel ca `65:00.0`. Adaptoarele Ethernet sunt pe `05:00.0` și `06:00.0`, pe alte căi PCI. |

## Cine folosește placa

- Kernelul a inițializat `simple-framebuffer.0`, `simpledrm` și `fbcon` la boot. NVIDIA a preluat apoi dispozitivul și jurnalul consemnează dezactivarea consolei VGA. La audit, `/proc/fb` era gol, sysfs nu avea dispozitiv EFI/simple-framebuffer activ și `vtcon0` era consola dummy. Hostul rulează deja headless după boot.
- `nvidia_drm` este încărcat cu `modeset=Y` și `fbdev=Y`. Placa are nodurile `card2` și `renderD129`, cu toți conectorii deconectați și lista DRM clients goală. Nu a apărut niciun proces Xorg, Xwayland ori compositor, iar display managerul este inactiv. Funcția audio are noduri ALSA fără clienți observați.
- NVIDIA SMI arată procesul CUDA al `pearl-gpu-65` pe UUID-ul exact. Același container cere un singur GPU prin UUID. `fuser` a identificat și descriptorul daemonului `nvidia-persistenced` pe `/dev/nvidia1`. Trebuie verificate din nou atât procesele CUDA/NVML, cât și descriptorii înainte de detach. [NVIDIA Persistence Daemon](https://docs.nvidia.com/deploy/driver-persistence/latest/persistence-daemon.html)

## Faza B propusă, pe boot-ul curent

Calea cu impact minim este o probă tranzitorie per BDF. Kernelul expune un grup dedicat și nu prezintă un framebuffer activ la audit. Markerul `boot_vga` și metoda raportată de reset sunt indicii. Compatibilitatea reală și revenirea în NVIDIA rămân de demonstrat.

1. Păstrează o conexiune SSH/Tailscale de monitorizare de pe Rig 2, verifică SSH pe LAN independent de Tailscale și confirmă o persoană cu acces fizic la Rig 1 sau consolă out-of-band funcțională. Rulează proba dintr-o unitate tranzitorie locală, cu deadline, urmărită independent de conexiunea SSH. Pregătește rollback pentru orice pas deja executat, inclusiv detach parțial.
2. Imediat înaintea probei, reconfirmă grupul exact, driverul fiecărei funcții, lipsa clienților DRM/ALSA și a framebufferului și înregistrează timpii de pornire ai celor patru mineri. Reutilizează launcherul de diagnostic izolat și păstrează excepția pentru boot VGA limitată la acest host, BDF și UUID. Schimbarea din scheduler urmează acceptanței hardware, nu probei de detach.
3. Oprește numai `pearl-gpu-65`. Dezactivează persistence numai cu `nvidia-smi -i GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd -pm 0` și confirmă că GPU-ul și funcția audio au rămas fără utilizatori. Dacă descriptorii persistă, revino la mining și diagnostichează. Nu se oprește daemonul comun. [NVIDIA SMI](https://docs.nvidia.com/deploy/nvidia-smi/index.html)
4. Restrânge metoda funcției VGA la FLR pentru probă. Folosește `virsh nodedev-detach` pentru `pci_0000_65_00_0` și `pci_0000_65_00_1` în instanța izolată libvirt, conform probei validate pe `17:00.0`. Alternativa manuală este `driver_override` per BDF cu unbind/bind explicit și curățare la rollback. Verifică ambele funcții în VFIO și refuză fallback de reset la nivel de bus. [Libvirt hostdev](https://www.libvirt.org/formatdomain.html) · [Linux PCI sysfs](https://docs.kernel.org/admin-guide/abi-testing.html)
5. Pornește Ubuntu din copia de diagnostic deja verificată pe Rig 1. Confirmă UUID-ul, driverul NVIDIA în guest, NVENC și un cadru Selkies real prin relay-ul local. Folosește QEMU Guest Agent pentru oprire, confirmă ieșirea QEMU și verifică separat streamingul prin gateway înainte de ofertare.
6. Reatașează ambele funcții, revalidează driverele, reface persistence și repornește doar Pearl 65. Cere share acceptat după noul `StartedAt`. Verifică SSH și Tailscale în timpul tranziției și confirmă că timpii de pornire și activitatea celorlalți trei mineri s-au păstrat.

## Rollback și recuperare

- Dacă testul eșuează înainte de VM, reatașează numai funcțiile deja detașate. Dacă VM-ul încă rulează, oprește-l prin QEMU Guest Agent, apoi ACPI. Un fallback forțat este rezervat VM-ului de diagnostic fără salvări și se raportează drept eșec al opririi controlate. Nu reatașa în timp ce QEMU deține dispozitivele.
- Reatașează audio la `snd_hda_intel` și VGA la `nvidia`, curăță override-urile temporare și verifică metoda de reset. Dacă restaurarea listei inițiale e refuzată de kernel, verifică explicit metodele disponibile și lasă placa în mentenanță dacă starea este incertă. Pornește minerul numai după verificarea driverului și UUID-ului.
- Când cade conexiunea, unitatea locală trebuie să continue rollback-ul și să lase log în journald. SSH folosește `ssh.socket` activ și enabled, iar `tailscaled` este activ și enabled. Aceste servicii nu probează recuperarea dintr-un blocaj al hostului.
- Dacă hostul se blochează sau cade și calea LAN, este necesară intervenția locală sau o consolă out-of-band verificată. Unitatea locală nu poate garanta rollback-ul dacă se blochează și kernelul. Cum prima probă nu schimbă configurația de boot, după o repornire autorizată atașarea urmărește configurația de boot existentă. Restaurarea minerului și accesului se verifică după pornire.
- Dacă va fi necesară ulterior o probă cu alt kernel command line, se păstrează intrarea GRUB funcțională și se testează o singură pornire din consola locală. Pentru BIOS se fotografiază setările și ordinea de boot înaintea oricărei schimbări. Clear CMOS rămâne recuperare locală de ultimă instanță, cu reaplicarea setărilor de stocare și boot. [Manual ASUS WS X299 PRO](https://dlcdnets.asus.com/pub/ASUS/mb/Socket2066/WS_X299_PRO/Manual/E16045_WS_X299_PRO_Series_UM_V4_WEB.pdf)

## Variante de boot dacă proba runtime eșuează

- IOMMU funcționează deja. Nu se justifică modificarea VT-d, Above 4G Decoding, CSM sau GRUB pentru prima probă. Opțiunea exactă de selectare a afișajului primar și comportamentul POST fără adaptor VGA nu au fost confirmate pentru BIOS 4803. Un parametru care inhibă framebufferul de firmware ar merita testat doar dacă o probă ulterioară dovedește că acesta rămâne legat și blochează detach-ul.
- Placa are un header COM1 documentat și Linux vede UART 16550A pe `ttyS0`. Loginul serial este inactiv și consola serială UEFI nu a fost demonstrată. Nu s-a detectat un BMC/IPMI funcțional. Un monitor și tastatură pe locație sau un KVM independent reprezintă calea de recuperare de verificat înainte de reboot. [Manual ASUS WS X299 PRO](https://dlcdnets.asus.com/pub/ASUS/mb/Socket2066/WS_X299_PRO/Manual/E16045_WS_X299_PRO_Series_UM_V4_WEB.pdf)
- Schimbarea plăcii primare către o altă RTX poate muta problema. Un adaptor de consolă separat, dacă există slot și resurse PCIe disponibile, rămâne ultima variantă după epuizarea probei software. ID-urile globale VFIO sunt excluse deoarece mai multe plăci împart aceleași ID-uri PCI.

## Reverificare înainte de aprobare

Bridge-ul `0000:64:00.0` are numai două dispozitive PCI subordonate, `65:00.0` și `65:00.1`. GPU-urile `17:00.0`, `b3:00.0` și `b4:00.0` sunt pe alte bridge-uri, iar NIC-urile sunt pe ramurile `00:1c.2` și `00:1c.3`. La nivel de topologie un reset al ramurii 65 ar atinge cele două funcții ale plăcii. Proba setează numai `flr` în lista funcției VGA și nu comandă un reset de bus. Audio nu expune FLR individual. Topologia reduce riscul de impact asupra vecinilor, dar nu poate demonstra înainte de test comportamentul fizic al resetului sau excluderea unui blocaj al platformei.

Launcherul `scripts/verify-remote-pci.sh` cere opțiunea explicită `--approved-boot-gpu` pentru combinația Rig 1, slot 65, profil browser. Verifică identitatea grupului, topologia exactă, consola dummy, serviciile de acces, nodurile DRM/ALSA, starea VFIO și timpii de pornire ai minerilor. Acesta rulează în namespace-ul libvirt privat deja folosit pentru probe. Scriptul separat `scripts/rollback-rig1-boot-gpu.sh --check` este read-only și a fost executat prin SSH. A confirmat `nvidia`, `snd_hda_intel` și `flr bus`. Modificările scripturilor au trecut `bash -n` și `git diff --check`.

Seed-ul offline pentru RTX 4080 SUPER a fost generat și verificat SHA-256 în `runtime/browser-seed.zOARZ7RL` pe controller. Imaginea de bază de pe Rig 1 este copia de diagnostic cu serviciul wait-online mascat în guest, care a trecut proba `17:00.0`. Înainte de execuție, instalează seed-ul și UUID-ul lui în staging. Copiază scripturile verificate în căi controlate de root și verifică amprentele, inclusiv fișierele Python pe care le rulează launcherul. Păstrează accesul la rollback și din consola locală.

După aprobarea explicită și confirmarea unei console independente, exemplul de lansare de pe Rig 1 este:

```bash
sudo systemd-run --unit=pcg-rig1-boot-gpu-test \
  --property=RuntimeMaxSec=20min --property=TimeoutStopSec=120s \
  /usr/bin/bash /root/pcg-boot-gpu/verify-remote-pci.sh \
  65 /root/pcg-boot-gpu/staging browser '' --approved-boot-gpu
```

De pe controller se deschide și se menține o sesiune SSH separată, cu verificare strictă a cheii gazdei. În timpul probei, verifică periodic un SSH nou prin Tailscale și, de pe o stație din LAN, unul direct. Pe host, urmărește `journalctl -fu pcg-rig1-boot-gpu-test`. Dacă SSH se pierde, unitatea tranzitorie păstrează controlul ciclului. Dacă eșuează și accesul LAN, operatorul local folosește monitorul și tastatura sau KVM-ul. Dacă VM-ul a ieșit și rollback-ul automat a eșuat, rulează din consola gazdei:

```bash
sudo bash /root/pcg-boot-gpu/rollback-rig1-boot-gpu.sh --recover-approved-trial
```

Scriptul de recuperare refuză intervenția în timp ce launcherul ține lock-ul, există QEMU activ sau grupul VFIO are utilizatori. El reface bind-ul numai pe cele două BDF-uri, curăță override-urile și pornește minerul după validarea UUID-ului. În caz de stare incertă se oprește. Dacă sistemul este blocat complet, operatorul solicită aprobarea de repornire și folosește consola locală. Nicio configurație persistentă de boot nu este necesară pentru această probă.

Selectorul rămâne blocat până la proba completă, verificarea gateway-ului și restricționarea opțiunii la administrator. Nu s-a confirmat accesul fizic, KVM-ul independent sau accesul SSH direct din LAN. Nu s-a efectuat detach, reset ori restart de miner.

## Rezultat Faza B

Operatorul a confirmat explicit detașarea plăcii de boot și calea de recuperare. Proba `pcg-rig1-boot-gpu-test.service` a trecut fără reboot. SSH/Tailscale au răspuns în timpul detașării și revenirii. Ubuntu a transmis un cadru Selkies de 34.420 bytes prin NVENC. VM-ul s-a închis controlat, funcțiile s-au reatașat la driverele gazdă, kernelul a păstrat FLR, iar `pearl-gpu-65` a confirmat un share acceptat. Scriptul a verificat timpii de pornire neschimbați ai celorlalți trei mineri. Dovada este în jurnalul unității și în `/var/tmp/pcg-remote-pci.GH1ECweD` pe Rig 1. Integrarea de producție rămâne distinctă de această probă hardware.

### Retest după revenirea Rig 1

Proba tranzitorie `pcg-rig1-boot-gpu-recheck` a pornit din imaginea Ubuntu
verificată, a livrat un payload Selkies de 34.426 bytes cu o sesiune NVENC
activă, apoi a închis guest-ul și a confirmat un share Pearl nou.

Prima probă publică a eșuat la directorul privat al relay-ului, care lipsea
după restart. Runnerul și-a retras regulile și a recuperat placa. După
instalarea directorului privat prin ExecStartPre, `pcg-rig1-boot-public-retry`
a trecut. Un receptor extern din Rig 4 a decodat 60 de cadre video la
60,27 FPS prin perechea UDP directă rig–client. La final runnerul a verificat
retragerea TAP și a regulilor media, reatașarea la NVIDIA și un share Pearl
acceptat. Celelalte trei containere au păstrat timpii de pornire. Proba
publică nu a validat GTA sau sunetul.

Slotul 65 este confirmat în `boot_passthrough_validated` și configurat în
lista de sloturi admise a agentului. Workerul îl anunță disponibil după
publicarea locală a ambelor copii GTA verificate. Schedulerul continuă să
ceară build-ul jocului în catalog. Pentru rollback, retrage slotul din
`enabled_slots` și revocă `boot_passthrough_validated` numai pentru placa
respectivă. Reîncarcă agentul când Rig 1 este liber.
