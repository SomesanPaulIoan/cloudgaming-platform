# Validarea predării GPU și a capacității pe rig

Auditul a folosit SSH cu cheile cunoscute și citiri locale. Toate alocările de test software au folosit o bază PostgreSQL izolată. Migrarea și flagul din producție nu au fost activate.

| Rig | GPU-uri inventariate | Fire CPU | RAM disponibilă la audit | SSD liber | VM QEMU observate | Limită a orchestratorului |
|---|---|---:|---:|---:|---:|---:|
| 1 | 1 RTX 4080, 3 RTX 4080 SUPER | 36 | ~122 GiB | 811 GiB | 0 | 1 |
| 2 | 5 RTX 4090 | 48 | ~118 GiB | 620 GiB | 0 | 1 |
| 3 | 5 RTX 5080 | 48 | ~104 GiB | 455 GiB | 1 | 1 |
| 4 | 5 RTX 5080 | 48 | ~119 GiB | 890 GiB | 0 | 1 |

Pe Rig 3, `0000:01:00.0` era atașat la vfio-pci și exista un proces QEMU. Proprietarul VM-ului nu a fost dedus și VM-ul a fost tratat ca ocupat. Pe celelalte riguri plăcile NVIDIA erau legate de nvidia. Al cincilea RTX 5080 de pe Rig 3 apare în sysfs chiar dacă lipsește din nvidia-smi al hostului în timpul passthrough. Pe Rig 1 placa `0000:65:00.0` rămâne boot VGA.

Fiecare GPU NVIDIA observat avea un grup distinct de celelalte GPU-uri și funcția audio asociată. Pe Rig 1 grupurile conțin perechile GPU/audio. Pe platformele EPYC grupurile includ și porturi PCI din amonte, de verificat la nivelul efectelor resetării. Grupurile separate și resursele disponibile justifică un pilot cu două VM-uri. Vor trebui măsurate memoria fără swap, spațiul fizic și rezervele pentru overlay-uri, I/O, CPU/NUMA și debitul UDP. Modelul plăcii și spațiul liber instantaneu nu certifică echivalența operațională.

## De ce limita rămâne la o VM pe rig

Workerul remote așteaptă finalizarea unei lansări înainte de următoarea. Launcherele iau lock-uri de host. Pe Rig 2 se folosește identitatea temporară comună `pcgaming-sbox`. Calea TAP/WebRTC are resurse de rețea care trebuie delimitate per sesiune înainte de testarea în paralel. Identificatorii VM și vsock sunt deja distinctivi; acest lucru nu izolează singur TAP, subnetul, porturile, regulile egress și teardown-ul.

Pentru pilotul dual, păstrează restricția de producție și separă în laborator identitățile sandbox, porturile publice, TAP/subneturile, regulile firewalled și overlay-urile. Folosește lease per GPU cu ownership persistent și retenție până la confirmarea cleanup. Validează mai întâi accesul cross-VM și efectul FLR asupra dispozitivelor vecine. Oprirea uneia dintre VM-uri trebuie să lase celeilalte GPU-ul, video, input și rețeaua intacte. Măsoară apoi resursele și abia după aceea definește capacitatea certificată per rig. Nu e justificat un reboot sau o schimbare de drivere pe baza acestui audit.

## Protocol pilot și măsurători

Folosește un rig fără VM activă, o singură placă eligibilă, două conturi sintetice și un controller/gateway de staging conectat exclusiv la baza izolată. Confirmă prin acces privilegiat autorizat că nu există VM activă, lease sau cleanup în curs și că există un share Pearl recent. Verifică din nou imediat înainte de start. Accesul la libvirt local a fost refuzat utilizatorului curent, iar sudo neinteractiv a cerut autentificare pe toate rigurile. Testele cu restart se pot executa numai asupra workerului dedicat stagingului. Producția și minerii celorlalte GPU-uri trebuie monitorizați fără a fi opriți.

Înregistrează pe un ceas monoton, cu sesiunea și placa aferente, punctele următoare:

| Etapă | Început → final | Rezultat în această rundă |
|---|---|---|
| Shutdown | STOP acceptat → domeniul nu mai rulează | Nemăsurat |
| Cleanup și recuperare | Domeniu oprit → overlay temporar curățat, GPU pe NVIDIA, rețea temporară eliminată | Nemăsurat |
| Pornire VM nouă | Claim următoarei → libvirt confirmă domeniul pornit | Nemăsurat |
| Readiness | Domeniu pornit → READY după verificarea playerului | Nemăsurat |
| Conectare | READY → primul cadru decodat prin gateway și input verificat | Nemăsurat |
| Revenire la Pearl | Pornire miner → primul share acceptat post-test | Nemăsurat |

Rulează perechi de sesiuni succesive la o limită de rezervare și simulează restartul controlat în pregătire și apoi în curățare. Reconciliază domeniul, driverul, procesul minerului și lease-ul înainte de orice retry. Pierderea workerului remote poate iniția teardown după aproximativ 300 s fără răspuns al controllerului. Fereastra respectivă este independentă de bufferul dintre sesiuni. Fără confirmarea explicită a cleanup, placa trebuie să rămână indisponibilă.

Probează și prelungirea fără restart, mutarea către un rig echivalent, păstrarea rezervării când nu există alternativă și reutilizarea după încheiere anticipată. Aceste scenarii au acoperire la nivel de bază și worker simulat. Nu au fost executate pe VM-uri reale în această rundă.

## Decizia de buffer

Valoarea istorică de 187 s este mediana, iar maximul observat a fost de 292 s din 21 porniri claim → READY. Acestea exclud shutdown-ul precedent și conectarea browserului. Pornirea maximă ar lăsa 8 s pentru restul predării dacă bufferul rămâne 300 s. Cinci minute nu sunt, așadar, un termen demonstrat. Pentru pilot, folosește provizoriu 10 minute de separare, fără garanție comercială și fără a modifica acum bufferul folosit în producție. După mai multe repetări per rig, alege bufferul din percentila 95 a predării complete plus o marjă pentru variație și timeout-uri, cu o rezervă conservatoare pe rig-urile cu puține măsurători.

## Activare

Rulează preflight-ul read-only, apoi revalidează constrângerile pe o copie de test. Oprește activarea dacă există alocări active multiple pe rig sau rezervări suprapuse. Păstrează flagul oprit până trec pilotul și recuperările. Rollback-ul așteaptă drenarea rezervărilor noi și păstrează ledgerul și auditul. Detalii în [planul de scheduling](SCHEDULING_V2.md).
