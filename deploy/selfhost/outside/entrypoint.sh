#!/bin/sh
# Makes this installation's own certificate authority once, in the shared volume, then serves.
set -e
if [ ! -s /ca/ca.pem ]; then
  mkdir -p /ca/private
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=selfhost outside CA" -keyout /ca/private/ca.key -out /ca/private/ca.pem 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -subj "/CN=outside" -keyout /ca/private/tls.key -out /ca/private/tls.csr 2>/dev/null
  { printf "subjectAltName="; sep=""; for h in $OUTSIDE_HOSTS; do printf "%sDNS:%s" "$sep" "$h"; sep=","; done; echo; } > /ca/private/san.txt
  openssl x509 -req -in /ca/private/tls.csr -CA /ca/private/ca.pem -CAkey /ca/private/ca.key -CAcreateserial -days 3650 -extfile /ca/private/san.txt -out /ca/private/tls.pem 2>/dev/null
  chmod 700 /ca/private
  cp /ca/private/ca.pem /ca/ca.pem && chmod 644 /ca/ca.pem
fi
exec python -u /srv/outside.py
