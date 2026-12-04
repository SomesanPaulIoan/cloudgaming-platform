# Arhitectură

Backendul Python/Flask și interfața HTML/CSS/JS oferă autentificare, autorizare, inventar și creditare cu PostgreSQL. Alegerea reduce dependențele pentru primul pilot. Ledgerul folosește secunde întregi și unicitate a cheilor de idempotency. Indexurile parțiale blochează două sesiuni active pentru același utilizator sau GPU. Funcțiile de stare, evenimente și decontare sunt disponibile pentru workerul viitor.

Agentul existent GPU Control Center rămâne independent. Inventarul local este read-only. Schedulerul primește inventare cu autoritate de alocare explicită și respinge inventarul disponibil acum. Modulul VM pregătește XML și discuri. Orchestratorul Docker operează numai pe containere per GPU auditate. Niciun endpoint HTTP nu apelează aceste operații privilegiate.

Pentru execuție, persistă operațiile și lease-urile în PostgreSQL, cu un agent autentificat per rig. Agentul trebuie să serialeze operațiile pe UUID și să verifice exclusivitatea local, inclusiv în timpul pierderii controllerului. Reconciliază UUID-ul sesiunii cu domeniul libvirt, driverul PCI și overlay-ul. Păstrează rezervarea dacă starea e incertă. Agenții nu primesc shell, căi sau XML arbitrar. Înregistrează tranziții și timpi în jurnal, cu coduri de eroare și fără secrete.
