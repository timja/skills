#!/usr/bin/env bash
# Run the Jenkins usage-in-plugins scanner locally or on a remote host over SSH.
#
#   uip.sh run    [options]   launch a scan (detached; survives SSH drops), wait, fetch
#   uip.sh status [options]   report the state of a run
#   uip.sh fetch  [options]   copy a finished run's reports to --out
#
# Exit codes: 0 ok, 1 run failed or aborted, 2 environment problem,
# 3 bad arguments, 4 still running (status only).
set -uo pipefail

die() { printf '%s\n' "$*" >&2; exit "${2:-3}"; }

CMD=${1:-help}
[ $# -gt 0 ] && shift

HOST=""
DIR=""
JAR=""
OUT=""
RUN_ID=""
MIN_FREE_GB=5
WAIT=1
POLL=60
ALL_USAGE=0
CLASSES="" METHODS="" FIELDS="" LIMIT_PLUGINS=""
EXTRA=()

usage() {
    sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
    cat <<'EOF'

Where to run
  --host [user@]HOST     run over SSH on HOST; omit to run on this machine
  --dir DIR              usage-in-plugins checkout on the executing machine
                         (default: ~/usage-in-plugins). Holds the work/ plugin
                         cache and the runs/ history.
  --jar PATH             path to deprecated-usage-in-plugins-*-jar-with-dependencies.jar
                         on the executing machine (default: discovered in DIR/target)

What to search for (each file is uploaded to the executing machine)
  --classes FILE         -C: class / package patterns
  --methods FILE         -M: Class#method patterns
  --fields FILE          -F: Class#field patterns
  --limit-plugins FILE   -l: restrict to these plugin artifact IDs, one per line
  --only-plugins IDS     -P: comma-separated plugin IDs
  --include-plugin-libs  -p: also scan jars bundled in WEB-INF/lib
  --include-core         also scan Jenkins core
  --skip-downloads       -s: use the cached plugins as-is, download nothing
  --all-usage            drop -i, i.e. also report deprecated-API usage
  --download-concurrent N  -D (default: the tool's own default)
  -- ARGS...             everything after -- is passed to the jar verbatim

Run control
  --out DIR              local directory for the fetched reports
                         (default: ./uip-output/RUN_ID)
  --run-id ID            name the run (default: uip-<timestamp>); status and
                         fetch default to the most recent run
  --min-free-gb N        abort the scan if free space drops below N GB (default: 5)
  --no-wait              return as soon as the run is launched
  --poll SECONDS         status poll interval while waiting (default: 60)
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --host) HOST=$2; shift 2 ;;
        --dir) DIR=$2; shift 2 ;;
        --jar) JAR=$2; shift 2 ;;
        --out) OUT=$2; shift 2 ;;
        --run-id) RUN_ID=$2; shift 2 ;;
        --classes) CLASSES=$2; shift 2 ;;
        --methods) METHODS=$2; shift 2 ;;
        --fields) FIELDS=$2; shift 2 ;;
        --limit-plugins) LIMIT_PLUGINS=$2; shift 2 ;;
        --only-plugins) EXTRA+=(-P "$2"); shift 2 ;;
        --download-concurrent) EXTRA+=(-D "$2"); shift 2 ;;
        --include-plugin-libs) EXTRA+=(-p); shift ;;
        --include-core) EXTRA+=(--includeCore); shift ;;
        --skip-downloads) EXTRA+=(-s); shift ;;
        --all-usage) ALL_USAGE=1; shift ;;
        --min-free-gb) MIN_FREE_GB=$2; shift 2 ;;
        --poll) POLL=$2; shift 2 ;;
        --no-wait) WAIT=0; shift ;;
        --wait) WAIT=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; while [ $# -gt 0 ]; do EXTRA+=("$1"); shift; done ;;
        *) die "unknown option: $1" ;;
    esac
done
[ -n "$DIR" ] || DIR='~/usage-in-plugins'

# Run a command on the executing machine, wherever that is.
sh_exec() {
    if [ -n "$HOST" ]; then ssh -o BatchMode=yes "$HOST" "$1"; else bash -c "$1"; fi
}
# Copy a local file onto the executing machine.
push() {
    if [ -n "$HOST" ]; then scp -q "$1" "$HOST:$2"; else cp "$1" "${2/#\~/$HOME}"; fi
}
latest_run() { sh_exec "ls -1t $DIR/runs 2>/dev/null | head -1"; }
resolve_run() {
    [ -n "$RUN_ID" ] || RUN_ID=$(latest_run)
    [ -n "$RUN_ID" ] || die "no runs under $DIR/runs${HOST:+ on $HOST}" 2
}

do_run() {
    # Resolve to an absolute path: the jar receives these paths as arguments and
    # does not expand a leading tilde itself.
    local resolved
    resolved=$(sh_exec "cd $DIR 2>/dev/null && pwd")
    [ -n "$resolved" ] || die "no usage-in-plugins checkout at $DIR${HOST:+ on $HOST}" 2
    DIR=$resolved
    if [ -z "$JAR" ]; then
        JAR=$(sh_exec "ls -1 $DIR/target/*-jar-with-dependencies.jar 2>/dev/null | head -1")
        [ -n "$JAR" ] || die "no jar-with-dependencies in $DIR/target${HOST:+ on $HOST}; build it with 'mvn -q clean package'" 2
    fi
    sh_exec "java -version" >/dev/null 2>&1 || die "no java on the executing machine" 2

    [ -n "$RUN_ID" ] || RUN_ID="uip-$(date +%Y%m%d-%H%M%S)"
    local run_dir="$DIR/runs/$RUN_ID"
    sh_exec "mkdir -p $run_dir/input $run_dir/output" || die "cannot create $run_dir" 2

    local args=() spec flag file base
    for spec in "C:$CLASSES" "M:$METHODS" "F:$FIELDS" "l:$LIMIT_PLUGINS"; do
        flag=${spec%%:*}; file=${spec#*:}
        [ -n "$file" ] || continue
        [ -f "$file" ] || die "no such file: $file"
        base=$(basename "$file")
        push "$file" "$run_dir/input/$base" || die "failed to upload $file" 2
        args+=("-$flag" "$run_dir/input/$base")
    done
    [ ${#args[@]} -gt 0 ] || die "give at least one of --classes / --methods / --fields"
    [ "$ALL_USAGE" = 1 ] || args+=(-i)
    [ ${#EXTRA[@]} -eq 0 ] || args+=("${EXTRA[@]}")

    local quoted min_free_kb runner
    quoted=$(printf '%q ' "${args[@]}")
    min_free_kb=$((MIN_FREE_GB * 1024 * 1024))

    # The runner is written to the executing machine and started detached, so a
    # dropped SSH connection cannot kill a scan that runs the better part of an
    # hour. A watchdog aborts it if the disk is about to fill.
    runner=$(mktemp)
    cat > "$runner" <<EOF
#!/usr/bin/env bash
set -uo pipefail
cd $DIR || exit 2
RUN=$run_dir
JAR=$JAR
echo RUNNING > "\$RUN/status"
(
  while :; do
    avail=\$(df -Pk . | awk 'NR==2{print \$4}')
    if [ "\${avail:-0}" -lt $min_free_kb ]; then
      echo "\$(date -Iseconds) low disk: \${avail}KB free, aborting" >> "\$RUN/disk-monitor.log"
      pkill -f "\$(basename "\$JAR")"
      echo "ABORTED_LOW_DISK \${avail}KB free" > "\$RUN/status"
      exit 0
    fi
    sleep 30
  done
) &
MON=\$!
java -jar "\$JAR" $quoted > "\$RUN/run.log" 2>&1
RC=\$?
kill \$MON 2>/dev/null
cp output/*.json output/*.html "\$RUN/output/" 2>/dev/null
case "\$(cat "\$RUN/status" 2>/dev/null)" in
  ABORTED*) ;;
  *) if [ \$RC -eq 0 ]; then echo COMPLETED > "\$RUN/status"; else echo "FAILED rc=\$RC" > "\$RUN/status"; fi ;;
esac
EOF
    push "$runner" "$run_dir/run.sh" || die "failed to upload the runner" 2
    rm -f "$runner"
    sh_exec "chmod +x $run_dir/run.sh && (setsid nohup $run_dir/run.sh > $run_dir/nohup.log 2>&1 &) && sleep 2 && cat $run_dir/status" \
        >/dev/null || die "failed to launch the run" 2

    echo "run-id: $RUN_ID"
    echo "on:     ${HOST:-localhost}:$run_dir"
    echo "args:   $quoted"
}

# $1: 1 to block until the run finishes, 0 to report once.
do_status() {
    resolve_run
    local st progress
    while :; do
        st=$(sh_exec "cat $DIR/runs/$RUN_ID/status 2>/dev/null")
        case "$st" in
            RUNNING|"")
                if [ "$1" = 1 ]; then
                    sleep "$POLL"
                else
                    progress=$(sh_exec "tail -c 400 $DIR/runs/$RUN_ID/run.log 2>/dev/null | tail -2")
                    echo "$RUN_ID: ${st:-STARTING}"
                    [ -n "$progress" ] && printf '%s\n' "$progress"
                    return 4
                fi ;;
            *) break ;;
        esac
    done
    echo "$RUN_ID: $st"
    [ "${st%% *}" = COMPLETED ] || {
        sh_exec "tail -20 $DIR/runs/$RUN_ID/run.log 2>/dev/null" >&2
        return 1
    }
    return 0
}

do_fetch() {
    resolve_run
    [ -n "$OUT" ] || OUT="uip-output/$RUN_ID"
    mkdir -p "$OUT" || die "cannot create $OUT" 2
    if [ -n "$HOST" ]; then
        scp -q "$HOST:$DIR/runs/$RUN_ID/output/*.json" "$OUT/" || die "no reports to fetch for $RUN_ID" 1
        scp -q "$HOST:$DIR/runs/$RUN_ID/run.log" "$OUT/" 2>/dev/null
    else
        local src=${DIR/#\~/$HOME}
        cp "$src/runs/$RUN_ID"/output/*.json "$OUT/" || die "no reports to fetch for $RUN_ID" 1
        cp "$src/runs/$RUN_ID/run.log" "$OUT/" 2>/dev/null
    fi
    echo "reports: $OUT"
    ls -1 "$OUT"
}

case "$CMD" in
    help|-h|--help) usage ;;
    run)
        do_run
        [ "$WAIT" = 1 ] || { echo "launched; poll with: $0 status ${HOST:+--host $HOST }--run-id $RUN_ID"; exit 0; }
        do_status 1 || exit $?
        do_fetch ;;
    status) do_status 0; exit $? ;;
    fetch) do_fetch ;;
    *) die "unknown command: $CMD" ;;
esac
