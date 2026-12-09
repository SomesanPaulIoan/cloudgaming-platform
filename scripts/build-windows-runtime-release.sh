#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 || $EUID -ne 0 ]]; then
  echo "usage: sudo $0 TARGET_DIR REDIST_SOURCE_RELEASE" >&2
  exit 2
fi

target=$1
redist_source=$2/windows-redist
source_root=$(cd "$(dirname "$0")/.." && pwd)

[[ $target == /opt/cloudgaming-windows-all-2* ]] || {
  echo "target must be an immutable CloudGaming Windows release" >&2
  exit 2
}
[[ ! -e $target ]] || {
  echo "target already exists: $target" >&2
  exit 1
}
[[ -d $redist_source ]] || {
  echo "signed Windows redistributables are missing: $redist_source" >&2
  exit 1
}

required=(vcredist_2010_x86.exe vcredist_2010_x64.exe
  vcredist_2013_x86.exe vcredist_2013_x64.exe
  VC_redist.x86.exe VC_redist.x64.exe
  directx_Jun2010_redist.exe
  'Microsoft-Windows-NetFx3-OnDemand-Package~31bf3856ad364e35~amd64~~.cab')
for name in "${required[@]}"; do
  [[ -s $redist_source/$name ]] || {
    echo "missing signed prerequisite: $name" >&2
    exit 1
  }
done

install -d -m 0755 -o root -g root "$target"
rsync -a --exclude='.git' --exclude='runtime' --exclude='__pycache__' \
  --exclude='*.pyc' "$source_root/" "$target"/
cp -a "$redist_source" "$target"/
chown -R root:root "$target"
chmod -R go-w "$target"

(
  cd "$target"
  find . -type f ! -name SHA256SUMS -print0 |
    sort -z |
    xargs -0 sha256sum >SHA256SUMS
  chmod 0644 SHA256SUMS
  sha256sum -c SHA256SUMS --quiet
  sha256sum SHA256SUMS
)
