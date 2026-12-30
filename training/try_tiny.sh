#!/bin/bash
# The way from examples to a model in Ollama, with a tiny model and without a graphics card: does every step work, do both sides put the
# same conversation before the model, and does Ollama answer in the way that was learned? For the test runs on GitHub.
# $1: a folder that the container "ollama" sees, $2: the Python of the training
set -e
folder=$1; python=$2; sample=training/sample.jsonl
"$python" training/same_words.py $sample --base Qwen/Qwen3-4B-Instruct-2507 --model qwen3:4b-instruct --most 3
"$python" -u training/train.py tune $sample "$folder" --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 12 --passes 6 --rate 3e-4 --together 2
"$python" training/train.py merge "$folder"
date; bash training/build_quantizer.sh /tmp/llama.cpp > /tmp/build.txt 2>&1 || { tail -30 /tmp/build.txt; exit 1; }; date
"$python" training/to_ollama.py "$folder" --like qwen3:0.6b --name omnispace-tiny --ollama "docker exec ollama ollama" --llama-cpp /tmp/llama.cpp > /tmp/ollama.txt 2>&1 || { tail -30 /tmp/ollama.txt; exit 1; }; tail -25 /tmp/ollama.txt
"$python" training/same_answers.py $sample "$folder/merged" omnispace-tiny
# The second part, with rewards and penalties. What it makes has to fit into the same way
"$python" -u training/rewards.py words training/sample_pairs.jsonl "$folder" --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 8 --together 2 --rate 2e-4
[ -d "$folder/rewarded/addition" ] && "$python" training/train.py merge "$folder/rewarded" && ls -la "$folder/rewarded/merged" | head -5
# And once in 4 bits, as on the graphics card of Google Colab
"$python" -u training/train.py tune $sample /tmp/four --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 2 --passes 1 --together 1 --four-bit
# Some of the real examples. They are longer, so a computer without a graphics card gets too few steps for the tiny model to learn anything from them: only that they can be read
head -24 training/examples.jsonl > /tmp/some.jsonl
"$python" training/same_words.py /tmp/some.jsonl --base Qwen/Qwen3-4B-Instruct-2507 --model qwen3:4b-instruct --most 3
"$python" -u training/train.py tune /tmp/some.jsonl /tmp/real --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 4 --passes 1 --together 1
head -24 training/pairs.jsonl > /tmp/some_pairs.jsonl
"$python" -u training/rewards.py words /tmp/some_pairs.jsonl /tmp/real --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 4 --together 1
