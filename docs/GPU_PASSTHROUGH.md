# Primul GPU

Candidatul preliminar este 0000:c1:00.0 și funcția audio 0000:c1:00.1. vm.py verifică boot VGA, FLR, vendorul și grupul, acceptând numai punți/infrastructură PCI suplimentare. Înainte de execuție verifică toate dispozitivele deschise, inclusiv grafica și sunetul. Confirmă explicit excluderea GPU din orice alocator extern și oprește exclusiv minerul asociat. Verifică access la /dev/kvm, disponibilitatea Q35/UEFI, libvirt și AppArmor.

Pornește un domeniu de test identificat prin UUID, cu managed hostdev pe ambele funcții. Verifică `nvidia-smi`, `vulkaninfo --summary`, rendererul Xorg și NVENC în guest. Confirmă că celelalte plăci rămân pe host. La oprire confirmă dispariția QEMU, reașezarea driverelor nvidia și snd_hda_intel, același UUID în nvidia-smi, apoi verifică overlay-ul și minerul. Un eșec de reset impune carantină. Nicio operație globală de driver sau reset de bus.

În prezent modulul produce XML și overlay. Validarea libvirt a XML-ului, provisioningul ISO/cloud-init și pornirea controlată rămân în etapa hardware.

Actualizare Rig 2: XML-ul offline a trecut schema Relax NG libvirt. Builderul QEMU/KVM cu OVMF a pornit Ubuntu. Prima probă PCI folosește un seed NoCloud și nicio interfață de rețea. [Pilot](RIG2_PILOT.md)
