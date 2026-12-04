# 03 · Audit infrastructură

## Verificare finală 2026-12-04

- 19/19 sloturi au publicat heartbeat proaspăt pe release-ul
  `20261204T2036Z`.
- Al cincilea ciclu simultan de oprire/pornire s-a încheiat cu 19 sloturi
  `idle`, fără sesiuni active.
- GPU-ul de boot Rig 1 `0000:65:00.0` funcționează în VM după corectarea
  recovery-ului `allow_boot_gpu`.
- Legăturile PCIe x8 și generația Gen2 rămân observații de performanță, nu
  motive automate de scoatere din pool fără impact măsurat.
- Toate VM-urile au rămas pornite la final.

## Metodă și limite

Auditul combină:

- date locale read-only pe Rig 2;
- SSH read-only pe Rig 1, Rig 3 și Rig 4;
- QEMU Guest Agent read-only în toate VM-urile Windows active;
- inventarul PostgreSQL actualizat prin SSH;
- documentele de preflight și staging.

Nu s-au oprit VM-uri, GPU-uri sau mineri. Nu s-a rulat un test de gaming nou pe hardware. Temperatura, puterea și linkul PCIe sunt observații de moment sub workload Pearl, nu benchmark de joc.

## Hosturi

| Rig | CPU | RAM | Disc liber | Uptime | Observație |
|---|---|---:|---:|---:|---|
| 1 | Intel i9-10980XE, 18C/36T | 125 GiB | ~1,5 TiB | 12 zile | 4 VM warm |
| 2 | AMD EPYC 7402P, 24C/48T | 125 GiB | ~1,1 TiB | 4 zile | 5 VM warm; 85% RAM utilizată |
| 3 | AMD EPYC 7402 | 125 GiB | ~1,4 TiB | 10 zile | 5 VM warm; 20% disc utilizat |
| 4 | AMD EPYC 7402 | 125 GiB | ~1,4 TiB | 1 zi | 5 VM warm; 20% disc utilizat |

Pe fiecare host, VM-urile warm rezervă aproximativ 16 GiB fiecare. Pe Rig 2–4, cinci VM-uri folosesc aproximativ 81 GiB, plus hostul. Hosturile au 40–58 GiB RAM disponibilă în timpul auditului; nu există marjă pentru o a șasea VM de 16 GiB pe un host de cinci.

## GPU și VM

Toate VM-urile au **8 vCPU, 16 GiB RAM, Windows 11 Enterprise LTSC Evaluation build 26100, driver NVIDIA Windows 621.40**. Toate au solicitat PCIe conform valorilor de mai jos.

| Rig | Slot | VM UUID | GPU | PCIe curent / max | Temp. | Putere | Link | Observație |
|---|---|---|---|---|---:|---:|---|---|
| 1 | 17 | `8d6168ee-6d0c-5b58-b5ff-232109ba8d3b` | RTX 4080 `c4883078` | Gen3 x16 / x16 | 76,4 °C | 304 W | normal | — |
| 1 | 65 | `ada21419-7cb8-5821-9555-0aa57b9e7e90` | RTX 4080 SUPER `e2a3a153` | Gen3 x16 / x16 | 70,1 °C | 299 W | normal | boot VGA istoric |
| 1 | b3 | `70caae98-02d2-58e1-acd8-97feceb67725` | RTX 4080 SUPER `3dd0c76b` | Gen3 **x8 / x16** | 66,4 °C | 307 W | degradat | risc performanță |
| 1 | b4 | `8879b670-00db-562f-bdcc-38f061352e87` | RTX 4080 SUPER `efdf3787` | Gen3 **x8 / x16** | 72,6 °C | 317 W | degradat | risc performanță |
| 2 | 01 | `7f104309-a36c-5240-9328-e56ea87b4aa5` | RTX 4090 `1ec8e934` | Gen4 **x8 / x16** | 67,2 °C | 309 W | degradat | risc performanță |
| 2 | 81 | `0a3b0fd9-a16a-5d5c-8139-5a1eb2dd2d78` | RTX 4090 `4d894d9b` | Gen4 x16 / x16 | **82,6 °C** | **438 W** | normal | temperatură ridicată |
| 2 | 82 | `e8e5166a-3f68-5c0a-9ddc-4fc7494e825a` | RTX 4090 `26bda789` | Gen3 x16 / x16 | 63,2 °C | 297 W | normal | a avut istoric Xid 79 |
| 2 | c1 | `838196b3-22d0-5684-9b53-b6b62f1a2fa4` | RTX 4090 `06177836` | Gen4 x16 / x16 | 62,8 °C | 397 W | normal | — |
| 2 | c2 | `6c2491cf-6ca8-5d08-86ae-c256fa221475` | RTX 4090 `95d7455c` | Gen4 x16 / x16 | 68,7 °C | 448 W | normal | cea mai mare putere |
| 3 | 01 | `001ddb22-0369-59f9-a767-e3f4b9a0969d` | RTX 5080 `15f5fa6c` | Gen3 x16 / x16 | 68,0 °C | 319 W | normal | — |
| 3 | 41 | `64db1297-49cd-559e-a7ed-96d0a382bad1` | RTX 5080 `5c86d729` | Gen3 x16 / x16 | 71,9 °C | 274 W | normal | — |
| 3 | 42 | `ce0d31b4-5801-50f5-b016-747e00af6441` | RTX 5080 `281bcb28` | Gen3 x16 / x16 | 67,4 °C | 318 W | normal | — |
| 3 | 81 | `f3f36d2b-c0ca-50f7-b759-3afe15c99d15` | RTX 5080 `2804e3f2` | Gen3 **x8 / x16** | 75,5 °C | 276 W | degradat | risc performanță |
| 3 | c1 | `9a5b5eda-379f-58e5-b140-5ee0483045f5` | RTX 5080 `8939991c` | Gen3 **x8 / x16** | 70,4 °C | 272 W | degradat | risc performanță |
| 4 | 01 | `510b7820-ca31-5110-a8fe-b3ef83319ad4` | RTX 5080 `771d085f` | Gen3 x16 / x16 | 74,7 °C | 330 W | normal | AER repetat |
| 4 | 41 | `bb0698d0-699f-58e6-af27-cf5e92ea6439` | RTX 5080 `56ecb253` | Gen3 x16 / x16 | 69,1 °C | 343 W | normal | — |
| 4 | 42 | `df9df5ea-43bd-5b3a-a2f7-4680e7f5f3be` | RTX 5080 `14adb696` | **Gen2** x16 / Gen3 x16 | 68,3 °C | 335 W | degradat | link generation inferior |
| 4 | 81 | `5ae0cff0-d883-50ff-a8ea-68d29ad4e917` | RTX 5080 `bb8fe53c` | Gen3 **x8 / x16** | 74,3 °C | 317 W | degradat | risc performanță |
| 4 | c1 | `f10d52fc-33da-502f-b2fb-661d301e5b39` | RTX 5080 `665ab39b` | Gen3 x16 / x16 | 74,6 °C | 349 W | normal | AER repetat |

### Interpretare

- Un GPU VFIO nu apare în `nvidia-smi` pe host. Toate cele 19 au fost confirmate în guest, cu UUID-ul așteptat.
- Toate cele 19 erau la aproximativ 99–100% GPU utilization sub Pearl la momentul auditului. Aceasta este starea idle de mining, nu capacitate de gaming nefolosită.
- 6 plăci negociază x8, deși suportă x16. Cauza poate fi slotul, riser-ul, BIOS-ul sau semnalul; necesită separare per host.
- GPU 42 de pe Rig 4 rulează doar PCIe Gen2 x16.
- NVIDIA a raportat istoric left-over IOVAS mappings la cicluri detach/rebind.
- Rig 4 a raportat repetat AER Physical Layer, Receiver ID, pe GPU-urile `c1:00.0/.1` și `01:00.0/.1` în timpul sesiunilor din 4 decembrie.

## Disc și stocare

- Toate cele patru hosturi au raportat SMART overall `PASSED`.
- Rig 2: WD_BLACK SN850X 2 TB, `1%` used, 100% spare, 0 media integrity errors, 35 unsafe shutdowns, 53,9 TB written.
- `assets/` pentru Windows are ~186 GiB: Windows base 24,2 GB, GTA Enhanced 103,4 GB, CS2 71,9 GB.
- Profilul Windows este un LUKS2 de ~108 GiB; `profiles/` ocupa ~49 GiB la audit.
- Save Vault pentru GTA ocupa ~156 MiB, cu 55 versiuni pentru un singur cont.
- Imaginile golden au trecut `qemu-img check` fără erori.
- Nu s-a finalizat hash-ul complet al imaginilor de 186 GiB în audit pentru a evita o citire masivă suplimentară sub sarcină; manifestul release-ului de cod a trecut pe toate hosturile.

## Servicii și watchdog

- Workerii Windows au `Restart=on-failure`, `RestartSec=5s` pe hosturile remote și `30s` pe template-ul generic.
- Toate cele cinci unități Warm de pe Rig 2 aveau `NRestarts=2` la audit.
- Workerul legacy `pcg-rig-worker` primește 403.
- `pcg-gpu-power-limit.service` este activ pe Rig 1/3/4, dar inactiv pe Rig 2 la audit.
- Nu există watchdog hardware/guest pentru imagine, audio, input sau joc.
- Nu există alertare la Xid, AER, temperatură, restart loop, disc sau certificate.

## Concluzie hardware

Capacitatea fizică este **19 GPU-uri**. Capacitatea sănătoasă de gaming este necunoscută până la un test simultan real. Conform deciziei fondatorului din 2026-12-04, nu se rezervă permanent GPU-uri și nu se aplică un plafon artificial: fiecare GPU sănătos și validat este comercializabil. Capacitatea trebuie calculată dinamic, iar componentele nesănătoase se scot automat din pool. Riscul lipsei unui N+1 hardware este asumat explicit.
