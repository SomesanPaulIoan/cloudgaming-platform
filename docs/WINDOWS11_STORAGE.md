# Stocare Windows 11 în staging

Standardul Windows este de 80.000.000.000 B per VM, în QCOW2 sparse, cu un overlay privat și un golden standalone imuabil per rig. Windows, update-urile și driverele trebuie validate în această limită. Overlay-urile rămân independente. Profilul Ubuntu nu a fost schimbat. Nu redimensiona imagini existente.

## Rig 3 protejat

Identitatea sesiuni READY din PostgreSQL corespunde RTX 5080 cu UUID `GPU-15f5fa6c-2058-17c3-89f8-dc2075380927`. Pe host a fost verificat un proces QEMU activ și legarea la vfio-pci pentru `0000:01:00.0` și `0000:01:00.1`. Stare **PROTECTED / DO NOT TOUCH**. Întregul Rig 3 a primit doar operații read-only. Intrările noului staging refuză operarea pe acest hostname independent de starea VM. Deblocarea necesită aprobarea explicită a operatorului. Există resurse comune de storage, worker, libvirt și rețea; nu se instalează, nu se repornește și nu se execută cleanup pe acest rig.

## Capacitate fizică

19 overlay-uri oferă 1.520 GB logici. La admitere se rezervă posibilitatea de creștere integrală, inclusiv metadatele estimabile de QEMU, fără prealocare. Raportul contabilizează blocurile alocate și creșterea rămasă, scade 20% din capacitatea filesystem-ului pentru host și încă 16 GiB de rezervă auxiliară. Bugetul presupune un workspace privat pe același filesystem și separarea altor scrieri concurente. Nu este un mecanism de cotă la runtime sau un sistem de alertare; înainte de producție, verifică și limitează consumatorii externi de spațiu și configurează monitorizare periodică.

| Rig | SSD liber aproximativ | VM-uri țintă | Overlay-uri logice | Marjă orientativă după overlay-uri și rezerve, înainte de noul golden și biblioteca Windows |
|---|---:|---:|---:|---:|
| 1 | 811 GiB | 4 | 320 GB | +130 GiB |
| 2 | 620 GiB | 5 | 400 GB | −135 GiB |
| 3 | 455 GiB | 5 | 400 GB | −307 GiB |
| 4 | 890 GiB | 5 | 400 GB | +125 GiB |

Aceste valori nu includ spațiul pentru încă o versiune Windows de rollback, conversia bibliotecii ori rezervă suplimentară pentru salvări. Patru goldens au fiecare plafonul logic de 80 GB. Dimensiunea lor fizică, a update-urilor și a overlay-urilor sub workload va fi cunoscută după instalare și teste. Alocarea pe Rig 3 este exclusă indiferent de buget.

## Biblioteca și securitatea guestului

Bibliotecile GTA existente folosesc ext4; builderul copiază fișierele jocurilor din Steam și păstrează separat prefixurile Proton. Nu atașa imaginea ext4 ca bibliotecă Windows. Opțiunea de staging atașează explicit un QCOW2 standalone imuabil ca disc secundar read-only. O bibliotecă Windows viitoare trebuie construită offline, cu filesystem compatibil, verificând întâi Steam, manifestele, DRM și cerințele de scriere. Un SMB read-only păstrează o singură copie de bază dar adaugă compatibilitate și rețea de verificat. Virtio-fs pe Windows cere drivere și servicii suplimentare și trebuie evaluat separat. O bază NTFS read-only cu overlay privat pe disc separat este alternativa dacă Steam sau jocul necesită scrieri. Consumă spațiu pentru modificări; necesită cote și verificarea integrității. Niciun NTFS comun read-write.

Se cere un cont standard Windows și allowlist aprobat per titlu și versiune, cu executabile, scripturi, MSI, DLL și aplicații împachetate controlate. Scriptul AppLocker de staging aplică o politică evaluată de administrator și verificată prin SHA-256. Nu include o politică de producție și nu a fost rulat pe Windows. Reguli care permit căi de utilizator sau foldere inscriptibile sunt incompatibile cu obiectivul. Validarea necesită probe cu instalatori și scripturi neautorizate, Steam Cloud, login și multiplayer legitim. Update-urile se publică de administrator în versiuni noi ale imaginilor. Cleanup fizic rămâne în responsabilitatea launcherului privilegiat; menține rezervarea până când salvările sunt confirmate și discul temporar este eliminat. Nu executa cleanup pe sesiuni active.

Testele automate locale verifică dimensiunea implicită, QCOW, refuzul unei biblioteci cu drept de scriere, attach read-only și blocarea Rig 3. Testele Windows reale se fac pe Rig 4 într-o fereastră autorizată.

## Măsurare fizică și praguri de admitere

Toate filesystemurile de rădăcină sunt ext4; opțiunile observate nu confirmă o cotă de proiect funcțională. Staging rezervă încă maximul de creștere per overlay, dar nu prealocă spațiul. Verificarea este acum parte din tranzacția locală de admitere, astfel că o respingere nu lasă lease activ. Rularea manuală sau periodică a `python windows_storage.py WORKSPACE REGISTRY --golden GOLDEN` expune JSON cu mărimea virtuală, blocurile fizice, maximul, creșterea rămasă și rezervele separate. Codul de ieșire este 0 normal, 1 avertizare și 2 blocaj. Pragurile permit integrarea cu monitorizarea; nu este instalat un timer sau un canal de alertare în producție.

Pe Rig 2, un QCOW2 temporar de 80 GB peste o bază sintetică a avut 200.704 B alocați înainte de scrieri și 268.705.792 B după o scriere de 256 MiB. Maximul raportat de qemu-img pentru 80 GB logici este 80.012.574.720 B. Acesta este un test fizic al formatului și filesystemului, fără Windows, Steam sau joc. Dimensiunea fizică a goldenului și un consum tipic Windows nu sunt încă măsurate.

### Scenarii pentru capacitatea țintă

Valorile sunt marje aproximative în GiB după cele 20% de rezervă a filesystemului, cei 16 GiB auxiliari și un provizion de planificare de 60 GiB pentru un golden Windows. Citirile libere includ bibliotecile ext4 deja prezente. Spațiul pentru o bibliotecă Windows suplimentară, o bază de rollback sau un transfer temporar se scade separat.

| Rig | SSD liber / capacitate GiB | 24 GiB/VM, ipoteză tipică de verificat | 40 GiB/VM, ipoteză de stres | ~74,52 GiB/VM, maxim |
|---|---:|---:|---:|---:|
| 1 (4 VM) | 811 / 1830 | +273 | +209 | +71 |
| 2 (5 VM) | 620 / 1831 | +58 | −22 | −195 |
| 3 (5 VM, PROTECTED) | 455 / 1864 | −114 | −194 | −366 |
| 4 (5 VM) | 890 / 1876 | +319 | +239 | +66 |

Scenariile de 24 și 40 GiB nu sunt cote și nu autorizează overcommit. În bugetul actual și cu provizionul de 60 GiB, limita de stocare conservatoare înaintea unei noi biblioteci este 4/2/0/5; 0 pe Rig 3 este și restricție operațională. Bibliotecile Enhanced și Legacy de pe Rig 4 însumează în jur de 216 GiB ca lungime a fișierelor QCOW2; o copie Windows comparabilă nu încape simultan cu cinci overlay-uri calculate la maxim și rezerva actuală. Pentru a păstra ambele formate, scade și spațiul Windows plus marja pentru un build nou. Deficitul la maxim pentru Rig 2 și Rig 3 este ~195/~366 GiB utilizabili înainte de bibliotecă. O bibliotecă Windows suplimentară de ~216 GiB ar ridica minimul la ~411/~582 GiB utilizabili, înainte de rollback și overhead. Cu o rezervă de 20% și pe noul volum, 1 TB suplimentar/rig este un punct de plecare pentru măsurare, nu o capacitate certificată.

Pentru runtime, prima opțiune este un filesystem dedicat overlay-urilor pe Rig 4 și o probă cu limite de proiect verificate pentru identitatea QEMU. Verifică ext4 project quota pe volumul de staging sau un volum separat cu XFS project quota, contorizarea blocurilor și comportamentul QEMU la atingerea cotei. Păstrează goldenul, biblioteca, spool-ul de salvări și spațiul temporar contorizate separat. După confirmarea unei cote reale per sesiune se poate evalua admiterea sub maxim; până atunci rămâne rezervarea integrală a creșterii. Nicio modificare de cotă, mount, miner sau VFIO nu a fost aplicată.

Pentru pilotul pe Rig 4, cere preflight administrativ pentru volumul ales și disponibilitatea swtpm; aprobarea de mutare a storage-ului sau creare a volumului rămâne separată de aprobarea opririi Pearl pentru GPU-urile 41:00 și 81:00. Măsoară goldenul după Windows, după drivere, după Steam/launcher/player și după update. Măsoară creșterea per VM după prima conectare, primul joc și un ciclu repetat de joc. Validează reutilizarea fișierelor Steam din ext4 prin import într-un build NTFS de staging, verificarea Steam și lansarea simultană a două sesiuni. Politica AppLocker rămâne de verificat cu Steam, joc, salvări, multiplayer și execuție refuzată din folderele inscriptibile. Nicio verificare Windows de acest tip nu a fost încă executată.
