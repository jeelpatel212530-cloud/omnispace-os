#!/bin/bash
# The way from drawn plans to a model in Ollama that sees, without a graphics card. For the test runs on GitHub.
# First the training with a tiny model that knows nothing, then the way into Ollama with a small real one whose addition changes nothing.
# $1: a folder that the container "ollama" sees, $2: the Python of the training. The usual python has the packages of the app
set -e
folder=$1; python=$2
python -m training.plan_examples /tmp/sheets --sheets 10
"$python" -u training/train_plans.py /tmp/sheets /tmp/tiny --base trl-internal-testing/tiny-Qwen3VLForConditionalGeneration --minutes 4 --together 2
"$python" training/train.py merge /tmp/tiny
python -m training.plan_examples /tmp/small_sheets --sheets 6 --seed 9 --together 4
"$python" -u training/rewards.py plans /tmp/small_sheets /tmp/tiny --minutes 3 --together 2
bash training/build_quantizer.sh /tmp/llama.cpp > /tmp/build.txt 2>&1 || { tail -30 /tmp/build.txt; exit 1; }
small=Qwen/Qwen3-VL-2B-Instruct
"$python" -u training/train_plans.py /tmp/sheets "$folder" --base $small --minutes 6 --together 1
"$python" training/train.py merge "$folder"
"$python" -u training/rewards.py plans /tmp/small_sheets "$folder" --minutes 12 --together 1 --rate 1e-4
"$python" training/to_ollama.py "$folder" --sees --tidy --like qwen3-vl:2b-instruct --name omnispace-sees-tiny --ollama "docker exec ollama ollama" --llama-cpp /tmp/llama.cpp > /tmp/ollama.txt 2>&1 || { tail -40 /tmp/ollama.txt; exit 1; }; tail -25 /tmp/ollama.txt
export LOCAL_LLM_URL=http://127.0.0.1:11434/v1
for m in qwen3-vl:2b-instruct omnispace-sees-tiny; do
  LOCAL_VISION_MODEL=$m python -m tests.plan_words_exam run "/tmp/$m.json" --drawings 3 --seed 3
  python -m tests.plan_words_exam show "/tmp/$m.json" | head -30
done
