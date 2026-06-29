#!/usr/bin/env bash
# Supply-chain security checks (run locally or in CI).
#   ./scripts/security_scan.sh
#
# 1. Dependency vulnerability scan (SCA) via pip-audit.
# 2. CycloneDX SBOM generation -> sbom.json.
set -uo pipefail
cd "$(dirname "$0")/.."

echo "== 1. Dependency vulnerability scan (pip-audit) =="
uv run --with pip-audit pip-audit
audit_status=$?

echo
echo "== 2. SBOM (CycloneDX 1.6) -> sbom.json =="
uv run --with cyclonedx-bom cyclonedx-py environment -o sbom.json
echo "Wrote sbom.json ($(python3 -c "import json;print(len(json.load(open('sbom.json'))['components']))") components)"

exit $audit_status
