#!/bin/bash
# Terminal B on the Q: the LLM server (llama.cpp). Leave it running; Ctrl+C stops it.
#   bash ~/bmo/start_llm.sh
DIR=~/llm/llama-b13000
MODEL=~/llm/models/qwen2.5-1.5b-instruct-q4_k_m.gguf
PORT=8089

[ -x "$DIR/llama-server" ] || { echo "ERROR: $DIR/llama-server not found"; exit 1; }
[ -f "$MODEL" ] || { echo "ERROR: model not found: $MODEL"; ls ~/llm/models; exit 1; }
if pgrep -f "llama-server.*--port $PORT" > /dev/null; then
  echo "A llama-server is already running on port $PORT:"; pgrep -af "llama-server"
  echo "Use it, or stop it first with:  pkill -f llama-server"; exit 1
fi
cd "$DIR" || exit 1
echo "Starting llama-server (loading the model takes ~30-60 s; wait for 'server is listening')"
exec ./llama-server -m "$MODEL" -c 4096 -t 4 -np 2 --host 127.0.0.1 --port $PORT
