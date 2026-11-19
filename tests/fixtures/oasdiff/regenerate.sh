#!/usr/bin/env bash
# Regenerate the raw oasdiff fixtures from the spec pairs in tests/fixtures/specs/.
#
#   bash tests/fixtures/oasdiff/regenerate.sh
#
# Writes tests/fixtures/oasdiff/<version>/:
#   version.txt                 output of `oasdiff --version`
#   schema.json                 output of `oasdiff schema` (JSON Schema of changelog output)
#   checks-changelog.json       output of `oasdiff checks changelog --format json`
#   <pair>.changelog.json       output of `oasdiff changelog base.yaml revision.yaml --format json`
#   <pair>.exit_code            exit code of that changelog run
#
# Refuses to run unless the installed oasdiff is exactly $EXPECTED_VERSION.
set -euo pipefail

EXPECTED_VERSION="1.39.0"
OASDIFF="${OASDIFF_BIN:-oasdiff}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SPECS="$HERE/../specs"

if ! command -v "$OASDIFF" >/dev/null 2>&1; then
  echo "error: '$OASDIFF' not found. Install with: HOMEBREW_NO_AUTO_UPDATE=1 brew install oasdiff && brew pin oasdiff" >&2
  exit 1
fi

VERSION_OUTPUT="$("$OASDIFF" --version 2>&1)"
if [[ "$VERSION_OUTPUT" != *"$EXPECTED_VERSION"* ]]; then
  echo "error: expected oasdiff $EXPECTED_VERSION, got: $VERSION_OUTPUT" >&2
  exit 1
fi

OUT="$HERE/$EXPECTED_VERSION"
mkdir -p "$OUT"
echo "$VERSION_OUTPUT" > "$OUT/version.txt"

"$OASDIFF" schema > "$OUT/schema.json"
"$OASDIFF" checks changelog --format json > "$OUT/checks-changelog.json"

for pair_dir in "$SPECS"/*/; do
  pair="$(basename "$pair_dir")"
  # Relative paths keep machine-specific absolute paths out of the fixtures.
  set +e
  (cd "$pair_dir" && "$OASDIFF" changelog base.yaml revision.yaml --format json) > "$OUT/$pair.changelog.json"
  code=$?
  set -e
  echo "$code" > "$OUT/$pair.exit_code"
  echo "$pair: exit $code"
done

echo "Fixtures written to $OUT"
