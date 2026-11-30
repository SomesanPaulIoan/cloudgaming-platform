# Licențierea infrastructurii Windows și NVIDIA

CloudGaming.ro furnizează infrastructura. Jucătorul folosește propriile conturi Steam și Rockstar și propriul drept de acces la GTA. Proprietarul a confirmat că acest model a trecut revizuirea sa juridică. Documentul de față acoperă sistemul de operare și driverul grafic.

| Configurație | Drept necesar | Confirmare de obținut |
|---|---|---|
| Windows 11 Enterprise LTSC pe KVM, un guest per sesiune, acces de către clienți externi | O ediție Windows cu drepturi pentru instalare virtuală și accesul remote al utilizatorilor externi în modelul de hosting CloudGaming.ro. Imaginea LTSC Evaluation servește probelor interne. | Confirmare scrisă Microsoft sau partener de licențiere privind ediția, programul, titularul licenței, accesul de pe dispozitivele clienților, metrica, hosturile Linux/KVM și dreptul de utilizare pentru infrastructură multi-client operată de prestator. Nu există încă un SKU confirmat pentru această implementare. |
| GeForce RTX 4090 cu driver GeForce și VFIO | Permisiune NVIDIA care acoperă hostingul comercial și, unde se aplică, deploymentul în datacenter pentru hardware-ul și driverul exact. | Contract sau aprobare scrisă ce acoperă RTX 4090, driverul Windows observat `32.0.16.2140`, passthrough KVM, NVENC, accesul terților și amplasarea efectivă. Termenii publici GeForce includ restricțiile din secțiunile 2.7 și 2.8. |

[Termenii Microsoft pentru Windows Desktop](https://www.microsoft.com/licensing/terms/product/WindowsDesktopOperatingSystem/all) · [Termenii NVIDIA GeForce](https://www.nvidia.com/en-us/drivers/geforce-license/)

## Alternative de confirmat

- Windows Server prin SPLA este o cale contractuală de evaluat cu un partener Microsoft. Solicitarea trebuie să specifice ediția Windows Server, licențierea per-core și dacă forma concretă de acces impune abonamente RDS SAL. Compatibilitatea GTA, BattlEye, launcherelor oficiale și a driverului trebuie calificată separat înainte de orice migrare. SPLA pentru Windows Server nu convertește imaginea Windows client LTSC. [Ghidul oficial SPLA](https://www.microsoft.com/licensing/guidance/SPLA)
- Un GPU din lista NVIDIA vGPU, de exemplu RTX 6000 Ada, cu ediția NVIDIA RTX Virtual Workstation, este o alternativă pentru servere cu sloturi PCIe și passthrough. Partenerul trebuie să confirme SKU-ul, drepturile de hosting, metrica de concurență, hypervisorul și versiunea de driver înainte de achiziție. Adaptarea la aceste riguri ar cere verificarea alimentării, răcirii și calificarea jocului. Achiziționarea unei licențe vWS nu confirmă automat dreptul de hosting pe RTX 4090 cu driver GeForce. [GPU-uri acceptate](https://docs.nvidia.com/vgpu/gpus-supported-by-vgpu.html) · [Ghid NVIDIA de licențiere](https://docs.nvidia.com/vgpu/latest/grid-licensing-user-guide/intro-to-grid-licensing.html)

Păstrează accesul comercial dezactivat până la confirmarea drepturilor pentru configurația efectiv publicată și la calificarea tehnică a izolării și a ciclului de sesiune. Probele tehnice private continuă separat.
