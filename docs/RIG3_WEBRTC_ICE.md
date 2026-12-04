# Rig 3 WebRTC ICE

## Diagnostic confirmat

Rig 3 rulează QEMU 8.2.2 și libslirp 4.7.0-1ubuntu3.1. Pilotul a folosit o interfață virtio cu `-netdev user,restrict=on,ipv6=off` și `hostfwd=udp:100.123.210.104:52000-10.0.2.15:52000`. Guest-ul are IPv4 static și rută de retur limitată către Rig 2 prin gateway-ul virtual `10.0.2.2`. Selkies semnalizează separat prin gateway-ul autentificat.

Într-un guest minimal fără GPU, am trimis din Rig 2 o cerere de diagnostic cu antet STUN, pe care guest-ul a returnat-o cu tipul Binding Success. Proba nu implementează autentificarea ICE sau negocierea DTLS. Am capturat pe `tailscale0` cu tcpdump și la interfața virtio cu QEMU filter-dump, apoi am decodat ambele fișiere cu tcpdump.

| Mod | tailscale0 ingress | NIC guest ingress | NIC guest egress | tailscale0 egress | Recepționat de client |
|---|---|---|---|---|---|
| restrict=on | Da | Da | Da | Nu | Nu |
| restrict=off | Da | Da | Da | Da | Da |

Cu SLIRP în mod restricționat, codul UDP respinge traficul transmis de guest înainte de căutarea socketului, inclusiv răspunsurile la portul redirecționat. Ruta de retur și oferta SDP nu pot remedia acest comportament. Capturi temporare Rig 3 în `/tmp/tmp.dAxKRDxUcj` și `/tmp/tmp.4MdBGD9kWe`. Nu folosi `restrict=off` pentru guest-uri de gaming în configurația existentă. [Sursa libslirp 4.7.0](https://qemu.googlesource.com/libslirp/+/refs/tags/v4.7.0/src/udp.c)

În Selkies 2.2.1, `SELKIES_WEBRTC_PORT_RANGE` limitează socketurile UDP individuale, `SELKIES_WEBRTC_UDP_MUX_PORT=52000` fixează portul mux, `SELKIES_WEBRTC_PUBLIC_IP` rescrie adresa anunțată în candidatul host, iar `SELKIES_WEBRTC_ICE_LITE=true` lasă inițierea verificărilor ICE clientului. Pentru pilot, adresa anunțată este IP-ul Tailscale al Rig 3, numai cu DNAT activ. Nu se configurează STUN/TURN extern pentru această etapă. [Documentația versiunii 2.2.1](https://github.com/selkies-project/selkies/blob/2.2.1/docs/settings.md)

## Reguli aplicate temporar în pilotul TAP

Rig 3 are IPv4 forwarding activ și politica FORWARD DROP. Docker și Tailscale au propriile lanțuri. Propunerea de mai jos adaugă o interfață dedicată unui singur guest, un tabel nftables separat și două excepții precise în DOCKER-USER. Nu implică bridge pe interfața fizică, schimbări SSH/Tailscale, sysctl sau acces public. IP-urile `172.29.253.1/30` și `172.29.253.2/30` trebuie reverificate înainte de aplicare, inclusiv pe toate tabelele de rutare și în rețelele Docker/libvirt. Verifică și că numele `pcgice3`, tabelul `pcg_ice3` și portul 52000 sunt libere.

Aplică mai întâi într-o singură tranzacție următorul tabel. Regulile au politică accept pentru traficul existent, cu filtre explicite pentru TAP:

```nft
table inet pcg_ice3 {
    chain ingress_nat {
        type nat hook prerouting priority dstnat - 5; policy accept;
        iifname "tailscale0" ip saddr 100.106.202.56 ip daddr 100.123.210.104 udp dport 52000 dnat ip to 172.29.253.2:52000
    }
    chain host_guard {
        type filter hook input priority filter - 15; policy accept;
        iifname "pcgice3" drop
    }
    chain forward_guard {
        type filter hook forward priority filter - 15; policy accept;
        iifname "tailscale0" oifname "pcgice3" ip saddr 100.106.202.56 ip daddr 172.29.253.2 udp dport 52000 ct state { new, established } ct status dnat accept
        iifname "pcgice3" oifname "tailscale0" ip saddr 172.29.253.2 ip daddr 100.106.202.56 udp sport 52000 ct state established ct status dnat accept
        iifname "pcgice3" drop
        oifname "pcgice3" drop
    }
}
```

Instalează excepțiile înaintea politicii FORWARD DROP, trecând prin filtrul de mai sus:

```bash
iptables -w -I DOCKER-USER 1 -i tailscale0 -o pcgice3 -s 100.106.202.56 -d 172.29.253.2 -p udp --dport 52000 -m conntrack --ctstate NEW,ESTABLISHED --ctdir ORIGINAL --ctorigdst 100.123.210.104 --ctorigdstport 52000 -m comment --comment pcg-ice3 -j ACCEPT
iptables -w -I DOCKER-USER 1 -i pcgice3 -o tailscale0 -s 172.29.253.2 -d 100.106.202.56 -p udp --sport 52000 -m conntrack --ctstate ESTABLISHED --ctdir REPLY --ctorigdst 100.123.210.104 --ctorigdstport 52000 -m comment --comment pcg-ice3 -j ACCEPT
ip tuntap add dev pcgice3 mode tap user libvirt-qemu
ip address add 172.29.253.1/30 dev pcgice3
ip link set pcgice3 up
```

QEMU atașează TAP-ul cu `-netdev tap,id=pcg_media,ifname=pcgice3,script=no,downscript=no` și o interfață virtio. Guest-ul folosește `172.29.253.2/30` cu ruta `100.106.202.56/32 via 172.29.253.1`. Media nu primește rută implicită. Semnalizarea rămâne pe vsock. Testează întâi un guest minimal, verifică accesul strict limitat și apoi ICE/DTLS/SRTP pe Selkies. Pilotul a aplicat această configurație temporar. Regulile efective din script au și contoare pentru audit. Runnerul setează un termen de 75 de secunde pentru QEMU și execută rollback la ieșire sau la semnalele HUP, INT și TERM.

Rollback: oprește guest-ul de test, coboară și elimină TAP-ul cu `ip link set pcgice3 down` și `ip tuntap del dev pcgice3 mode tap`, înlătură cele două reguli folosind aceleași argumente, schimbând `-I DOCKER-USER 1` în `-D DOCKER-USER`, apoi `nft delete table inet pcg_ice3`. Verifică SSH, Tailscale, dashboardul și portul 52000. Nu restaura un dump global de firewall. Dacă proba devine o sesiune cu GPU, confirmă și share Pearl după cleanup.

## Validarea pilotului privat

`iptables -V` a confirmat backendul `nf_tables`. `FORWARD` are implicit DROP și consultă `DOCKER-USER` înainte de `DOCKER-FORWARD` și `ts-forward`. S-au verificat coliziunile subnetului, endpointul Tailscale și portul. Verificarea `nft -c` a trecut înainte de aplicare. TAP-ul nu avea master bridge. QEMU a rulat ca `libvirt-qemu`, cu un NIC, fără disc și fără hostdev.

Peer-ul de diagnostic rulează stack-ul ICE/DTLS/SRTP din Selkies 2.2.1, cu un eșantion video H.264 generat pentru test. SDP circulă local prin fișiere și consolă. Proba dovedește transportul de la guest la Rig 2 fără a porni serviciul Selkies de captură desktop sau un browser.

| Verificare | Rezultat |
|---|---|
| Candidate pair | Client `100.106.202.56:51555`, server `100.123.210.104:52000`, UDP host |
| Stări | Peer `connected`, ICE `completed` |
| Video | 60 cadre H.264 decodate, 28,92 cadre/s la sursă de test configurată la 30 cadre/s |
| Trafic RTP video | 183 pachete, zero pierdute, jitter 67 tick-uri la 90 kHz, adică circa 0,74 ms |
| Canal bidirecțional | Mesaj și răspuns prin DataChannel |
| STUN | Două perechi cerere/răspuns observate atât la NIC-ul guest, cât și la interfața Tailscale |
| Izolare | Două pachete respinse la input și unul la forward. Captura guest arată probe independente către adresa hostului și către Rig 2, ambele din porturi fără conexiune permisă |
| Rollback | TAP-ul și tabelul temporar absente, `DOCKER-USER` identic înainte/după, SSH/Tailscale active și SSH reconectat. Toți cei cinci mineri au păstrat timestampul de start. Dashboardul privat a răspuns HTTP 200 |

Intervalele cerere/răspuns pe interfața Tailscale a Rig 3 au fost 0,80 și 0,41 ms. Acest interval este măsurat pe Rig 3, fără drumul dus-întors până la client. RTT end-to-end, latența encoderului/decoderului, Chrome, audio și inputul de joc rămân netestate. Capturile și contoarele ultimei probe sunt pe Rig 3 în `/var/tmp/pcg-ice-tap.RVHze9q7`.

Prima lansare a eșuat înainte de ICE din cauza unei dependențe lipsă din initramfs. Rollback-ul automat a trecut și în acel caz. O lansare ulterioară a transmis cadre, dar a emis un avertisment de despachetare din initramfs. Am mărit memoria VM-ului de diagnostic la 1 GiB și am repetat integral proba, fără avertisment. Runnerul și peer-ul reproductibile sunt în `scripts/probe-rig3-ice-tap.sh`, `scripts/build-rig3-ice-initrd.sh` și `scripts/probe-rig3-ice-peer.py`.

## Integrarea pregătită pentru următoarea aprobare

1. Păstrează rețeaua VM existentă pentru bootstrap și Steam. Adaugă o interfață media dedicată fără rută implicită. Configurează Selkies să folosească exact IP-ul și portul media eligibile. Verifică oferta SDP înainte de a publica ruta, inclusiv dacă guest-ul are mai multe NIC-uri.
2. Agentul rezervă perechea TAP/port per sesiune și verifică unicitatea. Activează filtrarea înainte de adăugarea TAP-ului. Folosește pilotul de mai sus ca referință, cu validare strictă și operații fixe în agent. Păstrează porturile administrative în afara planului media.
3. Gateway-ul autentifică semnalizarea și leagă permisul de sesiune, rig și expirare. Agentul aplică o expirare locală și elimină regulile sau interfața la stop, revocare ori expirare, inclusiv dacă se pierde conexiunea la controller. Revocarea de signaling trebuie să întrerupă și media directă.
4. Măsoară în Chrome exact perechea ICE aleasă, RTT, jitter, pierderi, cadre și timpi de decodare. Validează audio și input cu o sesiune RTX 5080 aprobată separat. Păstrează opțiunea WebSocket funcțională, inclusiv revenirea la ea când ICE nu se conectează.

Aplicarea în workerul de producție, sesiunea cu GPU, porturile publice și rollout-ul către alte rig-uri cer aprobare separată.

## Condiții pentru browser și alte rig-uri

După ICE în Tailnet, măsoară browserul cu getStats și validează audio, input și cleanup. Faza publică cere o mapare separată aprobată, un endpoint efectiv accesibil, un socket atribuit fiecărei sesiuni și revocare locală la expirare. TURN are credențiale scurte și rămâne fallback. WebSocket rămâne calea de producție până la verificarea Chrome. Pentru celelalte rig-uri, determină IP-ul, subnetul liber, portul propriu, politicile locale și versiunile QEMU/Selkies înainte de a adapta pilotul. Nu replica regulile de mai sus ca atare.
