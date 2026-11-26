# Diagnostic

- HTTP 503 la pornire cu sold pozitiv indică blocajul de execuție. Inventarul arată activitate CUDA, iar aceasta nu dovedește exclusivitate.
- HTTP 403 la POST impune verificarea URL-ului exact din APP_ORIGIN. Folosește 127.0.0.1 în tunelul documentat.
- Health web indisponibil: verifică Gunicorn, socket-ul PostgreSQL și jurnalul privat, fără a publica conținut sensibil.
- Defecțiune în guest: colectează starea libvirt, jurnalul QEMU, nvidia-smi din guest, Vulkan, ffmpeg NVENC, Xorg și Sunshine. Păstrează GPU-ul rezervat până la confirmarea eliberării.
