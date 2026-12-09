# GTA authentication preflight — 2026-12-09

Session: `911ec76d-9405-418b-853e-bb30a5c0794a`

Rig 2, RTX 4090, slot `warm01`, candidate release
`/opt/cloudgaming-windows-all-20261209T0005Z`.

Timeline:

- `00:39:17`: request accepted
- `00:39:40`: VM boot state
- `00:41:17`: stream preparation
- `00:47:45`: GTA lease prepared
- `00:48:14`: sender configured
- `00:52:17`: no approved Steam authentication or game window appeared
- `00:53:04`: session closed

The test made no credential entry, accepted no EULA and did not bypass Steam or
Rockstar launch. It produced no first browser frame, so EULA visibility and
keyboard interaction remain unvalidated on this profile. This is not evidence
that the WebRTC surface is broken: separate 1080p and 1440p sessions on the
same candidate delivered 200 valid decoded frames each.
