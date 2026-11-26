# Phase 14 — Micro-sacadări și recepția cadrelor

## Referința GTA

Analiza reprocesată a aceleiași sesiuni reale GTA de pe MacBook include 16.436 perechi consecutive confirmate. Percentilele intervalului estimat de prezentare P95/P99/P99,9 sunt 99,9/140,8/160,8 ms. Perechile cu timestamp de prezentare nepozitiv și salturile contorului callback rămân categorii separate.

| Prag strict | Perechi peste prag | Ferestre de 5 s afectate, din 127 |
|---:|---:|---:|
| >25 ms | 1.128 | 124 |
| >33 ms | 1.128 | 124 |
| >50 ms | 1.010 | 123 |
| >75 ms | 1.004 | 123 |
| >100 ms | 615 | 120 |

La pragul de 50 ms, 123/127 ferestre au fost afectate, adică 96,85%. În subsetul cu zero freeze-uri raportate de Chrome, ponderea a fost 117/121, adică 96,69%. Comparațiile viitoare trebuie să publice acoperirea perechilor și ponderea pe toate ferestrele eligibile înainte de a compara procente.

## Instrumentare

- `qa-frame-cadence-analysis.py` agregă pragurile și percentilele pe ferestre, inclusiv pentru probe fără MangoHud.
- `qa-ice-edge.py` poate exporta antete RTP pentru un lease QA, inclusiv SSRC, payload type, timestamp, secvență și marker. Captura opțională din runner include TAP, uplinkul rigului și clientul. Se capturează doar ruta QA.
- `qa-rtp-cadence-join.py` cere fluxul primar negociat, verifică secvențele și marginile cadrelor și identifică ultimul pachet sosit, chiar dacă markerul a sosit mai devreme. Comparația folosește intervale locale pe fiecare ceas. Un cadru cu pachet original lipsă, eventual reparat prin RTX, rămâne în categoria necorelată. Acoperirea este raportată explicit. Timestampurile software delimitează punctele de captură. O întrerupere a hostului client poate afecta chiar și marcarea software din kernel. [Documentația Linux](https://www.kernel.org/doc/html/latest/networking/timestamping.html)
- Profilul de diagnostic poate înregistra codecurile negociate și tipul de payload video. O ofertă FEC nu atestă trimiterea sau recuperarea unui pachet. Experimentul FEC necesită pierderi controlate și măsurarea costului în bytes și latență. [Cerințele WebRTC FEC](https://www.rfc-editor.org/rfc/rfc8854.html)

Exemplu de corelare după o nouă probă QA, cu SSRC și payload type din ICE:

```sh
python3 scripts/qa-rtp-cadence-join.py browser.json run-packets-edge.jsonl run-packets-browser.jsonl \
  --tap run-packets-source.jsonl --ssrc "$qa_video_ssrc" --payload "$qa_video_payload"
```

## Rută externă Hostinger

VPS-ul existent are IPv4 distinct, un vCPU, aproximativ 3,9 GiB RAM și găzduiește deja servicii publice. Inventarul nu a găsit dispozitive de accelerare video. Proba de temporizare de 120 s a obținut 7.200 de eșantioane. Întârzierea de trezire a avut P99 de 1,509 ms, P99,9 de 2,849 ms și maxim de 6,498 ms. Aceste date califică VPS-ul pentru proba de rețea cu sarcină redusă.

ICMP Hostinger → Rig 2 a avut 90 din 90 răspunsuri, RTT mediu de 51,787 ms și maxim 54,081 ms. Direcția sondei UDP a fost Rig 2 → Hostinger. Cele două faze au folosit câte 60 s și același debit de aproximativ 15 Mbps, cu 26 de pachete pentru fiecare grup de 60 Hz. Prima probă a avut 3.600 grupuri complete pentru fiecare mod și zero intervale de recepție de peste 50 ms. P99 în aplicația receptoare a fost 19,587 ms pentru rafale, respectiv 20,330 ms pentru pacing la 0,4 ms. Proba folosește pachete sintetice.

Gateway-ul copiază semnalizarea sesiunii QA cu o listă ICE servers goală pentru acest flux. Comparația direct versus TURN UDP necesită un releu dedicat autentificat și confirmarea candidatului selectat la ambele capete. O rută alternativă separată trebuie măsurată de pe același client, fără să confunde saltul de releu cu o schimbare a dispozitivului receptor. [Specificația TURN](https://www.rfc-editor.org/rfc/rfc8656.html)

Pentru următoarea comparație completă, propun un client extern izolat cu cel puțin 4 vCPU cu performanță predictibilă și 8 GiB RAM, IPv4 distinct și acces la un decodor hardware pentru comparația vizuală Moonlight versus Chrome. Un releu separat, fără decodare, poate începe cu 2 vCPU, 2–4 GiB RAM, IPv4 dedicat și UDP bidirecțional. Acestea sunt configurații de pornire care trebuie calificate cu testul de temporizare și sarcina reală.

## Blocajul nativ GTA

Exportul măsoară evenimentul GTA de 1.098,5 ms. Procesele QA istorice nu au lăsat contoare pe fir și pe disc suficient de apropiate de eveniment. `qa-gta-stall-sample.py` pregătește proba următoare cu eșantioane de 100 ms pentru CPU, coada de execuție și I/O al procesului GTA, numai în VM-ul QA cu diagnostic nativ. MangoHud rămâne sursa frametime-ului și a indicatorilor GPU. Identificarea unei compilări de shader cere o urmă DXVK / Proton dintr-o reproducere, iar contorul de I/O sau de scheduling nu demonstrează singur cauza.

În exportul real GTA s-au observat 26 NACK și 118 pachete retransmise, concentrate în 4 din cele 425 de intervale utile pentru acești contori. Pierderea netă pozitivă a apărut în 3 intervale. Aceste totaluri nu explică distribuția aproape continuă a pauzelor. Compararea FEC trebuie condiționată de pierderea măsurată și de penalizarea latenței.

## Repetare cu timestampuri din kernel

Am inversat ordinea celor două moduri. Am repetat câte 60 s cu 3.600 grupuri per mod. Timestampul de kernel și citirea aplicației au fost înregistrate separat pe VPS.

| Mod | Grupuri complete | P99 la sender | P99 la recepția din kernel | P99 la citirea din aplicație | Intervale peste 50 ms în kernel și aplicație |
|---|---:|---:|---:|---:|---:|
| Rafală | 3.600 / 3.600 | 16,778 ms | 19,096 ms | 19,081 ms | 0 / 0 |
| Pacing | 3.600 / 3.600 | 16,672 ms | 18,025 ms | 18,054 ms | 0 / 0 |

P99 de predare kernel–aplicație a fost 0,686 ms în rafale și 0,332 ms cu pacing. Niciun pachet reordonat în interiorul unui grup complet în această probă. Sub sarcină, proba de temporizare a VPS-ului a avut P99 de 1,172 ms, P99,9 de 2,475 ms și maxim de 4,756 ms. Rezultatele celor două probe nu demonstrează un avantaj reproductibil al pacingului. Ruta sintetică testată nu a reprodus pauzele din sesiunea MacBook. Benchmarkul de streaming, comparația TURN și Moonlight, latența la input și reducerea procentului de ferestre afectate rămân de validat end-to-end.

Verificările de sintaxă, regresia pentru wrap RTP / marker sosit devreme / cadru incomplet, `git diff --check` și 49 de teste locale au trecut. Alte 59 de teste au fost omise din suita locală. Nu a fost necesară o sesiune de gaming, o debitare sau o modificare de configurare comercială. Sonda publică a folosit socketuri efemere, cu acceptarea datagramelor numai de la IP-ul rigului și cu token temporar.
