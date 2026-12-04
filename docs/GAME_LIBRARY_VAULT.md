# GTA V Enhanced și Game Save Vault

## Sursa de pe rig 2

Discul personal `/var/lib/libvirt/images/gaming-pilot/machines/1.qcow2` a fost inspectat offline prin NBD read-only și ext4 `ro,noload`. În guest, jocul este în `/home/gaming/.steam/debian-installation/steamapps/common/Grand Theft Auto V Enhanced`. Manifestul `appmanifest_3240220.acf` raportează build-ul `25971420`, `StateFlags=4` și 103.265.684.584 bytes. Prefixul raportează versiunea `11.0-100`. AppID-ul GTA V Legacy este 271590.

## Disc comun și scrieri private

Importul copiază doar directorul jocului și un manifest filtrat într-o imagine ext4 de 120 GiB virtuali, apoi verifică fișierele și imaginea QCOW2. Build-ul se publică atomar în `/var/lib/libvirt/images/gaming-pilot/library/3240220/<build>/base.qcow2`. Un overlay QCOW2 separat se atașează ca disc virtio pe fiecare VM. Guest-ul montează biblioteca separată de discul de sistem. Scrierile Steam rămân în overlay-ul privat. Pilotul verifică spațiul la crearea overlay-ului, iar înainte de paralelizare este necesară contorizarea tranzacțională a capacității pe rig. Pilotul administrativ acceptă `browser_worker.py --diagnostic --game-build 25971420`. Acesta atașează biblioteca numai unei VM temporare și păstrează overlay-ul de joc pentru verificare. În guest, Steam Settings → Storage trebuie să recunoască `/mnt/pcg-games`. Butonul de pornire din dashboard folosește în continuare fluxul existent. Build-ul local a fost publicat. Ocupă 103.285.297.152 bytes fizici. `qemu-img check`, comparația fișierelor cu sursa și verificarea SHA-256 la înregistrare au trecut. Două guest-uri KVM au montat overlay-uri separate. Primul a scris un marker, iar al doilea nu l-a putut vedea. Un build copiat se înregistrează `INSTALLED`. Starea `READY` necesită lansare confirmată cu un cont autorizat și rezultatul testului pe rig.

## Salvări

Vault-ul folosește PostgreSQL pentru metadate și `runtime/save-vault/` pentru conținut, configurabil cu `PCG_VAULT_ROOT`. Pe rig 2 au fost citite din prefixul original două fișiere Story Mode, slotul și fișierul `.bak`. Profilul acceptă doar `<profil hex de 8 caractere>/SGTA5dddd[.bak]` în `Documents/Rockstar Games/GTAV Enhanced/Profiles`. Datele Rockstar și Steam din afara acestor fișiere rămân în sursă.

Încărcarea verifică formatul, dimensiunea, cota și checksum-ul. Un upload bazat pe o versiune anterioară rămâne separat ca `CONFLICT`. Restaurarea refuză să suprascrie un fișier local diferit. Pilotul nu șterge automat istoricul. Capturarea și restaurarea automată prin worker, carantina durabilă cu retry și backup-ul pe alt server rămân necesare înainte de utilizare în producție. Păstrați discul sursă și exportați metadatele împreună cu fișierele Vault către un volum independent. Verificați checksum-urile și exersați restaurarea offline înainte de a activa retenția.

## Distribuție și licențe

Fiecare rig eligibil trebuie să citească de pe SSD local. Distribuția online trebuie să scrie într-un director de staging și să verifice SHA-256 înainte de publicare. Versiunile utilizate de VM-uri se păstrează imuabile până se încheie toate sesiunile. Acest pilot nu transferă jocuri pe alte rig-uri. Înaintea unui transfer, verificați drepturile de distribuție și de utilizare comercială cu Steam și editorul. Steam și Rockstar gestionează autentificarea și dreptul de lansare în VM. Raportul Proton menționează compatibilitate variabilă între versiuni. Testul efectiv validează numai Story Mode.

- [GTA V Enhanced pe Steam](https://store.steampowered.com/app/3240220/Grand_Theft_Auto_V_Enhanced/)
- [Transferuri locale Steam](https://help.steampowered.com/en/faqs/view/46BD-6BA8-B012-CE43)
- [Raportul Valve Proton pentru GTA V Enhanced](https://github.com/ValveSoftware/Proton/issues/8495)

## Verificări

| Criteriu | Rezultat |
|---|---|
| Identificarea și protejarea instalării sursă | PASS, sursa accesată read-only |
| Joc disponibil într-o VM fără redescărcare | PASS pentru montarea fișierelor în VM Ubuntu cu RTX 4090. Validarea din Steam rămâne separată. |
| Recunoaștere de către Steam pentru cont autorizat | PASS, confirmată de utilizator în pilot. |
| Lansare Story Mode | PASS, confirmată de utilizator în două VM-uri pilot. |
| Bază comună reutilizată de mai multe VM-uri | PASS, două guest-uri KVM succesive |
| Izolarea scrierilor din VM-uri | PASS, markerul din primul overlay absent în al doilea |
| Extragere automată din VM la oprire | NOT TESTED |
| Salvări stocate central | PASS, două fișiere reale importate în Vault |
| Salvări versionate | PASS, test PostgreSQL și filesystem |
| Restaurare într-o VM nouă | PASS, două fișiere verificate octet cu octet, iar utilizatorul a confirmat continuarea progresului în Story Mode. |
| VM nouă pe alt GPU | NOT TESTED |
| Streaming în browser | PASS pentru cadru real Selkies prin WebSocket și NVENC activ. Clientul Chrome de pe MacBook rămâne NOT TESTED. |
| Time Wallet | PASS în suita software, NOT TESTED într-o sesiune hardware a acestui pilot |
| Revenire la mining după testul de gaming | PASS după pilotul Ubuntu RTX 4090, inclusiv share-uri acceptate la toți cei cinci mineri. Testul cu GTA lansat rămâne NOT TESTED. |
| Păstrarea progresului dacă Vault devine indisponibil | NOT TESTED, fluxul worker necesită integrare |
| Prevenirea suprascrierii accidentale | PASS, test de conflict în Vault |
| Dashboard cu bibliotecă reală | PASS pentru catalogul din PostgreSQL și rutarea HTTPS, acces vizual pe MacBook NOT TESTED |
| Scheduler selectează rig după joc | NOT TESTED |
| Transfer jocuri între rig-uri | NOT TESTED |
| Date și servicii existente protejate | PASS, sursa montată read-only și deconectată. Ceilalți patru mineri au continuat să ruleze. |

Testele KVM au folosit logurile seriale din `/var/tmp/pcg-vm-check.HbMPmyvQ/` și `/var/tmp/pcg-vm-check.qy3gGJBR/`. Primul test a eșuat când initramfs încerca să creeze `/dev` deja existent. După corecția `mkdir -p`, ambele teste au trecut. Suita software a trecut 25 de teste.

Primul pilot Ubuntu a montat corect vdb, dar a eșuat la atribuirea permisiunilor înainte ca utilizatorul gaming să fi fost creat. Al doilea pilot a trecut după corectarea ordinii din cloud-init. Logul este în `/var/tmp/private-cloud-gaming-pci.rDjEN6Ia`. Testul a confirmat montarea build-ului 25971420, NVIDIA GeForce RTX 4090, un mesaj video Selkies de 27.702 bytes, o sesiune NVENC activă și share-uri noi acceptate pentru fiecare dintre cei cinci mineri. VM-ul a fost oprit la final.

## Pilot interactiv GTA V Enhanced

Pe dashboardul privat Tailscale, contul `paul` poate alege **Biblioteca de jocuri → Pornește pilotul GTA V Enhanced**. Controlerul limitează pilotul la rig 2, RTX 4090 `c1:00.0` și build-ul local 25971420. Fiecare pornire creează două overlay-uri, unul pentru Ubuntu și unul pentru bibliotecă. La oprire, launcherul păstrează ambele discuri cu acces root pentru recuperare până ce progresul este verificat în Vault.

Pilotul configurează biblioteca `/mnt/pcg-games` în profilul curat Steam, marchează ca încheiată configurarea GNOME pentru utilizatorul `gaming` și pornește automat clientul prin autostart. Steam poate actualiza clientul la prima lansare. Autentifică-te manual și verifică în Library titlul Grand Theft Auto V Enhanced. Dacă Steam încearcă o descărcare integrală, pune-o pe pauză și investighează biblioteca configurată.

La testul de salvare, ieși normal din Story Mode și așteaptă eventualele sincronizări din interfețele launcherelor. Ține desktopul deschis pentru capturarea slotului prin agentul QEMU. Folosește snapshot-ul restricționat al guest-ului ca intrare pentru `scripts/commit-gta-pilot-save.py SESSION PARENT` și verifică rezultatul și checksum-ul înainte de închiderea VM-ului. Păstrează overlay-urile dacă operația eșuează sau dacă Vault raportează CONFLICT.

Pilotul interactiv `cf91413d-469f-4c7d-a7d6-0570c791e078` a expirat. Am recuperat din overlay-ul privat, montat read-only după oprire, slotul `SGTA50015` și copia `.bak`. Versiunea Vault `b5271d34-d693-438e-a0ee-5e1bffca2fb2` este COMMITTED, cu SHA-256 verificat după scriere. Versiunea anterioară a fost păstrată. Fișierele recuperate au timestamp 11:14:47 UTC. Progresul din joc rămâne de confirmat de utilizator într-o VM nouă.

În pilotul nou `4bb42fdf-4201-4544-b9c9-aa891a3b95d5`, utilizatorul a găsit GTA V Enhanced în Steam, a pornit jocul până la meniul principal și l-a închis. Snapshot-ul nu a găsit salvări locale. Versiunea `b5271d34-d693-438e-a0ee-5e1bffca2fb2` a fost restaurată în prefixul Proton al bibliotecii private, iar cele două fișiere au fost recitite și comparate cu Vault-ul. Utilizatorul a relansat GTA V Enhanced Story Mode și a confirmat că jocul a continuat de la progresul restaurat. Fluxul pilot a fost asistat de operator.

### Importul local GTA V Legacy

Legacy (AppID 271590) se descarcă prin Steam pe discul Ubuntu al pilotului. Build-ul se copiază într-o imagine QCOW2 proprie după ce Steam indică instalarea completă. Monitorul folosește o sesiune autorizată de pe rig 2 și așteaptă ca streamul și jocul să nu mai fie folosite înainte de a cere oprirea pentru import. Copiază numai fișierele instalării și manifestul filtrat. După verificare, catalogul marchează build-ul INSTALLED. Compatibilitatea Legacy și lansarea din dashboard necesită validare separată.

Un incident la deploy a oprit sesiunea din timpul descărcării. Migrarea bazei de date a fost apoi aplicată, iar descărcarea a fost reluată într-o sesiune cu copii private ale ambelor overlay-uri. Protecția temporară prelungește reconectarea numai pentru această sesiune, până la 24 de ore și în limita timpului disponibil.

GTA V Legacy build `24129523` a fost importat din pilotul `2de714ab-0064-48be-9f47-30e3aa87b20b`. Steam a raportat AppID 271590, instalare completă și 129.095.667.634 bytes. Imaginea imuabilă este `/var/lib/libvirt/images/gaming-pilot/library/271590/24129523/base.qcow2`. Comparația cu sursa, verificarea QCOW2 și testele KVM cu două overlay-uri separate au trecut. Am verificat prezența executabilului `GTA5.exe` din guest și izolarea scrierilor. Lansarea Legacy prin Steam într-o sesiune de gaming rămâne de validat.

Biblioteca din dashboard afișează coperți selectabile și plăcile disponibile pentru build-ul ales. Pentru contul pilot, ambele ediții se pot porni de pe gateway-ul privat și de pe cel public. Workerul execută sesiunile de bibliotecă pe cele cinci RTX 4090 de pe rig 2. Într-un pilot hardware Legacy, Ubuntu a montat build-ul 24129523, a detectat RTX 4090 și a transmis cadre Selkies cu NVENC. Lansarea jocului după autentificarea Steam rămâne un test separat.

### Biblioteca ca punct de intrare

După autentificare se deschide biblioteca. Utilizatorul alege coperta jocului, ediția și GPU-ul înainte de a porni. Sesiunile existente se pot redeschide cu **Continuă sesiunea**. O rezervare ajunsă în interval duce la alegerea jocului și păstrează GPU-ul rezervat. Schedulerul verifică prezența build-ului pe rig. Fiecare rig poate găzdui o sesiune în configurația curentă, iar rezervările suprapuse pe același rig sunt respinse.

Pe rig 2, fiecare dintre cele cinci RTX 4090 a trecut pornirea Ubuntu cu passthrough, montarea bibliotecii Enhanced și emiterea video prin Selkies cu NVENC. Probele individuale verifică și revenirea GPU-ului la driverul NVIDIA și Pearl. Fiecare utilizator pornește Steam cu propriul cont. Probele video individuale lasă lansarea efectivă a jocului pe fiecare placă de verificat interactiv.

## Restaurare la pornirea pilotului Enhanced pe Rig 2

Workerul încarcă ultima versiune confirmată pentru titularul pilotului înainte
să oprească minerul. Verifică dimensiunea și SHA-256 și transmite fișierele
printr-un seed privat al VM-ului. Guestul le restaurează în prefixul jocului
înainte să lanseze Steam. Un fișier local divergent oprește inițializarea
bibliotecii. Copiile din Vault rămân disponibile pentru recuperare.
Restaurarea byte-for-byte și refuzul suprascrierii au fost verificate separat.
Lansarea jocului și verificarea conținutului din meniul de încărcare trebuie
confirmate într-o sesiune reală.
