#!/usr/bin/env bash
# Add one line to /data/pipeline/DEPLOYED_COMMITS.txt on an SGS workspace (run on the laptop,
# inside a checkout of this repository). The file is a log: every deployment adds a line.
# Never write it with '>' or copy a file over it.
#
#   ml/pipeline/sgs/record_deploy.sh 22 guitar_tab ml/guitar-tab b959814 "PR #64" /data/rocky-unified/ml/guitar_tab.backup-20261202
#   ml/pipeline/sgs/record_deploy.sh 05 pipeline ml/unified-pipeline eeea21e "PR #74"
#
# Arguments: workspace (05 or 22), part (pipeline, beat_align, beat_fix, guitar_tab, midigpt, ...),
#            branch, commit, note, [backup path]
# A deployment recorded later: DEPLOYED_AT=2026-11-29 ml/pipeline/sgs/record_deploy.sh ...
# Kube config: gpu22 uses ~/.kube/gpu22.yaml (login cache in ~/.kube/home22); gpu05 uses the
# default config unless ROCKY_KUBECONFIG_05 (or ROCKY_KUBECONFIG_22) names another file.
set -euo pipefail
if [ $# -lt 5 ]; then sed -n 2,14p "$0"; exit 2; fi
ws=$1; part=$2; branch=$3; commit=$4; note=$5; backup=${6:-}
case $ws in
  05) if [ -n "${ROCKY_KUBECONFIG_05:-}" ]; then kc=(kubectl --kubeconfig "$ROCKY_KUBECONFIG_05"); else kc=(kubectl); fi ;;
  22) kc=(env HOME="$HOME/.kube/home22" kubectl --kubeconfig "${ROCKY_KUBECONFIG_22:-$HOME/.kube/gpu22.yaml}") ;;
  *) echo "workspace must be 05 or 22" >&2; exit 2 ;;
esac

# The commit must exist and be on the branch, so the line names a real branch/commit pair.
if git rev-parse --git-dir >/dev/null 2>&1; then
  if ! git rev-parse --quiet --verify "$commit^{commit}" >/dev/null; then
    echo "commit $commit is not in this repository (run git fetch first)" >&2; exit 1
  fi
  commit=$(git rev-parse --short "$commit^{commit}")
  if ! git rev-parse --quiet --verify "origin/$branch" >/dev/null; then
    echo "origin/$branch is not in this repository (check the name, or run git fetch first)" >&2; exit 1
  fi
  if ! git merge-base --is-ancestor "$commit" "origin/$branch"; then
    echo "commit $commit is not on origin/$branch (wrong branch, or run git fetch first)" >&2; exit 1
  fi
else
  echo "warning: not inside a git checkout, so the commit and branch are written unchecked" >&2
fi

if [ -n "${DEPLOYED_AT:-}" ]; then
  if ! [[ $DEPLOYED_AT =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}(T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)?$ ]]; then
    echo "DEPLOYED_AT must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ (UTC), so the log stays sortable" >&2; exit 2
  fi
  line="$DEPLOYED_AT $part <- $branch $commit ($note) [recorded $(date -u +%Y-%m-%d)]"
else
  line="$(date -u +%Y-%m-%dT%H:%M:%SZ) $part <- $branch $commit ($note)"
fi
if [ -n "$backup" ]; then line="$line, backup $backup"; fi
printf '%s\n' "$line" | "${kc[@]}" exec -i rocky-files -- sh -c 'cat >> /data/pipeline/DEPLOYED_COMMITS.txt'
echo "added: $line"
echo "--- last lines of /data/pipeline/DEPLOYED_COMMITS.txt (gpu$ws)"
"${kc[@]}" exec rocky-files -- tail -n 5 /data/pipeline/DEPLOYED_COMMITS.txt
