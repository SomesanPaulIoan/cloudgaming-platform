# 16 · Baseline de producție și rollback

## Baseline curent — 2026-12-04

- Control plane: tag `production-hardening-20261204-r5-control-plane`.
- Windows worker: pachet construit din `74005ea`; repo/tag r5.
- Pachet Windows canary: `/opt/cloudgaming-windows-all-20261204T2205Z`.
- Manifest: 601 fișiere, SHA-256
  `f4309a07252d3db284465a45798eb9f478ca3e81ac7ef7572ea31ecae7faf21c`.
- Pachet anterior pentru rollback:
  `/opt/cloudgaming-windows-all-20261204T2130Z`.
- Release-urile anterioare rămân instalate și permit rollback prin schimbarea
  symlink-ului.
- Backupul local pre-deployment și restaurarea izolată au trecut.
- Backupul criptat off-host rămâne `NOT IMPLEMENTED`.

## Scop

Acest document fixează versiunea sursă și artefactele necesare pentru a putea
reveni la starea de dinainte de programul de remediere. Baseline-ul nu schimbă
starea live și nu include date runtime în Git.

## Baseline capturat

- Data capturării: **2026-12-04T18:29:00Z**.
- Host: `paul-ioan-somesan-rig-ai-2`.
- Kernel: `6.8.0-147-generic`.
- Release Windows live:
  `/opt/cloudgaming-windows-all-20261204T1443Z`.
- Manifest release Windows:
  `a2e5c7e3d2a05c0d9907451f7dc29a1addbc264bd2374d77c353ed8a1b9c9151`.
- Sursă control plane înainte de commit: checkout `private-cloud-gaming`,
  fără commit inițial; backup-ul păstrează instantaneul exact.
- Sursă `cloudgaming-v2` înainte de commit:
  `23ec78a84819cc3c5ae045061df1d6e04b506d0a`.

## Backup

Backup-ul local este:

```text
/var/backups/cloudgaming-production-baseline.20261204T170003Z
```

Directorul are mod `0700`, fișierele au mod `0600`, iar `SHA256SUMS` a trecut
pentru toate artefactele. Pachetul conține:

- dump PostgreSQL custom format, UTF-8, PostgreSQL 16.15;
- row counts pentru reconciliere;
- sursa control plane, fără runtime, `.venv` sau obiecte Git;
- configurații systemd, Caddy și PCH host;
- credențiale protejate, lease registries și Save Vault;
- metadata pentru servicii, procese QEMU și release.

Hash-ul dump-ului PostgreSQL este
`4d40f3fdb2f5fdd2182524220df9342f87bd4cea0631a34678551e1f81960375`.
Hash-ul Save Vault este
`e2f8a150f7276be8de821b43bef192e020166258cd39a20c27506229dd5e5281`.

Nu există încă o copie off-host verificată. Backup-ul local nu este declarat
suficient pentru disaster recovery; criptarea și copierea externă rămân launch
gates operaționale.

## Restore test

Testul a rulat într-un PostgreSQL izolat, pe un socket Unix scurt din `/tmp`, cu
un workspace separat de producție:

```text
runtime/production-baseline-restore-20261204T183028Z
```

Rezultat:

| Verificare | Rezultat |
|---|---|
| Restaurare dump | `PASS` |
| Comparație row counts | `PASS` |
| Extragere Save Vault | `PASS` |
| Fișiere de rezultat accesibile doar proprietarului | `PASS` |

Row counts restaurate:

```text
accounts                         153
sessions                         379
events                         3.956
ledger                            83
gpu_inventory                     19
browser_rigs                      19
gpu_bookings                       0
commerce_orders                    1
commerce_invoices                  1
account_access_requests            5
game_save_versions                55
windows_catalog_slots             19
windows_customer_streams         177
```

Restore test demonstrează recuperarea datelor în baza izolată. Nu demonstrează
încă recuperarea completă a aplicației, hipervizorului, VM-urilor și streaming-ului.

## Diferențe producție ↔ repository

Control plane-ul live rulează direct din checkout-ul `private-cloud-gaming`.
Backup-ul sursă a fost capturat din același checkout și exclude exclusiv datele
runtime regenerabile. Baseline-ul Git va păstra toate fișierele sursă, fără
secretele și artefactele runtime identificate în `.gitignore`.

Release-ul Windows live este un checkout separat în `/opt`. Identitatea lui este
fixată prin manifestul `SHA256SUMS`; acesta a fost verificat anterior identic pe
toate cele patru hosturi.

## Identitatea Git

Cele două checkout-uri sunt worktree-uri ale aceluiași repository Git. Pentru
claritate, baseline-ul folosește tag-uri distincte:

| Checkout | Branch | Commit | Tag |
|---|---|---|---|
| `private-cloud-gaming` | `master` | `e395e0b40bf16339bff79cfde827f31441095fea` | `production-live-baseline-20261204` |
| `cloudgaming-v2` | `cloudgaming-v2` | `4965ea6df6167394d19a0b00841f45dcbaf2806f` | `production-v2-baseline-20261204` |

Tag-ul generic `production-baseline-20261204` rămâne alias pentru baseline-ul
`cloudgaming-v2`; pentru rollback se folosesc tag-urile explicite de mai sus.

## Rollback

Procedura de rollback software este:

1. Intrarea în maintenance mode și oprirea alocărilor noi.
2. Drenarea sesiunilor; nu se repornește un host cu VM-uri active.
3. Checkout la tag-ul explicit al worktree-ului:
   `production-live-baseline-20261204` sau
   `production-v2-baseline-20261204`.
4. Restaurarea configurațiilor systemd/Caddy din backup, dacă acestea au fost
   modificate.
5. Migrații compatibile înapoi sau restaurarea bazei din dump-ul verificat,
   numai după oprirea scriitorilor și păstrarea unui dump pre-rollback.
6. Repornirea controlată a serviciilor și verificarea health checks.
7. Validarea catalogului, autentificării, scheduling-ului și unei sesiuni QA.
8. Ieșirea din maintenance mode numai după reconcilierea stării.

Un rollback de cod nu trebuie să șteargă date comerciale produse după backup.
Restaurarea bazei este o operațiune excepțională și necesită aprobare separată.
