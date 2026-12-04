# CloudGaming.ro — Implementation Progress

Ultima actualizare: **2026-12-04 21:00 UTC**

## Etapa curentă

**Phase 7 — production qualification.** Codul de hardening este activ în
producție, cele 19 VM-uri sunt pe release-ul Windows curent și catalogul este
disponibil. Verdictul rămâne **NO-GO** până la dovada unui prim cadru video
end-to-end printr-o rețea externă, testarea A→B→A, backup off-host și
validarea juridică/licențele.

## Release activ

| Componentă | Versiune / dovadă |
|---|---|
| Control plane | commit `f6617fd`, tag `production-hardening-20261204-r4-control-plane` |
| Windows worker source | commit `b0383e0`, pe `cloudgaming-v2` |
| UI compensation/artwork | commit `69533fc`, inclus în control plane |
| Audit / release tag v2 | `production-hardening-20261204-r4` |
| Pachet Windows | `/opt/cloudgaming-windows-all-20261204T2036Z` |
| Symlink live | `/opt/cloudgaming-windows-all-current` → pachetul de mai sus |
| Manifest pachet | `f02bc1c93ad73b6410efc713af72181807f6feff63c2f50442dfd34b6600b296` |
| Fișiere manifest | 601, verificate SHA-256 pe toate cele 4 hosturi |

Pachetul include explicit `windows-redist/VC_redist.x86.exe`,
`VC_redist.x64.exe` și `directx_Jun2010_redist.exe`. Fișierele și directoarele
sunt deținute de `root`, iar fișierele sunt read-only.

## Migrații aplicate în producție

```text
migrations/account-access-status.sql
migrations/incidents-and-compensation.sql
migrations/session-not-started-compensation.sql
migrations/waitlist.sql
migrations/asset-health.sql
migrations/session-startup-metrics.sql
```

Migrațiile sunt additive și au fost reaplicate idempotent. Regula
`SESSION_NOT_STARTED` este acum **3600 secunde**, nu zero.

## Reconcilierea datelor live

| Indicator | Valoare |
|---|---:|
| Conturi totale | 160 |
| Conturi istorice păstrate | 153 |
| Conturi `APPROVED` | 11 (5 istorice + 6 sintetice) |
| Conturi `PENDING` | 149 |
| Ledger total | 234.109 secunde |
| Sesiuni | 391 |
| Versiuni de salvări | 62 |
| Incidente | 32, din care 7 deschise |
| Sesiuni active la finalul ciclurilor | 0 |

Cele 148 de conturi istorice în așteptare au rămas `PENDING`. Nu s-a aprobat
automat niciun cont necunoscut. Cele 5 aprobări istorice au fost păstrate.

## Acces comercial

- Gate-ul central este fail-closed: un token este valabil numai pentru un cont
  cu `access_status='APPROVED'`.
- `PCG_WINDOWS_CUSTOMER_ACCOUNTS` și `PCG_WINDOWS_CS2_ACCOUNTS` au fost
  eliminate din cod și din configurația serviciului.
- Toate cele 19 poziții sănătoase sunt returnate pentru orice cont aprobat.
- Aprobarea individuală și bulk este auditată.
- Emailul de aprobare este livrat prin coada durabilă.
- Contul sintetic `PENDING` primește 403 la login.

## Infrastructură și cicluri VM

- Ciclurile 1 și 2 fuseseră finalizate înainte de această sesiune.
- Ciclul 3 a validat release-ul de tranziție.
- Ciclul 4 a oprit și pornit simultan toate cele 19 VM-uri; toate au publicat
  din nou heartbeat.
- Ciclul 5 a repetat oprirea/pornirea simultană; rezultat final:
  **19/19 sloturi `idle`, heartbeat proaspăt, 0 sesiuni active**.
- Toate VM-urile au rămas pornite.
- Toate cele 4 hosturi au serviciile worker active.
- GPU-ul de boot Rig 1 `0000:65:00.0` a fost recuperat corect după ce excepția
  aprobată `allow_boot_gpu` a fost păstrată și în recovery.

## Teste executate

| Suită / verificare | Rezultat |
|---|---|
| Control plane, bază PostgreSQL nouă | **125 teste OK, 15 omise** |
| Windows catalog/player targeted suite | **29 teste OK, 1 omis** |
| Profile replication | **1 test OK** |
| VFIORecoveryTests pe worktree-ul de producție | **3 teste OK** |
| Compensare pentru 5 utilizatori | **PASS**, 5 claim-uri × 3600 secunde |
| Compensare înainte de primul cadru | **PASS**, 0 refund, 3600 bonus, idempotent |
| API catalog public | `/api/catalog-availability` → `available=true` |
| Health public | `200 {"ok":true}` |
| UI responsive | fără overflow orizontal la 390 px |
| Scanare copy public | fără `pilot`, `beta`, `early access`, `experimental` |
| Monitor extern pe Rig 4 | **activ**, verificare la 1 minut; certificat 77 zile |
| Self-test SMTP monitor extern | **PASS**, subiect marcat `TEST` |
| External monitor failure handling | **5 teste OK** pentru HTTP/TLS outage |

Testele omise necesită hardware sau contracte care nu sunt disponibile în
același mediu; nu sunt considerate reușite.

## Compensare live pe conturi sintetice

Un incident sintetic a afectat cinci sesiuni și cinci conturi aprobate.
Rezultat verificat în PostgreSQL:

- un singur incident grupat;
- câte un claim pentru fiecare dintre conturile `159–163`;
- `refund_seconds=0`;
- `bonus_seconds=3600`;
- status `NOTIFIED`;
- fără dublare la procesare repetată;
- cinci emailuri de compensare trimise către aliasurile sintetice ale
  proprietarului.

Captura finală:
`runtime/production-hardening-test/screenshots/compensation-message.png`.

Textul afișat, verificat în browser:

> Ne pare rău pentru întreruperea sesiunii tale. Sesiunea nu a consumat timp.
> În plus, pentru inconvenientul creat, ți-am oferit o oră suplimentară de
> gaming, din partea noastră. Soldul actualizat este 1 h. Poți relua jocul dacă
> există capacitate disponibilă sau poți face o nouă rezervare.

## Streaming și startup — măsurători curente

Sesiune GTA reală pe Rig 1, GPU
`GPU-c4883078-f9cb-def5-46a3-559bfc229111`:

| Etapă / metrică | Rezultat |
|---|---:|
| Request → `PREPARING_STREAM` | 126,27 s |
| Warm preparation total | 75,85 s |
| Fereastra joc selectată | 77,7 s după warm preparation |
| Captură WGC | 57,1 FPS mediu |
| Cadre capturate în proba finală | 2.998 |
| Cadre abandonate de captură | 0 |
| Primul cadru în browser | **nu s-a produs** |
| Cleanup până la starea terminală | 178,0 s |

Senderul a produs captură reală și a acceptat SDP. Browserul local și rigul
erau în aceeași rețea NAT/public IPv4, iar cele trei încercări ICE au eșuat
înainte de transport. Din acest motiv, rezultatul nu este considerat eșec al
encoderului și nici dovadă WAN reușită. Este necesar un browser pe o rețea
publică independentă.

## Artwork și UI

- Imaginile GTA și CS2 se încarcă cu HTTP 200.
- Cardurile aveau un defect de stacking care ascundea arta; a fost corectat.
- Hero-ul bibliotecii și cardurile specifice jocurilor sunt vizibile.
- Termenii de artwork rămân supuși validării drepturilor comerciale.

## Probleme rămase

### P0

1. Primul cadru video end-to-end nu a fost dovedit pe release-ul curent
   printr-o rețea externă.
2. A→B→A cu Steam, profil, salvare, clipboard și token nu este dovedit pe
   hardware real.
3. Nu există copie criptată off-host și restore complet din aceasta.
4. Drepturile comerciale pentru Windows, NVIDIA, Steam, Rockstar, GTA și CS2
   nu au validare finală.

### P1

1. Monitorul rulează independent pe Rig 4; un al doilea host în afara rețelei
   CloudGaming rămâne recomandat pentru dezastre la nivel de ISP.
2. Latența input-to-display WAN curentă nu este măsurată.
3. Nu s-a executat fereastra de 19 sesiuni comerciale simultane.
4. Steam Guard, update-ul de joc și launcher-ele suplimentare nu sunt testate.
5. Profilul persistent pentru un cont aprobat nou trebuie validat separat de
   accesul la catalog.
6. Incidentele sintetice vechi trebuie curățate sau rezolvate operațional.

## Politica de testare actualizată

Soak testing de 72 ore și sute de cicluri repetitive **nu sunt gate-uri de
lansare**. S-au executat 5 cicluri de pornire/oprire pentru cele 19 VM-uri.
Monitorizarea permanentă va furniza istoricul de uptime, rebooturi și
incidente după lansare.

## Următoarele acțiuni

1. Execută testul WAN dintr-o rețea publică independentă.
2. Rulează A→B→A pe același rig și pe alt rig.
3. Configurează storage off-host criptat și testează restore.
4. Instalează monitorul extern pe hostul independent autorizat.
5. Rezolvă incidentele sintetice și păstrează dashboard-ul operațional curat.
6. Finalizează validarea juridică și licențele.
7. Repetă scorecard-ul numai pe dovezi noi.
