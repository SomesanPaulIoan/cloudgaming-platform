# Preflight read-only pentru Rig 1, Rig 3 și Rig 4

Audit din Rig 2 prin SSH/Tailscale, 20 noiembrie 2026. Accesul a folosit cheia dedicată pilotului și acceptarea inițială a cheii de host la prima conectare. Nu au fost instalate pachete și nu au fost oprite servicii sau procese.

| Rig | KVM, memorie și stocare | GPU | Utilizare și blocaje |
|---|---|---|---|
| Rig 1 `100.121.132.6` | Intel i9-10980XE, 18 nuclee și 36 fire, 125 GiB RAM, 1,5 TiB disponibili | RTX 4080 la `17:00.0`, RTX 4080 SUPER la `65:00.0`, `b3:00.0`, `b4:00.0` | Un singur proces CUDA apare pe toate cele patru GPU-uri și aparține unui container Docker. Inventarierea Docker necesită acces administrativ. Serviciile Vast interogate erau inactive. |
| Rig 3 `100.123.210.104` | AMD EPYC 7402, 24 nuclee și 48 fire, 125 GiB RAM, 1,6 TiB disponibili | 5 × RTX 5080 la `01:00.0`, `41:00.0`, `42:00.0`, `81:00.0`, `c1:00.0` | Containerul `pearl-miner` acoperă toate cele cinci GPU-uri. La audit a apărut și un proces tranzitoriu `bandwidthTest` pe `c1:00.0`. Vast ai și serviciul de metrici erau active, contractele nu au fost verificate. |
| Rig 4 `100.80.13.40` | AMD EPYC 7402, 24 nuclee și 48 fire, 125 GiB RAM, 1,4 TiB disponibili | 5 × RTX 5080, aceleași adrese PCI ca Rig 3 | Un singur proces CUDA apare pe toate cinci GPU-urile și aparține unui container. Docker necesită acces administrativ. Serviciile Vast erau active, contractele nu au fost verificate. |

Toate rulează Ubuntu 24.04.4 LTS și expun `/dev/kvm`. Niciunul nu are `virsh` disponibil în PATH. La prima probă de utilizare toate plăcile raportau activitate de mining. Nicio placă nu a fost declarată liberă pentru alocare.

## Candidatul pentru prima extensie

Rig 1, RTX 4080 `0000:17:00.0` și funcția audio `0000:17:00.1`. Grupul IOMMU 7 conține doar cele două funcții, `boot_vga=0`, iar metodele raportate sunt `flr bus`. Legătura observată era PCIe Gen3 ×16. Temperatura la audit a fost 81 °C sub mining. A doua opțiune de topologie este RTX 4080 SUPER `b3:00.0/.1`, grup 2, Gen3 ×8, 71 °C la audit. RTX 4080 SUPER `65:00.0` este boot VGA și se exclude din prima probă. Compatibilitatea resetării reale rămâne de demonstrat.

Pe Rig 3 și Rig 4, fiecare GPU are grup propriu pentru perechea video/audio cu câte două dispozitive AMD upstream suplimentare. Acestea sunt un dummy host bridge și un PCIe GPP bridge gestionat de `pcieport`. Verifică viabilitatea VFIO pentru grupul țintă în fereastra de test. Nu detașa bridge-uri sau modifica izolarea IOMMU pentru a forța testul.

## Rezultatul simulării APT

APT selectează implicit QEMU x86 `1:8.2.2+ds-0ubuntu1.16` cu prioritate 990 și `qemu-system-common` `1:8.2.2+ds-0ubuntu1.18`, incompatibile între ele. Alegerea explicită a versiunii `.18` pentru `qemu-system-x86`, `qemu-system-common`, `qemu-system-data` și `qemu-utils` rezolvă prima dependență. Cu `libvirt-daemon-system`, simularea cere pe toate trei și 11 actualizări din familia systemd/udev, de la `255.4-1ubuntu8.18` la `255.4-1ubuntu8.19`.

Pachetul `libvirt-daemon`, împreună cu driverul QEMU, clienții și OVMF, a simulat **zero actualizări și zero eliminări** pe toate trei. Au rezultat 20 de pachete noi pe Rig 1 și Rig 4 și 19 pe Rig 3. Acest set nu configurează toate serviciile unității de sistem. Repetă simularea înainte de orice instalare.

```bash
version=1:8.2.2+ds-0ubuntu1.18
apt-get -s --no-install-recommends install \
  "qemu-system-x86=$version" "qemu-system-common=$version" \
  "qemu-system-data=$version" "qemu-utils=$version" \
  libvirt-daemon libvirt-daemon-driver-qemu libvirt-clients ovmf
```

## Fereastra de migrare

Pe Rig 1, inventariază cu acces administrativ configurația completă Pearl și salvează local parametrii și volumele în backup cu acces restricționat. Confirmă separat disponibilitatea în contul Vast dacă rigul apare acolo. Aplică împărțirea în mineri per GPU numai într-o fereastră aprobată pentru Rig 1. Păstrează containerul original pentru rollback și confirmă procesarea individuală pe toate patru înainte de prima probă VFIO. Dacă migrarea eșuează, oprește containerele noi din fereastra de mentenanță și revino la containerul original, cu aceleași volume și aceeași configurație.

Pentru Rig 3 și Rig 4, confirmă contractele și alocările Vast din contul proprietarului înainte de orice schimbare. Accesul SSH pentru read-only a trecut, însă comenzile administrative și starea contractelor sunt blocaje separate.

## Execuția pregătirii

- Rig 1, inventar privilegiat și configurația unui container miner în `/var/backups/private-cloud-gaming/preflight.eaNxhmK8`. Instalarea a adăugat 20 de pachete, fără actualizări sau eliminări. `virsh` raportează 10.0.0. Proba QEMU fără disc și fără GPU a confirmat KVM. Toate cele patru plăci raportau utilizare 100% după probă.
- Rig 3, configurația unui container miner și simularea APT în `/var/backups/private-cloud-gaming/preflight.3cu6BHpk`. Simularea propune 19 pachete noi. Toate cele cinci plăci raportau utilizare 100%.
- Rig 4, configurația unui container miner și simularea APT în `/var/backups/private-cloud-gaming/preflight.ZZrp74TR`. Simularea propune 20 de pachete noi. Toate cele cinci plăci raportau utilizare 100%.

Arhivele inventarului au acces restricționat și pot conține secrete. Nu sunt backupuri complete ale filesystemului containerului sau ale volumelor. Nu s-a executat încă migrarea minerilor sau un test VFIO pe aceste rig-uri.

## Probă libvirt/KVM după confirmarea proprietarului

Proprietarul a confirmat că nu există contracte Vast active. Pe Rig 3 au fost instalate 19 pachete noi și pe Rig 4 au fost instalate 20, cu zero actualizări și eliminări. Serviciile Vast locale au fost lăsate în starea lor existentă. Ubuntu nu a fost repornit.

Scriptul `scripts/verify-rig-vm.sh` a pornit câte un domeniu tranzitoriu KVM cu kernelul Linux și initramfs propriu sub libvirt, a verificat markerul din userspace prin portul serial și a oprit domeniul. Fiecare probă a fost izolată, fără GPU, disc al utilizatorului sau interfață de rețea.

| Rig | Rezultat Linux/KVM | Evidență pe rig | GPU-uri cu procese miner după probă |
|---|---|---|---|
| 1 | PASS | `/var/tmp/pcg-vm-check.15R0VX2F/serial.log` | 4/4 |
| 2 | PASS | `/var/tmp/pcg-vm-check.GNEmeWnx/serial.log` | 5/5 |
| 3 | PASS | `/var/tmp/pcg-vm-check.K9kbqVrW/serial.log` | 5/5 |
| 4 | PASS | `/var/tmp/pcg-vm-check.yWSkLOx2/serial.log` | 5/5 |

Verificarea de mai sus nu validează desktopul, passthrough-ul sau streamingul pe Rig 1, 3 și 4. Minerii comuni de pe aceste rig-uri trebuie separați înaintea probelor de gaming pe GPU individual.

## Separarea Pearl pe Rig 1

Migrarea a creat `pearl-gpu-17`, `pearl-gpu-65`, `pearl-gpu-b3` și `pearl-gpu-b4`. Procesele CUDA au fost corelate cu câte un singur UUID și fiecare miner a confirmat progres susținut. Arhiva completă a containerului original și configurația inspectată sunt în `/var/backups/private-cloud-gaming/pearl-backup-20261120-223047` pe Rig 1.

Containerul original este păstrat oprit cu restart dezactivat, pentru a împiedica pornirea în paralel. Într-o fereastră fără VM-uri active, rollback-ul oprește cele patru containere individuale, le dezactivează restartul și repornește containerul original cu politica salvată în backup. Rig 1 rămâne neeligibil pentru gaming până la probarea VFIO și conectarea workerului la controller.

După migrare, pool-ul de mining a confirmat cel puțin un share acceptat pentru fiecare dintre cele patru containere Pearl.

## Verificare înainte de activarea GPU-urilor în dashboard

Inventarul verificat include 4 plăci pe Rig 1, 5 pe Rig 2 și câte 5 pe Rig 3 și 4. Rig 3 și Rig 4 au fiecare un container Pearl comun, `pearl-miner`. Separarea pe GPU implică o oprire temporară a acelui container și se face într-o fereastră aprobată. RTX 4080 SUPER `0000:65:00.0` de pe Rig 1 are `boot_vga=1` și rămâne în afara probelor de gaming.

Workerul dashboardului este activ pe Rig 2 pentru cele cinci RTX 4090 la `01:00.0`, `81:00.0`, `82:00.0`, `c1:00.0` și `c2:00.0`. Modul de gaming pentru fiecare rig necesită pregătirea agentului, verificarea GPU-ului în guest, streamingul și recuperarea minerului.

Pe Rig 1, instalarea standard `libvirt-daemon-system` propunea și 11 actualizări systemd/udev. Am folosit daemonii deja instalați într-un namespace privat pentru probele cu RTX 4080 `0000:17:00.0`, fără actualizări, reboot sau schimbarea hookului existent. Primele probe au detectat dependențe locale lipsă pentru daemon, apoi permisiuni insuficiente pentru directorul QEMU și dispozitivul VFIO. GPU-ul a fost recuperat, iar containerul Pearl dedicat a repornit după fiecare probă. După prima probă care a trecut placa în VFIO, kernelul a rămas la metoda `flr` și a refuzat reaplicarea listei inițiale `flr bus`. Scrierea `default` a menținut `flr`.

Ultima probă Rig 1 (`/var/tmp/pcg-rig1.f0D4Ph4u`) a eșuat cu `Permission denied` la deschiderea `/dev/vfio/7` din QEMU, inclusiv cu ACL temporar pe dispozitivul exact. ACL-ul a fost retras, funcțiile PCI au fost reatașate, iar Pearl a fost repornit. Placa nu a fost declarată disponibilă în scheduler.

## Migrarea Pearl după aprobarea proprietarului

Rig-urile 3 și 4 au fost migrate succesiv de la `pearl-miner` la `pearl-gpu-{01,41,42,81,c1}`. Am verificat același proces CUDA pe un singur UUID pentru fiecare container, rate pozitive de lucru și cel puțin un share acceptat pentru fiecare dintre cele zece GPU-uri. Configurațiile și imaginile de rezervă ale containerelor originale sunt pe rig-urile respective, în `/var/backups/private-cloud-gaming/pearl-backup-20261121-143116` și `/var/backups/private-cloud-gaming/pearl-backup-20261121-143822`. Containerele originale sunt păstrate oprite.

Prima migrare Rig 3 a revenit la containerul original după ce toate clonele rulau, dar lipsea un share acceptat în fereastra inițială. A doua probă a confirmat separarea și toate cele cinci share-uri. Serviciile Vast nu au fost modificate. La audit, singurul container local activ înainte de migrare era Pearl, iar toate procesele CUDA detectate erau ale acelui container.

Pe Rig 1 și Rig 3, fixarea versiunii `systemd-container` la versiunea systemd deja instalată a permis instalarea celor cinci pachete libvirt lipsă, cu zero actualizări sau eliminări. Pornirea implicită din pachet a fost blocată și autostartul rețelei NAT nou create a fost salvat dezactivat. Rig 4 avea pachetele de sistem, cu configurarea incompletă a pachetului libvirt. Rig 1 a revenit la Pearl după noile probe. QEMU continua să raporteze lipsă de acces la `/dev/vfio/7` în proba izolată cu utilizatorul libvirt dedicat.

## Probele izolate de passthrough din 21 noiembrie

| Rig | GPU | Rezultat |
| --- | --- | --- |
| 1 | RTX 4080 `17:00.0` | Kernelul guest a enumerat placa și funcția audio. Namespace-ul de probă pornește libvirtd cu umask 022 pentru dispozitivele create de daemon. Dovadă pe rig în `/var/tmp/pcg-remote-pci.uM8X4X64/serial.log`. |
| 3 | RTX 5080 `c1:00.0` | Kernelul guest a enumerat placa și funcția audio. Driverul NVIDIA și Pearl au revenit. Kernelul a refuzat reaplicarea listei inițiale FLR și bus reset. Dovadă pe rig în `/var/tmp/pcg-remote-pci.idqV6krG/serial.log`. |
| 4 | RTX 5080 `c1:00.0` | Pachetul `libvirt-daemon-system` era despachetat fără configurare completă. După crearea contului de sistem `libvirt-qemu`, kernelul guest a enumerat placa și funcția audio. NVIDIA și Pearl au revenit, cu reset implicit `flr`. Dovadă pe rig în `/var/tmp/pcg-remote-pci.paX99LeY/serial.log`. |

Probele de enumerare PCI preced validarea Ubuntu Desktop, a driverului NVIDIA în guest și a cadrelor Selkies. Rig-urile 1, 3 și 4 au nevoie de worker, transport către gateway și biblioteci locale validate înainte ca schedulerul să le prezinte drept eligibile pentru jocul selectat.
