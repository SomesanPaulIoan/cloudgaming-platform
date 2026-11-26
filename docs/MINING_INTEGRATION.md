# Mining

Containerul existent `pearl-miner` folosește toate GPU-urile. Adaptorul Docker îl respinge. Autorizarea migrării trebuie să acopere întreruperea temporară a tuturor celor cinci GPU-uri. Păstrează containerul original, digestul și configurația sensibilă în locația existentă.

În fereastra aprobată, pregătește câte un container cu același digest și setări verificate, DeviceIDs=[UUID], fără restart automat pentru containerele administrate. Verifică întâi mounts, porturi, nume de workeri și comportamentul aplicației cu un singur dispozitiv. Selectarea plăcii prin Docker este documentată. [Docker GPU access](https://docs.docker.com/engine/containers/gpu/)

Oprește originalul controlat, verifică eliberarea plăcilor și pornește variantele individuale. Confirmă share-uri și maparea PID→UUID înainte de orice passthrough. Pentru rollback, oprește variantele individuale și repornește originalul numai după ce toate plăcile sunt din nou sănătoase pe host. Adaptorul per GPU are teste cu fake Docker. Adaptorul nativ, cooldown-ul, backoff și integrarea de runtime rămân de implementat.
