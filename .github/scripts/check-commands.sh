#!/usr/bin/env bash
# The commands of the README that need no network, run as the README writes
# them, with what each one has to print or leave behind. Run from anywhere:
#
#     bash .github/scripts/check-commands.sh
#
# Nothing here reaches EDGAR: the commands that would are only checked to
# refuse to start without a contact address.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"
server=""
cleanup() {
  [ -n "$server" ] && kill "$server" 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT
cp -R "$root/examples" "$work/examples"
cd "$work"
export PYTHONUNBUFFERED=1

fail() { echo "FAILED: $*" >&2; exit 1; }

# run STATUS COMMAND...: the command must end with that status.
run() {
  local want="$1"; shift
  local got=0
  echo "\$ $*"
  "$@" > out.txt 2>&1 || got=$?
  cat out.txt
  [ "$got" -eq "$want" ] || fail "status $got, expected $want"
}
said() { grep -qF -- "$1" out.txt || fail "did not print: $1"; }

echo "== The packaged cases"
run 0 coiscope validate
[ "$(grep -c '^PASS' out.txt)" -eq 8 ] || fail "expected eight PASS lines"
said "All benchmarks reproduced."
run 0 coiscope --version
said "COIScope "

echo "== Nothing goes to EDGAR without a contact"
run 2 coiscope run -i examples/sample_deals.csv -o scored.xlsx
said "contact e-mail is required"
run 2 coiscope discover --from 2010 --to 2012 --forms "DEFM14A" --company bank --limit 200
said "--email is required"
run 2 coiscope score-url https://www.sec.gov/Archives/edgar/data/1105360/000119312510204018/dsc14d9.htm --bank STIFEL
said "--email is required"
[ ! -e scored.xlsx ] || fail "a workbook was written by a run that was refused"

echo "== A run on the packaged documents"
run 0 coiscope run -i examples/offline_demo.csv -o scored.xlsx --email you@university.edu
said "Done: 3/3 scored"
run 0 coiscope export-db -o all_deals.xlsx --only-scored
said "Database exported"
python - <<'PY'
import openpyxl

expected = [("Salary.com Inc", 3, 3, "high"),
            ("Illuminet Holdings Inc", 1, 1, "high"),
            ("Bio-Logic Systems Corp", 3, 1, "high")]
for name in ("scored.xlsx", "all_deals.xlsx"):
    sheet = openpyxl.load_workbook(name)["Scores"]
    head = [c.value for c in sheet[1]]
    rows = [tuple(row[head.index(t)] for t in
                  ("Target", "COI_Contingent_Fees", "COI_Material_Ties", "Confidence"))
            for row in sheet.iter_rows(min_row=2, values_only=True)]
    assert rows == expected, (name, rows)
    print(name, "holds the three deals with the published scores")
PY

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    echo "== Windows: the two long-running commands are not started here"
    exit 0 ;;
esac

echo "== coiscope serve"
coiscope serve --no-browser --port 8477 --db serve.db > serve.log 2>&1 &
server=$!
for _ in $(seq 1 60); do
  curl -fsS http://127.0.0.1:8477/api/state -o state.json 2>/dev/null && break
  sleep 0.25
done
cat serve.log
python - <<'PY'
import json
state = json.load(open("state.json"))
assert state["db"]["deals"] == 0, state["db"]
print("serving version", state["version"], "rule set", state["ruleset"])
PY
# To a file first: grep -q leaves at the first match, and a curl still
# writing into the closed pipe would fail the line under pipefail.
curl -fsS http://127.0.0.1:8477/ -o page.html
grep -q "<title>COIScope" page.html || fail "the page was not served"
kill "$server"; wait "$server" 2>/dev/null || true; server=""

echo "== coiscope gui (a window where one can be opened, the browser otherwise)"
BROWSER=true coiscope gui --db gui.db > gui.log 2>&1 &
server=$!
sleep 8
kill -0 "$server" 2>/dev/null || { cat gui.log; fail "coiscope gui had stopped after eight seconds"; }
grep -v "^\s" gui.log | tail -n 5 || true
kill "$server"; wait "$server" 2>/dev/null || true; server=""
echo "All commands behaved as the README says."
