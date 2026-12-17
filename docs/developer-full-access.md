# Developer Full Access

Modul dedicat de validare rulează pe `rig2`, slotul `warm01`, RTX 4090
(`0000:01:00.0`). Nu folosește rezervări, sold sau fluxul de pornire
Steam/Rockstar/GTA al sesiunilor comerciale.

## Acces

1. Autentifică-te pe <https://cloudgaming.ro/cont> cu un cont administrator
   inclus în `PCG_DEVELOPER_ACCOUNTS`.
2. Deschide tabul **Administrare** → **Developer Full Access**.
3. Folosește **Connect to Desktop** sau
   <https://cloudgaming.ro/admin/developer/desktop>.
4. **Activează sunetul**, **Pointer lock (raw mouse)** și **Fullscreen** sunt
   controale în bara playerului. **Performanță** pornește overlay-ul.
5. Închiderea browserului nu oprește VM-ul. Revenirea pe pagină sau
   **Reconnect** reia aceeași mașină și aceleași aplicații.

## Mașina dedicată

- Windows 11 Pro, sesiune `pcg-dev`, cont administrator local.
- Profil persistent criptat pe `P:`; Desktop-ul efectiv este
  `P:\Profile\Windows\Desktop`.
- Biblioteci montate pe volume NVMe QCOW2 cu overlay persistent:
  GTA V Enhanced, biblioteca Steam comună și CS2.
- Imaginile golden și bibliotecile de bază rămân read-only; modificările
  utilizatorului ajung exclusiv în overlay-uri.
- Steam, Rockstar Games Launcher și Social Club sunt preinstalate la
  provisioning. Ele nu sunt autentificate automat.

## Pipeline media

- Captură WGC full-monitor pe ecranul virtual 1920×1080 la 60 Hz, convertit
  în GPU (D3D11) la NV12 1920×1080 și trimis nativ către encoder. Desktopul
  Windows, captura și streamul rămân astfel la 1080p cap-coadă, fără pasul
  suplimentar de downscale 1440p→1080p. Profilul 2560×1440 rămâne configurabil
  pentru comparații.
- Encoder hardware H.264 prin `mfh264enc` (Media Foundation MFT pe NVENC),
  `low-latency=true`, CBR 12 Mbps și GOP 60. Media Foundation setează
  encoderul NVIDIA în mod hardware; în validare `nvidia-smi` a confirmat
  `encoder.stats.sessionCount=1`, 60 FPS și 2,874 ms latență medie NVENC.
- Un puls de compoziție 2×2, non-activ, într-un proces separat, menține DWM și
  WGC la 60 FPS și pe un desktop static. Fără el, WGC se oprește pe suprafețe
  nemișcate și GCC coboară inutil bitrate-ul.
- GCC rămâne activ pentru estimare și pacing RTP, dar reconfigurarea dinamică
  a bitrate-ului MFT este dezactivată în profilul de latență: reinițializarea
  MFT la schimbarea țintei a produs vârfuri P99. Profilul activ folosește
  CBR fix 12 Mbps; streamul implicit este nativ 1920×1080, iar 2560×1440
  rămâne disponibil doar ca profil opțional.
- Audio system loopback WASAPI → Opus, 128 kbps, cadre de 10 ms și
  playout-delay limitat la 20 ms.
- WebRTC direct, transport UDP, portul public dedicat `51000`, fără
  RDP/VNC/Parsec.
- DataChannel ordonat pentru tastatură/butoane și canal neordonat cu
  expirare 75 ms pentru mișcarea relativă a mouse-ului. Pointer lock-ul cere
  `unadjustedMovement` când browserul îl suportă.

## Izolare și scheduler

- `windows_catalog_slots.policy = DEVELOPER` exclude slotul din rezervările
  Windows comerciale.
- Heartbeat-ul păstrează `browser_rigs.available = false`, inclusiv când VM-ul
  este în mining idle, astfel încât schedulerul generic nu îl poate atribui
  altei sesiuni.
- Înainte de a intra în sesiunea developer, workerul oprește minerul din
  `pcg-idle` și verifică eliberarea GPU-ului. `Stop Virtual Machine` revocă
  sesiunea desktop și readuce mașina în `pcg-idle`/mining; nu distruge
  profilul persistent.
- `Restart Virtual Machine` repornește Windows în aceeași VM și reatașează
  profilul și bibliotecile.

Workerul pornește din imaginile immutable `/opt/cloudgaming-windows-all-*`, iar
configurația dedicated este în `/etc/pcg-windows-catalog-warm01.json` și în
drop-in-ul systemd `zz-developer-full-access.conf`.

## Metrici

Overlay-ul separă valorile **măsurate** de estimări:

- browser/WebRTC: FPS decodat, FPS afișat din
  `requestVideoFrameCallback.metadata.expectedDisplayTime`, refresh browser
  separat prin `requestAnimationFrame`, bitrate, RTT pe perechea ICE, jitter,
  pierderi, cadre abandonate, decodare și jitter buffer;
- input DataChannel: evenimente mouse brute pe secundă, poziții absolute
  trimise, procentul de coalescing, buffer-ul canalului de control, vârful
  sesiunii și blocările din backpressure. Când mouse-ul este pe desktop fără
  pointer lock, poziția se păstrează latest-wins și se trimite la cel mult
  125 Hz; click-urile și starea tastelor rămân imediate pe canalul ordonat;
- Windows guest: FPS WGC/NVENC, bitrate encoder, timpi captură→encoder,
  encoding și packetizare, GPU/VRAM prin NVML și CPU;
- latența end-to-end este **estimată** ca sumă între componente; RTT-ul ICE
  reprezintă doar perechea de transport și nu este prezentat ca latență totală
  de gaming.

## Profil de latență — măsurat 2026-12-15

Profilul activ folosește 1920×1080 H.264 hardware la 60 FPS, Opus 10 ms,
WebRTC UDP direct și un plafon de playout de 20 ms. Măsurătoarea proaspătă
dintr-o sesiune externă, după stabilizare:

| Etapă | Măsurat P50 | Măsurat P95 |
|---|---:|---:|
| Captură WGC → intrare encoder | 0,24 ms | 0,51 ms |
| Ieșire encoder (pipeline) | 5,05 ms | 9,34 ms |
| Decodare browser | 1,79 ms | 2,18 ms |
| RTT ICE (doar transport) | 16 ms | 29 ms |
| Jitter buffer video | 7,46 ms | 11,23 ms |
| FPS capturat / codificat | 59,88 / 59,77 | ~63 / ~64 |
| FPS RTP decodat | 59,72 | 66,49 |

Suma componentelor măsurate și estimate pentru end-to-end a avut **P50
53,4 ms, P95 71,2 ms și P99 71,2 ms** într-o fereastră proaspătă de 38 s.
Într-o a doua fereastră consecutivă de 38 s, aceeași configurație a avut
**P50 49,5 ms, P95/P99 87,7 ms și maxim 87,7 ms**, cu `loss=0`,
`dropped_frames=0`, encoder median 5,0 ms și jitter buffer median 4,9 ms.
Valoarea este etichetată drept estimare, nu măsurătoare optică: nu include
timpul propriu al aplicației Windows sau al dispozitivului fizic de input.
RTT-ul nu este prezentat drept latență totală.

Prima versiune a overlay-ului calcula FPS-ul afișat din momentul execuției
callback-ului JavaScript; când firul principal era ocupat, aceleași cadre
prezentate la 60 Hz puteau apărea ca 29–33 FPS. Metrica folosește acum
`metadata.expectedDisplayTime`, adică timpul programat de browser pentru
prezentare. `Refresh browser (rAF)` este afișat separat, astfel încât un afișaj
real de 30 Hz să poată fi diferențiat de o întârziere de callback. Overlay-ul
resetează istograma la fiecare reconectare, astfel încât valorile vechi să nu
se amestece cu profilul curent.
