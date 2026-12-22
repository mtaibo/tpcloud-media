#!/usr/bin/env bash
# Publishes the module: tpcloud-module.tar.gz (the manifest and its files) and SHA256SUMS, as the
# GitHub release v<version> of the manifest. `tpcloud module add mtaibo/tpcloud-media` reads them.
#
#   ./release.sh           the version in tpcloud-module.json (must not be released yet)
#   ./release.sh --check   only builds dist/, publishes nothing
set -euo pipefail
cd "$(dirname "$0")"
version="$(python3 -c 'import json; print(json.load(open("tpcloud-module.json"))["version"])')"
[[ -z "$(git status --porcelain)" ]] || { echo "  ✗ commit everything first"; exit 1; }
rm -rf dist && mkdir -p dist
files=(tpcloud-module.json LICENSE common.py run.py setup.py api web)
tar --exclude=__pycache__ -czf dist/tpcloud-module.tar.gz "${files[@]}"
(cd dist && (command -v sha256sum >/dev/null && sha256sum tpcloud-module.tar.gz || shasum -a 256 tpcloud-module.tar.gz) > SHA256SUMS)
echo "  built dist/ for $version: $(cut -c1-16 dist/SHA256SUMS)…"
[[ "${1:-}" == --check ]] && exit 0
git push -q origin main
gh release create "v$version" dist/tpcloud-module.tar.gz dist/SHA256SUMS --title "TPCloud Media $version" --notes "Install or update on a TPCloud server: \`sudo tpcloud module add mtaibo/tpcloud-media\`."
echo "  ✓ TPCloud Media $version is out"
