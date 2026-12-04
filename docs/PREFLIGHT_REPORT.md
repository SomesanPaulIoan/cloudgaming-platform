# Audit read-only al rig-ului

- Supermicro H12SSL-i, AMD EPYC 7402P, 24 nuclee, 48 thread-uri, AMD-V `svm`, 125 GiB RAM, 119 GiB disponibil la audit, swap 8 GiB.
- Ubuntu 24.04.4 LTS, kernel 6.8.0-147-generic, NVIDIA 580.178.04, NVIDIA Container Toolkit 1.19.1. Minerul folosește executabilul CUDA 13. Toolkitul CUDA de dezvoltare al hostului este nvcc 12.0.140.
- NVMe de 1,8 TiB. Root ext4 pe LVM, aproximativ 1,59 TB disponibil din 1,97 TB Raportat de df. Docker folosește un filesystem XFS separat montat prin loop. Imaginile VM trebuie ținute în afara stocării Docker. Pragul de 20% este aproximativ 393 GB la capacitatea observată.
- AMD-Vi are grupuri populate în sysfs. Niciun override ACS în linia kernel. `/dev/kvm` există și contul curent nu are drept de scriere. QEMU, OVMF și daemonul libvirt nu sunt instalate/configurate pentru acest proiect. sudo necesită autentificare interactivă.
- Boot VGA este ASPEED 43:00.0. Plăcile RTX nu sunt boot VGA. Fiecare grup include funcțiile .0 (nvidia) și .1 (snd_hda_intel) ale unei singure plăci și două dispozitive de infrastructură PCI 0600/0604. Funcția .0 raportează reset `flr bus`. Recuperarea reală rămâne de testat.

| PCI .0 | Grup | GPU UUID | Lane curent/max | °C | Utilizare | W |
|---|---:|---|---|---:|---:|---:|
| 0000:01:00.0 | 49 | GPU-1ec8e934-9f53-ad06-d20c-20b151963b46 | 8/16 | 68 | 100% | 269 |
| 0000:81:00.0 | 13 | GPU-4d894d9b-859c-f833-0513-6f42e8c491be | 16/16 | 84 | 100% | 433 |
| 0000:82:00.0 | 15 | GPU-26bda789-6e57-3c63-21b5-e09b564a35ca | 16/16 | 66 | 100% | 281 |
| 0000:c1:00.0 | 0 | GPU-06177836-e3bb-94f3-4a27-93c4de292fe6 | 16/16 | 68 | 100% | 411 |
| 0000:c2:00.0 | 2 | GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311 | 16/16 | 73 | 100% | 448 |

Toate plăcile au 24.564 MiB VRAM, cu 774 MiB ocupați în momentul auditului. Topologia NVIDIA raportează PHB pentru perechile 81/82 și c1/c2, NODE între celelalte perechi. Serviciul existent `pcie-gpu2-gen3.service` trebuie investigat înainte de a selecta 82:00.0.

## Alocare și servicii

PID 20158, `/app/miner-cuda13`, apare pe toate plăcile. Containerul unic `pearl-miner` folosește `pearlfortune/pearl-miner:v2.3.7`, DeviceRequests Count=-1 și restart unless-stopped. `vastai.service` și `vast_metrics.service` active. La audit Docker nu a listat containere Vast. Situația ofertelor și rezervărilor din contul Vast rămâne neconfirmată.

Docker, tailscaled și nvidia-persistenced sunt active. Hostul folosește SSH TCP 22, Tailscale UDP 41641 și TCP 8790 pe 100.106.202.56 pentru agentul GPU Control Center. Tailscale Serve nu are configurare. `gpu-control-center` local nu conține sursa controllerului. `gpu-rig-agent` oferă telemetrie autentificată read-only, cu verificare a sursei. Proiectul separat reutilizează modelul de inventar UUID/BDF și nu extinde privilegiile agentului existent.

## Decizie

0 plăci disponibile și 5 candidate structurale de investigat. C1:00.0 este prima candidată preliminară datorită temperaturii, linkului x16 și funcției FLR. Selectarea finală cere excludere verificabilă din Vast, eliminarea expunerii către miner și verificare libvirt/VFIO. O fotografie de moment a proceselor nu este o rezervare.

Ordine: control plane și verificare locală, imagine guest într-un mediu izolat, autorizarea unei migrări de mining și confirmarea disponibilității Vast, instalarea controlată libvirt, un singur ciclu de GPU, streaming, GTA V, apoi două sesiuni. Păstrează configurația minerului intactă și documentează revenirea înaintea ferestrei de migrare. Vezi ROLLBACK.md.

Actualizare de după audit: utilizatorul a aprobat fereastra Pearl. Migrarea și starea actuală sunt raportate separat în [pilot](RIG2_PILOT.md).
