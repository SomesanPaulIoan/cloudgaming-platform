# Diagnostic pentru primul passthrough c1

Logul anterior /var/tmp/private-cloud-gaming-pci.ll9CPnzw are 0 bytes și mod 0600 root. Testul a ieșit înainte de pornirea consolei libvirt, deci logul respectiv nu are diagnostic sau output guest. Scriptul vechi folosea indexul NVIDIA 3 ca minor /dev/nvidia3. Kernelul mapează c1:00.0 la minor 0, iar minorul 3 aparține 82:00.0. La verificare, PID 1123306 al pearl-gpu-82 figura ca proces CUDA pe 82:00.0. PID 1142031 al pearl-gpu-c1 figura pe c1:00.0, după revenirea minerului. Captura veche nu permite atribuirea istorică a descriptorilor.

nvidia-persistenced rulează cu PID 1944 și persistence mode este activ pe toate plăcile. Verificarea descriptorilor daemonului după oprirea minerului c1 cere root. PCI audio c1:00.1 mapează la ALSA card0. Retry-ul capturează descriptorii GPU și audio cu PID, utilizator și executabil înainte și după oprirea minerului c1. Un holder audio sau un PID GPU diferit de daemon blochează detașarea. Dacă e cazul, se dezactivează temporar persistence mode doar pentru UUID-ul c1. NVIDIA UVM și daemonul de persistență rămân încărcate și funcționale pentru minerii vecini.

Socketul libvirt funcționează. Au fost confirmate via conexiunea read-only zero domenii și rețeaua default inactivă, cu autostart dezactivat. Jurnalul arată pornirea manuală și ieșirea normală a daemonului după inactivitate. Mesajul dnsmasq este relevant pentru viitoarea rețea, iar proba fără NIC îl evită.

C1:00.0 are reset_method flr bus, FLR disponibil, zero boot VGA. Grupul IOMMU include numai perechea NVIDIA și două dispozitive de infrastructură PCI. Funcția audio nu își expune o metodă de reset separată în sysfs. Retry-ul selecționează FLR pentru funcția GPU, fără a declanșa reset manual sau global. Verificarea efectivă a reatașării rămâne condiționată de rezultatul libvirt și de health pe host. Scriptul revine la setarea reset_method și persistence anterioare după recuperarea verificată.

```bash
sudo bash /home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/scripts/retry-c1-passthrough.sh
```

Comanda nu reinstalează nimic, nu reia operațiile Vast și nu pornește o rețea. Capturează separat logul consolei guest și logul descriptorilor host, apoi verifică progresul și share-urile noi. Dacă un share întârzie, containerul recuperat continuă să mineze, iar absența share-ului este raportată distinct.

## Primul ciclu pe hardware

La 10:43 UTC, logul host `/var/tmp/private-cloud-gaming-pci-host.eWQTE9x5` a confirmat că PID 1944 al nvidia-persistenced rămânea pe /dev/nvidia0 după oprirea minerului. Funcția audio nu avea holdere. RPC-ul de persistență aplicat exclusiv UUID-ului c1 a eliberat dispozitivul, iar libvirt a atașat ambele funcții la vfio-pci.

Captura inițială a consolei s-a blocat în controlul terminalului: timeout a pus virsh în alt grup de procese, iar virsh a rămas suspendat cu domeniul în pauză. Am reluat domeniul și am capturat serialul dintr-o sesiune în prim-plan. În guest au fost observate:

```text
GAMING_PCI_PROBE_BEGIN
NVIDIA GeForce RTX 4090, GPU-06177836-e3bb-94f3-4a27-93c4de292fe6, 580.178.04
deviceName = NVIDIA GeForce RTX 4090
GAMING_PCI_PROBE_OK
```

Markerul OK urmează verificărilor NVIDIA și Vulkan și unui encode H.264 prin NVENC. Guestul s-a oprit controlat. După dispariția QEMU și revenirea driverelor nvidia și snd_hda_intel, am închis doar clientul virsh suspendat, iar rutina de cleanup a readus persistența pe c1 și a repornit minerul. Kernelul a respins revenirea la lista de metode `flr bus` cu EINVAL. Metoda vizibilă a rămas `flr`; nu s-a executat un reset manual.

Pentru rulări viitoare, scriptul pornește domeniul fără terminal interactiv și configurează jurnalizarea serialului în XML. XML-ul revizuit trece schema Relax NG instalată. Acest mecanism de jurnalizare nu a fost rulat încă pe hardware. Sunshine, capturarea X11 și Moonlight sunt teste distincte.

După reatașare, pearl-gpu-c1 a pornit la 10:48:09 UTC, a reapărut în inventarul CUDA cu un PID nou și a primit un share acceptat. Celelalte patru containere și PID-urile CUDA au rămas aceleași. În fereastra testului au fost verificate share-uri acceptate pentru toate cinci. Libvirt nu mai raportează domenii active.

Testul Moonlight cere o sesiune nouă cu rețea guest izolată, egress controlat, identitate Tailscale efemeră per guest și acces din MacBook permis de politica tailnet. Sunshine trebuie întâi probat pe Xorg cu captură reală și NVENC. Asocierea cere PIN-ul Moonlight. GTA V Story Mode se testează ulterior după login manual în Steam și Rockstar.
