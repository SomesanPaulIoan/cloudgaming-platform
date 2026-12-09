# GTA V Enhanced real-profile authentication — 2026-12-09 10:29 UTC

Session `d8833830-3a95-4ab5-90bd-a17e6cc02bdc` used the production
CloudGaming.ro API and the real portable Windows profile on Rig 2, RTX 4090,
slot `warm01`, release `20261209T1020Z`.

The localized `Conectează-te la Steam` WebHelper window was selected by the
server-side allowlist. The browser decoded `90` frames at native
`2560x1440`, with `0` dropped frames, `25 ms` selected-pair RTT and `3.36 ms`
mean jitter-buffer delay at sampling time. A pointer move and a harmless click
in the login body were sent through the production DataChannel and input
controller. No Steam/Rockstar credentials were entered and no legal terms were
accepted.

| Field | Result |
|---|---:|
| CloudGaming request accepted | `459 ms` |
| Request to first decoded login frame | `179.841 s` |
| Decoded resolution | `2560x1440` |
| Codec | H.264 |
| Decoded frames at sample | `90` |
| Dropped frames | `0` |
| Jitter buffer at sample | `3.36 ms` |
| Selected-pair RTT | `25 ms` |
| Auth click reached DataChannel | yes |
| EULA accepted | no |
| Credentials submitted | no |

`auth-before-pointer.png`, `auth-after-pointer.png`,
`auth-after-click.png` and `auth-surface.json` are the raw browser evidence.
The Windows private-key prompt visible in these images was caused by an
Authenticode call in the limited user context; it was removed in the subsequent
release hardening and is tracked as a separate regression gate.

This is a login-surface measurement, not gameplay. Request-to-first-gameplay
frame remains unmeasured and the 20–30 second warm target was not met.
