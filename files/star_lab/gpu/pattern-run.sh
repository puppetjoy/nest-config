#!/bin/bash
# Retained single-core module wrapper. The owner supplies the existing inner guard.
set -eu
cd "${HERMES_KANBAN_WORKSPACE:?}"
: "${STAR_JOB_KEY:?use one stable task and input revision key}"
: "${STAR_LIMIT:?absolute path to the existing limit839.sh}"
[[ $STAR_LIMIT == /*/limit839.sh && -f $STAR_LIMIT && -d .venv/check ]]
export CPU=2 TMPDIR=$PWD/.venv/check RAYON_NUM_THREADS=1
case ${1:?module required} in
  pytest) kind=test ;;
  *) kind=diagnostic ;;
esac
exec /usr/local/bin/star-place "$STAR_JOB_KEY" "$kind" bash "$STAR_LIMIT" "$@"
