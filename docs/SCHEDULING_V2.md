# Planificarea sesiunilor CloudGaming.ro

Producția folosește `PCG_BOOKINGS=1` și `PCG_SCHEDULING_V2=1`.
`PCG_MULTI_VM_RIGS` include Rig 4, Rig 2, Rig 1 și Rig 3. Lista din
controller și gateway trebuie să coincidă cu politica de admitere PostgreSQL.

## Ce folosește implementarea

- Rigurile cu admitere multi-VM protejează intervalele și sesiunile per GPU. Regula per rig rămâne disponibilă pentru configurațiile legacy.
- Confirmările, pornirile, prelungirile și mutările iau același lock tranzacțional PostgreSQL. Lock-ul este eliberat înainte de operațiile hardware. Indexurile împiedică sesiuni active duplicate pentru un cont sau un GPU. Excluderile GiST protejează rezervările suprapuse pe GPU și cont, iar regula legacy protejează și rigul întreg când acesta rulează în acel mod.
- Joacă acum acceptă 30–240 de minute în pași de 30. Calculatorul primește o marjă de pornire nefacturabilă de cinci minute. După pregătire, deadline-ul se strânge la durata aleasă de la momentul READY, în limita protejată, a soldului și a următoarei rezervări. La oprire se facturează doar secundele efective. GPU-ul rămâne blocat până la confirmarea curățării.
- Rezervările noi aleg jocul, data, ora locală și 60–240 de minute în pași de 30. Interfața respinge orele inexistente sau ambigue la schimbarea orei. API-ul stochează intervalul ca momente UTC. După confirmare, intervalul integral se debitează o singură dată. Oprirea voluntară eliberează restul intervalului după confirmarea cleanup-ului, fără creditare automată.
- Intervalele se tratează ca semi-deschise. Între două rezervări pe același GPU se păstrează cinci minute pentru predare. Porțiunea dinaintea unei rezervări este ocupată de pregătire numai în acea fereastră. Dacă sesiunea anterioară este încă în cleanup, noua VM așteaptă.
- Workerul revendică programarea din PostgreSQL când are un dispozitiv verificat și liber. Pentru rezervări ajunse în fereastra de pregătire încearcă lansarea cu până la cinci minute înainte. O încercare nereușită poate fi reluată o singură dată după recuperare confirmată. Tichetul de streaming rămâne blocat până la ora rezervării. Rezervările istorice fără un joc selectat păstrează traseul manual.
- Prelungirea este idempotentă și păstrează VM-ul pornit. Pentru o sesiune imediată, soldul acoperă durata protejată, iar consumul efectiv rămâne la încheiere. Pentru un interval rezervat, durata suplimentară se debitează numai în tranzacția care confirmă extinderea.
- Migrarea unei rezervări viitoare este posibilă doar pentru solicitările care acceptă schimbarea plăcii, pe un GPU cu același model, aceeași grupă de echivalență și jocul local compatibil. Pe un rig multi-VM, placa alternativă poate fi pe același rig. Rezervările deja revendicate rămân fixe. Dacă o singură mutare sau prelungirea eșuează, întreaga tranzacție se anulează.
- Playerul afișează timpul rămas pe baza ceasului backendului și avertizează la 10, 5 și 1 minut. La cinci minute eliberează captura mouse-ului pentru dialog și păstrează fullscreen. La un minut actualizează și dialogul, dacă a rămas deschis. Reconectarea păstrează implicit fereastra de cinci minute, configurabilă prin `PCG_RECONNECT_GRACE_SECONDS`, în limita rezervării sau a soldului.

## Limite validate înainte de activare

Cele 21 de porniri istorice înregistrate au avut mediană de 187 s, percentila 95 de 277 s și maxim 292 s între revendicare și READY. Curățarea sesiunii anterioare și revenirea GPU-ului pot consuma din aceeași fereastră de cinci minute. Pornirea punctuală după o sesiune precedentă trebuie măsurată pe rig; produsul nu o promite pe baza acestor date.

Termenele după pierderea unui worker deja conectat la hardware necesită verificarea VM-ului, libvirt, driverului și minerului. Solicitările nerevendicate pot fi expirate fără acces la hardware. Sesiunile revendicate rămân protejate până la recuperare confirmată; starea necunoscută nu autorizează eliberarea plăcii. Trebuie verificat un restart real pe fiecare tip de worker și validat traseul de recuperare cu minerul.

## Activare și rollback

1. Fă o copie a definiției view-ului `session_access_deadline` și rulează `migrations/scheduling-v2-preflight.sql` pentru suprapuneri istorice și alocări active duplicate. Auditul read-only inițial a găsit zero rezervări și zero suprapuneri. Repetă verificarea înainte de migrare.
2. Rulează `migrations/scheduling-v2.sql` într-o tranzacție și aplică `migrations/scheduling-v2-exclusion.sql` după preflight. A doua migrare cere permisiuni pentru extensia `btree_gist` și fereastră de mentenanță. Nu rula migrarea veche a deadline-ului peste noua schemă.
3. Activează flagul uniform pe controllerul public/privat, gateway și procesul local care apelează operațiile DB. Testează întâi cu utilizatori și rig dedicate. Nu certifica echivalențe până nu sunt verificate CPU, RAM, stocare, software și recuperare.
4. Pentru rollback, oprește admiterea de rezervări noi, părăsește controlat rezervările deja confirmate sau folosește o procedură administrativă aprobată. Rulează migrarea de rollback după verificarea drenării. Ea păstrează tabelele de audit și ledgerul. Nu reveni la implementarea veche cât timp există rezervări sau sesiuni dependente de regula nouă.
5. Confirmă comercial ce se întâmplă în cazul unei rezervări nelivrate, al neprezentării și al reutilizării intervalului eliberat. Nu se aplică refund, penalizare sau taxă suplimentară automat. Alimentarea disponibilă acum este creditare fără procesare de plăți. Tarifele publice rămân 10 / 40 / 150 lei.

## Auditul multi-VM din 23 noiembrie 2026

Pe Rig 4, două rezervări QA suprapuse ca timp au pornit pe GPU-uri
diferite, folosind workerul și două VM-uri reale cu PostgreSQL izolat.
Playerul a refuzat tichetele înainte de oră și le-a emis la începutul
intervalului. Oprirea, reconectarea și mutarea unei rezervări flexibile
au trecut. Proba de restart a întrerupt workerul QA după eliberarea
resurselor, cu decontarea încă în așteptare. Workerul repornit a finalizat
decontarea și a restaurat ambele containere Pearl.

Producția are trei grupe de echivalență: RTX 4080 SUPER pe Rig 1,
RTX 4090 pe Rig 2 și RTX 5080 pe Rig 3 și Rig 4. Mutările între riguri
cer build instalat cu același hash și o capacitate de disc cel puțin
egală. Profilurile Ubuntu au 8 vCPU și 16 GiB RAM. Pentru RTX 5080,
mutarea între riguri e permisă din Rig 3 (16 GiB disc) în Rig 4 (32 GiB
disc). Un RTX 4080 rămâne eligibil individual.

Proba izolată la sarcină maximă a menținut patru streamuri în timpul
predării celui de-al cincilea GPU. Între rezervări au fost 300 s,
revendicarea a avut loc după cleanup, iar VM-ul următor a ajuns READY
cu 141,60 s înainte de oră. În proba de recuperare, workerul QA a ieșit
după unbind din VFIO și înainte de reatașarea la NVIDIA. Noul proces a
blocat publicarea plăcii până la recuperare, a confirmat decontarea o
singură dată și a readus minerul Pearl.

## Verificare în staging

Pentru o bază de test nouă, aplică `schema.sql`, `migrations/scheduling-v2.sql` și `migrations/scheduling-v2-exclusion.sql`, în această ordine, exclusiv pe PostgreSQL izolat. Rulează `python -m unittest discover -s tests` cu `TEST_DATABASE_URL` legat de acea bază și `TEST_QEMU_IMG` setat la calea binarului `qemu-img`. Fără ultima migrare, testul de exclusivitate la nivel de rig eșuează chiar dacă celelalte teste trec.

Rularea pe PostgreSQL 16 cu socket local separat a trecut 72 din 74 de teste, inclusiv exclusivitatea la nivel de rig și izolarea a două conturi prin gateway. Au fost omise proba de streaming pe o sesiune reală Rig 3 și proba pentru un dispozitiv PCI fizic. Această rulare nu validează passthrough-ul sau numărul de sesiuni simultane pe hardware.
