# GTA V Enhanced localized Steam authentication — 2026-12-09

Session `1f26fbb3-262f-41b1-bbb5-a978497e2648` used the production
CloudGaming.ro API from the owner MacBook. It authenticated only the
CloudGaming QA account; no Steam/Rockstar credentials were entered and no EULA
was accepted.

The real portable Windows profile reached `PREPARING_STREAM`, selected the
localized `Conectează-te la Steam` WebHelper surface, and delivered 11 decoded
frames at native 2560×1440. The selected UDP candidate pair reported 15 ms
RTT. A harmless pointer move and click into the login body were sent through
the production DataChannel/input controller and captured in the browser.

Evidence:

- `auth-before-pointer.png`
- `auth-after-pointer.png`
- `auth-after-click.png`
- `auth-surface.json`

Observed limitations:

- Request-to-first-decoded login frame was 226.685 s. This is not gameplay
  readiness and did not meet the startup target.
- Only 11 frames were decoded because the login screen became static. The
  initial Chrome jitter-buffer statistic was therefore not representative at
  that sampling point.
- The test did not authenticate Steam or validate a post-login EULA/gameplay
  transition.
- The A→B→A isolation, physical controller, and physical
  input-to-photon gates remain separate qualification requirements.

The first run of the QA harness opened a Windows private-key prompt because of
a concurrent diagnostic PowerShell probe. It was not caused by the product
player. Screenshots after the click include that diagnostic dialog; no
credential or legal action was taken.
