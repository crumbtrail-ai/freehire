#!/bin/sh
# The schedule of the run-once workers on a single host. Every worker is safe to run again, so a missed turn costs nothing.
# every SECONDS NAME ARGS...: starts the worker when its turn has come; a failure is logged and the next turn tries again.
cd /app || exit 1
mkdir -p /tmp/turns
every() {
  s=$1; shift; f=/tmp/turns/$(echo "$*" | tr ' /' '__'); now=$(date +%s); last=$(cat "$f" 2>/dev/null || echo 0)
  [ $((now - last)) -ge "$s" ] || return 0
  echo "$now" > "$f"
  echo "worker: $*"
  "./$@" || echo "worker: $1 ended with $?"
}
if [ ! -f /tmp/turns/.boards ]; then
  for b in northwindlabs:Northwind_Labs tidewater:Tidewater_Systems maplecore:Maplecore sundial:Sundial_Health kumquat:Kumquat ferrotype:Ferrotype graniteworks:Granite_Works \
           lumenrail:Lumen_Rail papercrane:Papercrane voltahouse:Volta_House quillstack:Quillstack harborline:Harborline; do
    ./add-board --provider=greenhouse --board="${b%%:*}" --company="$(echo "${b#*:}" | tr _ ' ')" --apply 2>&1 | tail -n 1
  done
  ./ingest greenhouse; ./recount-companies; ./reindex; ./reindex-companies; ./build-suggestions
  touch /tmp/turns/.boards
fi
while :; do
  every 20 search-drain
  every 60 changes-webhook
  every 60 notify
  every 60 message-notify
  every 60 remind
  every 120 nudge
  every 120 mentorship-remind
  every 300 embed
  every 600 ingest greenhouse
  every 600 promote-copies
  every 600 recount-companies
  every 900 rollup-stats
  every 900 rollup-facets
  every 900 rollup-company
  every 900 onboarding
  every 1800 reindex-companies
  every 1800 enrich
  every 3600 build-suggestions
  every 3600 cv-lifecycle-mail
  sleep 5
done
