# C2 · Acceptanța pilotului privat

Stare la 2 decembrie 2026. **Acceptanța finală rămâne deschisă.** Dovezile de mai jos provin din Rig 2, baza de producție consultată read-only și teste cu PostgreSQL izolat.

## Arhitectura instalată

- C2 rulează o VM Windows permanentă cu RTX 4090 prin VFIO, QMP/QGA, UEFI/TPM, bibliotecă GTA V Enhanced read-only (AppID 3240220) și rețea proprie. Workerul dedicat este `pcg-v2-windows-catalog@c2.service`.
- C2 și referințele 01/81 folosesc familia GOLDEN cu captură WGC pe fereastră, H.264 NVENC, UDP direct și playerul web comun v26. Configurațiile instalate au `audio=true`. Sursa C# a injectorului de input instalată pe host are același SHA-256 în pachetele de referință și C2. Scripturile WGC și de input diferă, inclusiv pentru display, launcherele portabile și verificarea hardware.
- C2 oprește minerul Windows înainte de hotplug, folosește un cont Windows limitat distinct per cont CloudGaming și montează un volum Steam din LUKS. Profilul Windows și starea locală Rockstar rămân pe discul de sistem al VM-ului, separate prin conturile Windows. Portabilitatea completă a profilului Windows și Rockstar rămâne de calificat. Save Vault gestionează fișierele Story Mode.
- 01 și 81 folosesc workeri la cerere și Pearl pe host. C2 schimbă consola și volumul Steam la fiecare lease, păstrează VM-ul pornit în fluxul normal și cere un share acceptat înaintea admiterii următorului lease. Accesul general rămâne blocat.

## Dovezi din producție

| Probă | Rezultat |
|---|---|
| 01, 2 decembrie | Primul cadru browser în 30,1 s după selectarea ferestrei GTA. PostgreSQL a înregistrat READY la 234,76 s de la cerere. |
| 81, 1 decembrie | Primul cadru browser în 33,2 s după selectarea ferestrei GTA. READY la 213,79 s de la cerere, apoi COMPLETED. QEMU a ieșit după 12,99 s de așteptare în cleanup. |
| C2, cerere 11:45:40 UTC | Steam confirmat și lansare GTA declanșată. Ultima generație a ajuns la fereastra Rockstar. Sesiunea a fost închisă din dashboard la 11:54:14 UTC, cu zero timp debitat și fără READY. |
| C2, după închiderea sesiunii | QMP a confirmat VM în execuție, QGA a confirmat bootul de la 11:41:07 UTC, iar jurnalul guest a raportat șase share-uri acceptate din încercarea de mining curentă. |
| C2, după publicare | QMP a confirmat execuția. QGA a confirmat buildul Windows 26100, RTX 4090, driver 621.40 și Defender activ. Workerul a confirmat primul share al bootului nou și a intrat în idle la 12:21:19 UTC. QGA a confirmat și un miner, un share acceptat, lipsa volumului P:, GStreamer 1.28.9 și DLL-ul WGC cu SHA-256 `f227db4cb488f0ea473db450aa00a7e445ede110059f884186dd8641e46d9e35`. QMP a confirmat discul QCOW2 de joc read-only. |
| Verificarea randării | SHA-256 al scriptului de captură citit din guest înainte de rollout `db423d32d29f5234a4253f63a62528d2667e3b009df55769b4c559fcbf7b484e`, identic cu pachetul C2 și checkout-ul. Contorul 3D cumulativ pe PID rămâne condiționat de LUID NVIDIA. Ultimul lease s-a încheiat în autentificare, deci corecția încă necesită o probă GTA. |

Timpii până la READY includ autentificarea și pregătirea. Nicio măsurătoare din tabel nu reprezintă latența input-to-display. Rămân de măsurat pe C2 timpul complet de lansare GTA, timpii pe etapă, FPS distincte, frame pacing, latența, audio redat și durata completă a cleanupului. Deploymentul C2 a folosit o repornire de mentenanță a guestului după confirmarea absenței lease-urilor C2 active. Workerii și fișierele 01/81 au rămas în loc.

## Remedierea cleanupului

O sesiune anterioară a rămas blocată în cleanup după ce GTA a depășit timpul alocat închiderii normale. Workerul warm cere acum un checkpoint Vault înainte să escaladeze. Controllerul pornește oprirea forțată din același cont Windows limitat și revalidează procesul, sesiunea și calea executabilului. După ieșirea GTA, verifică încă o dată checkpointul și permite curățarea locală numai pentru fișierele confirmate. Un eșec de salvare sau o modificare conflictuală păstrează slotul blocat. Escaladarea a trecut teste de regresie și parserul PowerShell din guest. Execuția ei cu GTA real rămâne deschisă.

Fișierele publicate în pachetul dedicat C2 au fost comparate byte-for-byte cu sursa. `Control-CustomerGta.ps1` este instalat în guest la pregătirea următorului lease.

| Fișier publicat | SHA-256 |
|---|---|
| `guest/windows/Control-CustomerGta.ps1` | `901ca59e68670af8aeb2581226e7701ecabf98c00737f00bbec66f54b0d6216d` |
| `windows_interactive.py` | `9cc2dc174e7d67c425e255ca19c654d0d4d47c67af16f7015e6a048f805eb1d1` |
| `windows_warm_guest.py` | `85b1add13f8a0e19db8aeac86de27c9447682bd56d6a7d387670763b4b72e415` |

## Teste software și validări rămase

- PostgreSQL izolat UTF-8. 33 de teste Windows trecute, cinci omise, plus trei teste Save Vault trecute. Au fost acoperite admiterea, semnalizarea, primul cadru din fixture, idempotency și izolarea logică a salvărilor. Testele noi verifică ordinea checkpoint–oprire forțată și blocarea escaladării la eșec Vault.
- Node. Șapte teste v26 au trecut, inclusiv combinația Alt, schimbarea fluxului de la autentificare la joc, redeschiderea din lobby și cererea unei generații noi la reload. Probele folosesc fixture-uri WebRTC și evenimente browser sintetice.
- Acceptanța reală necesită cel puțin o lansare C2 din browser cu un cont autorizat și confirmarea dialogurilor oficiale, apoi gameplay, salvare, cleanup și reluarea Pearl pe același boot. După acest prag urmează A → B → A, restaurarea progresului real, sesiunea extinsă și zece cicluri. Lipsește o probă C2 echivalentă cu referințele pentru mouse, tastatură, fullscreen, Esc, meniu, audio și reconectare. Lipsește implementarea completă a controllerului end-to-end.
- Fluxul privat verifică soldul și conflictele pentru Joacă acum. Ruta publicată de rezervări GTA planificate este încă blocată, iar configurarea Steam alege primul slot din lista privată. Rezervările C2, prelungirea, ratele de cleanup și recuperarea automată la crash ori căderea QGA trebuie calificate separat. Blocarea lease-ului la cleanup incert este prezentă, iar reconcilierea automată a unui lease warm după crash nu este demonstrată.

- Suita generală de scheduling a avut 18 eșecuri, două erori și trei teste omise în instanța izolată. Majoritatea așteaptă rute GTA anterioare pilotului privat. Un test cere migrarea de excludere separată. Rezultatul nu califică rezervările.

## Recuperare, rollback și replicare

La un eșec de cleanup, consultă starea din PostgreSQL și verifică jurnalul handoff, identitatea QMP, volumul atașat, prezența procesului și commitul Vault. Păstrează lease-ul blocat până când salvările, logoff-ul, ejectul și revocarea media sunt confirmate. Verifică rebootul doar în recuperarea controlată, după punerea la adăpost a salvărilor. Verifică apoi un share acceptat dintr-o încercare nouă înainte de reexpunerea slotului.

Pentru rollback, drenează C2 și verifică absența unei sesiuni active, a volumului de client atașat și a rezervărilor care trebuie servite. Oprește doar serviciul C2, restaurează cele trei fișiere din `/var/backups/pcg-c2-close.SFhsySht/opt/cloudgaming-v2-permanent-c3x6v3g7/` în pachetul dedicat, verifică prin `cmp` și pornește același serviciu. Confirmă QMP, QGA, GPU în guest și un share acceptat în jurnalul nou. Copiile de rollback au fost verificate byte-for-byte înainte de publicare.

După acceptanța C2, replicarea refolosește workerul warm și fluxul comun GOLDEN. Configurează separat identitatea GPU/VM, IOMMU și VFIO, tap și interval UDP, imaginea Windows și biblioteca verificată, montura de profil, contul idle și configurația Pearl. Califică stocarea, autorizarea, izolarea și performanța țintei înainte de a o adăuga în catalog.
