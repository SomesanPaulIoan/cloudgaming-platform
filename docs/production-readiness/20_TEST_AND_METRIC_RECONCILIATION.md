# 20 · Reconcilierea testelor și valorilor raportate

Actualizat: **2026-12-05 00:12 UTC**

Acest document separă rezultatele istorice de cele ale release-ului curent.
Valorile diferite nu sunt combinate într-o singură rată de succes.

## 177 / 42 / 141

`177` este cohorta istorică de cereri analizată pe ultimele 7 zile la auditul
inițial. `42` este numărul de sesiuni care au atins milestone-ul `ready_at`, iar
`141` este numărul de sesiuni terminale `FAILED`.

Numerele nu sunt trei măsurători disjuncte:

- `36` sesiuni au fost `READY` și s-au terminat `COMPLETED`;
- `6` sesiuni au fost `READY` și au eșuat ulterior;
- `135` sesiuni au eșuat fără să atingă `READY`;
- `36 + 6 = 42` au atins `READY`;
- `135 + 6 = 141` au eșuat;
- `36 + 141 = 177`.

De aceea `42 + 141 = 183`, nu `177`. Suprapunerea este reprezentată exact de
cele șase sesiuni care au atins `READY` și au eșuat după aceea.

## Starea bazelor la 2026-12-05 00:12 UTC

| Indicator PostgreSQL live | Valoare |
|---|---:|
| Sesiuni istorice total | 410 |
| Sesiuni cu `ready_at` | 230 |
| Sesiuni `FAILED` | 189 |
| Sesiuni `COMPLETED` | 221 |
| `FAILED` înainte de `ready_at` | 175 |
| `FAILED` după `ready_at` | 14 |

Aceste valori includ sesiuni istorice, QA, operator și diagnostice. Nu sunt o
rată comercială de succes și nu se folosesc drept dovadă de calificare.

## Rezultatele testelor pe versiunea curentă

| Suită | Rezultat |
|---|---|
| Control plane, PostgreSQL izolat, suita completă | **131 rulate, 116 OK, 15 omise** |
| Runtime critic țintit: TURN, customer stream, CS2, warm seat | **35 rulate, 34 OK, 1 omisă** |
| Player Node curent | **15/15 OK** |
| Runtime, suita completă pe o bază generică fără toate migrațiile și variabilele de fleet | **205 rulate, 23 eșecuri, 14 erori, 26 omise** |

Suita completă a runtime-ului nu este declarată verde. Eșecurile provin din
contracte vechi pilot, variabile de fleet neconfigurate, migrații lipsă și
izolarea insuficientă a stării între clasele de test. Testele țintite ale
componentelor modificate sunt verzi atunci când baza are schema și variabilele
cerute.

## 17 versus 15 teste Node

Fișierul `tests/windows-customer-player.test.mjs` are 15 teste în HEAD,
în baseline-ul de hardening și în worktree-ul curent. Istoricul Git pentru
fișier nu conține o versiune cu 17 teste.

Cele 17 teste menționate în documentația de evaluare aparțin prototipului
upstream `moonlight-webrtc-web`, nu suitei `windows-customer-player.test.mjs`.
Cele două numere descriu coduri diferite și nu trebuie reconciliate ca și cum
ar fi aceeași suită.

## Benchmark-uri WAN

Probele recente au rulat din containerul Chrome de pe Hostinger
`31.97.46.227`, într-o rețea independentă de riguri. Sunt comparabile cu
probele externe anterioare numai pentru valorile WebRTC măsurate efectiv.

- RTT ICE măsurat recent: `23–32 ms`;
- Packet loss video în fereastra stabilă: `0`;
- Primul cadru direct pe `warm01`: `177,2 s`;
- `answer-to-frame`: `0,1 s`;
- H.264 1080p și Opus au fost decodate;
- input channels `cg-pilot-motion` și `cg-pilot-control` au fost deschise.

RTT ICE nu este latență totală input-to-display. Obiectivul de `90 ms` nu se
închide prin această valoare și rămâne neverificat.

### TURN forțat

Primele două încercări au arătat candidați privați în ofertă și au fost
respinse corect de allowlist. A treia încercare a folosit pachetul
`20261205T001245Z`, după repornirea control plane-ului privat; workerul a
raportat `sender TURN route configured`. Pornirea procesului sender a eșuat
totuși în controllerul Windows înainte de publicarea unei oferte, deci nu
există încă o dovadă de prim cadru prin relay. Testul rămâne **FAILED / blocked**
și nu se atribuie unei probleme de rețea exterioară până la obținerea
diagnosticului din guest.

Configurația directă a rămas separată: browserul primește numai STUN în modul
normal și cere TURN doar după eșecul explicit al transportului direct.

## PCIe

Nu s-a clasificat automat PCIe x8 drept defect. Operațiile de calificare
înregistrează lățimea linkului, dar un GPU nu este declarat degradat comercial
fără un test de joc care să arate impact. Impactul x8 asupra GTA/CS2 rămâne
necunoscut până la benchmark-ul per GPU.

## Mining și VM-urile warm

Minerul rulează în contul idle al fiecărui slot `warm` și este oprit înainte
de atașarea profilului clientului. Faptul că `browser_rigs.available=false`
pentru un slot catalog nu înseamnă indisponibilitate: disponibilitatea
comercială este dată de worker-ul catalogului, heartbeat și starea
`windows_catalog_slots`. La verificarea de după revenirea Rig 4, toate cele
19 sloturi erau simultan `idle`, cu heartbeat proaspăt.

## Scor și efort

Scorul istoric `38/100` a fost un scor de audit cu launch gates deschise, nu o
medie procentuală a testelor. Nu se recalculează optimist doar pentru că
testele unitare trec. Infrastructura fizică, streaming-ul WAN, izolarea A→B→A,
restore-ul off-host și licențele pot bloca lansarea indiferent de scor.

Estimarea `55–86 persoane-săptămâni / 12–18 săptămâni` includea implementare,
testare calendaristică, intervenții fizice și validări externe. Nu este o
estimare de «coding»; termenul calendaristic nu poate fi redus prin rularea
testelor în paralel.
