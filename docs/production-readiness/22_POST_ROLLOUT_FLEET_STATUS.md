# Starea flotei după rollout — 2026-12-05

## Acces și release

| Rig | Cont SSH valid | Host online | Uptime host | Workeri activi |
|---|---|---:|---:|---:|
| Rig 1 | `paul-ioan-somesan-rig-ai-1` | da | 12 zile | 4/4 |
| Rig 2 | `paul-ioan-somesan-rig-ai-2` | da | peste 4 zile | 5/5 |
| Rig 3 | `paul-ioan-somesan-rig-ai-3` | da | 10 zile | 5/5 |
| Rig 4 | `paul-ioan-somesan-rig-ai-4` | da | aproximativ 10 ore de la revenirea energiei | 5/5 |

Toate cele patru hosturi au activ:

```text
/opt/cloudgaming-windows-all-current
→ /opt/cloudgaming-windows-all-20261205T1235Z
```

`SHA256SUMS` este verificat pe toate cele patru hosturi. În plus,
`windows_warm_seat.py` are amprenta:

```text
de8fbd1c12b56cf71c538fd27098e2955c279d77591356ab53a4ee28ac095f2f
```

Pachetul a fost încărcat pe canary-ul `warmc2`; celelalte procese rulează
codul deja calificat până la restarturile controlate.

## Licențiere Windows

Toate cele 19 VM-uri rulează golden-ul Windows 11 Pro build `26300.9457` și
raportează:

```text
Microsoft Windows(R), Professional edition
LicenseStatus = 5
GracePeriodRemaining = 0
```

Catalogul păstrează realitatea licenței: `licensed=false` și
`activation_required=true`. Activarea și drepturile de hosting comercial
rămân separate de funcționarea tehnică aprobată prin override-ul fondatorului.

Toate cele 19 sloturi sunt `idle`, cu heartbeat proaspăt și fără sesiuni
active. Contul limitat `pcg-idle` menține Windows-ul pornit, iar Pearl rulează
în guest. Fiecare slot a confirmat cel puțin un share
`event=submit.ack accepted=true`.

Ciclul hardware `miner → quiesce → resume → share` a fost verificat pe Rig 2
`c2`: GPU-ul a coborât la 202 MiB, Pearl a repornit și următorul share a fost
acceptat. Workerul a revenit la starea `idle`.

## GPU-uri văzute în guest

Toate cele 19 VM-uri răspund prin QGA și văd GPU-ul corect prin `nvidia-smi`,
cu driverul `621.40`.

| Rig / slot | GPU UUID | Model | Temp. | Putere | VRAM folosit |
|---|---|---:|---:|---:|---:|
| rig1 / 17 | `GPU-c4883078-f9cb-def5-46a3-559bfc229111` | RTX 4080 | 77,0 °C | 306 W | 668 MiB |
| rig1 / 65 | `GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd` | RTX 4080 SUPER | 70,2 °C | 299 W | 658 MiB |
| rig1 / b3 | `GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae` | RTX 4080 SUPER | 67,7 °C | 308 W | 658 MiB |
| rig1 / b4 | `GPU-efdf3787-4161-781d-77eb-2a325347a6bd` | RTX 4080 SUPER | 72,3 °C | 313 W | 658 MiB |
| rig2 / 01 | `GPU-1ec8e934-9f53-ad06-d20c-20b151963b46` | RTX 4090 | 68,0 °C | 308 W | 893 MiB |
| rig2 / 81 | `GPU-4d894d9b-859c-f833-0513-6f42e8c491be` | RTX 4090 | 83,3 °C | 437 W | 894 MiB |
| rig2 / 82 | `GPU-26bda789-6e57-3c63-21b5-e09b564a35ca` | RTX 4090 | 63,1 °C | 298 W | 893 MiB |
| rig2 / c1 | `GPU-06177836-e3bb-94f3-4a27-93c4de292fe6` | RTX 4090 | 63,0 °C | 391 W | 893 MiB |
| rig2 / c2 | `GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311` | RTX 4090 | 68,5 °C | 448 W | 893 MiB |
| rig3 / 01 | `GPU-15f5fa6c-2058-17c3-89f8-dc2075380927` | RTX 5080 | 68,1 °C | 320 W | 686 MiB |
| rig3 / 41 | `GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d` | RTX 5080 | 70,9 °C | 274 W | 686 MiB |
| rig3 / 42 | `GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f` | RTX 5080 | 67,6 °C | 318 W | 686 MiB |
| rig3 / 81 | `GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03` | RTX 5080 | 75,6 °C | 276 W | 686 MiB |
| rig3 / c1 | `GPU-8939991c-0fdf-e964-83bb-0350e4382890` | RTX 5080 | 71,6 °C | 274 W | 686 MiB |
| rig4 / 01 | `GPU-771d085f-6921-12e9-2f44-df31e78fdec8` | RTX 5080 | 74,8 °C | 331 W | 686 MiB |
| rig4 / 41 | `GPU-56ecb253-e236-149b-015c-315783c66531` | RTX 5080 | 69,2 °C | 344 W | 686 MiB |
| rig4 / 42 | `GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a` | RTX 5080 | 69,3 °C | 339 W | 686 MiB |
| rig4 / 81 | `GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c` | RTX 5080 | 73,6 °C | 319 W | 686 MiB |
| rig4 / c1 | `GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7` | RTX 5080 | 74,7 °C | 349 W | 686 MiB |

Procentul raportat de GPU era 98–100% deoarece sloturile rulau minerul idle,
nu o sesiune de gaming. `GPU-4d894d9b…` avea temperatura cea mai mare, 83,3 °C,
și trebuie urmărit ca WARNING; nu a fost oprit fără aprobare.

## Limitări

- Vechile comenzi SSH foloseau greșit contul Rig 2 pe toate hosturile.
- Conturile locale se numesc corespunzător hostname-ului fiecărui rig.
- `nvidia-smi` pe host nu vede GPU-urile în timpul VFIO; telemetria a fost
  citită din guest prin QGA.
- Licențele comerciale nu sunt activate; activarea rămâne responsabilitatea
  fondatorului.
- Gameplay complet, TURN forced-relay și A→B→A trebuie încă validate pe Pro.
