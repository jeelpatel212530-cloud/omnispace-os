#!/bin/bash
# Makes frontend/vendor/architect-three-<version>.min.js: the parts of Three.js that the page "From an architect" uses, with the reader for GLB files. It is
# loaded only there. Only needed for a newer version or when architect_3d.js or architect_pictures.js uses something new. It needs Node and the internet.
#   scripts/make_architect_three.sh 0.188.0 [FOLDER in which three and esbuild are installed already]
set -e; cd "$(dirname "$0")/.."; VERSION=${1:-0.188.0}; HERE=$PWD; WORK=${2:-}
if [ -z "$WORK" ]; then
  WORK=$(mktemp -d); cd "$WORK"; npm init -y > /dev/null; npm install --ignore-scripts --no-audit --no-fund "three@$VERSION" esbuild@0.28.0 > /dev/null; node node_modules/esbuild/install.js > /dev/null 2>&1 || true
fi
cd "$WORK"
NAMES=$(grep -ohE "\b(T|t|T\(\))\.[A-Z][A-Za-z0-9]+" "$HERE"/frontend/architect_{3d,pictures}.js | sed 's/.*\.//' | sort -u | grep -vE "^(GLTFLoader|RoomEnvironment)$" | paste -sd, -)
printf 'export { %s, REVISION } from "three";\nexport { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";\nexport { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";\n' "$NAMES" > architect_entry.js
node_modules/.bin/esbuild architect_entry.js --bundle --minify --format=iife --global-name=THREE_MODELS --target=es2020 --legal-comments=none --log-level=warning --outfile=architect_three.js \
  --banner:js="/*! three.js $VERSION, only the parts that the page From an architect uses. (c) three.js authors, MIT License, see three.LICENSE.txt. github.com/mrdoob/three.js. Made with scripts/make_architect_three.sh */"
rm -f "$HERE"/frontend/vendor/architect-three-*.min.js
cp architect_three.js "$HERE/frontend/vendor/architect-three-$VERSION.min.js"
ls -l "$HERE"/frontend/vendor/architect-three-*.min.js; echo "gzip: $(gzip -9 -c architect_three.js | wc -c)"
