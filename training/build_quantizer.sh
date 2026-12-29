#!/bin/bash
# Gets llama.cpp (https://github.com/ggml-org/llama.cpp, MIT) into the folder $1 and builds the one program of it that makes a model smaller.
set -e
[ -d "$1/.git" ] || git clone -q --depth 1 https://github.com/ggml-org/llama.cpp "$1"
cmake -S "$1" -B "$1/build" -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build "$1/build" --target llama-quantize -j "$(nproc)"
"$1/build/bin/llama-quantize" --help > /dev/null || true
