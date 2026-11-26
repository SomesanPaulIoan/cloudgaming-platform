# Operațiuni

```sh
systemctl --user status private-cloud-gaming-web
systemctl --user restart private-cloud-gaming-web
journalctl --user -u private-cloud-gaming-web -n 60
curl -fsS http://127.0.0.1:8873/health
docker ps --filter name=pearl-miner
nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name --format=csv
```

Pentru PostgreSQL folosește pg_ctl din runtime/tools/usr/lib/postgresql/16/bin, cu LD_LIBRARY_PATH către runtime/tools/usr/lib/x86_64-linux-gnu. Directorul `-D` este calea absolută către runtime/db. La start folosește `-o "-c listen_addresses='' -k $PWD/runtime/socket -p 55432"` și jurnalul runtime/postgres.log. Acest deploy de verificare necesită repornirea explicită a PostgreSQL și reînregistrarea unității tranzitorii după reboot.

## Backup și actualizări ale pilotului

Aplică schema PostgreSQL înainte de publicarea codului care o folosește. Workerul pornește subprocessuri Python din checkout și poate vedea o modificare a helperului înainte de restart. Fă actualizările workerului într-o fereastră în care sesiunea este încheiată, GPU-ul este pe host, iar Pearl este sănătos.

Un backup logic PostgreSQL se face cu `pg_dump --format=custom --no-owner` către un director privat. Pentru probă, restaurează cu `pg_restore --exit-on-error` într-o bază temporară distinctă și compară numărul de conturi, sesiuni și tranzacții. Backupul local protejează împotriva unor greșeli de aplicație, dar o copie de recuperare trebuie păstrată pe o destinație separată de SSD-ul rig-ului.

Pentru discul personal folosește `sudo bash scripts/backup-personal-disk.sh ID_CONT PUNCT_MONTARE` într-o fereastră de mentenanță, cu VM-ul oprit și admiterea oprită. Scriptul cere alt volum, blochează pornirea VM-ului pe durata copierii și verifică imaginea cu `qemu-img check` și `qemu-img compare`. Validează restaurarea pornind o clonă izolată înainte de a înlocui discul funcțional.

Profilul Performanță folosește 8 vCPU și 24 GiB. Dashboardul îl arată când un worker disponibil îl anunță. Selectează profilul înainte de pornirea VM-ului și păstrează același disc al contului.

## Rezervări preplătite GPU

Dashboardul folosește soldul de timp existent. Un interval costă exact durata lui, debitată atomic la confirmare. Nu există plată în bani sau taxare suplimentară când rulează VM-ul în acel interval. Titularul poate porni din „Rezervări” cât timp intervalul este activ, inclusiv dacă soldul disponibil a ajuns la zero. Un interval rezervat și nefolosit rămâne debitat.

Rezervările sunt permise pentru GPU-uri înregistrate de un worker validat. Alegerea GPU-ului la pornire este explicită sau automată. Alocările obișnuite se opresc cu 10 minute înaintea următorului interval protejat pe aceeași placă, pentru cleanup. Rezervările pe aceeași placă păstrează 10 minute între ele. Timpul de pornire intră în perioada rezervată. Incidentele se verifică pe baza istoricului sesiunii și se compensează manual atunci când platforma nu livrează intervalul.

## Pornire la rece pe Rig 2

Pentru sesiunile temporare de browser, launcherul preferă imaginea imuabilă
`golden-browser-v2.qcow2` din directorul `/var/lib/libvirt/images/gaming-pilot`.
Imaginea include Selkies 2.2.1 și clientul Steam actualizat într-un guest
izolat, fără autentificare. La montarea bibliotecii, clientul este copiat
în profilul Steam privat al sesiunii. Valve poate publica actualizări noi
după construirea imaginii.

Constructorul este `guest/build-browser-refresh.sh`. Publică o copie verificată
sub un nume nou, cu permisiuni 0444, după `qemu-img check`, verificarea SHA-256
și `guest/verify-image.sh IMAGINE --browser-image`. Imaginea maschează
`systemd-networkd-wait-online.service` în guest. Clona de validare fără GPU
a ajuns la cloud-init final după aproximativ 10 secunde și a verificat HTTPS
către Steam la 12,06 secunde de uptime.
Într-o sesiune anterioară, comanda libvirt de creare a domeniului a durat
aproximativ 84 de secunde. Launcherul înregistrează acum această durată sub
`libvirt_create_seconds` în logul de pornire.

Pentru rollback, scoate versiunea din lista launcherului. Sesiunile noi vor
folosi `golden-browser-fast-v1.qcow2`, apoi `golden.qcow2` dacă prima lipsește.
Păstrează orice
imagine care figurează ca backing file într-un overlay existent. Discurile
personale și imaginile vechi rămân independente de selecția versiunii rapide.
