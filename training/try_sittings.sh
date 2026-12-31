#!/bin/bash
# A training of the plan model that is spread over two computers, without a graphics card. For the test runs on GitHub.
# In the first sitting the computer is lost in the middle of the training: everything is killed at once. The second one is another computer that has only the folder
# that was kept, like a new session in Google Colab with Google Drive.
# $1: 1 or 2, $2: a folder that the container "ollama" sees, $3: the Python of the training, $4: the folder that is kept
set -e
sitting=$1; folder=$2; python=$3; kept=$4
run="python training/on_a_card.py $folder --trainer $python --plans qwen3-vl:2b-instruct --drawings 10 --questions 2 --together 1 --minutes 14 --reward-minutes 0 --keep $kept"
[ "$sitting" = 1 ] || { ls -laR "$kept"; $run --ollama "docker exec ollama ollama" 2>&1 | tee /tmp/second.txt; grep -q "GOES ON" /tmp/second.txt; grep -q "goes on after step" /tmp/second.txt; grep -q "exam-today: done before" /tmp/second.txt; cat "$folder/result.md"; exit 0; }
setsid $run --ollama "docker exec ollama ollama" &
for _ in $(seq 400); do sleep 5; [ -e "$kept/going_on.pt.place" ] && break; kill -0 $! 2>/dev/null || { echo "It ended before anything was kept"; exit 1; }; done
kill -9 -- -$!; pkill -9 -f training/train_plans.py || true
echo "The computer is gone"; ls -laR "$kept"
