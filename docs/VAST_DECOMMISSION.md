# Dezafectare Vast.ai pe rig-ul 2

## Inventar și rezultat curent

- `vastai.service` și `vast_metrics.service` active sub `vastai_kaalia`. `vastai_bouncer.service` instalat și inactiv. Există două joburi în cron.d și un utilitar de update în /usr/local/bin.
- `/var/lib/vastai_kaalia` este home-ul contului de serviciu și conține binare, stare, jurnale și date inaccesibile utilizatorului normal. Configurațiile citibile au fost salvate și verificate în `runtime/vast-preflight.GoP4qKav/`.
- Docker nu arată containere Vast. Sunt 15 etichete din namespace-ul vastai și alte imagini cu originea încă neclasificată. Volumele `V.60917883` și `V.61028029` nu au etichete de proprietate. Acestea pot fi date de clienți și rămân păstrate.
- CLI-ul pipx Vast.ai și configurația personală există în contul interactiv. Același cont poate administra alte rig-uri. Verifică domeniul credențialei înaintea curățării profilului.
- Există un drop-in exclusiv Vast pentru pre-start Docker, care apelează un script din home-ul Kaalia. Pinii APT ating Docker, XFS și libvirt. Override-ul SSH schimbă autentificarea globală. Regulile sysctl/blacklist afectează rețeaua globală. Unitatea `pcie-gpu2-gen3.service` este activată și limitează PCIe pentru altă placă. Păstrează acele setări de sistem până la confirmarea proprietății și a impactului. Scriptul îndepărtează drop-in-ul exclusiv Vast fără restart Docker și lasă regulile firewall intacte pentru audit.
- Nu s-au identificat socketuri TCP ascultând pe porturi rezervate Vast. Lipsa socketurilor nu exclude DNAT. Inventariază firewall-ul privilegitat și atribuie fiecare regulă înaintea ștergerii.
- API-ul contului accesibil a returnat zero mașini și zero instanțe. Căutarea publică pentru ID-ul cunoscut 157301 a returnat zero oferte. Aceasta nu confirmă situația contractelor pe contul proprietarului. Nicio componentă de producție nu a fost eliminată.

## Comenzi după confirmarea proprietarului și autentificarea sudo

Confirmă în contul proprietarului că rig-ul nu mai acceptă rezervări și că nu există instanțe, contracte sau alocări active. Dacă există, oprește procedura. Din checkout-ul auditat rulează:

```bash
cd ~/private-cloud-gaming
sudo bash scripts/remove-vast-host.sh --confirmed-no-contracts
```

Scriptul arhivează lista fixă de căi cu metadate, verifică arhiva, scoate joburile de update, oprește serviciile și șterge exclusiv instalarea de host din manifest. Raportează directorul din /var/backups. Pentru revenire, verifică SHA256SUMS, restaurează arhiva cu tar ca root în /, rulează systemctl daemon-reload și restaurează stările unităților consemnate. Evită reactivarea agentului după începerea unei sesiuni PCI.

După oprirea confirmată a hostului Vast, auditează imaginile cu `docker image inspect` pentru toate tagurile și containerele care le referă. Elimină numai taguri Vast nereutilizate prin `docker image rm repository:tag`, fără forțare. Verifică separat volumele, regulile firewall, contul de serviciu și artefactele istorice. Păstrează restartul Docker, SSH și Tailscale în afara intervenției.

## Hypervisor fără upgrade și primul PCI

Planul APT cu provider-ul SysV pentru libvirt are **0 upgrade-uri, 21 pachete noi, 0 removals**. APT ar configura implicit pachetul existent `nvidia-docker2` aflat în stare incompletă. Cele 21 de arhive Ubuntu autentificate de APT sunt pregătite în `runtime/hypervisor-debs`. Instalarea explicită cu dpkg a acestor arhive, fără `dpkg --configure -a` sau `apt --fix-broken`, evită programarea manuală a configurării NVIDIA. Simulează mai întâi și oprește dacă oricare pachet este deja instalat, există schimbări în afara listei sau dependențele sunt insuficiente.

```bash
(
  cd runtime/hypervisor-debs
  sha256sum -c SHA256SUMS &&
  sudo dpkg --no-act --install ./*.deb
)
```

Scripturile de instalare verificate pot porni libvirtd și pot crea autostart pentru rețeaua implicită. Acest pas poate adăuga o punte virtuală și reguli NAT. Execută instalarea doar după ce administratorul a prevăzut izolarea interfeței și a acceptat impactul asupra firewall-ului. În sesiunea administrativă, după simulare și această verificare:

```bash
(
  cd runtime/hypervisor-debs
  sha256sum -c SHA256SUMS &&
  sudo dpkg --install ./*.deb
)
sudo systemctl start libvirtd
sudo virsh -c qemu:///system domcapabilities
```

Pilotul nu folosește NIC. Verifică `sudo virsh -c qemu:///system net-list --all` și compară firewall-ul și porturile cu inventarul anterior. Nu trece la test dacă libvirt nu este funcțional sau dacă starea Docker ori NVIDIA s-a schimbat.

Stagează imaginea read-only într-un director dedicat libvirt, creează overlay-ul și ajustează căile XML fără a modifica dispozitivele:

```bash
set -euo pipefail
pilot=/var/lib/libvirt/images/gaming-pilot
stage=runtime/pci-smoke/c5318fb4-65e2-43ca-9222-628988eaa616
sudo test ! -e "$pilot"
sudo install -d -m 0755 "$pilot"
sudo install -m 0444 runtime/golden-build.Zinqngp7/golden.qcow2 "$pilot/golden.qcow2"
sudo install -m 0444 "$stage/probe.iso" "$pilot/probe.iso"
sudo qemu-img create -f qcow2 -F qcow2 -b "$pilot/golden.qcow2" "$pilot/session.qcow2" 250000000000
python3 - "$stage/domain.xml" "$pilot" <<'PY' | sudo tee "$pilot/domain.xml" >/dev/null
import sys
from xml.etree import ElementTree as ET
tree = ET.parse(sys.argv[1])
for elem in tree.findall("./devices/disk/source"):
    elem.set("file", sys.argv[2] + "/" + elem.attrib["file"].rsplit("/", 1)[-1])
print(ET.tostring(tree.getroot(), encoding="unicode"))
PY
sudo chmod 0600 "$pilot/domain.xml"
sudo bash scripts/rig2-pci-smoke.sh "$pilot/domain.xml"
```

Scriptul verifică lipsa serviciilor Vast și a altor domenii, confirmă minerii celorlalte patru plăci, oprește numai pearl-gpu-c1 și lasă libvirt să gestioneze funcțiile PCI. Repornește minerul c1 dacă domeniul a dispărut și driverul NVIDIA, funcția audio și UUID-ul au revenit pe host. Un eșec de revenire lasă GPU-ul izolat de mining până la diagnostic. După acest ciclu, configurează guest-ul de streaming cu rețea izolată, Tailscale efemer și pairing Moonlight, apoi testează GTA V Legacy Story Mode.

## Punct unic de execuție actual

După confirmarea explicită a contractelor și dezlistării în contul Vast proprietar, rulează:

```bash
sudo bash /home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming/scripts/admin-rig2.sh --confirmed-no-contracts
```

Acest punct de intrare orchestrează backupul și eliminarea fișierelor core Vast, instalarea verificată a celor 21 de arhive, blocarea temporară a pornirii serviciilor libvirt în timpul instalării, dezactivarea autostartului rețelei implicite, pregătirea VM fără NIC și ciclul PCI. Nu rulează instalare APT și nu configurează pachete deja instalate. Verifică faptul că rețeaua libvirt nu este activă înainte de detașare. Pornește / oprește doar minerul c1 din cadrul ciclului PCI.

Există un hook QEMU local moștenit, fără proprietar de pachet, care face rebind manual la release pe adrese PCI extrase din întreg XML-ul. Punctul unic validează amprenta acestuia, îl arhivează în /var/backups și îl lasă dezactivat pentru pilot. Dacă este necesară restaurarea hook-ului, mută copia înapoi doar când toate VM-urile sunt oprite și după evaluarea comportamentului de rebind. Pentru reluare după dezafectarea reușită folosește același punct de intrare cu `--resume-pci`. O instalare DPKG parțială cere diagnostic manual înainte de reluare. Restaurarea Vast folosește `--restore-vast /var/backups/private-cloud-gaming-vast.ID`, numai într-o fereastră separată, fără domenii active.

Prima probă verifică NVIDIA, Vulkan și NVENC sintetic din VM fără rețea. Sunshine/Moonlight necesită etapa de rețea privată și pairing separat. Scriptul verifică progres Pearl după revenire. Confirmarea unui share acceptat se face ulterior din logul proaspăt al minerului c1.
