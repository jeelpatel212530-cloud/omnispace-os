#!/bin/bash
# The way from examples to a model in Ollama, with a tiny model and without a graphics card: does every step work, do both sides put the
# same conversation before the model, and does Ollama answer in the way that was learned? For the test runs on GitHub.
# $1: a folder that the container "ollama" sees, $2: the Python of the training
set -e
folder=$1; python=$2; sample=training/sample.jsonl
"$python" training/same_words.py $sample --base Qwen/Qwen3-4B-Instruct-2507 --model qwen3:4b-instruct --most 3
"$python" -u training/train.py tune $sample "$folder" --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 12 --passes 6 --rate 3e-4 --together 4
"$python" training/train.py merge "$folder"
date; bash training/build_quantizer.sh /tmp/llama.cpp > /tmp/build.txt 2>&1 || { tail -30 /tmp/build.txt; exit 1; }; date
"$python" training/to_ollama.py "$folder" --like qwen3:0.6b --name omnispace-tiny --ollama "docker exec ollama ollama" --llama-cpp /tmp/llama.cpp > /tmp/ollama.txt 2>&1 || { tail -30 /tmp/ollama.txt; exit 1; }; tail -25 /tmp/ollama.txt
"$python" training/same_answers.py $sample "$folder/merged" omnispace-tiny
# And once in 4 bits, as on the graphics card of Google Colab
"$python" -u training/train.py tune $sample /tmp/four --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 2 --passes 1 --together 1 --four-bit
