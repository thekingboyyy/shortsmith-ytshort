#!/bin/sh
set -eu
MAX_UPLOAD_MB=${MAX_UPLOAD_MB:-2048}
case "$MAX_UPLOAD_MB" in ''|*[!0-9]*) echo 'MAX_UPLOAD_MB must be an integer' >&2; exit 1;; esac
UPLOAD_BODY_MB=$((MAX_UPLOAD_MB + 1))
TLS_LISTEN=''
TLS_CONFIG=''
if [ "${TLS_ENABLED:-false}" = true ]; then
    TLS_LISTEN='listen 8443 ssl;'
    TLS_CONFIG='ssl_certificate /etc/shortsmith/tls/fullchain.pem; ssl_certificate_key /etc/shortsmith/tls/privkey.pem; ssl_protocols TLSv1.2 TLSv1.3; add_header Strict-Transport-Security "max-age=31536000" always;'
fi
export UPLOAD_BODY_MB TLS_LISTEN TLS_CONFIG
envsubst '${UPLOAD_BODY_MB} ${TLS_LISTEN} ${TLS_CONFIG}' < /etc/nginx/shortsmith.template > /etc/nginx/conf.d/default.conf
exec nginx -g 'daemon off;'
