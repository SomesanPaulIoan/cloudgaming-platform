# Reconcilierea alertelor 4–5 decembrie 2026

Fereastra analizată este `2026-12-04 20:08:00 UTC` –
`2026-12-05 07:01:00 UTC`. Sursa este baza control plane-ului, tabela
`incidents` și cozile `incident_notifications`; orele sunt UTC.

## Rezultat

- 46 incidente și 83 emailuri acceptate de SMTP.
- 34 incidente `RIG_OFFLINE` (68 emailuri).
- 12 incidente `SESSION_FAILURE` (15 emailuri).
- Un singur eveniment hardware real: Rig 4 și-a pierdut alimentarea la
  `22:09:26`, a revenit la `22:31:47`, iar capacitatea a revenit automat la 19.
- Toate cele 12 incidente `SESSION_FAILURE` au fost pe contul administratorului
  sau pe `rig-compensation-test`; niciun client real nu a fost afectat.
- Restul incidentelor `RIG_OFFLINE` au fost tranzitorii sau restarturi
  controlate. Nu există dovezi de oprire reală a hosturilor.

Uptime-ul exact al hosturilor Rig 1, Rig 3 și Rig 4 nu a putut fi citit în
această fereastră deoarece cheia de audit este încă respinsă prin SSH.
Heartbeat-urile, VM-urile și agenții au fost corelate din baza control
plane-ului. Lipsa SSH este documentată ca blocaj, nu completată prin presupuneri.

## Toate incidentele

| Ora | Categorie | Rig | Durată | Emailuri | Clasificare |
|---|---|---:|---:|---:|---|
| 20:08:08 | SESSION_FAILURE | rig4 | 7603 s | 1 | diagnostic administrator |
| 20:19:15 | SESSION_FAILURE | rig1 | 6936 s | 1 | diagnostic administrator |
| 20:23:35 | RIG_OFFLINE | rig1 | 411 s | 2 | tranziție control plane, patru riguri simultan |
| 20:23:35 | RIG_OFFLINE | rig2 | 379 s | 2 | aceeași cauză agregată |
| 20:23:35 | RIG_OFFLINE | rig3 | 413 s | 2 | aceeași cauză agregată |
| 20:23:37 | RIG_OFFLINE | rig4 | 453 s | 2 | aceeași cauză agregată |
| 20:37:34 | RIG_OFFLINE | rig1 | 182 s | 2 | heartbeat tranzitoriu |
| 20:37:34 | RIG_OFFLINE | rig2 | 167 s | 2 | heartbeat tranzitoriu |
| 20:37:34 | RIG_OFFLINE | rig3 | 167 s | 2 | heartbeat tranzitoriu |
| 20:37:34 | RIG_OFFLINE | rig4 | 167 s | 2 | heartbeat tranzitoriu |
| 20:43:28 | RIG_OFFLINE | rig1 | 184 s | 2 | heartbeat tranzitoriu |
| 20:43:28 | RIG_OFFLINE | rig2 | 167 s | 2 | heartbeat tranzitoriu |
| 20:43:28 | RIG_OFFLINE | rig3 | 167 s | 2 | heartbeat tranzitoriu |
| 20:43:28 | RIG_OFFLINE | rig4 | 169 s | 2 | heartbeat tranzitoriu |
| 20:49:32 | SESSION_FAILURE | rig-compensation-test | 295 s | 2 | test sintetic de compensare |
| 21:18:05 | SESSION_FAILURE | rig2 | 3406 s | 1 | diagnostic administrator |
| 21:34:45 | SESSION_FAILURE | rig2 | 2371 s | 2 | diagnostic administrator |
| 21:42:31 | SESSION_FAILURE | rig2 | 1905 s | 2 | diagnostic administrator |
| 21:46:04 | RIG_OFFLINE | rig1 | 97 s | 2 | restart/heartbeat tranzitoriu |
| 21:46:16 | RIG_OFFLINE | rig2 | 98 s | 2 | restart/heartbeat tranzitoriu |
| 21:46:16 | RIG_OFFLINE | rig3 | 74 s | 2 | restart/heartbeat tranzitoriu |
| 21:46:39 | RIG_OFFLINE | rig4 | 87 s | 2 | restart/heartbeat tranzitoriu |
| 22:09:26 | RIG_OFFLINE | rig4 | 1341 s | 2 | **pană reală de alimentare** |
| 22:42:29 | SESSION_FAILURE | rig2 | 5925 s | 1 | diagnostic administrator |
| 22:47:48 | RIG_OFFLINE | rig2 | 300 s | 2 | restart operațional |
| 22:47:48 | RIG_OFFLINE | rig3 | 125 s | 2 | heartbeat tranzitoriu |
| 23:00:04 | SESSION_FAILURE | rig2 | 4870 s | 1 | diagnostic administrator |
| 23:31:01 | RIG_OFFLINE | rig4 | 144 s | 2 | heartbeat tranzitoriu |
| 23:42:04 | SESSION_FAILURE | rig3 | 2350 s | 1 | diagnostic administrator |
| 23:49:07 | RIG_OFFLINE | rig2 | 530 s | 2 | restart operațional |
| 23:49:09 | RIG_OFFLINE | rig3 | 134 s | 2 | heartbeat tranzitoriu |
| 00:05:07 | SESSION_FAILURE | rig2 | 967 s | 1 | diagnostic administrator |
| 00:10:54 | SESSION_FAILURE | rig2 | 620 s | 1 | diagnostic administrator |
| 00:20:36 | SESSION_FAILURE | rig2 | 38 s | 1 | diagnostic administrator, eroare TURN înainte de ofertă |
| 00:50:42 | RIG_OFFLINE | rig3 | 123 s | 2 | heartbeat tranzitoriu |
| 01:34:04 | RIG_OFFLINE | rig4 | 134 s | 2 | heartbeat tranzitoriu |
| 01:51:56 | RIG_OFFLINE | rig3 | 133 s | 2 | heartbeat tranzitoriu |
| 02:35:38 | RIG_OFFLINE | rig4 | 133 s | 2 | heartbeat tranzitoriu |
| 02:53:19 | RIG_OFFLINE | rig3 | 132 s | 2 | heartbeat tranzitoriu |
| 03:37:11 | RIG_OFFLINE | rig4 | 133 s | 2 | heartbeat tranzitoriu |
| 03:54:43 | RIG_OFFLINE | rig3 | 124 s | 2 | heartbeat tranzitoriu |
| 04:38:36 | RIG_OFFLINE | rig4 | 134 s | 2 | heartbeat tranzitoriu |
| 04:56:07 | RIG_OFFLINE | rig3 | 132 s | 2 | heartbeat tranzitoriu |
| 05:57:36 | RIG_OFFLINE | rig3 | 122 s | 2 | heartbeat tranzitoriu |
| 06:41:27 | RIG_OFFLINE | rig4 | 143 s | 2 | heartbeat tranzitoriu |
| 06:58:58 | RIG_OFFLINE | rig3 | 123 s | 2 | heartbeat tranzitoriu |

## Retrospectivă cu logica nouă

Logicile noi ar fi eliminat emailul pentru orice indisponibilitate care revine
înainte de timeout-ul de 60 s plus confirmarea de 240 s. De asemenea, cele trei
valuri simultane de la 20:23, 20:37 și 20:43 ar fi fost un singur incident
principal, nu 12. Cele 12 diagnostice administrative ar fi rămas auditabile,
dar `test_mode=true` ar fi suprimat emailurile.

Fără a inventa heartbeat-uri care nu au fost păstrate, limita superioară
reconstruită este de **4 incidente RIG_OFFLINE și 8 emailuri**: valul de la
20:23, pană reală Rig 4 de la 22:09, restartul Rig 2 de la 22:47 și
restartul Rig 2 de la 23:49. Dacă ultimele două ar fi fost declarate în
ferestre de mentenanță, rămâneau **2 emailuri** pentru incidentul real.
Această cifră este o reconstrucție, nu o redare exactă a unor eșantioane
heartbeat inexistente.

## Modificări aplicate

- timeout heartbeat 60 s;
- confirmare după 3 eșecuri și 240 s;
- recuperare după 3 succese și 60 s;
- grace la startup 180 s;
- fereastră flapping 1800 s;
- un reminder după 3600 s;
- un incident principal pentru rig/GPU/VM cu aceeași cauză;
- incident separat pentru o defecțiune reală ulterioară unui incident agregat;
- `test_mode` pentru diagnosticele administratorului și sesiunile sintetice;
- fereastră de mentenanță globală/per-rig/per-slot și blocarea alocărilor în
  această perioadă;
- monitor extern Hostinger activ la fiecare minut; starea normală a unității
  `oneshot` este `inactive (dead)` după un exit 0, iar timerul rămâne activ.

Suportul implementării:

```text
private-cloud-gaming commit 6d48d9c
private-cloud-gaming commit 9338754
private-cloud-gaming commit f5dcd58
```
