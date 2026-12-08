#!/bin/bash
# Terminal C on the Q: BMO itself. Stops any old copy first (two copies = the connect/disconnect loop),
# waits for the LLM server, then starts BMO.
#   bash ~/bmo/start_bmo.sh
# Optional: BMO_PERSON_COOLDOWN=20 bash ~/bmo/start_bmo.sh   (greet again after 20 s, for testing)
export BMO_NAME="${BMO_NAME:-victor}"
cd ~/bmo || exit 1

pkill -f "[m]ain.py"; pkill -f "[c]amera_feed.py"; sleep 2
if pgrep -f "[m]ain.py" > /dev/null; then echo "ERROR: an old main.py will not stop:"; pgrep -af "[m]ain.py"; exit 1; fi

echo "Waiting for the LLM server on port 8089 (start it in the other terminal: bash ~/bmo/start_llm.sh)"
for i in $(seq 1 90); do      # up to 3 minutes: the first model load after a reboot is slow (503 = still loading)
  if ./venv/bin/python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8089/health', timeout=2)" 2>/dev/null; then
    echo "LLM server is up."; break
  fi
  [ "$i" = 90 ] && echo "WARNING: LLM server still not reachable. Starting BMO anyway; commands will fail until it is up."
  sleep 2
done

exec ./venv/bin/python main.py
