#!/bin/bash
# Makes frontend/vendor/three-<version>.min.js: the parts of Three.js that the detailed 3D view uses, as one small file.
# Only needed for a newer version or when one of its files uses something new. It needs Node and the internet; OmniSpace itself needs neither.
#   scripts/make_three.sh 0.188.0
set -e; cd "$(dirname "$0")/.."; VERSION=${1:-0.188.0}; HERE=$PWD; WORK=$(mktemp -d)
cd "$WORK"
npm init -y > /dev/null; npm install --ignore-scripts --no-audit --no-fund "three@$VERSION" esbuild@0.28.0 > /dev/null
node node_modules/esbuild/install.js > /dev/null 2>&1 || true
NAMES=$(grep -ohE "THREE\.[A-Za-z0-9]+" "$HERE"/frontend/building_{3d,own,inside}.js | sort -u | sed 's/THREE\.//' | paste -sd, -)
echo "export { $NAMES, REVISION } from \"three\";" > entry.js
npx esbuild entry.js --bundle --minify --format=iife --global-name=THREE --target=es2020 --legal-comments=none --log-level=warning --outfile=three.js \
  --banner:js="/*! three.js $VERSION, only the parts that the detailed 3D view uses. (c) three.js authors, MIT License, see three.LICENSE.txt. github.com/mrdoob/three.js. Made with scripts/make_three.sh */"
rm -f "$HERE"/frontend/vendor/three-*.min.js
cp three.js "$HERE/frontend/vendor/three-$VERSION.min.js"; cp node_modules/three/LICENSE "$HERE/frontend/vendor/three.LICENSE.txt"
ls -l "$HERE"/frontend/vendor/three-*.min.js; echo "gzip: $(gzip -9 -c three.js | wc -c)"
echo "Put the version into index.html (class for-3d) and docs/building_design.md if it has changed."
