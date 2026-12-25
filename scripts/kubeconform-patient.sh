#!/usr/bin/env bash
# kubeconform-patient.sh <kubeconform arguments> - kubeconform, run again when
# the only thing that went wrong is a schema that did not download.
#
# scripts/validate.sh's kubeconform check fetches each kind's schema from
# raw.githubusercontent.com. On 2026-12-25 that host did not answer for two
# of them and a pull request's check failed ("failed downloading schema",
# run 51739808054) with nothing wrong in the tree. kubeconform keeps what it
# has fetched in its -cache directory, so each try asks only for the schemas
# still missing.
#
# Only a download that failed is tried again. A resource that does not
# validate, any other kind of error, or a download failure beside either of
# them ends the run at once with kubeconform's own answer: the check is not
# loosened, it is given more time to reach its schemas. A schema that is
# still not there after the last try fails the check, as before.
#
#   KUBECONFORM_TRIES        how many times to run it, default 5
#   KUBECONFORM_RETRY_DELAY  seconds between tries, default 15
set -uo pipefail
tries="${KUBECONFORM_TRIES:-5}"
delay="${KUBECONFORM_RETRY_DELAY:-15}"
rc=1
for ((try = 1; try <= tries; try++)); do
  out="$(kubeconform "$@" 2>&1)"
  rc=$?
  printf '%s\n' "$out"
  [ "$rc" -eq 0 ] && exit 0
  # What else kubeconform said besides a failed download.
  refused="$(grep -E ' is invalid| failed validation: |Invalid: [1-9]' <<<"$out" | grep -v 'failed downloading schema' || true)"
  if ! grep -q 'failed downloading schema' <<<"$out" || [ -n "$refused" ]; then
    exit "$rc"
  fi
  [ "$try" -lt "$tries" ] || break
  echo "kubeconform: a schema did not download (try $try of $tries), trying again in ${delay} s" >&2
  sleep "$delay"
done
exit "$rc"
