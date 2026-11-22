#!/bin/bash
# Invoke in the temporary Ubuntu guest, after booting from the existing golden image.
set -euo pipefail
[[ $EUID == 0 && ( $# == 2 || ( $# == 3 && $3 == --offline ) ) &&
   $1 == --inside-disposable-guest ]]
systemd-detect-virt --quiet --vm
. /etc/os-release
[[ $VERSION_CODENAME == noble ]]
package=$(realpath -e -- "$2")
printf '%s  %s\n' '4bc87969acf45951fbf6148b9d7e23717df58411e5a47d361b99b78842caaa8c' "$package" | sha256sum -c -
version=$(dpkg-deb -f "$package" Version)
if [[ $(dpkg-query -W -f='${Status} ${Version}' selkies 2>/dev/null) == "install ok installed $version" ]]; then
    exit 0
fi
options=(-y --no-install-recommends)
if [[ ${3:-} == --offline ]]; then options+=(--no-download); fi
apt-get install "${options[@]}" "$package"
