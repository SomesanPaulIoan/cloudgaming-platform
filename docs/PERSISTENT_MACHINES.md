# Calculator personal în pilot

Un cont folosește același disc QCOW2 de 400 GB între sesiuni. Workerul obține ID-ul contului din sesiunea rezervată în PostgreSQL și folosește calea `/var/lib/libvirt/images/gaming-pilot/machines/<id>.qcow2`. La prima pornire, workerul clonează imaginea de bază într-un fișier independent, verifică rezerva de spațiu și alocă spațiul pentru extindere. Pornirile următoare atașează discul existent. Identitatea de streaming și ISO-ul de inițializare sunt specifice fiecărei sesiuni.

Închiderea sesiunii oprește Ubuntu și permite RTX 4090 să revină la Pearl. Discul personal rămâne. Dacă browserul se deconectează, sesiunea existentă are aceeași perioadă de grație de cinci minute. După închiderea ei, pornește calculatorul din nou pentru a reveni la fișierele și jocurile tale.

Înregistrarea pe email este dezactivată în mod implicit. Pentru reactivare, configurează explicit `PCG_OPEN_REGISTRATION=1` și SMTP. Pilotul actual are un singur cont activ. Tratează discurile personale ca date de utilizator. Pentru backup consistent, copiază discul după închiderea completă a sesiunii.
