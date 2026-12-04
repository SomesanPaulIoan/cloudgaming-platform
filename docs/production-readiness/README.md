# CloudGaming.ro — Production Readiness Audit

Audit efectuat la **2026-12-04**, între aproximativ 16:30 și 17:00 UTC, pe Rig 2, prin acces read-only la hosturile Rig 1–4, la PostgreSQL-ul de producție și QA, la serviciile systemd, la release-urile Windows instalate și la endpoint-urile publice.

## Stare curentă — deployment executat

La **2026-12-04 22:10 UTC**, canary-ul Rig 2 rulează release-ul cu benzile UDP
per rig, iar un browser public independent a decodat video 1080p H.264, audio
Opus şi input channel. Au fost executate 5 cicluri de pornire/oprire. Verdictul
rămâne **NO-GO** pentru A→B→A, backup off-host, aplicarea release-ului pe toate
hosturile, redundanţa monitorului în afara reţelei CloudGaming şi licenţiere.
Dovada curentă este în
[IMPLEMENTATION_PROGRESS.md](IMPLEMENTATION_PROGRESS.md).

## Identități auditate

| Element | Valoare |
|---|---|
| Worktree auditat | `cloudgaming-v2` |
| Commit Git worktree / tag | `da7173f` / `production-hardening-20261204-r5` |
| Worktree `cloudgaming-v2` | curat la ultima verificare |
| Sursa control plane live | `/home/paul-ioan-somesan-rig-ai-2/private-cloud-gaming` |
| Commit control plane live | `1540d9e`, tag `production-hardening-20261204-r5-control-plane` |
| Release Windows canary | `/opt/cloudgaming-windows-all-20261204T2205Z` |
| Verificare release | `SHA256SUMS` verificat pe Rig 2; celelalte hosturi aşteaptă acces SSH |
| Domeniu public | `https://cloudgaming.ro` |
| Mediul de execuție | Rig 2: QEMU/KVM 8.2, Windows 11 Enterprise LTSC Evaluation build 26100 |

## Metodă

- Inventar complet de fișiere, servicii, unități systemd, containere, VM-uri, GPU-uri, interfețe și endpoint-uri.
- Citirea documentelor de arhitectură, streaming, scheduling, Windows, plăți, securitate, operațiuni și rollback.
- Interogări SQL în tranzacții `READ ONLY` pe baza de producție și pe baza QA.
- Verificări QEMU Guest Agent read-only în fiecare VM Windows activă.
- Verificări HTTPS, DNS, certificat, headere și acces anonim la API.
- Teste software într-o bază PostgreSQL nouă, izolată, fără date de producție.
- Teste Node pentru player: 17/17 trecute.
- Teste UI cu Chromium pentru 390, 768, 1440 și 1920 px.
- Nu s-au efectuat plăți, emailuri reale, opriri/porniri de VM, restarturi, migrări, rebooturi sau teste distructive.

## Fișiere

1. [Rezumat executiv](01_EXECUTIVE_SUMMARY.md)
2. [Arhitectura actuală](02_CURRENT_ARCHITECTURE.md)
3. [Audit infrastructură](03_INFRASTRUCTURE_AUDIT.md)
4. [Benchmark-uri performanță](04_PERFORMANCE_BENCHMARKS.md)
5. [Benchmark-uri pornire VM](05_VM_STARTUP_BENCHMARKS.md)
6. [Matrice QA funcțională](06_FUNCTIONAL_QA_MATRIX.md)
7. [Audit securitate](07_SECURITY_AUDIT.md)
8. [Fiabilitate și recuperare](08_RELIABILITY_AND_RECOVERY.md)
9. [Capacitate și scheduling](09_CAPACITY_AND_SCHEDULING.md)
10. [Plăți și compensații](10_PAYMENTS_AND_COMPENSATIONS.md)
11. [UI/UX și texte](11_UI_UX_AND_COPY_AUDIT.md)
12. [Checklist juridic și comercial](12_LEGAL_AND_COMMERCIAL_CHECKLIST.md)
13. [Scorecard](13_LAUNCH_READINESS_SCORECARD.md)
14. [Plan de implementare](14_IMPLEMENTATION_PLAN.md)
15. [Runbook ziua lansării](15_LAUNCH_DAY_RUNBOOK.md)
16. [Baseline și rollback](16_BASELINE_AND_ROLLBACK.md)
17. [Hardening implementat](17_IMPLEMENTED_HARDENING.md)
18. [Staging și activare controlată](18_HARDENING_STAGING_DEPLOYMENT.md)

## Convenții de stare

| Stare | Semnificație |
|---|---|
| `VERIFIED` | Există implementare și dovadă directă pe fluxul relevant. |
| `IMPLEMENTED_UNVERIFIED` | Există cod/configurație, dar fluxul real nu a fost probat. |
| `PARTIAL` | Numai o parte din flux sau din infrastructură este acoperită. |
| `NOT_IMPLEMENTED` | Nu există mecanismul cerut. |
| `BLOCKED` | Implementarea sau testul nu poate continua fără aprobare, acces ori resurse. |
| `UNKNOWN` | Datele disponibile nu permit o concluzie. |

## Verdict

**NO-GO.** Accesul fail-closed, aprobarea bulk, waitlist-ul, capacitatea
dinamică, incidentele, alertarea, compensarea de 60 minute şi primul cadru WAN
sunt dovedite. Decizia rămâne NO-GO până la A→B→A, backup off-host cu restore,
deployment-ul verificat pe toate hosturile, monitor independent de locaţia
CloudGaming şi validarea juridică/licenţe. Testul artificial de 72 ore nu mai
este launch gate.
