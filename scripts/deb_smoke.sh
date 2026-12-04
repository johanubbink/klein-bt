#!/bin/sh
# Smoke test of a klein .deb on a machine without Python: install it, run the
# mock robot and klein, and wait until klein records the robot's statuses and
# serves the dashboard. Runs as root in a throwaway container, as CI does:
#
#   docker run --rm -v "$PWD:/w" -w /w ubuntu:20.04 \
#       sh scripts/deb_smoke.sh build/deb/klein-bt_<version>_amd64.deb
set -eu
deb=$1
case $deb in /*) ;; *) deb=./$deb ;; esac  # apt takes a path, not a name

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends curl ca-certificates "$deb" >/dev/null
if command -v python3 >/dev/null || command -v python >/dev/null; then
    echo "this machine has a Python: the test proves nothing" >&2
    exit 1
fi

klein-bt --version
klein-bt-mock --port 1777 >/tmp/mock.log 2>&1 &
mock=$!
klein-bt --robot-port 1777 --no-browser --debug >/tmp/klein.log 2>&1 &
klein=$!

recorded=
for _ in $(seq 100); do
    if curl -sf http://127.0.0.1:8080/debug/state | grep -q '"records": *\[\['; then
        recorded=1
        break
    fi
    sleep 0.2
done
if [ -z "$recorded" ]; then
    echo "klein recorded nothing from the mock in 20 s" >&2
    cat /tmp/mock.log /tmp/klein.log >&2
    exit 1
fi
curl -sf http://127.0.0.1:8080/ | grep -qi '<!doctype html'
echo "ok: $(dpkg-query -W klein-bt) records the mock and serves the dashboard"

# Removal leaves nothing behind (the prerm takes the bytecode with it).
kill "$klein" "$mock"
apt-get remove -y -qq klein-bt >/dev/null
if [ -e /opt/klein-bt ]; then
    echo "/opt/klein-bt is left after removal:" >&2
    find /opt/klein-bt | head >&2
    exit 1
fi
