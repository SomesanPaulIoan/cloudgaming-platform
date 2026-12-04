# Phase 10 · Calificare Rust pe Rig 2 și Rig 3

## Profil și izolare

Profilul de control este Selkies Rust `1af613f`, H.264 NVENC P3, intrare directă, 1920×1080 la 60 Hz, 15 Mbps, cerere de jitter buffer de 50 ms, 8 vCPU și 16 GiB. Admiterea pe Rig 2 și Rig 3 se face numai pe slotul QA 01, pe porturile 51000/52000, cu entitlement valid, GPU exact, marker backend și un singur IPv4 autorizat. Endpointurile de management rămân în rețeaua existentă. Transportul comercial folosește același flux stabilit. Oprirea markerilor QA revocă admiterea de sesiuni noi.

Chrome de probă rulează pe Rig 4, în rețeaua externă față de Rig 2 și 3. Portul DevTools ascultă numai pe loopback. Un tunel SSH cu cheie temporară, expirare, sursă Tailnet fixă și destinație limitată la acel port controlează browserul. UDP media circulă prin rutarea publică. Automatizarea fixează portul urmărit și capturează numai antetele traficului QA la ambele capete. Rezultatele clientului headless pot include schedulingul deficitar al hostului Rig 4. Metricile senderului și capturile de pe uplinkul rigului sunt importante pentru separarea browserului de motor.

În timpul integrării am întâlnit incompatibilitatea dintre worker și modulul de verificare instalat, filtrele de egress care refuzau adresa rețelei opuse și rescrierea candidatului ICE local care cunoștea doar Rig 4. Testele inițiale au eliberat VM-urile și GPU-urile. Am sincronizat modulele workerului, am permis numai endpointul UDP QA autorizat și am adăugat maparea exactă în proba locală. Backup-ul workerului Rig 2 este identificat în `runtime/phase10/rig2-worker-backup`.

## Rig 3

Workerul a fost readus activ prin crearea directorului `/run/user/1000/pcg-browser` cu proprietarul și modul existent pe rigurile sănătoase. Un drop-in systemd adaugă dependența de runtime-ul utilizatorului și creează directorul la fiecare pornire. Prima probă VFIO a respectat oprirea de siguranță deoarece PID-urile de pe GPU nu aparțineau minerului așteptat. Toate cele cinci containere vedeau alte GPU-uri decât cele declarate în configurare. O corecție a specificației individuale nu a fost suficientă și a fost retrasă. `/etc/cdi/nvidia.yaml` conținea minori NVIDIA vechi. După regenerare cu același set de nume CDI, toate cele cinci containere au fost pornite și verificate separat pe BDF-ul atribuit. Backup pe Rig 3 în `/var/lib/pcg-rig3-cdi-rollback.x92d8jOU`.

## Rig 4

Observație read-only. Rig 3 și Rig 4 folosesc Linux 6.8.0-149, TSC, `acpi_idle`, `schedutil`, patru noduri NUMA și patru dispozitive IOMMU listate. Plăcile de bază sunt S8030GM4NE-2T V4.03 și S8030GM2NE V4.04. Slotul 42 negociază în ambele Gen3 ×16. În eșantion, GPU-urile de pe Rig 4 erau în jur de 71–79 °C și 342–363 W sub workload Pearl, iar cele vizibile atunci pe Rig 3 erau în jur de 71–79 °C și 287–307 W. Eșantionul nu măsoară tranzienți de alimentare. BMC Rig 4 a raportat SEL plin și intrări PCI PERR; Rig 3 a raportat SEL plin cu overflow și ultima intrare în septembrie. Logurile BMC complete și măsurarea SMI din firmware rămân separate. Nu s-a schimbat BIOS-ul, driverul, politica de putere sau configurația fizică.

După repararea mapării CDI, Rig 3 a trecut un benchmark NVENC independent în VM cu 7.200 de cadre prin VFIO. Lock maxim 15,16 ms și interval maxim 30,20 ms, cu zero episoade de 100 ms. Cleanup-ul a încheiat sesiunea, workerul a rămas activ și toate cele cinci mapări Pearl au fost reverificate după reatașarea GPU-ului.

O probă `rtla hwnoise` de 60 s, pe CPU 12, 500 µs per 100 ms, cu prioritate normală, a raportat un episod HW de **107.535 µs** și zero NMI în Rig 4. Aceeași probă pe Rig 3 a raportat zero evenimente peste pragul de 20 µs. Motorul de trasare a fost activat temporar și nu cuantifică tipul exact de blocaj firmware. Rezultatul este compatibil cu un blocaj sub nivelul schedulingului obișnuit; nu dovedește o anumită SMI. SEL-urile sunt pline, iar pe Rig 4 există intrări PCI PERR. Nu am șters SEL-ul.

## Matrice end-to-end Rig 2

| Scenă | Durată | FPS P1 / P5 / P50 | Freeze-uri / ms | Prezentare P99,9 | Encoder RTP P99,9 | RTT ICE P50/P95 | Jitter P50/P95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Video 1080p60 | 619,5 s | 58 / 59,33 / 60 | 0 / 0 | 33,5 ms | 3 ms | 3 / 8 ms | 2 / 3 ms |
| Desktop în mișcare | 619,5 s | 58,66 / 59,33 / 60 | 1 / 177 | 33,4 ms | 2 ms | 3 / 5 ms | 1 / 4 ms |
| SuperTuxKart | 619,5 s | 55,10 / 59,98 / 60 | 4 / 726 | 133,3 ms | 3 ms | 3 / 5 ms | 1 / 3 ms |

Referința Rust Rig 4 pe același video a avut 5, 15 și 9 freeze-uri în trei probe de 619,5 s, P5 aproximativ 51,3–52 și encoder P99,9 între 142 și 151 ms. Rig 2 a arătat 0 intervale RTP de 80 ms sau mai mari pe uplink, cu P99,9 de 26,38 ms la egress. La client, P99,9 a fost 114,56 ms. Controalele CPU pe browserul Rig 4 au identificat 29 perechi de întârzieri de cel puțin 100 ms în timpul ferestrei eșantionate. Toate s-au suprapus cu intervale de recepție RTP lungi, deși browserul nu a raportat freeze-uri în această probă. Comparația nu atribuie toate diferențele CPU-ului server: ruta a fost inversată, iar browserul de probă rulează acum pe Rig 4.

ICE a nominalizat UDP `prflx → host`, cu adresa publică Rig 2 și pachete media observate pe portul QA la ambele capete. Exportul efectiv al monitorului a fost descărcat în contextul Chrome și transferat prin SSH pe controller. Prima probă scurtă a generat export cu 88 de eșantioane și zero freeze-uri. Colectorul a fost corectat să citească fișierul pe hostul browserului pentru probele lungi.

În desktop, Chrome a măsurat 12 din 12 răspunsuri de input. Mediana până la primul cadru cu schimbarea vizibilă a fost 28,6 ms, iar maximul 44,5 ms. Proba Rust precedentă pe Rig 4 a raportat mediană de 51 ms în Phase 7 și 42,9 ms în Phase 8. Diferența include schimbarea hostului client. Fullscreen, pointer lock și gamepad sintetic până în evdev au trecut. După redeschidere, sesiunea a redat din nou pe o pereche ICE directă cu aceeași VM READY. Niciun interval RTP la egress nu a depășit 80 ms în fereastra corelată a probei.

SuperTuxKart a raportat 119,42 FPS nativ pe Rig 2 (80.405 cadre în 673,32 s), față de 116,62 pe Rig 4. Browserul a raportat 4 freeze-uri / 726 ms față de 5 / 947 ms în referința Rust Rig 4. Valorile la egress separă importantele diferențe dintre sender și client: Rig 2 are zero intervale de minimum 80 ms pe uplink. Cel mai mare interval corelat de prezentare, 200 ms, a avut 33,4 ms la egress și 201,16 ms la ingressul Chrome. Alt episod de 183,4 ms a avut numai 16,74 ms la egress, iar unul de 166,7 ms avea ≈17 ms la ambele capete, până la recepție. Aceste măsurători localizează întârzierile după Rig 2. Ruta și hostul de recepție pot contribui diferit, deci validarea fizică pe MacBook rămâne necesară.

În proba separată A/V pe Rig 2, semnalele audio Opus și flash-urile video au fost primite în 7 din 7 perechi. Diferența mediană între detecția tonului în Web Audio și prezentarea estimată a fost 49,8 ms, în intervalul 32,4–117,6 ms. Chrome nu a furnizat perechi `estimatedPlayoutTimestamp`. Analizorul Web Audio are buffer propriu și nu măsoară offsetul fizic dintre difuzor și panou.

Smoke-ul Rust Rig 3 a trecut 120 s prin domeniul public, cu ICE UDP `prflx → host`, RTX 5080 dedicat, 8 vCPU și 16 GiB. FPS P1/P5/P50 53,62/58,67/60, zero freeze-uri, encoder P99,9 de 2 ms, RTT ICE P50/P95 3/6 ms și input median 28,8 ms (12/12). Reconectarea pe aceeași VM a trecut. Proba scurtă s-a suprapus cu testul A/V pe Rig 2 la același host de browser. Aceasta este verificarea funcțională end-to-end pe Rig 3. Matricea lungă și calificarea comercială rămân separate.

## Acces owner și închidere

În toate cele trei probe lungi Rig 2, encoderul RTP a rămas la P99,9 de cel mult 3 ms și uplinkul nu a avut pauze RTP de minimum 80 ms. Am deschis QA pe Rig 2 pentru verificarea GTA pe MacBook și am păstrat vizibile cele patru freeze-uri ale browserului de probă în comparație. Selectorul autentificat de pe domeniul public a afișat RTX 4090 și opțiunea WebRTC direct. Cererea anonimă a fost refuzată cu HTTP 401. Entitlementul proprietarului are trei porniri în trei ore și este legat de IPv4-ul autorizat anterior. Timerul activ dezactivează entitlementul și retrage markerii la expirare. Pentru activarea pe toți clienții ar fi necesară o calificare separată.

Am oprit Chrome temporar pe Rig 4, am revocat cheia CDP, am retras profilul temporar AppArmor și am confirmat `current_tracer=nop`. Toate sesiunile benchmark au ajuns în stări terminale, cu zero debitări și zero operațiuni de ledger. Inventarul raportat disponibil a revenit la 4/5/5/5 și `/health` a răspuns HTTP 200. Verificările locale au raportat 49 teste trecute și 59 omise, cu zero eșecuri. Sumarele probelor lungi sunt în `runtime/phase10/rig2-*-r2.json`.
