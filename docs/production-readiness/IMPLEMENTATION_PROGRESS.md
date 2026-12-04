# CloudGaming.ro — Implementation Progress

Ultima actualizare: **2026-12-04**

## Etapa curentă

**Phase 0 — finalizare baseline și tranziție către accesul comercial.**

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

## Taskuri în lucru

- Commit-ul baseline și tag-ul Git în ambele checkout-uri:
  `e395e0b40bf16339bff79cfde827f31441095fea` (live) și
  `4965ea6df6167394d19a0b00841f45dcbaf2806f` (v2).
- Înregistrarea SHA-urilor finale și a diferențelor production↔repository.

## Taskuri rămase

- Copie off-host criptată a backup-ului și test de restaurare din aceasta.
- Mediul de test reproductibil.
- Fazele 1–7 din programul aprobat.

## Probleme descoperite

- Producția control plane rulează din `../private-cloud-gaming`, checkout fără commit Git.
- Worktree-ul `cloudgaming-v2` are modificări locale necomise.
- Eșantionul de 177 sesiuni include QA/operator: 42 au atins `ready_at`, 36 `COMPLETED`, 141 `FAILED`; 6 au ajuns `READY` și au eșuat ulterior.
- Benchmark-ul WAN de 144,4 ms este istoric și nu poate fi atribuit release-ului Windows curent.
- Mining-ul și slotul `idle` coexistă: GPU-ul rulează Pearl în guest până la lease.
- Politica aprobată nu rezervă hardware N+1; toate GPU-urile sănătoase sunt comercializabile, iar bonusul pentru terminare prematură este 60 min.
- Backup-ul este protejat local, dar nu este încă suficient pentru disaster
  recovery: lipsește copia off-host criptată.

## Commit-uri

- `e395e0b40bf16339bff79cfde827f31441095fea` — baseline live control plane.
- `4965ea6df6167394d19a0b00841f45dcbaf2806f` — baseline v2 și rapoarte audit.

## Teste și rezultate

- Audit: 197 teste Python, 148 trecute, 25 eșuate, 18 erori, 6 omise.
- Node player: 17/17 trecute.
- UI public: fără overflow la 390, 768, 1440 și 1920 px.
- Restore PostgreSQL izolat: `PASS`.
- Row-count reconciliation: `PASS`.
- Save Vault extraction: `PASS`.

## Benchmark-uri

- Valorile inițiale sunt în `04_PERFORMANCE_BENCHMARKS.md` și `05_VM_STARTUP_BENCHMARKS.md`.
- Valorile „before/after” se completează numai după teste comparabile.

## Blocaje externe

- Licențele Microsoft, NVIDIA, Steam, Rockstar și publisher.
- Validarea juridică finală.
- Aprobarea pentru teste hardware disruptive sau chaos.
- Intervenții fizice pentru PCIe, AER și răcire.

## Următoarele acțiuni

1. Crea commit-urile și tag-ul baseline.
2. Documenta SHA-urile finale.
3. Recalcula eșantioanele după versiunea live.
4. Implementa accesul fail-closed și aprobarea administrativă.
5. Implementa ledgerul de compensare cu bonus implicit de 60 minute.
