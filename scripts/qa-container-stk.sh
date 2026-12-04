#!/bin/bash
# Disposable local game trial. Caller must hold the GPU's drained maintenance lease.
set -euo pipefail
[[ $# == 2 && $EUID == 0 ]]
game=$(realpath "$1")
out=$(realpath "$2")
[[ -f "$game/run_game.sh" && -f "$out/qa-frames.so" && -d "$out" ]]
gpu=GPU-1ec8e934-9f53-ad06-d20c-20b151963b46
miner=pearl-gpu-01
name=pcg-phase20-container-stk
[[ $(docker inspect -f '{{.State.Running}}' "$miner") == true ]]
# Support a short isolated graphics check, then always restore the exact miner.
miner_owned=false
cleanup() {
    if docker container inspect "$name" >/dev/null 2>&1; then docker stop --time 5 "$name" >/dev/null || true; fi
    if "$miner_owned"; then
        docker start "$miner" >/dev/null
        test "$(docker inspect -f '{{.State.Running}}' "$miner")" = true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
exec 9>/run/lock/private-cloud-gaming-01.lock
flock -n 9
python3 -c 'from staging_vfio import PilotGPU; PilotGPU("0000:01:00.0", rig="rig2").preflight_miner()'
miner_owned=true
docker stop --time 15 "$miner" >/dev/null
python3 -c 'from staging_vfio import PilotGPU; PilotGPU("0000:01:00.0", rig="rig2").preflight_miner(running=False)'
if nvidia-smi -q -d PIDS -i "$gpu" | grep -q 'Process ID'; then
    exit 1
fi
uid="$(stat -c %u "$out")"
gid="$(stat -c %g "$out")"
[[ $uid != 0 ]]
timeout --kill-after=8 85 docker run --rm --pull=never --name "$name"     --network none --read-only --cap-drop ALL --security-opt no-new-privileges     --pids-limit 256 --cpuset-cpus 1-8 --memory 16g --user "$uid:$gid"     --tmpfs /tmp:rw,nosuid,nodev,size=512m     --gpus "device=$gpu" -e NVIDIA_DRIVER_CAPABILITIES=graphics,display,utility,video     -e HOME=/tmp -e XDG_CONFIG_HOME=/tmp/config -e XDG_DATA_HOME=/tmp/data     -e SDL_VIDEODRIVER=offscreen -e SDL_AUDIODRIVER=dummy     -e LD_PRELOAD=/results/qa-frames.so -e PCG_QA_OPENGL_TRACE=/results/frames.csv     --mount "type=bind,source=$game,target=/game,readonly"     --mount "type=bind,source=$out,target=/results"     pcg-phase20-stk:qa /game/run_game.sh --fullscreen --screensize=1920x1080     --track=lighthouse --seed=42 --profile-time=60 --numkarts=20
