#!/bin/sh
# Starts the server for a check of a change. Where the check asks which files the requests ran, Go's
# coverage of this run is written there as LCOV once the server has ended.
[ -n "$CRUMBTRAIL_FILES_RAN_DIR" ] || exec /app/hire "$@"
GOCOVERDIR=$(mktemp -d)
export GOCOVERDIR
/app/hire "$@" &
server=$!
trap 'kill -TERM $server' TERM INT
wait $server
wait $server
code=$?
/app/covdata textfmt -i="$GOCOVERDIR" -o "$GOCOVERDIR/all.txt"
awk -F'[: ,.]' '
  NR == 1 { next }
  {
    # github.com/strelov1/freehire/internal/x/y.go:12.3,14.5 2 1
    n = split($0, part, ":"); file = part[1]; sub("^github.com/strelov1/freehire/", "", file)
    split(part[n], at, /[., ]/); from = at[1]; to = at[3]; ran = at[6]
    if (file != last) { if (last) print "end_of_record"; print "SF:" file; last = file }
    for (line = from; line <= to; line++) print "DA:" line "," ran
  }
  END { if (last) print "end_of_record" }' "$GOCOVERDIR/all.txt" > "$CRUMBTRAIL_FILES_RAN_DIR/coverage.info.part"
mv "$CRUMBTRAIL_FILES_RAN_DIR/coverage.info.part" "$CRUMBTRAIL_FILES_RAN_DIR/coverage.info"
exit $code
