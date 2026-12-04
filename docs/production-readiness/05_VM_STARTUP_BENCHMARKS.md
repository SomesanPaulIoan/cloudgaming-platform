# 05 · Timpi de pornire VM și joc

## Actualizare production — 2026-12-04

Release-ul Windows curent are 19/19 sloturi `idle`, cu heartbeat proaspăt, după
al cincilea ciclu complet de oprire/pornire. Toate VM-urile au rămas pornite.

O probă GTA reală a oferit următoarea defalcare parțială:

| Etapă | Durată |
|---|---:|
| Request → `PREPARING_STREAM` | 126,27 s |
| Warm preparation total | 75,85 s |
| Până la fereastra joc aprobată | 77,7 s după warm preparation |
| Cleanup până la `FAILED` terminal | 178,0 s |

`PREPARING_STREAM` nu înseamnă gameplay. În această probă, browserul nu a primit
primul cadru din cauza topologiei ICE locale. Obiectivele P50/P95 pentru
time-to-play rămân neîndeplinite până la o probă WAN validă.

## Rezultat agregat din producție

Ultimele 7 zile:

| Metrică | Rezultat |
|---|---:|
| Cereri de sesiune | 177 |
| Sesiuni care au atins `ready_at` | 42 |
| Sesiuni terminale `COMPLETED` | 36 |
| Sesiuni eșuate | 141 |
| Rată `READY` | 23,7% |
| Request → READY P50 | 286,73 s |
| Request → READY P95 | 411,56 s |
| Request → READY maxim | 518,98 s |
| Cleanup P50 | 274,53 s |
| Cleanup P95 | 1.815,16 s |

Acești timpi includ pregătirea Windows, profilul, Steam, jocul și semnalizarea. Nu sunt timpi de boot QEMU izolați.

`42` și `36` nu sunt alternative pentru aceeași rată. `ready_at` este un milestone care poate fi urmat de eșec; `COMPLETED` și `FAILED` sunt stări terminale disjuncte. Astfel:

- **42/177 = 23,7%** au atins `READY`;
- **36/177 = 20,3%** s-au încheiat normal;
- **141/177 = 79,7%** au eșuat;
- **6** sesiuni au ajuns `READY` și au eșuat ulterior.

Eșantionul provine din baza live și include sesiuni de operator/QA, nu un cohort de clienți plătitori. Nu se interpretează drept rata de succes comercială finală.

## Mostre end-to-end

| Sesiune | Joc / Rig | Request → READY | Primul cadru browser | Cleanup |
|---|---|---:|---:|---:|
| `60794a9d…` | GTA / Rig 1 | 319,71 s | 35,7 s după generația jocului; ~329,2 s total | 196,8 s |
| `3e64099f…` | CS2 / Rig 4 | 179,52 s | 188,6 s total raportat | 150,6 s |
| Warm-seat Rig 4 | GTA | pregătire seat 60,90 s | 203,476 s total | — |

### Defalcare GTA Rig 1

| Etapă | Durată aproximativă |
|---|---:|
| Worker claim/allocation | 54,7 s |
| GPU preparation | 0,06 s |
| Creare VM/logical launcher | 25,0 s |
| Boot / guest prepare | 77,0 s |
| Pregătire stream, Steam, joc, media | 162,9 s |
| Total request → READY | 319,7 s |
| De la confirmarea game window la primul cadru | 35,7 s |

### Defalcare CS2 Rig 4

| Etapă | Durată aproximativă |
|---|---:|
| Alloc + GPU preparation | 2,2 s |
| Creare VM/logical launcher | 20,7 s |
| Boot / guest prepare | 48,9 s |
| Pregătire stream, Steam, joc, media | 107,4 s |
| Total request → READY | 179,5 s |
| First browser game frame | 188,6 s |

## Matricea scenariilor A–J

| Scenariu | Stare | Dovezi / limitări |
|---|---|---|
| **A. VM oprită, Steam neautentificat** | `PARTIAL` | boot și launcher măsurate; fluxul complet pentru un cont nou nu este dovedit |
| **B. VM oprită, Steam deja autentificat** | `PARTIAL` | token persistent funcționează pe profilul contului existent; timpi separați lipsesc |
| **C. VM pornită, Steam neautentificat** | `PARTIAL` | CS2 se oprește controlat la fereastra de login; tranziția completă login → joc nu este calificată |
| **D. VM pornită, Steam autentificat** | `PARTIAL` | CS2 ajuns la cadru real; GTA și CS2 pe conturi normale multiple nu au matrice completă |
| **E. VM pregătită în avans pentru rezervare** | `BLOCKED` | warm pool există, dar rezervările GTA noi sunt blocate intenționat |
| **F. Reconectare la sesiune existentă** | `PARTIAL` | player și signaling au teste; pierderea bruscă a SCTP/rețelei nu este complet calificată |
| **G. Revenire pe același rig și VM** | `PARTIAL` | profilul portabil și warm seat sunt reutilizate; A→B→A real este deschis |
| **H. Alocare pe alt GPU/rig** | `PARTIAL` | replicarea profilului și restaurarea logică au teste; restaurarea fizică completă între riguri lipsește |
| **I. Steam Guard / autentificare suplimentară** | `NOT TESTED` | nu s-au colectat și nu s-au automatizat credențiale utilizator |
| **J. Update de joc / launcher suplimentar** | `NOT TESTED` | prerequisitele VC++/DirectX sunt instalate; update flow în gameplay nu este calificat |

## Costurile reale care domină startupul

1. Așteptarea workerului și a slotului.
2. Pregătirea profilului și atașarea volumului criptat.
3. Pornirea Steam și inițializarea ferestrei.
4. Încărcarea jocului și a meniului online.
5. Pregătirea capturii și primei oferte WebRTC.
6. Autentificarea utilizatorului, dacă nu există token persistent.

Nu s-a dovedit că reducerea timpului de boot QEMU singură poate atinge 90 s. Warm seat-ul reduce componente, dar încărcarea Steam/GTA rămâne dominantă.

## Warm pool

### Ce există

- 19 VM-uri Windows warm, toate active.
- Fiecare are un cont Windows idle, Pearl și bibliotecile pregătite.
- Profilul clientului este atașat numai în lease.

### Riscuri

- 19 VM-uri consumă 81 GiB RAM per host de cinci plăci, plus hostul.
- Nu există VM de rezervă.
- O repornire a tuturor workerilor a consumat aproximativ 10 minute până la `ready for leases`.
- Un warm pool este inutil dacă aprobarea nu deblochează slotul sau dacă Steam trebuie autentificat de la zero.
- Izolarea depinde de profilul Windows per cont, ACL, LUKS și ștergerea/relogarea corectă; nu există încă probă A→B→A completă.

## Obiective propuse

| Metrică | Azi | Țintă pre-lansare | Țintă matură |
|---|---:|---:|---:|
| Warm VM → login Steam | 60–100 s | ≤ 45 s | ≤ 30 s |
| Steam login → primul cadru joc | 35–120 s | ≤ 45 s | ≤ 30 s |
| Request → primul cadru, cont pregătit | 180–330 s | ≤ 90 s P50, ≤ 150 s P95 | ≤ 60 s P50 |
| Success rate | 23,7% | ≥ 99% pe hardware calificat | ≥ 99,5% |
| Cleanup | P95 1.815 s | ≤ 180 s P95 | ≤ 90 s P95 |

Acestea sunt obiective, nu rezultate obținute.

## Benchmark lipsă

Nu s-a executat matricea completă A–J cu eșantioane multiple și instrumentare pe fiecare etapă. Pentru fiecare scenariu trebuie colectate:

- allocation;
- VM prepare/boot;
- guest agent ready;
- Steam process ready;
- auth UI shown;
- auth completed, separat de timpul utilizatorului;
- game launch;
- encoder ready;
- first frame;
- input-ready;
- total time-to-play.

**Verdict:** startupul este blocant comercial. Nu se poate promite „imediat” cu timpi P50 de 287 s și P95 de 412 s.
