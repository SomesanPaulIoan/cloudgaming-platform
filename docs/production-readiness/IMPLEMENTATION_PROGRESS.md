# CloudGaming.ro — Implementation Progress

Ultima actualizare: **2026-12-04**

## Etapa curentă

**Phase 1 — hardening software implementat în sursă; urmează staging și
validarea live.**

## Taskuri finalizate

- Auditul inițial a fost aprobat pentru implementare.
- Structura de raportare `docs/production-readiness/` există.
- Backup local securizat și verificat prin `SHA256SUMS`.
- Restaurare PostgreSQL în mediu izolat: `PASS`.
- Comparație row counts backup/restore: `PASS`.
- Extragere Save Vault: `PASS`.
- Release Windows live identificat și legat de manifest SHA-256.
- Scanare inițială de secrete: fără chei private sau tokenuri reale în
  fișierele candidate la versionare; potrivirile rămase sunt variabile,
  credențiale de test sau referințe la fișiere protejate.
- Politica 19 GPU dinamice și bonusul de 60 minute a fost propagată în
  documentele de capacitate, scoring, juridic și compensare.
- Stare de acces fail-closed și aprobare individuală/bulk implementate.
- Allowlist-urile comerciale de cont au fost eliminate din admission.
- Capacitatea comercială nu mai are plafon artificial de 14 GPU-uri.
- Waitlist, oferte de 10 minute, poziție și estimare implementate.
- Rezervările pot fi pregătite înainte de start și retry pe hardware echivalent.
- Ledgerul de compensare separă refundul, bonusul și plata.
- Compensarea este tranzacțională, idempotentă și persistentă.
- Incidente, dashboard de capacitate și stări GPU/VM implementate.
- Alertare rig offline și rezolvare automată implementate.
- Monitor extern independent implementat ca artefact deployment.
- Migrații repetate pe clona dump-ului real: 5 conturi `APPROVED`, 148
  `PENDING`.

## Taskuri în lucru

- Staging și validarea hardware a commit-ului de hardening.

## Taskuri rămase

- Deployment în staging și validarea pe release-ul curent.
- Copie off-host criptată a backup-ului și test de restaurare din aceasta.
- Benchmark WAN, startup, cleanup și 19 sesiuni simultane.
- Test A→B→A pe hardware real.
- Chaos tests aprobate și test de restaurare completă.

## Probleme descoperite

- Producția control plane rulează din `../private-cloud-gaming`, checkout fără commit Git.
- Eșantionul de 177 sesiuni include QA/operator: 42 au atins `ready_at`, 36 `COMPLETED`, 141 `FAILED`; 6 au ajuns `READY` și au eșuat ulterior.
- Benchmark-ul WAN de 144,4 ms este istoric și nu poate fi atribuit release-ului Windows curent.
- Mining-ul și slotul `idle` coexistă: GPU-ul rulează Pearl în guest până la lease.
- Politica aprobată nu rezervă hardware N+1; toate GPU-urile sănătoase sunt comercializabile, iar bonusul pentru terminare prematură este 60 min.
- Backup-ul este protejat local, dar nu este încă suficient pentru disaster
  recovery: lipsește copia off-host criptată.
- Implementarea nu este încă activă în producție; serviciile nu au fost
  repornite și migrațiile nu au fost aplicate bazei live.

## Commit-uri

- `e395e0b40bf16339bff79cfde827f31441095fea` — baseline live control plane.
- `4965ea6df6167394d19a0b00841f45dcbaf2806f` — baseline v2 și rapoarte audit.
- `74945ac52825ed617ab5d19c59ee4b23023d1e32` — hardening acces, capacitate,
  incidente, waitlist și compensare.
- `5048aa460de414b5b9079c71bb5af32929341337` — certificate alerts, loading
  states și copy tehnic generic; tag `production-hardening-20261204`.
- `84f877a484b8c58253458a919d769c9d5189554c` — startup/cleanup metrics; tag
  `production-hardening-20261204-r2`.
- `8f27529b56f4f44b6938686ab9e79ce12e78b5d6` — incident resolution, admin
  pagination, termeni comerciali; tag `production-hardening-20261204-r3`.

## Teste și rezultate

- Audit: 197 teste Python, 148 trecute, 25 eșuate, 18 erori, 6 omise.
- Node player: 17/17 trecute.
- UI public: fără overflow la 390, 768, 1440 și 1920 px.
- Restore PostgreSQL izolat: `PASS`.
- Row-count reconciliation: `PASS`.
- Save Vault extraction: `PASS`.
- Suita completă pe baza izolată `gaming_tests_hardening8`: **123 teste,
  rezultat `OK`, 10 omise**. Testele omise nu sunt considerate reușite.
- Migrații aplicate pe clona dump-ului de producție: `PASS`.
- Verificare sintaxă Python și JavaScript: `PASS`.
- Smoke test Gunicorn pe clona DB restaurată: `/health` 200, landing 200, fără
  text `pilot/beta/early access/experimental`.
- Email real marcat `TEST`: livrat către adresa administrativă.
- Suita branch-ului v2 rămâne neverde: 197 teste, 22 eșuate, 15 erori,
  26 omise. Aceste teste păstrează contracte pilot vechi și necesită fie
  sincronizare cu control plane-ul, fie retragerea branch-ului QA ca sursă
  independentă.

## Benchmark-uri

- Valorile inițiale sunt în `04_PERFORMANCE_BENCHMARKS.md` și `05_VM_STARTUP_BENCHMARKS.md`.
- Valorile „before/after” se completează numai după teste comparabile.

## Blocaje externe

- Licențele Microsoft, NVIDIA, Steam, Rockstar și publisher.
- Validarea juridică finală.
- Aprobarea pentru teste hardware disruptive sau chaos.
- Intervenții fizice pentru PCIe, AER și răcire.

## Următoarele acțiuni

1. Crea un mediu staging pornit din commit-ul `74945ac`.
2. Aplica migrațiile în ordinea documentată și rula smoke tests.
3. Validarea aprobării unui cont sintetic până la sesiune completă.
4. Rerula benchmark-urile pe release-ul curent.
5. Testa alertarea reală cu mesaj marcat `TEST`.
6. Instala monitorul extern pe un host independent.
7. Continua cu A→B→A, 19 sesiuni și chaos testing aprobat.
