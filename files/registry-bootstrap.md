# Eyrie cold start

On an isolated amd64 Linux recovery host with Podman and free local disk,
use a protected copy of Falcon `/nest/backup/registry-bootstrap/current/`.
Hold a shared flock on the sibling `.lock` while copying. Verify SHA256SUMS
against the independent operator receipt if available. Never run from writable
untrusted media. No production credentials are needed for the rehearsal.

```bash
set -euo pipefail
sha256sum --strict -c SHA256SUMS
load() { podman load -i "$1.tar" >/dev/null; podman image inspect seed --format '{{.Id}}'; }
copy=$(load "$(awk '/quay.io\/skopeo/{print $1}' refs)")
registry=$(load "$(awk '/distribution\/distribution/{print $1}' refs)")
podman run --pull=never -d --network none --name seed-registry -e OTEL_TRACES_EXPORTER=none "$registry"
sk() { podman run --rm --pull=never --network container:seed-registry -v "$PWD:/kit:ro" "$copy" "$@"; }
while read -r hash ref platforms; do
  repo=${ref#*/}; repo=${repo%:*}; repo=${repo%@sha256}
  tag=${ref##*:}; if [[ $ref == *@* ]]; then tag=seed-$hash; fi
  dst=docker://localhost:5000/$repo
  sk copy --all --preserve-digests --dest-tls-verify=false "oci-archive:/kit/$hash.tar:seed" "$dst:$tag"
  sk copy --all --preserve-digests --src-tls-verify=false "$dst@sha256:$hash" dir:/tmp/verify
done < refs
```

Keep the HTTP seed private. For real recovery, restore storage, DNS, trust,
secrets and the registry chart from independent recovery media. Preload the
Distribution and docker_auth images under the chart's names (3.0.0 and
1.14.0); the optional browser and other public dependencies need separate
upstream access or mirrors. Seed an **empty replacement** over verified TLS
with authenticated Skopeo, using the same loop, `docker://registry.eyrie/$repo`
for Nest images and no insecure flags. Check digest pulls before switching DNS.
Restore Stage1 and Config first for OpenVox/Puppet restore and Bolt. Restore
GitLab with matching CNG toolbox, secrets, database and Workhorse before
runners (Hawk uses the standalone GitLab fork). Restore Honcho and pinned
consumers, then rebuild branch images from source through Nest CI. This is
not a backup of GitLab data, private keys, public upstreams or GitLab registry.
Remove the disposable registry with `podman rm -fv seed-registry`.
