#!/usr/bin/env bash
# Check the production Golden inputs against the immutable reference tree.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
reference=a81138bd2037a95eb93a6af5b526bfb56c2df009
test "$(git rev-parse 'windows-pilot-golden-performance^{commit}')" = "$reference"
git diff --exit-code "$reference" -- \
  deploy/systemd/pcg-v2-windows-seat01.service \
  deploy/systemd/pcg-private-gta-pilot.service \
  scripts/boot-windows-qa-installer.py scripts/run-windows-vfio-pilot.py \
  scripts/windows-pilot-bridge.py scripts/windows-pilot-supervisor.py \
  scripts/start-windows-pilot-supervisor.py scripts/windows-webrtc-peer-egress.py \
  scripts/windows-webrtc-probe.py scripts/windows-seat-probe.py \
  windows_pilot_controller.py windows_pilot_signaling.py windows_pilot_input.py \
  migrations/windows-pilot-signaling.sql gaming_v2.py \
  guest/windows/PilotGst.cs guest/windows/Test-QAWebRtc.ps1 \
  guest/windows/Run-QAPilotInput.ps1 guest/windows/Start-QAPilotMedia.ps1 \
  guest/windows/QAPilotSendInput.cs guest/windows/Test-QAGraphics.ps1 \
  static/v2-windows-pilot.js templates/v2-windows-pilot.html
printf 'Golden sources match %s\n' "$reference"
