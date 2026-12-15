#!/bin/bash
# Run inside the pinned Skopeo image. /tmp is local; only final files go to Falcon.
set -euo pipefail
umask 077
cd /kit
exec 9>.lock
flock -n 9
stamp() {
  sha256sum current/SHA256SUMS | cut -d' ' -f1 > .verified
  mv -Tf .verified verified
}
old=$(readlink current || :)
[[ -z $old || $old =~ ^kit\.[a-zA-Z0-9]{10}$ ]]
work=$(mktemp -d)
next=
cleanup() {
  rm -rf "$work"
  if [[ -n $next && $(readlink current || :) != "$next" ]]; then
    rm -rf -- "$next" ".current-$next"
  fi
}
trap cleanup EXIT
cp /code/registry-bootstrap.images "$work/images"
cp /code/registry-bootstrap.md "$work/README.md"
resolve() {
  while read -r ref platforms || [[ -n $ref ]]; do
    case $ref in
      *@sha256:*) hash=${ref##*:} ;;
      *) hash=$(skopeo inspect --raw "docker://$ref" | sha256sum); hash=${hash%% *} ;;
    esac
    [[ $hash =~ ^[0-9a-f]{64}$ && -n $platforms ]]
    printf '%s %s %s\n' "$hash" "$ref" "$platforms"
  done < "$work/images"
}
resolve > "$work/refs"
[[ -s $work/refs ]]
if [[ -n $old ]]; then
  (cd "$old" && sha256sum --strict -c SHA256SUMS)
  before=$(cd "$old" && sha256sum refs README.md images)
  after=$(cd "$work" && sha256sum refs README.md images)
  if [[ $before == "$after" ]]; then
    stamp
    echo 'Coverage unchanged'
    exit 0
  fi
fi
while read -r hash ref platforms; do
  file=$hash.tar
  if [[ -f $work/$file || ( -n $old && -f $old/$file ) ]]; then continue; fi
  repo=${ref%:*}; repo=${repo%@sha256}
  src=docker://$repo@sha256:$hash
  echo "Archiving $src"
  for platform in $platforms; do
    arch=${platform%/*}
    flags=(--override-arch "$arch" --override-os linux)
    if [[ $platform == */* ]]; then flags+=(--override-variant "${platform#*/}"); fi
    actual=$(skopeo inspect --no-tags "${flags[@]}" --format '{{.Os}}/{{.Architecture}}' "$src")
    [[ $actual == linux/"$arch" ]]
  done
  skopeo copy --retry-times 2 --all --preserve-digests --digestfile "$work/digest" "$src" "oci-archive:$work/$file:seed"
  [[ $(<"$work/digest") == sha256:$hash ]]
done < "$work/refs"
resolve > "$work/check"
[[ $(<"$work/check") == "$(<"$work/refs")" ]]
next=$(mktemp -d kit.XXXXXXXXXX)
cp "$work"/{refs,README.md,images} "$next/"
while read -r hash _; do
  file=$hash.tar
  if [[ -f $next/$file ]]; then continue; fi
  if [[ -f $work/$file ]]; then
    (cd "$work" && sha256sum "$file") >> "$next/SHA256SUMS"
    cp "$work/$file" "$next/"
  else
    ln "$old/$file" "$next/"
    grep -E "^[a-f0-9]{64}  $hash\.tar$" "$old/SHA256SUMS" >> "$next/SHA256SUMS"
  fi
done < "$work/refs"
(cd "$next" && sha256sum refs README.md images >> SHA256SUMS && sha256sum --strict -c SHA256SUMS && sync -f .)
ln -s "$next" ".current-$next"
mv -Tf ".current-$next" current
sync -f .
stamp
if [[ -n $old ]]; then rm -rf -- "$old"; fi
