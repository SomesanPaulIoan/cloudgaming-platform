# Rig 1 · Reguli propuse pentru pilotul Steam

Stadiu: propunere pentru aprobare. Proba locală Selkies prin AF_VSOCK nu necesită aceste reguli. Regulile de mai jos sunt pentru o probă ulterioară cu Internet în guest.

## Domeniu

QEMU rulează cu un UID temporar rezervat unei singure VM. Traficul VM iese prin rețeaua QEMU în user mode și este identificat în lanțul OUTPUT prin UID. Interfața de ieșire se obține din ruta IPv4 spre resolverul propus la momentul lansării. Operatorul verifică faptul că interfața este cea de uplink și că UID-ul aparține exclusiv procesului de probă. SSH, Tailscale și ceilalți mineri rulează sub alte UID-uri. Selkies folosește AF_VSOCK și relay-ul controlerului, fără port deschis pentru guest.

## Tabel propus

Înlocuiește `QEMU_UID` și `WAN_IF` cu valorile verificate. Numele tabelei este rezervat pilotului. Aplicarea se face înaintea pornirii guest-ului și se oprește dacă tabela există deja.

```nft
table inet pcg_rig1_pilot {
    chain output {
        type filter hook output priority -10; policy accept;
        meta skuid QEMU_UID jump vm_egress
    }
    chain vm_egress {
        meta nfproto ipv6 counter reject
        fib daddr type local counter reject
        oifname != "WAN_IF" counter reject
        ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8,
                   169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16,
                   198.18.0.0/15, 224.0.0.0/4, 240.0.0.0/4 } counter reject
        ip daddr { 9.9.9.9, 149.112.112.112 } udp dport 53 counter accept
        ip daddr { 9.9.9.9, 149.112.112.112 } tcp dport 53 counter accept
        tcp dport { 80, 443 } counter accept
        counter reject
    }
}
```

Înainte de aplicare, verifică regulile cu `nft -c -f <rules>` și păstrează inventarul read-only al tabelelor existente. Testează din guest rezoluția DNS, HTTPS, refuzul conexiunilor către gateway-ul LAN, host și Tailscale. Accesul Steam și Rockstar trebuie testat cu aceste porturi. Orice port suplimentar se justifică din loguri și se aprobă separat.

## Rollback

Oprește controlat VM-ul pilot. Confirmă că procesul QEMU a ieșit și GPU-ul a revenit la driverul NVIDIA. Elimină exclusiv tabela nouă cu `nft delete table inet pcg_rig1_pilot`. Nu încărca global o copie a rulesetului. Verifică accesul SSH/Tailscale și un share acceptat în containerul Pearl al GPU-ului recuperat.
