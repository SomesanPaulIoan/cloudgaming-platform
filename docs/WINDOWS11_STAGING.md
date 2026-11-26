# Windows 11 pe Ubuntu/KVM

Ubuntu rămâne host. Windows 11 rulează în guest cu GPU și audio dedicate. Această etapă nu a modificat producția, sistemul de operare al rigurilor sau servicii active.

## Inventar

| Rig | CPU | Fire logice | RAM disponibilă | SSD liber | Țintă |
|---|---|---:|---:|---:|---:|
| 1 | Core i9-10980XE | 36 | ~122 GiB | 811 GiB | 4 |
| 2 | EPYC 7402P | 48 | ~118 GiB, audit anterior | 620 GiB | 5 |
| 3 | EPYC 7402 | 48 | ~104 GiB | 455 GiB | 5 |
| 4 | EPYC 7402 | 48 | ~119 GiB | 890 GiB | 5 |

Modelele EPYC apar pe lista Microsoft. Lista Intel include familia Core i9 generația a zecea; compatibilitatea SKU-ului 10980XE cu ediția și buildul selectat rămâne de confirmat în Windows Setup înaintea promovării. Nu aplica bypass-uri. OVMF Secure Boot există pe toate patru. Binara swtpm nu a fost găsită în PATH. Nu au fost identificate un ISO Windows, ISO VirtIO, un golden Windows sau drivere NVIDIA Windows în directoarele de imagini inspectate prin accesul disponibil. O VM preexistentă a fost observată pe Rig 3.

## Flux de construcție

1. Obține ISO-ul Windows din [Microsoft Software Download](https://www.microsoft.com/en-us/software-download/windows11) și verifică SHA-256 pentru limba și ediția alese. Obține media VirtIO semnată prin [proiectul VirtIO Windows](https://github.com/virtio-win/kvm-guest-drivers-windows) și verifică proveniența și digestul aprobat. Pentru NVIDIA folosește [distribuția oficială a driverelor](https://www.nvidia.com/en-us/drivers/). Fără chei sau parole în imagine.
2. Rulează `python windows_image.py WORKSPACE WINDOWS_ISO WINDOWS_SHA256 VIRTIO_ISO VIRTIO_SHA256`. Rezultatul conține un QCOW2 de instalare, domeniu libvirt cu UEFI Secure Boot și TPM 2.0, două CD-ROM-uri read-only, consolă legată de loopback și nicio interfață de rețea. Fișierele private trebuie puse la dispoziția unei identități QEMU de staging autorizate înainte de boot. Generatorul nu pornește domeniul. Media copiată trebuie păstrată în workspace privat.
3. Instalează ediția licențiată, driverele VirtIO și actualizările într-un mediu de build controlat. Driverul NVIDIA, DXGI/NVENC, audio și mecanismul de input se validează pe un guest cu GPU alocat. Generalizează instalarea cu Sysprep, oprește builderul și exportă un QCOW2 standalone. Publică-l ca artefact imuabil cu hash și manifest al versiunilor. Păstrează versiunea anterioară cât există overlay-uri dependente.
4. Workerul de staging leagă lease-ul persistent de overlay, planul libvirt și contractul launcherului. Pe restart reconciliază aceeași identitate. Un cleanup neconfirmat păstrează rezervarea. Backendul privilegiat pentru lansare, rețea, streaming Windows și recuperare trebuie integrat și validat. Consola locală a builderului este pentru instalare; sesiunea comercială trebuie să folosească gateway-ul de browser cu autorizare per sesiune.

## Stocare și resurse

Pornește pilotul cu 4 vCPU și 16 GiB pe VM. Cinci guesturi înseamnă 20 vCPU și 80 GiB RAM. Cu o rezervă de 16 GiB pentru host, pe Rig 3 rămân aproximativ 8 GiB pentru costuri suplimentare față de instantaneul măsurat. Cinci fluxuri de 50 Mbps înseamnă 250 Mbps media înainte de overhead; uplink și jitter necesită probe.

Păstrează activ cel puțin 20% spațiu liber și contabilizează separat baza Windows, o versiune de rollback, bibliotecile, creșterea Windows/game overlay și zona pentru salvări în așteptare. La aproximativ 455 GiB liberi și 1,9 TiB capacitate, Rig 3 are numai aproximativ 70 GiB peste rezerva de 20%, înainte de o bază Windows nouă. Cinci discuri virtuale de 250 GB trebuie susținute prin bugete fizice și cote verificate, storage suplimentar dacă măsurătorile o cer. Nu trata dimensiunea virtuală ca spațiu liber real. Biblioteca Windows folosește o bază imuabilă separată cu un overlay per guest; nu partaja NTFS read-write. Persistă salvările în Vault înainte de ștergerea overlay-ului și reține fișierele de recuperare când uploadul eșuează.

## Fereastră hardware

Rig 4, `0000:41:00.0/.1` și `0000:81:00.0/.1`, necesită acces administrativ autorizat, preflight pentru compatibilitatea swtpm/libvirt, verificarea serviciilor Vast/Docker și a lease-urilor, oprirea temporară exclusiv a celor doi mineri Pearl și aprobarea regulilor TAP izolate. Dacă lipsește swtpm, instalarea pachetului trebuie autorizată separat conform restricției asupra hostului. Rollback oprește exclusiv domeniile QA, revocă doar rutele lor, elimină resursele lor temporare după confirmarea salvărilor, atașează GPU-urile la NVIDIA și verifică share-uri Pearl noi. Bufferul de pilot este 10 minute. Boot, Windows/NVIDIA, browser, două sesiuni și timpii de cleanup nu au fost încă verificați pe hardware.

## Licențiere

Imaginea de instalare și drepturile de acces la desktop virtual sunt chestiuni distincte. Verifică ediția, licența pentru fiecare utilizator sau dispozitiv, drepturile de hosting pe infrastructura proprie pentru utilizatori externi și regulile de activare aplicabile. Nu considera licențele OEM, Retail sau Pro suficiente automat. Solicită confirmarea scrisă a scenariului comercial de la Microsoft sau un partener de licențiere. [Ghidul Microsoft pentru Windows 11 Virtual Desktops](https://www.microsoft.com/licensing/guidance/Windows-11-Licensing-for-Virtual-Desktops).
