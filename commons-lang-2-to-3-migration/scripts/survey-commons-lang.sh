#!/bin/sh
# Survey a Jenkins plugin checkout for Apache Commons Lang 2 usage and recommend a
# migration strategy. Read-only: this script never modifies the checkout.
#
# Exit codes:
#   0  Commons Lang 2 usages found (see output)
#   1  no usages found -- nothing to migrate
#   2  not a usable checkout (no pom.xml, or not a git repository)
#   3  bad arguments

set -eu

PROG=$(basename "$0")
DIR=.
FORMAT=text
MAX_ROWS=60

usage() {
    cat <<EOF
$PROG - survey a Jenkins plugin for Apache Commons Lang 2 usage

Usage: $PROG [options]

Options:
  -C, --dir DIR     Plugin checkout to survey (default: current directory)
      --json        Emit machine-readable JSON instead of the table
      --max-rows N  Cap the symbol table at N rows (default: $MAX_ROWS)
  -h, --help        Show this help

Output covers: every org.apache.commons.lang.* symbol with call-site counts split
between src/main and src/test, fully-qualified references in non-Java resources
(.groovy/.jelly/.template/.properties -- the enforcer rule cannot see these),
whether commons-lang3-api / commons-text-api / the plugin BOM are already declared,
the parent POM version, and a recommended strategy.

Exit codes: 0 usages found, 1 clean, 2 not a plugin checkout, 3 bad arguments.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        -C|--dir) DIR=${2:-}; [ -n "$DIR" ] || { echo "$PROG: --dir needs a value" >&2; exit 3; }; shift 2 ;;
        --json) FORMAT=json; shift ;;
        --max-rows) MAX_ROWS=${2:-}; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "$PROG: unknown argument: $1" >&2; usage >&2; exit 3 ;;
    esac
done

cd "$DIR" || { echo "$PROG: cannot enter $DIR" >&2; exit 2; }
ROOT=$(pwd)

[ -f pom.xml ] || { echo "$PROG: no pom.xml in $ROOT -- not a Maven plugin checkout" >&2; exit 2; }
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || {
    echo "$PROG: $ROOT is not a git repository (needed for git grep)" >&2; exit 2; }

PLUGIN=$(basename "$ROOT")

# ------------------------------------------------------------- freshness -----
# Never fetch here (read-only, and a fetch can hang); just report what git already knows,
# so a survey of a stale checkout cannot pass unnoticed.
DEFAULT_BRANCH=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | cut -d/ -f2- || true)
BEHIND=""
STALE_NOTE=""
if [ -n "$DEFAULT_BRANCH" ]; then
    BEHIND=$(git rev-list --count "HEAD..origin/$DEFAULT_BRANCH" 2>/dev/null || echo "")
    [ "${BEHIND:-0}" -gt 0 ] 2>/dev/null &&
        STALE_NOTE="HEAD is $BEHIND commit(s) behind origin/$DEFAULT_BRANCH"
else
    STALE_NOTE="cannot determine the remote default branch (run: git remote set-head origin --auto)"
fi
FETCH_AGE_DAYS=""
if [ -f "$(git rev-parse --git-dir)/FETCH_HEAD" ]; then
    FETCH_EPOCH=$(stat -f %m "$(git rev-parse --git-dir)/FETCH_HEAD" 2>/dev/null ||
                  stat -c %Y "$(git rev-parse --git-dir)/FETCH_HEAD" 2>/dev/null || echo "")
    NOW=$(date +%s)
    [ -n "$FETCH_EPOCH" ] && FETCH_AGE_DAYS=$(( (NOW - FETCH_EPOCH) / 86400 ))
else
    STALE_NOTE="${STALE_NOTE:+$STALE_NOTE; }never fetched in this clone"
fi
[ -n "${FETCH_AGE_DAYS:-}" ] && [ "$FETCH_AGE_DAYS" -gt 1 ] &&
    STALE_NOTE="${STALE_NOTE:+$STALE_NOTE; }last fetch was $FETCH_AGE_DAYS day(s) ago"

# ---------------------------------------------------------------- pom facts ---
pom_all() { find . -name pom.xml -not -path '*/target/*' -not -path '*/work/*' 2>/dev/null; }

has_dep() { pom_all | xargs grep -l "<artifactId>$1</artifactId>" 2>/dev/null | head -1; }

LANG3_API=no;  [ -n "$(has_dep commons-lang3-api)" ] && LANG3_API=yes
TEXT_API=no;   [ -n "$(has_dep commons-text-api)"  ] && TEXT_API=yes
HAS_BOM=no;    grep -q 'io\.jenkins\.tools\.bom' pom.xml 2>/dev/null && HAS_BOM=yes

BAN_PROP=unset
if grep -q '<ban-commons-lang-2\.skip>false<' pom.xml 2>/dev/null; then BAN_PROP=false
elif grep -q '<ban-commons-lang-2\.skip>' pom.xml 2>/dev/null; then BAN_PROP=true
fi

PARENT=$(awk '
    /<parent>/       { inp = 1 }
    inp && /<groupId>/    && !g { sub(/.*<groupId>/, ""); sub(/<\/groupId>.*/, ""); g = $0 }
    inp && /<artifactId>/ && !a { sub(/.*<artifactId>/, ""); sub(/<\/artifactId>.*/, ""); a = $0 }
    inp && /<version>/    && !v { sub(/.*<version>/, ""); sub(/<\/version>.*/, ""); v = $0 }
    /<\/parent>/     { inp = 0 }
    END { if (g != "") printf "%s:%s:%s", g, a, v }
' pom.xml)
PARENT_VERSION=${PARENT##*:}

# Enforcer rule needs org.jenkins-ci.plugins:plugin >= 6.2116.v7501b_67dc517
ENFORCER_OK=unknown
case "$PARENT" in
    org.jenkins-ci.plugins:plugin:*)
        MAJOR=$(printf '%s' "$PARENT_VERSION" | cut -d. -f1)
        MINOR=$(printf '%s' "$PARENT_VERSION" | cut -d. -f2)
        case "$MAJOR$MINOR" in
            ''|*[!0-9]*) ENFORCER_OK=unknown ;;
            *) if [ "$MAJOR" -gt 6 ] || { [ "$MAJOR" -eq 6 ] && [ "$MINOR" -ge 2116 ]; }; then
                   ENFORCER_OK=yes
               else
                   ENFORCER_OK=no
               fi ;;
        esac ;;
esac

# ------------------------------------------------------------ java symbols ---
# Every (file, symbol) pair. Symbol is Class.member, or Class for a bare reference.
SYMBOLS=$(
    git grep -h -n -E 'org\.apache\.commons\.lang\.[A-Za-z]' -- '*.java' 2>/dev/null || true
)

RAW=$(git grep -l -E 'org\.apache\.commons\.lang\.[A-Za-z]' -- '*.java' 2>/dev/null || true)

TMP=$(mktemp) || exit 2
trap 'rm -f "$TMP" "$TMP.res" "$TMP.fq"' EXIT

for f in $RAW; do
    scope=main
    case "$f" in */src/test/*|src/test/*|*/test/*) scope=test ;; esac

    # Classes imported from Commons Lang 2, e.g. "StringUtils", "time.FastDateFormat"
    classes=$(sed -n 's/^[[:space:]]*import[[:space:]]\{1,\}org\.apache\.commons\.lang\.\([A-Za-z0-9_.]*\);.*/\1/p' "$f")
    for c in $classes; do
        simple=${c##*.}
        n=$(grep -c "\<$simple\." "$f" 2>/dev/null || true)
        [ -n "$n" ] || n=0
        if [ "$n" -eq 0 ]; then
            printf '%s\t%s\t%s\n' "$scope" "$simple" 1 >>"$TMP"
        else
            grep -o "\<$simple\.[A-Za-z_][A-Za-z0-9_]*" "$f" 2>/dev/null |
                sort | uniq -c |
                while read -r cnt sym; do printf '%s\t%s\t%s\n' "$scope" "$sym" "$cnt" >>"$TMP"; done
        fi
    done

    # Static imports: import static org.apache.commons.lang.StringUtils.isBlank;
    sed -n 's/^[[:space:]]*import[[:space:]]\{1,\}static[[:space:]]\{1,\}org\.apache\.commons\.lang\.\([A-Za-z0-9_.]*\);.*/\1/p' "$f" |
        while read -r s; do
            cls=${s%.*}; cls=${cls##*.}; mem=${s##*.}
            printf '%s\t%s.%s\t1\n' "$scope" "$cls" "$mem" >>"$TMP"
        done

    # Fully-qualified usages inside Java, not via an import
    grep -o 'org\.apache\.commons\.lang\.[A-Za-z0-9_.]*' "$f" 2>/dev/null |
        grep -v '^org\.apache\.commons\.lang\.[A-Za-z0-9_]*$' |
        sed 's/^org\.apache\.commons\.lang\.//' |
        while read -r s; do
            cls=${s%%.*}; rest=${s#*.}; mem=${rest%%.*}
            case "$cls" in time|math|builder|exception|reflect|mutable|text|enums)
                cls=$mem; rest=${rest#*.}; mem=${rest%%.*} ;;
            esac
            [ "$mem" = "$cls" ] && mem=""
            printf '%s\t%s%s%s\t1\n' "$scope" "$cls" "${mem:+.}" "$mem" >>"$TMP"
        done
done

# ---------------------------------- fully-qualified references inside Java ---
# These carry no import line, so a rename that only rewrites imports misses them --
# and the ban-commons-lang-2 enforcer rule cannot see them either.
git grep -n -E 'org\.apache\.commons\.lang\.[a-zA-Z]' -- '*.java' 2>/dev/null |
    grep -v -E '^[^:]*:[0-9]+:[[:space:]]*import[[:space:]]' >"$TMP.fq" || true

# ------------------------------------------------------- non-Java resources ---
git grep -n -E 'org\.apache\.commons\.lang\.[A-Za-z]' -- \
    '*.groovy' '*.jelly' '*.template' '*.properties' '*.xml' '*.js' '*.html' 2>/dev/null |
    grep -v '^pom\.xml:' | grep -v '/pom\.xml:' >"$TMP.res" || true

TOTAL=$(awk -F'\t' '{s += $3} END {print s + 0}' "$TMP" 2>/dev/null || echo 0)
RES_COUNT=$(wc -l <"$TMP.res" | tr -d ' ')
FQ_COUNT=$(wc -l <"$TMP.fq" | tr -d ' ')
FILE_COUNT=$(printf '%s\n' $RAW | grep -c . || true)

if [ "$TOTAL" -eq 0 ] && [ "$RES_COUNT" -eq 0 ] && [ "$FQ_COUNT" -eq 0 ]; then
    if [ "$FORMAT" = json ]; then
        printf '{"plugin":"%s","usages":0,"recommendation":"none","staleWarning":"%s"}\n' \
            "$PLUGIN" "$STALE_NOTE"
    else
        [ -n "$STALE_NOTE" ] && echo "!! CHECKOUT MAY BE STALE: $STALE_NOTE (fetch before trusting this)"
        echo "No org.apache.commons.lang.* usage in $PLUGIN -- nothing to migrate."
        [ "$BAN_PROP" = false ] || echo "Consider setting <ban-commons-lang-2.skip>false</ban-commons-lang-2.skip> to keep it that way."
    fi
    exit 1
fi

# ------------------------------------------------------------- classify -----
CLASSIFIED=$(awk -F'\t' -v OFS='\t' '
BEGIN {
    split("isEmpty isNotEmpty isBlank isNotBlank equals EMPTY length startsWith endsWith " \
          "repeat join defaultString defaultIfEmpty trimToNull substringBefore left split " \
          "trimToEmpty chomp", n, " ")
    for (i in n) native_su[n[i]] = 1

    split("abbreviate stripEnd stripStart strip isAnyEmpty isAnyBlank isNoneBlank removeStart " \
          "removeEnd defaultIfBlank capitalize uncapitalize substringAfter substringBetween " \
          "leftPad rightPad center countMatches difference", l, " ")
    for (i in l) lang3_su[l[i]] = 1

    split("SystemUtils Validate RandomStringUtils ArrayUtils SerializationUtils NumberUtils " \
          "DateUtils DateFormatUtils FastDateFormat ExceptionUtils EqualsBuilder HashCodeBuilder " \
          "ToStringBuilder CompareToBuilder ReflectionToStringBuilder BooleanUtils CharUtils " \
          "CharSetUtils FieldUtils MethodUtils MutableInt MutableBoolean NotImplementedException " \
          "UnhandledException Enum ValuedEnum", c, " ")
    for (i in c) lang3_cls[c[i]] = 1

    split("StringEscapeUtils WordUtils", t, " ")
    for (i in t) text_cls[t[i]] = 1
}
{
    scope = $1; sym = $2; cnt = $3
    cls = sym; mem = ""
    p = index(sym, ".")
    if (p > 0) { cls = substr(sym, 1, p - 1); mem = substr(sym, p + 1) }

    if (cls in text_cls)                              tgt = "text"
    else if (cls in lang3_cls)                        tgt = "lang3"
    else if (cls == "ObjectUtils")                    tgt = "native"
    else if (cls == "IllegalClassException")          tgt = "native"
    else if (cls == "NullArgumentException")          tgt = "native"
    else if (cls == "ClassUtils") {
        if (mem == "primitiveToWrapper" || mem == "wrapperToPrimitive" || mem == "isAssignable")
            tgt = "native"
        else tgt = "lang3"
    }
    else if (cls == "StringUtils") {
        if (mem in native_su)     tgt = "native"
        else if (mem in lang3_su) tgt = "lang3"
        else if (mem == "")       tgt = "review"
        else                      tgt = "review"
    }
    else tgt = "review"

    key = tgt "\t" sym
    if (scope == "test") test[key] += cnt; else main[key] += cnt
    seen[key] = 1
}
END {
    for (k in seen) print k, main[k] + 0, test[k] + 0
}
' "$TMP" | sort -t"$(printf '\t')" -k1,1 -k2,2)

need_text=$(printf '%s\n' "$CLASSIFIED"  | awk -F'\t' '$1 == "text"   {c++} END {print c + 0}')
need_lang3=$(printf '%s\n' "$CLASSIFIED" | awk -F'\t' '$1 == "lang3"  {c++} END {print c + 0}')
need_review=$(printf '%s\n' "$CLASSIFIED"| awk -F'\t' '$1 == "review" {c++} END {print c + 0}')
need_native=$(printf '%s\n' "$CLASSIFIED"| awk -F'\t' '$1 == "native" {c++} END {print c + 0}')
main_sites=$(printf '%s\n' "$CLASSIFIED" | awk -F'\t' '{s += $3} END {print s + 0}')
test_sites=$(printf '%s\n' "$CLASSIFIED" | awk -F'\t' '{s += $4} END {print s + 0}')
lang3_main=$(printf '%s\n' "$CLASSIFIED" | awk -F'\t' '$1 == "lang3" {s += $3} END {print s + 0}')

if [ "$need_lang3" -gt 0 ] || [ "$need_review" -gt 0 ]; then
    STRATEGY=lang3
    if [ "$lang3_main" -eq 0 ] && [ "$test_sites" -gt 0 ]; then STRATEGY=hybrid; fi
elif [ "$need_native" -eq 0 ] && [ "$need_text" -gt 0 ]; then
    STRATEGY=text
elif [ "$LANG3_API" = yes ]; then
    STRATEGY=rename
elif [ "$TOTAL" -gt 20 ]; then
    STRATEGY=lang3
else
    STRATEGY=native
fi

case "$STRATEGY" in
    native) HEADLINE="NATIVE JAVA -- rewrite with Java Platform equivalents, no dependency" ;;
    rename) HEADLINE="PACKAGE RENAME to org.apache.commons.lang3 -- commons-lang3-api is already declared" ;;
    lang3)  HEADLINE="COMMONS LANG 3 -- add io.jenkins.plugins:commons-lang3-api and rename the package" ;;
    hybrid) HEADLINE="HYBRID -- rewrite src/main natively, add commons-lang3-api with <scope>test</scope>" ;;
    text)   HEADLINE="COMMONS TEXT ONLY -- move to org.apache.commons.text, no Commons Lang 3 needed" ;;
esac
[ "$need_text" -gt 0 ] && [ "$STRATEGY" != text ] && HEADLINE="$HEADLINE
                  plus io.jenkins.plugins:commons-text-api for StringEscapeUtils/WordUtils"

# ---------------------------------------------------------------- output -----
if [ "$FORMAT" = json ]; then
    printf '{"plugin":"%s","root":"%s","parent":"%s","enforcerSupported":"%s",' \
        "$PLUGIN" "$ROOT" "$PARENT" "$ENFORCER_OK"
    printf '"declared":{"commons-lang3-api":"%s","commons-text-api":"%s","bom":"%s"},' \
        "$LANG3_API" "$TEXT_API" "$HAS_BOM"
    printf '"banProperty":"%s","files":%s,"mainSites":%s,"testSites":%s,"resourceHits":%s,' \
        "$BAN_PROP" "${FILE_COUNT:-0}" "$main_sites" "$test_sites" "$RES_COUNT"
    printf '"fullyQualifiedJavaHits":%s,"defaultBranch":"%s","behind":"%s","staleWarning":"%s",' \
        "$FQ_COUNT" "$DEFAULT_BRANCH" "$BEHIND" "$STALE_NOTE"
    printf '"strategy":"%s","needsCommonsText":%s,"symbols":[' \
        "$STRATEGY" "$([ "$need_text" -gt 0 ] && echo true || echo false)"
    printf '%s\n' "$CLASSIFIED" | awk -F'\t' 'NF >= 4 {
        printf "%s{\"target\":\"%s\",\"symbol\":\"%s\",\"main\":%s,\"test\":%s}", (n++ ? "," : ""), $1, $2, $3, $4
    } END { print "]}" }'
    exit 0
fi

if [ -n "$STALE_NOTE" ]; then
    echo "!! CHECKOUT MAY BE STALE: $STALE_NOTE"
    echo "!! Surveying stale code produces a redundant or conflicting PR. Sync first:"
    echo "!!   git fetch origin --prune && git remote set-head origin --auto"
    echo "!!   git switch -c commons-lang3 \"origin/\$(git symbolic-ref --short refs/remotes/origin/HEAD | cut -d/ -f2-)\""
    echo
fi

echo "Commons Lang 2 survey: $PLUGIN"
echo "  checkout : $ROOT"
echo "  branch   : $(git branch --show-current 2>/dev/null || echo '<detached>')${DEFAULT_BRANCH:+   (remote default: $DEFAULT_BRANCH${BEHIND:+, HEAD behind by $BEHIND})}"
echo "  parent   : ${PARENT:-<none>}   (supports ban-commons-lang-2.skip: $ENFORCER_OK)"
echo "  declared : commons-lang3-api=$LANG3_API  commons-text-api=$TEXT_API  jenkins BOM=$HAS_BOM"
echo "  ban-commons-lang-2.skip: $BAN_PROP"
echo
echo "Symbols -- $main_sites call sites in src/main, $test_sites in tests, across ${FILE_COUNT:-0} Java file(s)"
printf '  %-8s %-42s %6s %6s\n' target symbol main test
printf '%s\n' "$CLASSIFIED" | awk -F'\t' -v max="$MAX_ROWS" 'NF >= 4 {
    if (++n > max) { extra++; next }
    printf "  %-8s %-42s %6s %6s\n", $1, $2, $3, $4
} END { if (extra) printf "  ... and %d more symbol(s); re-run with --max-rows\n", extra }'

echo
if [ "$FQ_COUNT" -gt 0 ]; then
    echo "!! FULLY-QUALIFIED references inside .java files ($FQ_COUNT) -- these have NO import line,"
    echo "!! so an import-only rename misses them AND the ban-commons-lang-2 enforcer rule cannot"
    echo "!! see them. The build will go green with these still present. Fix each one by hand:"
    head -20 "$TMP.fq" | sed 's/^/  /'
    [ "$FQ_COUNT" -gt 20 ] && echo "  ... and $((FQ_COUNT - 20)) more"
else
    echo "Fully-qualified references in .java files: none."
fi

echo
if [ "$RES_COUNT" -gt 0 ]; then
    echo "!! References in NON-JAVA resources ($RES_COUNT) -- also invisible to the enforcer rule,"
    echo "!! also must be fixed by hand:"
    head -20 "$TMP.res" | sed 's/^/  /'
    [ "$RES_COUNT" -gt 20 ] && echo "  ... and $((RES_COUNT - 20)) more"
else
    echo "Non-Java resources: clean."
fi

echo
echo "Recommendation: $HEADLINE"
[ "$need_review" -gt 0 ] && echo "  NOTE: $need_review symbol(s) marked 'review' have no entry in references/api-mapping.md."
[ "$need_review" -gt 0 ] && echo "        Check them against the Commons Lang 3 javadoc before assuming a rename is safe."
case "$STRATEGY" in
    native) [ "$need_text" -gt 0 ] \
                && echo "  pom.xml : nothing needed for the Java Platform rewrites (Commons Lang 2 comes from core)." \
                || echo "  pom.xml : no change needed -- Commons Lang 2 arrives transitively from core." ;;
    text)   [ "$TEXT_API" = yes ] \
                && echo "  pom.xml : commons-text-api already declared; no dependency change needed." \
                || echo "  pom.xml : add io.jenkins.plugins:commons-text-api (versionless, recipe A)." ;;
    rename) echo "  pom.xml : no dependency change needed -- commons-lang3-api is already declared." ;;
    lang3)  [ "$LANG3_API" = yes ] \
                && echo "  pom.xml : commons-lang3-api already declared; no dependency change needed." \
                || echo "  pom.xml : add io.jenkins.plugins:commons-lang3-api (versionless, recipe A)." ;;
    hybrid) echo "  pom.xml : add io.jenkins.plugins:commons-lang3-api with <scope>test</scope> (recipe B)." ;;
esac
[ "$need_text" -gt 0 ] && [ "$TEXT_API" = no ] && [ "$STRATEGY" != text ] \
    && echo "  pom.xml : also add io.jenkins.plugins:commons-text-api (recipe A)."
[ "$main_sites" -eq 0 ] && [ "$test_sites" -gt 0 ] && [ "$STRATEGY" != hybrid ] \
    && echo "  pom.xml : usage is tests-only, so use <scope>test</scope> (recipe B)."
[ "$HAS_BOM" = no ] && echo "  pom.xml : no Jenkins plugin BOM -- add it first (recipe C) so the version is managed."
if [ "$BAN_PROP" != false ]; then
    if [ "$ENFORCER_OK" = yes ]; then
        echo "  also    : set <ban-commons-lang-2.skip>false</ban-commons-lang-2.skip> to prevent regressions."
    else
        echo "  also    : set <ban-commons-lang-2.skip>false</ban-commons-lang-2.skip>; needs parent"
        echo "            org.jenkins-ci.plugins:plugin >= 6.2116.v7501b_67dc517, so bump the parent first."
    fi
fi
echo
echo "Next: read references/api-mapping.md before editing, references/pom-recipes.md before touching pom.xml."
exit 0
