#!/bin/bash
# The way from examples to a model in Ollama, with a tiny model and without a graphics card: does every step work, and do both sides
# put the same conversation before the model? For the test runs on GitHub. $1: a folder that the container "ollama" sees, $2: the Python of the training
set -e
folder=$1; python=$2; sample=training/sample.jsonl
"$python" training/same_words.py $sample --base Qwen/Qwen3-4B-Instruct-2507 --model qwen3:4b-instruct
"$python" training/train.py tune $sample "$folder" --base Qwen/Qwen3-0.6B --words-of Qwen/Qwen3-4B-Instruct-2507 --minutes 6 --passes 2 --rate 3e-4 --together 2
"$python" training/train.py merge "$folder"
ls -la "$folder/merged"
"$python" training/to_ollama.py "$folder" --like qwen3:0.6b --name omnispace-tiny --ollama "docker exec ollama ollama"
docker exec ollama ollama list
