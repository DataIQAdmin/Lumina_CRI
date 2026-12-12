#!/bin/sh
# Start Ollama, make sure the model is downloaded (only the first time: it stays on the disk), then keep running.
set -e
ollama serve &
SERVER=$!
until ollama list >/dev/null 2>&1; do sleep 1; done
ollama pull "${MODEL:-qwen2.5:7b}"
wait "$SERVER"
