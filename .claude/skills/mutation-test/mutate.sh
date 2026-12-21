#!/usr/bin/env bash
# Mutation-test klein modules against tests/unit in a throwaway clone.
#
#   mutate.sh <workdir> <module.py>...    e.g. mutate.sh /tmp/x klein/recording.py klein/btlog.py
#
# Leaves the repo and the dev venv untouched: clones the committed HEAD of the
# repo into <workdir>/klein-mut, makes <workdir>/venv (pytest, mutmut, klein's
# runtime deps), runs mutmut, and writes:
#   <workdir>/summary.txt    the counts and surviving mutants per function
#   <workdir>/survivors.txt  every surviving mutant's diff
# Rerunning reuses the venv and re-clones, so it tests the current HEAD.
set -euo pipefail

work=${1:?usage: mutate.sh <workdir> <module.py>...}
shift
[ $# -gt 0 ] || { echo "name at least one module, e.g. klein/recording.py" >&2; exit 2; }
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
mkdir -p "$work"
work=$(cd "$work" && pwd)

if [ ! -x "$work/venv/bin/mutmut" ]; then
    python3 -m venv "$work/venv"
    "$work/venv/bin/pip" install -q pytest mutmut pyzmq websockets msgpack
fi

rm -rf "$work/klein-mut"
git clone -q "$repo" "$work/klein-mut"
cd "$work/klein-mut"
paths=$(printf '"%s", ' "$@")
cat >> pyproject.toml <<EOF

[tool.mutmut]
source_paths = [${paths%, }]
pytest_add_cli_args_test_selection = ["tests/unit/"]
pytest_add_cli_args = ["-p", "no:cacheprovider"]
also_copy = ["tests/", "klein/"]
EOF

# The unit tier must pass under pytest first, or every mutant looks killed.
"$work/venv/bin/python" -m pytest -q -p no:cacheprovider tests/unit | tail -1

"$work/venv/bin/mutmut" run --max-children "$(nproc)" > "$work/run.log" 2>&1 || true
"$work/venv/bin/mutmut" results 2>/dev/null | grep -E '^ *klein' | sed 's/^ *//' > "$work/results.txt" || true

{
    tail -c 200 "$work/run.log" | tr '\r' '\n' | grep -E '[0-9]+/[0-9]+' | tail -1
    echo
    echo "surviving / timed-out mutants per function:"
    awk -F'__mutmut' '{print $1}' "$work/results.txt" | sort | uniq -c | sort -rn
} > "$work/summary.txt"

: > "$work/survivors.txt"
for mutant in $(grep -oE '^klein[^:]*' "$work/results.txt"); do
    echo "=== $mutant" >> "$work/survivors.txt"
    "$work/venv/bin/mutmut" show "$mutant" 2>/dev/null | grep -E '^[-+][^-+]' >> "$work/survivors.txt" || true
done

cat "$work/summary.txt"
echo
echo "diffs: $work/survivors.txt"
