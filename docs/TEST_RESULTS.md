# Rezultatele verificării MVP

Testele de software au rulat pe rig pe 20 noiembrie 2026, cu o bază de test PostgreSQL 16 separată. 10/10 au trecut după corectarea fixture-ului pentru starea MINING. Health HTTP local a răspuns 200. Conturile de test automate există numai în baza de test. Inventarul sysfs a confirmat grupul candidatului fără detașare. Testul qemu-img a creat un overlay real de 250 GB peste un disc QCOW2 gol și a respins admiterea când rezerva ar fi fost depășită. Testele mining folosesc fake Docker. Aceste verificări nu implică pornirea unui guest.

| Criteriu | Stare | Dovadă sau dependență |
|---|---|---|
| Dashboard funcțional prin Tailscale | NOT TESTED | HTTP loopback verificat. Tunelul SSH din Mac și accesul direct HTTPS rămân neverificate. |
| Creare cont de test | PASS | API autenticat și PostgreSQL, în baza de test. |
| Acordare 10 ore | PASS | Patru cereri simultane au produs o singură creditare de 36.000 secunde. |
| Pornește calculatorul din dashboard | FAIL | Cererea autentificată întoarce 503 în configurația actuală. |
| Rezervare GPU eligibil | BLOCKED | Toate plăcile în minerul comun. Workerul de execuție trebuie integrat. |
| Oprire independentă mining | BLOCKED | Necesită fereastră și migrare. Adaptor testat izolat. |
| VM Ubuntu cu disc 250 GB | PASS | Clonă reală KVM/OVMF pornită. Guestul a confirmat discul de 250 GB și pachetele. Startul din dashboard și asignarea RTX sunt criterii separate. |
| GPU atribuit prin passthrough | PASS | Perechea c1:00.0/.1 a fost atașată prin vfio-pci în primul pilot. |
| Guest vede RTX 4090 | PASS | NVIDIA a raportat același UUID ca pe host. |
| NVIDIA funcțional în guest | PASS | Driver 580.178.04, Vulkan și encode sintetic H.264/NVENC verificate. |
| Sunshine funcționează | BLOCKED | Necesită guest și configurarea desktopului headless. |
| Moonlight pe MacBook | BLOCKED | Necesită guest, identitate Tailscale și client disponibil. |
| Desktop, input și sunet | BLOCKED | Necesită sesiune Moonlight. |
| Steam pornește și permite login | BLOCKED | Necesită imagine, guest și acțiune manuală. |
| GTA V Story Mode prin streaming | BLOCKED | Necesită Steam, Rockstar și Moonlight. |
| Debitare corectă a orelor în sesiune reală | NOT TESTED | Decontarea concurentă, idempotency și limita soldului au trecut în PostgreSQL cu fixture. Workerul de expirare și verificările de disponibilitate lipsesc. |
| Închidere voluntară din dashboard | NOT TESTED | Primitiva de cutoff există, endpointul de stop și workerul lipsesc. |
| Reset complet VM | NOT TESTED | Trebuie rulat un ciclu real și verificată a doua clonă. |
| Eliberare GPU | PASS | După oprirea guestului, ambele funcții au revenit la driverele hostului. |
| Revenire GPU la mining | PASS | Pearl c1 a repornit după recuperare și a trimis un share acceptat. |
| Două sesiuni independente | BLOCKED | După primul ciclu complet și validarea unei a doua plăci. |

Simularea APT implicită a eșuat pe versiuni nealiniate QEMU. Varianta cu versiuni aliniate include schimbări systemd/udev și un pachet incomplet. `dpkg --audit` necesită acces suplimentar pe acest rig. La verificarea finală, minerul original rula pe toate plăcile.

## Rig 2 follow-up

- PASS — Five independent Pearl containers resumed actual compute, each with the expected UUID and sustained nonzero proof rate. See [pilot](RIG2_PILOT.md) for the first attempt and recovery.
- PASS — Ubuntu booted under KVM/OVMF. The golden image completed package provisioning, shutdown and QCOW2 validation.
- PASS — The actual offline PCI pilot XML passed libvirt Relax NG validation.
- PASS — 11 automated cases passed on the rig, including a new test for the networkless PCI domain and CIDATA attachment.
- BLOCKED — Live RTX assignment, GPU return, X11/NVENC capture, Moonlight, Steam login and GTA V. Root-mediated handoff and independent confirmation of Vast exclusivity remain required.
- PASS — Guestul din clona KVM de 250 GB a confirmat Ubuntu Desktop, Steam Installer, Sunshine, QEMU Guest Agent și prezența modulului NVIDIA. Testul nu a avut interfață de rețea sau GPU atașat.

## Primul test PCI pe hardware

- PASS — Doar pearl-gpu-c1 a fost oprit. Ceilalți patru mineri au rămas activi și au avut share-uri acceptate în fereastra testului.
- PASS — Ubuntu/KVM a pornit cu RTX 4090 dedicată. NVIDIA, Vulkan și NVENC H.264 sintetic au trecut.
- PASS — Guestul s-a oprit, QEMU a dispărut, ambele funcții PCI s-au reatașat la host. Pearl c1 a repornit și a obținut un share acceptat ulterior.
- Recuperarea a necesitat reluarea domeniului din pauza creată de consola veche și terminarea clientului virsh suspendat după oprirea guestului. Scriptul revizuit folosește serial în fișier. Kernelul a păstrat metoda FLR, după respingerea restaurării setului flr bus.
- NOT TESTED — Sunshine cu captură X11 reală, Moonlight și GTA V. Proba PCI a rulat fără rețea.

[Detalii ale probei](RIG2_PCI_RETRY.md)
