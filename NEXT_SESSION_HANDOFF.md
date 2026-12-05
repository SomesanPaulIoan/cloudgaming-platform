# CloudGaming.ro — Session Handoff

Data: `2026-12-05 10:30 UTC`. Scop: serviciu comercial de cloud gaming în
browser, Windows 11 Pro pe KVM/VFIO, fără pilot/beta. Nu există încă aprobare GO.

## Starea esențială

- Există un golden Windows 11 Pro construit și verificat hardware, dar nu este
  încă integrat în worker sau în capacitatea comercială.
- Toate cele 19 VM-uri de producție rulează încă vechea imagine `Windows 11
  Enterprise LTSC Evaluation`, build 26100, și rămân carantinate cu
  `LicenseStatus=5`, `GracePeriodRemaining=0`. Capacitatea comercială este
  **0/19**; **0/19 sloturi de producție sunt migrate**.
- Flota a revenit complet după build: 19/19 workeri activi, heartbeat proaspăt,
  0 sesiuni active. Sloturile `warm01` și `warm82`, oprite temporar pentru GPU
  și memorie, au fost repornite.
- Nu există builder, QEMU QA sau relay QA rămas activ.

## Decizii obligatorii ale fondatorului

- Toate GPU-urile sănătoase, inițial 19, sunt disponibile comercial.
- Nu există rezervă hardware permanentă și nu se aplică plafon artificial.
- Aprobarea manuală inițială a contului este singurul gate comercial permanent.
- După aprobare, utilizatorul are acces complet la funcționalitățile platformei.
- Rezervările sunt opționale; „Joacă acum” rămâne disponibil când există GPU.
- Sesiunile închise prematur fără vina utilizatorului primesc timpul taxat
  incorect restituit plus **60 minute bonus**.
- Nu se face soak testing artificial de 72 ore.
- Migrarea țintă este Windows 11 Pro standard, cu licențierea separată de
  starea tehnică. Nu se folosesc activatoare sau modificări de licențiere.
- Nu se fac achiziții, rambursări reale sau cheltuieli externe fără aprobare.
- Alertarea trebuie să fie exactă, debounced, deduplicată și fără emailuri
  repetate pentru restarturi planificate.

## Repository și cod live

- Runtime Windows: `/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2`
- Control plane: `/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming`
- Cod Windows live pe riguri: `/opt/cloudgaming-windows-all-current`
- Pachet live: `/opt/cloudgaming-windows-all-20261205T075052Z`
- Manifest pachet: `f5d26047b42878abe0f1c2f2c0cad7427a068877cc78ad07f235593db9cb1038`
- PostgreSQL: `dbname=postgres host=/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/runtime/socket port=55432`

## Acces la riguri

Cheia privată de audit rămâne pe Rig 2:
`~/.ssh/pcg-rig-audit-ed25519`. Nu copia cheia în documentație.

| Rig | Hostname | Tailscale | SSH user |
|---|---|---|---|
| 1 | `paul-ioan-somesan-rig-ai-1` | `100.121.132.6` | `paul-ioan-somesan-rig-ai-1` |
| 2 | `paul-ioan-somesan-rig-ai-2` | local | `paul-ioan-somesan-rig-ai-2` |
| 3 | `paul-ioan-somesan-rig-ai-3` | `100.123.210.104` | `paul-ioan-somesan-rig-ai-3` |
| 4 | `paul-ioan-somesan-rig-ai-4` | `100.80.13.40` | `paul-ioan-somesan-rig-ai-4` |

Exemplu:

```bash
ssh -o BatchMode=yes -i ~/.ssh/pcg-rig-audit-ed25519 \
  paul-ioan-somesan-rig-ai-3@100.123.210.104 hostname
```

Hostinger: `root@31.97.46.227`, cheie locală
`~/.ssh/pcg-hostinger-edge-ed25519`. Nu există parole în acest document.

## Hardware și configurație

Rig 1: Intel i9-10980XE, 4 GPU-uri, UDP `50000–50999`:

- `0000:17`: `GPU-c4883078-f9cb-def5-46a3-559bfc229111`, RTX 4080.
- `0000:65`: `GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd`, RTX 4080 SUPER.
- `0000:b3`: `GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae`, RTX 4080 SUPER.
- `0000:b4`: `GPU-efdf3787-4161-781d-77eb-2a325347a6bd`, RTX 4080 SUPER.

Rig 2: AMD EPYC 7402P, 5 GPU-uri RTX 4090, UDP `51000–51999`:

- `01`: `GPU-1ec8e934-9f53-ad06-d20c-20b151963b46`.
- `81`: `GPU-4d894d9b-859c-f833-0513-6f42e8c491be`.
- `82`: `GPU-26bda789-6e57-3c63-21b5-e09b564a35ca`.
- `c1`: `GPU-06177836-e3bb-94f3-4a27-93c4de292fe6`.
- `c2`: `GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311`.

Rig 3: AMD EPYC 7402, 5 GPU-uri RTX 5080, UDP `52000–52999`:

- `01`: `GPU-15f5fa6c-2058-17c3-89f8-dc2075380927`.
- `41`: `GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d`.
- `42`: `GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f`.
- `81`: `GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03`.
- `c1`: `GPU-8939991c-0fdf-e964-83bb-0350e4382890`.

Rig 4: AMD EPYC 7402, 5 GPU-uri RTX 5080, rețea separată,
UDP `53000–53999`:

- `01`: `GPU-771d085f-6921-12e9-2f44-df31e78fdec8`.
- `41`: `GPU-56ecb253-e236-149b-015c-315783c66531`.
- `42`: `GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a`.
- `81`: `GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c`.
- `c1`: `GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7`.

Toate VM-urile au 8 vCPU, 16 GiB RAM și disc virtual de 96 GiB. Serviciile
worker sunt `pcg-v2-windows-catalog@warm-rigN-<slot>.service`, respectiv
`warm01`, `warm81`, `warm82`, `warmc1`, `warmc2` pe Rig 2.

## Windows 11 Pro — golden construit

- ISO oficial Microsoft descărcat:
  `runtime/windows-media/windows11-pro-26h2-ro-ro.iso`
- Ediție: `Windows 11 Pro`, index 5, build `26300.9457`, limbă `ro-RO`.
- SHA-256 ISO:
  `f29eb5d997a7822ad8e7d6af2b9d23c9484ac86bdfd17f61cb287797cda66b13`.
- Golden: `runtime/win11pro-golden-20261205/windows.qcow2`, QCOW2 virtual
  96 GiB, 36 GiB alocați.
- Tooling și handoff: tag
  `production-hardening-20261205-r12-win11pro-golden`.
- SHA-256 imagine:
  `302a048cee63d85e751ff17bc858e80e7063f84107d0ed89d51a7895d92a889d`.
  `qemu-img check` nu a găsit erori.
- `Get-ItemProperty ... CurrentVersion` raportează `EditionID=Professional`,
  `DisplayVersion=26H2`, `CurrentBuild=26300`, `UBR=9457`. Eticheta legacy
  `ProductName=Windows 10 Pro` nu schimbă ediția.
- Licența este separată: `RETAIL`, `LicenseStatus=5`,
  `GracePeriodRemaining=0`. Golden-ul este tehnic Pro, dar **nu este eligibil
  comercial** până la activare.
- FirstBoot a instalat Steam, Sunshine, GStreamer, VC++ și a copiat pachetele
  aprobate. Markerul `windows-11-pro-bootstrap.ready` este prezent.
- NVIDIA `621.40` este instalat pe RTX 4090; `nvidia-smi` vede 24.564 MiB și
  driverul `621.40`. NVENC a codat 120 cadre 1080p în 8,97 s, iar
  `webrtcsink=true`. D3D11 și D3D12 au inițializat pe adaptorul NVIDIA.
- QGA, audio NVIDIA/HD Audio, tastatura și input-ul HID au fost verificate.
- Buildul folosește acum answer disk FAT32 cu MBR și un floppy separat pentru
  `Autounattend.xml`, deoarece WinPE enumera prea târziu discul USB. Cheia
  generică Microsoft selectează ediția Pro și nu activează licența.
- Answer media, fișierul host-side cu parola în clar, task-urile QA și
  fișierele de test au fost eliminate. Contul local `pcgbuild` rămâne în imagine
  până la pregătirea seat-ului comercial. Regenerarea answer media este
  reproductibilă cu `scripts/win11pro/build-answer-media.py`.

Golden-ul trebuie încă pregătit ca seat comercial (conturile workerului,
tasks, profiluri și overlays) și calificat într-un singur slot înainte de
propagarea pe celelalte 18.

## Rollback pregătit

Pe fiecare rig, imaginea veche este păstrată în:

```text
/var/lib/pcg-windows-catalog/rollback/20261205-pre-win11pro/
```

Copie și original au SHA-256:

```text
ab65dee00e275a41c563ae4882408105cc807a4214ad6aed19ef4baabca28310
```

Configurațiile workerilor și unitatea systemd sunt copiate în același
director. Nu șterge această copie până când Windows Pro nu este complet
calificat pe toate cele 19 sloturi.

## Alertare și monitorizare

- Control plane: tag `production-hardening-20261205-r6-control-plane`,
  commit `4fccc32`.
- Runtime de producție documentat: tag `production-hardening-20261205-r10`,
  commit `8ef87f2`.
- Tooling build Windows 11 Pro și handoff: tag
  `production-hardening-20261205-r11-handoff`.
- Alertarea are debounce/histerezis, corelare, dedup, reminder, recovery și
  `test_mode` pentru QA.
- Rollout-ul controlat a produs zero incidente false în fereastra de
  mentenanță; a existat un reminder legitim pentru licența invalidă.
- Hostinger rulează monitorul extern și timerul independent.
- Backup orar criptat GPG este activ; cheia privată rămâne pe Hostinger.
- Ultimul backup verificat: `20261205T090130Z`.

## Funcționalități comerciale existente

- Înregistrare, confirmare email, aprobare manuală, bulk approval și audit.
- Credite, ledger idempotent, facturare/reconciliere și compensații.
- Scheduler, rezervări, waitlist, coadă și capacitate dinamică.
- WebRTC direct, input, audio, fullscreen și Control+Shift+X.
- Profiluri Windows persistente, biblioteci GTA/CS2 și Save Vault.
- Alertare, dashboard, backup extern și recuperare după pană.

## Blocaje tehnice/comerciale

1. Toate VM-urile sunt Enterprise Evaluation expirat. Este necesar Windows 11
   Pro licențiat pentru hosting comercial, fără activatoare.
2. Golden-ul Pro este construit, dar nu este integrat în worker și nu există
   încă VM de producție migrată.
3. Nu există teste gameplay/TURN/WAN pe golden-ul Pro și licența îl menține
   carantinat.
4. A→B→A cu Steam/profil/salvare/token și AppLocker/Assigned Access trebuie
   validate pe Pro.
5. Drepturile Windows/NVIDIA/Steam/Rockstar/GTA/CS2/artwork nu sunt confirmate
   juridic.
6. Startup-ul măsurat anterior rămâne ~177 s până la primul cadru. Cleanup-ul
   a fost redus în cod prin timeout grațios 4 s și detach bibliotecă în paralel
   cu schimbarea consolei; nu există încă o remăsurare hardware pe Pro.
7. TURN sender URL a fost corectat la `timestamp%3Asession:credential`, dar
   forced-relay nu a fost validat hardware.
8. GPU-ul Rig 2 `4d894d9b…` a raportat 83,3 °C sub mining; monitorizare
   termică automată per guest rămâne de finalizat.

## Teste și benchmark-uri

- Control plane/alertare: **28 teste OK**.
- Runtime Windows țintit în această sesiune: **37 teste OK**, inclusiv
  cleanup, QEMU, storage, licență și relay QGA.
- Player browser: **15/15 OK**.
- `pip-audit`: fără vulnerabilități cunoscute în requirements.
- Golden Pro: Windows Setup, FirstBoot, QGA, NVIDIA, NVENC și D3D11/D3D12
  validate.
- Ultima probă streaming de producție validă rămâne H.264 1080p, Opus,
  ICE RTT ~32 ms, packet loss 0.
- Ultimul first frame GTA pe Enterprise a fost 177,2 s; cleanup-ul măsurat
  înainte de optimizările curente a fost 89–90 s.

## Următoarele acțiuni, în ordine

1. Confirmă și obține licența Windows 11 Pro potrivită pentru VM-uri comerciale.
2. Pregătește golden-ul ca seat canary pentru worker, păstrând rollback-ul și
   bibliotecile/profilurile existente; validează QGA, catalogul și isolation.
3. Rulează canary-ul Pro cu licența validă și remăsoară startup/cleanup,
   NVENC, input/audio și first frame.
4. Propagă numai după canary pe celelalte hosturi, un slot pe rând, apoi
   validează toate cele 19.
5. Reia WAN/TURN forced-relay, input-to-display și A→B→A pe Pro.
6. Menține backup-ul extern verificat după fiecare schimbare de infrastructură
   și finalizează blocajele comerciale/juridice.

## Referințe

- [Starea flotei](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/22_POST_ROLLOUT_FLEET_STATUS.md)
- [Reconcilierea alertelor](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/21_ALERT_RELIABILITY_RECONCILIATION.md)
- [Progres implementare](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/IMPLEMENTATION_PROGRESS.md)
- [Remote access și rollback](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/19_REMOTE_ACCESS_AND_POWER_RECOVERY.md)
- [Scor readiness](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/13_LAUNCH_READINESS_SCORECARD.md)
- [Backup/DR](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/docs/production-readiness/08_RELIABILITY_AND_RECOVERY.md)
- [Legacy technical handoff](/home/paul-ioan-somesan-rig-ai-2/cloudgaming-v2/DEEPSEEK_HANDOFF.md)

