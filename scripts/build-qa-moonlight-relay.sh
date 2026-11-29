#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ $# != 1 || -e $1 ]]; then
    printf '%s\n' 'Usage: build-qa-moonlight-relay.sh NEW_DIRECTORY' >&2
    exit 2
fi

scripts_dir=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -- "$1"
build_dir=$(cd -- "$1" && pwd)

relay_rev=cb3de8864b12b43f7904967e64c24392a7fc44f2
common_rev=62bf8579166fd2e934b23924b2765114ab5c18e6
git clone --quiet --branch v3.0.2 --depth 1 https://github.com/MrCreativ3001/moonlight-web-stream.git "$build_dir/relay"
test "$(git -C "$build_dir/relay" rev-parse HEAD)" = "$relay_rev"

git clone --quiet --no-checkout https://github.com/MrCreativ3001/moonlight-common-rust.git "$build_dir/moonlight-common"
git -C "$build_dir/moonlight-common" checkout --quiet --detach "$common_rev"
git -C "$build_dir/moonlight-common" submodule update --init --depth 1
git -C "$build_dir/moonlight-common" apply "$scripts_dir/../guest/windows/qa-patches/moonlight-audio-ping-retry.patch"

python3 - "$build_dir/relay" "$common_rev" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
revision = sys.argv[2]
remote = "https://github.com/MrCreativ3001/moonlight-common-rust.git"

def replace_once(filename, old, new):
    file = root / filename
    source = file.read_text()
    if source.count(old) != 1:
        raise SystemExit(f"The pinned moonlight-common dependency changed in {filename}")
    file.write_text(source.replace(old, new, 1))

replace_once("Cargo.toml", f'git = "{remote}", rev = "{revision}"', 'path = "../moonlight-common"')
replace_once("Cargo.lock", f'source = "git+{remote}?rev={revision}#{revision}"\n', "")
PY

cd -- "$build_dir/relay"
cargo +1.100.1 build --locked --release -j 3
sha256sum "${CARGO_TARGET_DIR:-target}/release/web-server"
