#!/bin/bash
# The way from examples to a model in Ollama, with a tiny model and without a graphics card: does every step work, do both sides put the
# same conversation before the model, and does Ollama answer in the way that was learned? For the test runs on GitHub.
# $1: a folder that the container "ollama" sees, $2: the Python of the training
set -e
folder=$1; python=$2; sample=training/sample.jsonl
git clone -q --depth 1 https://github.com/ggml-org/llama.cpp /tmp/llama.cpp
"$python" training/same_words.py $sample --base Qwen/Qwen3-4B-Instruct-2507 --model qwen3:4b-instruct --most 3
"$python" -u training/train.py tune $sample "$folder" --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 12 --passes 6 --rate 3e-4 --together 4
"$python" training/to_ollama.py "$folder" --like qwen3:0.6b --name omnispace-tiny --ollama "docker exec ollama ollama" --converter /tmp/llama.cpp
"$python" training/same_answers.py $sample qwen3:0.6b omnispace-tiny
