# Deploy

Instanța de verificare folosește un venv și pachete Ubuntu extrase în runtime/tools. Web-ul rulează ca unitate tranzitorie systemd user, cu două procese Gunicorn. Baza de date are propriul director local, fără TCP. Vezi README pentru tunel și inițializarea administratorului.

Pentru o instalare nouă, creează un venv cu requirements.txt, un PostgreSQL 16 separat și un rol de aplicație dedicat. Aplică schema.sql și creează administratorul. Configurează DATABASE_URL și APP_ORIGIN, apoi pornește Gunicorn pe loopback. Pentru acces fără SSH, configurează un endpoint HTTPS privat numai după aprobarea unei configurări Tailscale distincte și a politicii de acces. Activează cookie Secure prin APP_ORIGIN HTTPS.

Simularea apt pentru libvirt și QEMU a arătat un conflict 1.16/1.18. Selectarea explicită a buildului Ubuntu 1.18 pentru qemu-system-x86 și qemu-utils a rezolvat dependența în simulare. Tranzacția ar instala 22 pachete, actualiza 11 pachete systemd/udev și configura un pachet aflat deja în stare incompletă. Se cere o fereastră aprobată, analiza `dpkg --audit` și planul operațional înainte de execuție. Accesul interactiv sudo este necesar.

Actualizare Rig 2: am identificat planul cu 17 pachete noi și zero upgrade-uri folosind libvirt minimal. APT ar configura totuși pachetul existent nvidia-docker2. Vezi lista exactă și izolarea instalării de lucru în [pilot](RIG2_PILOT.md).
