#!/bin/bash
# Build the kancil-service Debian package into the repository directory.
set -e
cd "$(dirname "${BASH_SOURCE[0]}")"

if ! command -v dpkg-buildpackage >/dev/null 2>&1; then
    echo "Error: dpkg-buildpackage not found. Install with: sudo apt install dpkg-dev debhelper"
    exit 1
fi

rm -f ../kancil-service_*.deb ../kancil-service_*.changes ../kancil-service_*.buildinfo
dpkg-buildpackage -us -uc -b
mv ../kancil-service_*.deb ./

echo
ls -l kancil-service_*.deb
echo "Install with: sudo apt install ./$(ls kancil-service_*.deb | tail -1)"
