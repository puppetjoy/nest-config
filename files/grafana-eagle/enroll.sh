#!/bin/bash
# Run as joy via Bolt. Only the public, single-purpose trust anchor leaves Eagle.
set -euo pipefail
umask 077
[[ $(hostname -s) == eagle && $(id -un) == joy ]]
root=$HOME/.local/share/nest-overview
if [[ -e $root ]]; then
  certutil -L -d "sql:$root/firefox" -n eagle-desk >/dev/null
  cat "$root/client-ca.pem"
  exit
fi
scratch=$(mktemp -d /dev/shm/eagle.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
cd "$scratch"
openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj '/CN=Eagle display only' -days 1096 -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign' -keyout issuer.key -out ca.pem
openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj '/CN=eagle-desk' -keyout desk.key -out desk.csr
printf '%s\n' 'basicConstraints=critical,CA:FALSE' 'keyUsage=critical,digitalSignature' 'extendedKeyUsage=clientAuth' > leaf.ext
openssl x509 -req -in desk.csr -CA ca.pem -CAkey issuer.key -CAcreateserial -days 1095 -extfile leaf.ext -out desk.pem
rm issuer.key
openssl verify -purpose sslclient -CAfile ca.pem desk.pem >&2
openssl pkcs12 -export -in desk.pem -inkey desk.key -name eagle-desk -passout pass: -out desk.p12
mkdir -p "$root/firefox"
cp ca.pem "$root/client-ca.pem"
certutil -N -d "sql:$root/firefox" --empty-password
pk12util -i desk.p12 -d "sql:$root/firefox" -W '' >&2
certutil -L -d "sql:$root/firefox" -n eagle-desk >/dev/null
cat ca.pem
