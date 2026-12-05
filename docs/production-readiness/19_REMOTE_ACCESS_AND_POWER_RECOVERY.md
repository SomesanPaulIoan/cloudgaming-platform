# Remote access și recuperare după pană de curent

## Autorizarea cheii de audit

Cheia privată rămâne numai pe Rig 2. Cheia publică care trebuie adăugată pe
Rig 1, Rig 3 și Rig 4 este:

```text
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJojCWWsC6gG561QW4C4CkZcyuAoMtWTdN/kp0naxo1vuS private-cloud-gaming-rig2-audit
```

Contul local este diferit pe fiecare host și corespunde hostname-ului:

| Host | Adresă Tailscale | Cont SSH |
|---|---|---|
| Rig 1 | `100.121.132.6` | `paul-ioan-somesan-rig-ai-1` |
| Rig 3 | `100.123.210.104` | `paul-ioan-somesan-rig-ai-3` |
| Rig 4 | `100.80.13.40` | `paul-ioan-somesan-rig-ai-4` |

Cheia de audit există deja în configurația curentă și autentificarea a fost
validată pe toate cele trei hosturi. Dacă lipsește pe un host, rulează
următorul bloc pe consola acelui host:

```bash
key='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJojCWWsC6gG561QW4C4CkZcyuAoMtWTdN/kp0naxo1vuS private-cloud-gaming-rig2-audit'
umask 077
install -d -m 0700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
chmod 0600 "$HOME/.ssh/authorized_keys"
grep -qxF "$key" "$HOME/.ssh/authorized_keys" ||
  printf '%s\n' "$key" >> "$HOME/.ssh/authorized_keys"
```

Comenzile nu șterg și nu rescriu cheile existente. Verificarea se face din
Rig 2:

```bash
ssh -T -o BatchMode=yes -o IdentitiesOnly=yes \
  -i "$HOME/.ssh/pcg-rig-audit-ed25519" \
  paul-ioan-somesan-rig-ai-1@100.121.132.6 hostname

ssh -T -o BatchMode=yes -o IdentitiesOnly=yes \
  -i "$HOME/.ssh/pcg-rig-audit-ed25519" \
  paul-ioan-somesan-rig-ai-3@100.123.210.104 hostname

ssh -T -o BatchMode=yes -o IdentitiesOnly=yes \
  -i "$HOME/.ssh/pcg-rig-audit-ed25519" \
  paul-ioan-somesan-rig-ai-4@100.80.13.40 hostname
```

### Comenzi individuale

Rulează blocul următor pe consola fiecărui host. Fiecare comandă cere parola
hostului și numai adaugă cheia dacă lipsește.

Rig 1:

```bash
ssh -t paul-ioan-somesan-rig-ai-1@100.121.132.6 'bash -s' <<'EOF'
key='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJojCWWsC6gG561QW4C4CkZcyuAoMtWTdN/kp0naxo1vuS private-cloud-gaming-rig2-audit'
umask 077
install -d -m 0700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
chmod 0600 "$HOME/.ssh/authorized_keys"
grep -qxF "$key" "$HOME/.ssh/authorized_keys" ||
  printf '%s\n' "$key" >> "$HOME/.ssh/authorized_keys"
ssh-keygen -lf "$HOME/.ssh/authorized_keys" | tail -5
EOF
```

Rig 3:

```bash
ssh -t paul-ioan-somesan-rig-ai-3@100.123.210.104 'bash -s' <<'EOF'
key='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJojCWWsC6gG561QW4C4CkZcyuAoMtWTdN/kp0naxo1vuS private-cloud-gaming-rig2-audit'
umask 077
install -d -m 0700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
chmod 0600 "$HOME/.ssh/authorized_keys"
grep -qxF "$key" "$HOME/.ssh/authorized_keys" ||
  printf '%s\n' "$key" >> "$HOME/.ssh/authorized_keys"
ssh-keygen -lf "$HOME/.ssh/authorized_keys" | tail -5
EOF
```

Rig 4:

```bash
ssh -t paul-ioan-somesan-rig-ai-4@100.80.13.40 'bash -s' <<'EOF'
key='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJojCWWsC6gG561QW4C4CkZcyuAoMtWTdN/kp0naxo1vuS private-cloud-gaming-rig2-audit'
umask 077
install -d -m 0700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
chmod 0600 "$HOME/.ssh/authorized_keys"
grep -qxF "$key" "$HOME/.ssh/authorized_keys" ||
  printf '%s\n' "$key" >> "$HOME/.ssh/authorized_keys"
ssh-keygen -lf "$HOME/.ssh/authorized_keys" | tail -5
EOF
```

Cheia are amprenta:

```text
SHA256:w0BVq9O/kB6487CVH1COdb/Xw7/n39X8s5IOdz3tRUc private-cloud-gaming-rig2-audit
```

## Revenirea după alimentare

Pornirea automată a hostului depinde de firmware. Pe Rig 4, după revenirea
energiei, setează în BIOS opțiunea `Restore on AC Power Loss` sau echivalentul
ei pe `Power On`. Dacă BMC-ul este disponibil, echivalentul poate fi verificat
cu:

```bash
sudo ipmitool chassis policy list
sudo ipmitool chassis policy always-on
```

A doua comandă este o schimbare persistentă de firmware și se aplică numai
după confirmarea comenzii prin `list`.

Pe fiecare host, serviciile necesare trebuie să fie `enabled`; pe Rig 2 s-a
verificat deja acest lucru:

```bash
systemctl is-enabled tailscaled.service
systemctl is-enabled pcg-windows-profile-volume.service
systemctl is-enabled pcg-gpu-power-limit.service
systemctl is-enabled 'pcg-v2-windows-catalog@warm-rig1-17.service'
systemctl is-enabled 'pcg-v2-windows-catalog@warm-rig1-65.service'
systemctl is-enabled 'pcg-v2-windows-catalog@warm-rig1-b3.service'
systemctl is-enabled 'pcg-v2-windows-catalog@warm-rig1-b4.service'
```

Pentru Rig 3 și Rig 4 se înlocuiește prefixul cu `warm-rig3-` și,
respectiv, `warm-rig4-`, păstrând identificatorii GPU instalați pe host.

Criteriile de reintroducere automată sunt:

1. Tailscale este online.
2. Toate unitățile worker sunt active.
3. `nvidia-smi` vede GPU-urile hostului.
4. Fiecare slot are QEMU activ și guest agent disponibil.
5. Toate cele cinci sloturi au heartbeat mai nou de 20 secunde.
6. `windows_catalog_slots.state='idle'`.
7. Capacitatea comercială crește numai cu sloturile sănătoase.
8. Incidentul `RIG_OFFLINE` se închide doar după ce toate sloturile sunt
   proaspete.

Înainte de remedierea din 4 decembrie, monitorul putea închide incidentul la
primul heartbeat reapărut. Acum recuperarea cere toate sloturile rigului.
Calculul `capacity_remaining` include și sloturile Windows aflate în
mentenanța internă dar sănătoase, deci pentru Rig 4 raportează 14, nu 9.

## Deployment după obținerea accesului

Pentru fiecare host:

1. Copiază pachetul imuabil `/opt/cloudgaming-windows-all-20261204T2205Z`.
2. Verifică `SHA256SUMS` înainte de orice modificare.
3. Confirmă că toate cele cinci VM-uri sunt `idle` și nu există sesiuni active.
4. Schimbă atomic symlink-ul `/opt/cloudgaming-windows-all-current`.
5. Repornește câte un worker canary și validează heartbeat-ul.
6. Continuă cu celelalte sloturi.
7. La orice regresie, revino la `/opt/cloudgaming-windows-all-20261204T2130Z`.

Release-ul curent de propagat este
`/opt/cloudgaming-windows-all-20261205T073427Z`, cu `SHA256SUMS`
`ca89cd2726046f29d22f9ef74526acff0a475d20ca567f1055b546a5c4afc18e`.
După copiere rulează:

```bash
cd /opt/cloudgaming-windows-all-20261205T073427Z
sha256sum -c SHA256SUMS
sudo -n systemctl list-units --all --no-pager 'pcg-v2-windows-catalog@*'
```

Înainte de restart, creează fereastra de mentenanță pe control plane:

```bash
cd /home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming
DATABASE_URL='dbname=postgres host=runtime/socket port=55432' \
  .venv/bin/python scripts/alert-maintenance.py start \
  --scope global --minutes 20 --reason 'Deployment Windows verificat'
```

La finalul validării:

```bash
DATABASE_URL='dbname=postgres host=runtime/socket port=55432' \
  .venv/bin/python scripts/alert-maintenance.py list
DATABASE_URL='dbname=postgres host=runtime/socket port=55432' \
  .venv/bin/python scripts/alert-maintenance.py end --id ID_FEREASTRA
```

Nu se repornește hostul și nu se oprește un slot cu sesiune activă.
