#!/bin/bash
# Run as the desktop user from its Xorg session.
set -euo pipefail
[[ -n ${DISPLAY:-} ]]
nvidia-smi --query-gpu=name,uuid,driver_version --format=csv
glxinfo -B | grep -E '^OpenGL renderer string:.*NVIDIA'
vulkaninfo --summary 2>/dev/null | grep -E 'deviceName.*NVIDIA'
xrandr --current | grep -E 'current 1920 x 1080'
ffmpeg -hide_banner -v error -f x11grab -video_size 1920x1080 -framerate 60 \
  -i "$DISPLAY" -frames:v 60 -pix_fmt yuv420p -c:v h264_nvenc -bf 0 -f h264 -y /dev/null
if [[ ${SELKIES_LOCAL:-0} != 1 ]]; then ss -H -ltn 'sport = :47990' | grep -q .; fi
printf 'Captură X11 și NVENC verificate. Testează input, audio și Moonlight separat.\n'
