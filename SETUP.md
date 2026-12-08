# BMO on an Arduino Uno Q: full setup guide

This takes you from a new Uno Q and a laptop to a working BMO: a small LLM on the Q that takes typed commands over MQTT,
a phone web app that is BMO's face and voice, and a camera that greets people.

**What you need:** Arduino Uno Q, USB-C power supply, a USB hub with a PD port and a USB webcam (optional, for person detection),
a Wi-Fi network both the Q and your laptop can join, an Android phone with Chrome (or any phone browser), and a laptop with Python 3.

**Words used below**
- **Laptop** = your computer. Commands marked `[laptop]` run there (Windows PowerShell shown, macOS/Linux work with small changes).
- **Q** = the Uno Q, reached over SSH. Commands marked `[Q]` run there. The prompt looks like `arduino@<name>:~$`.
- If a command says "command not found" or "not recognized", you are probably in the wrong one. `bash`, `free`, `pgrep` belong on the Q; `scp`, `ssh`, `python tools\...` belong on the laptop.
- Replace `<Q_IP>` with the Q's IP address and `<name>` with your own short name, lower case (for example `victor`). The name is your MQTT topic prefix.

---

## Part 1: Get the Q running

1. **First boot.** Power the Q from its USB-C port and set it up with Arduino App Lab (https://www.arduino.cc/en/software, "Arduino App Lab"):
   connect over USB-C, give the board a name, a password for the `arduino` user, and your Wi-Fi. (The screens change between App Lab versions; follow the on-screen steps.)
2. **Find the Q's IP address.** In App Lab it is shown for the board, or look in your router's device list, or run `arp -a` on the laptop.
   The IP comes from DHCP and can change after a reboot. School or campus Wi-Fi often blocks device-to-device traffic: if the laptop cannot reach the Q, use a phone hotspot for both.
3. **Check SSH works** `[laptop]`:
   ```
   ssh arduino@<Q_IP>
   ```
   Type the password. You should now see `arduino@...:~$`. Type `exit` to come back. You will open this connection several times.

## Part 2: Install what BMO needs (once)

Everything lives in your home folder on the Q. Open one SSH session `[Q]` and paste each block.

### 2a. Python environment
```
mkdir -p ~/bmo ~/llm/models
cd ~/bmo
python3 -m venv venv || { sudo apt update && sudo apt install -y python3-venv && python3 -m venv venv; }
```
The project files come in step 3. Install the Python packages after you have copied `requirements.txt` (step 3b).

### 2b. The LLM runtime (llama.cpp) and the model
The Q has no compiler in its app container, so use the prebuilt llama.cpp program from the llama.cpp GitHub releases.
```
cd ~/llm
wget https://github.com/ggml-org/llama.cpp/releases/download/b13000/llama-b13000-bin-ubuntu-arm64.tar.gz
tar xzf llama-b13000-bin-ubuntu-arm64.tar.gz
ls ~/llm/llama-b13000/llama-server
```
The last line should print the path. If the download says "404", open https://github.com/ggml-org/llama.cpp/releases, pick a release, copy the link of the file named `llama-<version>-bin-ubuntu-arm64.tar.gz`,
and use it instead (then change the folder name in `q/start_llm.sh`, `DIR=...`, to match).

Download the model (Qwen2.5 1.5B Instruct, 4-bit, about 1 GB):
```
cd ~/llm/models
wget https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf
ls -lh
```
Keep models in the home folder. The Q's root disk is small (about 2.7 GB free); `/home/arduino` has about 13 GB.

### 2c. Camera person-detection model (optional)
```
mkdir -p ~/bmo/models && cd ~/bmo/models
curl -L -O https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/deploy.prototxt
curl -L -O https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/mobilenet_iter_73000.caffemodel
```
If you skip this, BMO still works and just prints `person detection disabled`.

## Part 3: Copy BMO onto the Q

### 3a. Get the project on your laptop
```
git clone https://github.com/Vanavi01/bmo-uno-q.git
cd bmo-uno-q
```
(Or your own copy of it.) All laptop commands below run from this folder.

### 3b. Copy the files `[laptop]`
Windows PowerShell blocks `.ps1` scripts by default, so run the helper like this:
```
powershell -ExecutionPolicy Bypass -File .\tools\deploy_to_q.ps1 -Ip <Q_IP>
```
Or copy by hand (works on any system):
```
scp q/main.py q/camera_feed.py q/llm_common.py q/persona.json q/quotes.json q/requirements.txt q/start_llm.sh q/start_bmo.sh arduino@<Q_IP>:~/bmo/
```
Then in an SSH session `[Q]`:
```
sed -i 's/\r$//' ~/bmo/start_llm.sh ~/bmo/start_bmo.sh
cd ~/bmo && ./venv/bin/pip install -r requirements.txt
```
Run the copy again every time you change a file in `q/`.

### 3c. The webcam (skip if you have none)
The Q must be the USB **host**, with the camera on a powered hub:
- Camera in a hub USB-A port. Q's USB-C port to the hub's host-facing USB-C port. 5 V supply into the hub's PD port.
- Do **not** plug the laptop into the Q's USB-C while the hub is attached: use Wi-Fi/SSH instead.
- After **every Q reboot**, force host mode `[Q]`, then check the camera shows up:
  ```
  echo host | sudo tee /sys/kernel/debug/usb/4e00000.usb/mode
  ls /dev/video*
  ```
  You should see `/dev/video0`. (`q/usb-host-mode.service` is meant to do this automatically at boot, but it is untested. Use the manual command until you have tried it.)

## Part 4: Run BMO: three terminals

You need three windows. **Start them in this order.**

| Terminal | Where | Prompt | Job |
|---|---|---|---|
| **B** | SSH to the Q | `arduino@...:~$` | the LLM server. Leave it running |
| **C** | SSH to the Q | `arduino@...:~$` | BMO itself (also runs the camera). Leave it running |
| **A** | your laptop | `PS C:\...>` | send test commands |

**Terminal B** `[laptop]` then `[Q]`:
```
ssh arduino@<Q_IP>
bash ~/bmo/start_llm.sh
```
Wait until it prints `server is listening` (30 to 60 s, longer after a reboot). A `503` from anything means "still loading the model".

**Terminal C** `[laptop]` then `[Q]`:
```
ssh arduino@<Q_IP>
BMO_NAME=<name> bash ~/bmo/start_bmo.sh
```
It stops any old copy of BMO, waits for the LLM server, then starts. You should see:
```
LLM server is up.
BMO eyes is live:  http://<Q_IP>:8090/?k=<key>     <- the camera view (open that exact link; the key keeps others out)
connected: Success
```
For testing greetings with a short cooldown: `BMO_PERSON_COOLDOWN=20 BMO_NAME=<name> bash ~/bmo/start_bmo.sh`.
Without a camera: `BMO_PERSON=0 BMO_NAME=<name> bash ~/bmo/start_bmo.sh`.

**Terminal A** `[laptop]`, in the project folder (install the one Python package once: `pip install paho-mqtt`):
```
python tools/mqtt_test.py <name> "/status" 20
python tools/mqtt_test.py <name> "remind me to stretch in 1 minute and play something chill" 90
```
The arguments are: your name, the command (use `"-"` to only listen), and how many seconds to listen. Replies print as they arrive.
The first LLM answer after startup is slow (warm-up); later ones take a few seconds.

## Part 5: The phone app

The app is a web page in `docs/`, published with GitHub Pages (repo Settings, Pages, branch `main`, folder `/docs`).
Open `https://<github-user>.github.io/<repo>/` on the phone, type the same `<name>`, tap **Wake BMO** (this unlocks sound), and choose "Add to Home screen" to install it full screen.
- BMO's face follows the Q's state. Lines BMO "says" are spoken and shown as a caption.
- The status line at the bottom shows the app version. After you publish a new version, reload twice if the number did not change.
- Controls: text box, Mic button (Chrome on Android, https only), Arcade (Pong, Snake, Breakout, Tanks), Controller setup (Joy-Con calibration).

## Part 6: Things to try
```
python tools/mqtt_test.py <name> "/status" 20
python tools/mqtt_test.py <name> "/reminders" 20
python tools/mqtt_test.py <name> "i got a 100 on my test!" 60
python tools/mqtt_test.py <name> "give me an Ice King quote" 60
python tools/mqtt_test.py <name> "play something energetic" 60
python tools/mqtt_test.py <name> "type Hi on the LED matrix" 30
```
Walk in front of the camera: BMO says hello. Reminder alerts show on the phone; type `done` to dismiss.

---

## Troubleshooting

**`Connection refused` or `LLM parser not reachable` in terminal C.** The LLM server (terminal B) is not running yet. Start B first. `HTTP 503` = it is still loading the model: wait.

**`bash: ... No such file or directory` / `bash is not recognized`.**
Files not copied (redo 3b), or you are in a laptop PowerShell window instead of an SSH session on the Q. Check the prompt.

**"Running scripts is disabled on this system" (PowerShell).** Use the `-ExecutionPolicy Bypass -File` form in 3b, or copy with `scp`.

**Terminal C keeps printing `connected` / `disconnected`.** Two programs are using the same MQTT name, so the broker keeps kicking one off. On the Q:
```
pgrep -af "main.py|camera_feed.py"
pkill -f main.py
pkill -f camera_feed.py
sleep 2
BMO_NAME=<name> bash ~/bmo/start_bmo.sh
```
`start_bmo.sh` already does the kill step, so just re-running it usually fixes this. You should only ever see ONE `main.py`, and no `camera_feed.py` while BMO is running.
If it still flaps: `ping -c 3 test.mosquitto.org`; wait a few minutes (the public broker throttles); and make sure nobody else uses your `<name>`.
A single `disconnected: Unspecified error` followed by `connected: Success` is only a network blip.

**Phone does not speak.**
1. Tap **Wake BMO** after every page load (browsers block sound until you tap).
2. Raise the **media** volume (not just ring volume) and turn off silent mode.
3. Check the version line shows the newest version (see Part 5).
4. Type `/status` in the app. A line like `say #3: I'm just hanging out...` should appear in the log, and the caption should show the text. If it appears but there is no sound, it is the phone's voice or volume; open `voice_lab.html` to test voices. If it does not appear, BMO is not publishing: check terminal C for `reply:` lines.

**Camera not found.** Re-run the host-mode command in 3c, then `ls /dev/video*`. Check the hub wiring (Q upstream of the hub, supply in the PD port).

**`person detection disabled: model files missing`.** Do step 2c.

**`pip` fails installing OpenCV.** BMO needs OpenCV below version 5 (`opencv-python-headless<5`); `requirements.txt` already says so.

**Q IP changed.** Find it again (Part 1, step 2) and use the new address in every `ssh`/`scp` command.

**Memory check.** `free -h` on the Q with everything running: about 2.7 GiB should stay available.

## What each file does
| File | Job |
|---|---|
| `q/main.py` | BMO's brain: MQTT, command handling, reminders, scheduler, camera greeting |
| `q/llm_common.py` | skill schema, prompt, validation shared by BMO and the benchmark |
| `q/camera_feed.py` | webcam, person detection, live "decision view" page |
| `q/persona.json`, `q/quotes.json` | BMO's personality prompt, Adventure Time quote list |
| `q/start_llm.sh`, `q/start_bmo.sh` | start scripts for terminals B and C |
| `q/bench.py` | scores a model on the test commands (for the model comparison) |
| `tools/mqtt_test.py` | send a command and print replies (terminal A) |
| `tools/deploy_to_q.ps1` | copies the files to the Q |
| `docs/` | the phone web app and games (published with GitHub Pages) |

## MQTT topics (public test broker `test.mosquitto.org`)
- `ME193/q/<name>/cmd`: commands in (text)
- `<name>`: BMO's replies (text, for example `I am done`)
- `ME193/q/<name>/state`: retained JSON of BMO's state (face, mood, what it just said)
- `ME193/q/<name>/event`: events (`reminder_due`, `person_arrived`, game events from the phone)

The broker is public and unencrypted: anyone who guesses your topic can send commands, so do not put anything private in commands.
