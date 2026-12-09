# Final GTA Steam authentication surface — 2026-12-09 11:42 UTC

Session `71630e0b-d076-4d28-824c-75e365f68e09`, Rig 2 RTX 4090, release
`20261209T1124Z`.

The real portable profile reached the localized official Steam WebHelper
login page. The browser decoded it at native `2560x1440`, transmitted pointer
movement and a harmless click through the production DataChannel, and showed
no Windows certificate or firewall prompt. No credentials were entered and no
EULA was accepted.

| Field | Result |
|---|---:|
| CloudGaming request accepted | `955 ms` |
| Request to first decoded login frame | `189548 ms` |
| Resolution | `2560x1440` |
| Decoded login frames at sample | `2` |
| Dropped frames | `0` |
| Selected-pair RTT | `21 ms` |
| Jitter buffer (sample) | `2.365 ms` |
| Auth pointer click reached VM | yes |
| Windows prompt visible | no |
| EULA accepted / credentials submitted | no / no |

The two-frame count reflects a static CEF login surface, not a video freeze.
The screenshot and `auth-surface.json` contain the actual browser state.
Gameplay and the post-login EULA handoff remain pending the owner's personal
authentication.
