# 09 · Capacitate, rezervări și scheduling

## Verificare live 2026-12-04

- Scheduler-ul a publicat 19/19 sloturi `idle` cu heartbeat proaspăt după al
  cincilea ciclu.
- Nu s-a păstrat o rezervă hardware artificială; capacitatea este derivată din
  sănătatea reală.
- Minerul în stare `mining` nu mai elimină slotul din catalog; checkout-ul îl
  oprește înainte de attach.
- Testele de overlap, buffer, waitlist și admission au trecut în suita
  control plane.
- Fereastra de 19 sesiuni simultane rămâne `NOT TESTED`.

## Capacitatea reală

| Rig | GPU fizice | GPU sănătoase dovedite | VM warm | RAM VM | vCPU VM |
|---|---:|---:|---:|---:|---:|
| 1 | 4 | 4 | 4 | 64 GiB | 32 |
| 2 | 5 | 5 | 5 | 80 GiB | 40 |
| 3 | 5 | 5 | 5 | 80 GiB | 40 |
| 4 | 5 | 5 | 5 | 80 GiB | 40 |
| **Total** | **19** | **19 la nivel de guest** | **19** | **304 GiB** | **152** |

Aceasta este capacitate tehnică observată, nu capacitate comercială. Nu există încă un test cu 19 sesiuni de gaming simultane, audio, input și rezervări.

## Capacitate comercială

La audit:

- pool-ul Windows are 19 sloturi;
- conturile eligibile explicit sunt `1` și `157`;
- un cont nou aprobat are acces comercial efectiv **0**;
- nu există waitlist;
- rezervările pentru jocurile din catalog sunt deblocate în sursă, dar nu sunt
  încă validate pe release-ul live;
- rezerva hardware N+1 nu este obligatorie prin decizia fondatorului din 2026-12-04.

Prin urmare:

| Definiție | Valoare |
|---|---:|
| Capacitate fizică | 19 |
| Capacitate sănătoasă | 19, dar necalificată sub joc |
| Capacitate comercială pentru conturi noi | 0 |
| Capacitate rezervată | 0 |
| Capacitate de rezervă impusă | 0 |
| Capacitate indisponibilă | 0 la nivel de guest; degradările PCIe se măsoară înainte de excludere |

## Ce funcționează în scheduler

- PostgreSQL serializează claim/book/extend/move.
- Excluderi GiST împotriva suprapunerii pe GPU și cont.
- Admitere imediată refuză suprapunerea cu rezervările viitoare.
- O sesiune fără rezervare primește un deadline înaintea următoarei rezervări.
- Buffer-ul actual este 5 min în scheduling-v2, cu 10 min în fluxul legacy.
- Prelungirea este idempotentă și nu întrerupe arbitrar utilizatorul.
- Mutarea viitoare este permisă doar pe hardware echivalent și build identic.
- Workerul păstrează lease-ul până la cleanup confirmat.
- Expirarea unei cereri nerevendicate este implementată.

## Ce lipsește sau e blocat

| Cerință | Stare |
|---|---|
| Rezervări 30–240 min | `IMPLEMENTED_UNVERIFIED`; blocajul artificial a fost eliminat |
| Alocare atomică | `PASS` în teste |
| Double booking | `PASS` prin excluderi |
| Joacă acum fără rezervare | `PARTIAL` |
| Waitlist | `IMPLEMENTED_UNVERIFIED` |
| Estimare de așteptare | `IMPLEMENTED_UNVERIFIED` |
| Notificare slot disponibil | `IMPLEMENTED_UNVERIFIED` |
| Expirare invitație din coadă | `IMPLEMENTED_UNVERIFIED`, TTL 10 min |
| Cancel booking | `PARTIAL` |
| No-show | `PARTIAL` |
| Abuz rezervări | `PARTIAL` |
| Rezervare+sesiune conflict | `PASS` în teste |
| Restart backend în sesiune | `NOT TESTED` |
| Restart agent în sesiune | `NOT TESTED` |
| Reconcilere reală DB↔GPU/VM | `IMPLEMENTED_UNVERIFIED`; stări GPU/VM proiectate din heartbeat/catalog/sesiuni |
| Notificare 5 min final | `PASS` în UI |
| Cumpărare ore în sesiune | `PARTIAL` |
| Fallback pe hardware echivalent | `IMPLEMENTED_UNVERIFIED`; retry după prima pregătire eșuată |
| N+1 | `NOT REQUIRED`; riscul este asumat explicit |

## Model de capacitate

Propunere de sursă unică:

```text
physical_capacity
  = GPU-uri detectate + VM-uri valide
healthy_capacity
  = physical - quarantined - degraded - offline
commercial_capacity
  = healthy - maintenance - game/license unavailable
reserved_capacity
  = bookings confirmate neîncepute
live_capacity
  = sessions IN_USE
walk_in_capacity
  = commercial - reserved - live - turnover buffer
waiting_capacity
  = cerere - walk_in_capacity
```

Numai `walk_in_capacity` se afișează public. Nu se afișează inventar fizic drept disponibilitate.

## Cerere 5–100 utilizatori

Capacitatea GPU:

| Cerere simultană | GPU necesare | Deficit față de 19 |
|---:|---:|---:|
| 5 | 5 | 0 |
| 10 | 10 | 0 |
| 15 | 15 | 0 |
| 20 | 20 | −1 |
| 30 | 30 | −11 |
| 50 | 50 | −31 |
| 100 | 100 | −81 |

Fără GPU-uri suplimentare, 20+ utilizatori simultan trebuie plasați în coadă și informați corect. O coadă fără estimare și notificare este o experiență comercială inacceptabilă.

## Bandwidth minim agregat

Valorile sunt nominale, înainte de RTCP/FEC/retransmisii. Rețeaua reală trebuie să aibă headroom de minimum 30%.

| Sesiuni | 5 Mbps | 15 Mbps | 20 Mbps |
|---:|---:|---:|---:|
| 5 | 25 Mbps | 75 Mbps | 100 Mbps |
| 10 | 50 | 150 | 200 |
| 15 | 75 | 225 | 300 |
| 20 | 100 | 300 | 400 |
| 30 | 150 | 450 | 600 |
| 50 | 250 | 750 | 1.000 |
| 100 | 500 | 1.500 | 2.000 |

Toate hosturile au link fizic 1 Gbps, dar uplink-ul WAN agregat nu a fost măsurat. Rig 1–3 împart aceeași adresă publică. Nu se poate certifica un număr maxim de sesiuni WAN din link-ul NIC.

## Scenarii de capacitate

| Scenariu | Azi | Comportament dorit |
|---|---|---|
| Toate GPU ocupate | request eșuează 409/503 | waitlist + ETA |
| 100 utilizatori simultan | nu există queue | fair queue, admit rate limit |
| Două rezervări pe același GPU | excludere DB | 201/409 determinist |
| GPU dispare | slot poate rămâne `idle` dacă monitorizarea nu vede | QUARANTINED în <15 s |
| VM se blochează | cleanup manual/retry | per-VM recovery |
| Rig offline | 4–5 GPU dispar | retragere imediată din capacitate, incident și compensare; fără N+1 obligatoriu |
| backend restart | netestat | sesiunile media continuă, DB reconcile |
| agent restart | netestat | lease păstrat, reclaim idempotent |
| DB indisponibil | web 500/503 | maintenance mode, fără debit |
| toate sesiunile se termină simultan | cleanup poate lua 30 min | rate limit cleanup, cohort scheduling |

## Capacitate integrală și risc asumat

Prin decizia fondatorului, toate GPU-urile sănătoase și validate trebuie să fie comercializabile. Nu se rezervă permanent 5 GPU-uri și nu se aplică un plafon artificial de 14 sesiuni. Dacă toate cele 19 GPU-uri sunt sănătoase, capacitatea comercială poate fi 19.

Lipsa N+1 nu mai este launch blocker. Consecința rămâne explicită: defectarea unui rig de 5 GPU-uri reduce capacitatea instant de la 19 la 14. Scheduler-ul, rezervările și waitlist-ul trebuie să reflecte imediat capacitatea redusă; sesiunile afectate trebuie recuperate unde este posibil și compensate automat.

## Scalare

| Prag | Necesar |
|---:|---|
| 30 GPU | automatizare onboarding, waitlist, storage per host, monitoring central |
| 50 GPU | scheduler/worker sharding, două control planes, DB replica/HA |
| 100 GPU | observability distribuit, queue dedicat, object storage, multi-region control |
| 250 GPU | identity/role separation, autoscaling policy, capacity forecasting, multi-region |
| 500 GPU | platformă de orchestrare, FinOps, incident management, DR multi-site |

Nu este nevoie de rescriere acum. Este nevoie de contracte stabile, ownership per GPU, inventar verificabil și operațiuni idempotente.

## Verdict

Scheduler-ul este una dintre cele mai bune părți ale proiectului. În sursă
există acum admission dinamic pentru toate GPU-urile sănătoase, waitlist, ETA,
ofertă TTL, rezervări deblocate, retry și compensare. Blocajul rămas nu este
absența software-ului, ci dovada live: 19 sesiuni simultane, concurență reală,
restart de backend/agent și reconcilierea după un rig offline.
