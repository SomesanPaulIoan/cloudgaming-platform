# 04 · Performance și latență

## Actualizare live 2026-12-04

Pe release-ul curent, o sesiune GTA pe Rig 1 a produs captură WGC reală:

- 57,1 FPS mediu;
- 2.998 cadre capturate în proba finală;
- 0 cadre abandonate de sursa de captură;
- SDP acceptat de sender;
- request → `PREPARING_STREAM` în 126,27 s;
- warm preparation în 75,85 s;
- fereastra joc selectată 77,7 s după warm preparation.

Browserul de test și rigul au ieșit prin aceeași rețea NAT/aceeași adresă IPv4
publică. Toate cele trei încercări ICE s-au oprit înainte de transport și nu
au produs primul cadru. Aceasta este o limitare a topologiei de test, nu o
dovadă că encoderul a eșuat. Nu există încă o măsurătoare WAN nouă pe acest
release și nu se reutilizează valorile istorice ca rezultat curent.

## Reguli de interpretare

- RTT ICE nu este latență input-to-display.
- FPS decodat nu este FPS afișat fizic.
- `requestVideoFrameCallback` oferă un timp estimat de prezentare, nu o măsurătoare optică.
- Măsurătorile din laborator, VM QA și hardware diferit nu se combină într-o singură distribuție.
- Valorile lipsă nu sunt estimate prin interpolare și nu sunt prezentate ca benchmark nou.

## Latență input-to-display

### Măsurători instrumentate existente

| Rută / eșantion | Reacții complete | P50 | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|
| LAN Rig 1, primul cadru prezentat | 17/24 | 105,0 ms | 112,3 ms | 115,4 ms | 137,9 ms |
| LAN Rig 1, cadru vizibil exact | 17/24 | 97,7 ms | 115,4 ms | 115,4 ms | 137,9 ms |
| LAN repetare 1, primul cadru | 12/24 | 101,6 ms | 127,9 ms | 131,1 ms | 131,6 ms |
| LAN repetare 2, primul cadru | 13/24 | 106,8 ms | 129,9 ms | 130,5 ms | 133,9 ms |
| WAN Chrome, cameră în mișcare | 24 comenzi; 21 prezentate | 144,4 ms | 222,8 ms | N/A | 237,5 ms |

Pe WAN, cele 21 de cadre au avut separat:

| Segment | P50 |
|---|---:|
| Recepție input → selecție Windows | 50,31 ms |
| Marker RTP → ieșire GCC | 24,10 ms |
| Recepție completă → prezentare Chrome | 41,20 ms |

Concluzie: obiectivul median de ~90 ms este aproape de limita inferioară LAN, dar **nu este demonstrat pe WAN**. Obiectivul de 60 ms nu este susținut de datele existente.

## Cadence și frame pacing

### GTA nativ în VM

| Probă | Intervale | P50 / P95 / P99 / P99,9 | Max | >50 ms | Swap FPS |
|---|---:|---|---:|---:|---:|
| Golden VM | 6.000 | 16,666 / 16,722 / 16,771 / 20,432 ms | 23,179 ms | 0 | 60,00 |
| Pinned VM | 5.999 | 16,667 / 16,726 / 17,033 / 22,495 ms | 53,714 ms | 1 | 59,99 |

Randarea nativă este bună. Problema majoră apare între sursă și prezentarea în browser.

### Prezentare în browser, sesiune reală GTA

| Metrică | Rezultat |
|---|---:|
| Perechi consecutive valide | 16.436 |
| Interval de prezentare P50 | 20 ms |
| Interval de prezentare P95 | 99,9 ms |
| Interval de prezentare P99 | 140,8 ms |
| Interval de prezentare P99,9 | 160,8 ms |
| Intervale >50 ms | 1.010 / 16.436 |
| Ferestre de 5 s afectate de >50 ms | 123 / 127 |
| Intervale >100 ms | 615 |

96,85% dintre ferestrele de cinci secunde au avut cel puțin o pauză peste 50 ms. Comutarea pe fullscreen și reducerea bufferului au îmbunătățit unele probe, dar nu au eliminat problema.

### CS2 la 20 Mbps

| Variantă | FPS decodat | Buffer video | Buffer audio | Freeze-uri noi | Bitrate |
|---|---:|---:|---:|---:|---:|
| Control | 59,71 | 57,1 ms | 198,7 ms | 2 | ~20 Mbps țintă |
| Playout 0–20 ms | 59,74 | 6,2 ms | 195,1 ms | 0 | 18,5–18,6 Mbps |
| Playout + audio separat | 59,69 | 6,6 ms | 234,6 ms | 0 | 18,5–18,6 Mbps |

Eșantioane: câte 120 de probe după 15 s warm-up, Chrome vizibil pe MacBook, aceeași rută UDP directă. Pierderile au fost 0%, RTT 17–19 ms, decodarea 2,1–2,4 ms. Audio de ~195 ms rămâne dominant pentru senzația de latență.

### Baseline CS2 la 15 Mbps

60 de eșantioane pe MacBook:

| Metrică | Mediană |
|---|---:|
| Rezoluție | 1920×1080 |
| FPS decodat | 59,71 |
| Bitrate video | 15,17 Mbps |
| Bitrate audio | 0,130 Mbps |
| Pierdere | 0% |
| RTT ICE | 20 ms |
| Jitter | 12 ms |
| Buffer video | 24,3 ms |
| Buffer audio | 175,2 ms |
| Decodare video | 2,75 ms |

În aceste 60 s au apărut un freeze de 284 ms și 28 cadre abandonate. RTT a variat între 18 și 105 ms.

### SuperTuxKart, control 619,5 s

| Metrică | Rezultat |
|---|---:|
| Eșantioane | 414 |
| FPS P5 / median | 59,33 / 60,00 |
| FPS P1 | 55,33 |
| Prezentare P50 / P95 / P99 / P99,9 | 16,7 / 16,8 / 33,4 / 133,3 ms |
| Freeze-uri | 6 |
| Durată cumulată freeze | 1.086–1.117 ms |
| RTT P50 / P95 | 3 / 7 ms |
| Bitrate median | 14,92 Mbps |

Aceasta demonstrează că pipeline-ul poate fi stabil pe o scenă simplă, dar nu înlocuiește testul GTA/CS2 la sarcină și pe rețele reale.

## Rețea

### Cadence sintetică 4 / 10 / 15 Mbps

3 × 10 s, 60 frame trains/s, trei receptori simultani:

| Rată | Rig 1 arrival P99 | Rig 3 arrival P99 | Hostinger arrival P99 | Hostinger RTT P95 |
|---:|---:|---:|---:|---:|
| ~4 Mbps | 16,866 ms | 16,937 ms | 18,839 ms | 49,869 ms |
| ~10 Mbps | 16,973 ms | 16,927 ms | 18,091 ms | 50,458 ms |
| ~15 Mbps | 17,061 ms | 17,065 ms | 18,866 ms | 51,222 ms |

Toate cele 33.600 de pachete per receptor au sosit, fără reordonare și fără goluri peste 50 ms. Proba este sintetică și nu testează uplink-ul agregat la capacitate maximă.

### Condiții adverse controlate

- S-a injectat netem cu latență de bază de 8,5 ms per sens și vârfuri de 60/78 ms per sens.
- Jitter variabil și pierdere configurată de 0,1%.
- În Auto: RTT P95 45,58 ms; pierderi mediane 0,11%, P95 0,22%.
- 68 pachete pierdute, 65 NACK, 136 pachete retransmise.

Nu există o matrice completă nouă pentru 10/30/50/80 ms, Wi-Fi real, Ethernet real, bandwidth shrink, reconectare după pierderea internetului și 20 de sesiuni simultane.

## FPS, bitrate și quality presets

| Profil | Rezoluție | Țintă | Stare |
|---|---|---:|---|
| GOLDEN Windows | 1920×1080 | 60 FPS, 5 Mbps video-only | `VERIFIED` pe scenarii |
| CS2 baseline | 1920×1080 | 60 FPS, 15 Mbps | `VERIFIED` |
| CS2 canary C1 | 1920×1080 | 60 FPS, 20 Mbps, FEC 10% | `VERIFIED` pe rigul C1 |
| 1440p60 | 2560×1440 | 60 FPS | `BLOCKED`: Titan VDS nu expune modul |
| 1080p120 | 1920×1080 | 120 FPS | `NOT VERIFIED` end-to-end |

## P50/P90/P95/P99 solicitate

| Metrică | P50 | P90 | P95 | P99 | Max | Stare |
|---|---:|---:|---:|---:|---:|---|
| Input→display LAN | 97,7–105,2 ms | N/A | 112,3–129,9 ms | 115,4–131,1 ms | 137,9 ms | eșantion mic |
| Input→display WAN | 144,4 ms | N/A | 222,8 ms | N/A | 237,5 ms | 24 comenzi |
| Presentation interval GTA | 20 ms | N/A | 99,9 ms | 140,8 ms | N/A | 16.436 perechi |
| Native GTA frame interval | 16,666 ms | N/A | 16,722 ms | 16,771 ms | 23,179 ms | 6.000 intervale |
| CS2 decode | ~16,7 ms | N/A | N/A | N/A | N/A | FPS median 59,7 |
| Encode | 2,1–2,4 ms | N/A | N/A | ~2,4–5 ms | N/A | profil-dependent |
| RTT ICE CS2 | 17–20 ms | N/A | N/A | N/A | 105 ms observat | WAN |

P90 este absent din majoritatea exporturilor și nu a fost inventat.

## Verdict performanță

**PARTIAL / sub țintă.** Randarea și encoding-ul sunt competitive, iar 1080p60 este dovedit în laborator. Experiența WAN și cadence-ul de prezentare nu ating nivelul unui produs premium. Nu se poate promite 90 ms median sau zero micro-freeze la lansare.
