# Hugging Face Studio

English · [Deutsch](docs/README.de.md) · [Türkçe](docs/README.tr.md) · [简体中文](docs/README.zh-CN.md) · [Español](docs/README.es.md) · [Français](docs/README.fr.md) · [Português (Brasil)](docs/README.pt-BR.md) · [日本語](docs/README.ja.md) · [한국어](docs/README.ko.md) · [Русский](docs/README.ru.md) · [العربية](docs/README.ar.md) · [हिन्दी](docs/README.hi.md)

**Say what you want. Your computer makes it.**

A smart model (Claude, GPT or Gemini) plans the work and writes the prompts. Small open models from Hugging Face,
chosen to fit your hardware, do it on your own machine. Once installed, everything happens in the app.

![The Explore page with ready-made flows](docs/images/explore.png)

- **Make:** images, video, music, voice-overs, 3D models
- **Understand:** photos, recordings, documents, tables
- **Combine:** draw it, cut it out, make it 3D, all in one sentence
- **Explore:** 50+ ready-made flows you start with one click, and every public model on Hugging Face
- **Share the work:** other computers on your network help, and Claude can send work to the app

*This is an independent community project. It is not affiliated with or endorsed by Hugging Face.*

## Demo

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

"Thunder Rider" ([MP3](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3), 2 minutes) was made from these two sentences:

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

The smart model wrote the lyrics and the music prompt. [Runware/acestep-v15-turbo-diffusers](https://huggingface.co/Runware/acestep-v15-turbo-diffusers) composed
and sang it on an Apple M3 with 16 GB in about 70 seconds, after the model was downloaded. The song is AI-generated.

<details>
<summary>Music prompt and lyrics</summary>

80s heavy metal, classic heavy metal, crunchy distorted electric guitar riffs, palm-muted rhythm guitar, pounding drums, double kick, driving bass, gritty high-pitched male vocals, powerful screams, huge anthemic catchy chorus with gang vocals, screaming shredding guitar solo, energetic, dark, epic, stadium reverb, 150 bpm

[intro]  
  
[verse]  
Black clouds rolling on the midnight sky  
Engine screaming as the miles go by  
Lightning cracks across the broken road  
No turning back, I ride alone  
  
[verse]  
Rain like bullets on my leather and steel  
Wind is howling but I grip the wheel  
The thunder calls me, I hear my name  
Heart of iron in a world of flame  
  
[chorus]  
Thunder rider, ride the storm tonight  
Thunder rider, burning through the night  
No fear, no chains, no end in sight  
Thunder rider, ride the storm tonight  
  
[verse]  
Headlight cutting through the wall of rain  
Steel and fire running in my veins  
The darkness chases but it can't keep up  
I was born to ride, I will never stop  
  
[chorus]  
Thunder rider, ride the storm tonight  
Thunder rider, burning through the night  
No fear, no chains, no end in sight  
Thunder rider, ride the storm tonight  
  
[guitar solo]  
  
[chorus]  
Thunder rider, ride the storm tonight  
Thunder rider, burning through the night  
No fear, no chains, no end in sight  
Thunder rider, ride the storm tonight  
  
[outro]  
Ride the storm  
Ride the storm tonight

</details>

## Install

You need Python 3.11 to 3.14, Git and an internet connection, on macOS or Windows. Linux should work too.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

The installer creates `.venv` and picks the CUDA build of PyTorch when it finds an NVIDIA GPU. Apple Silicon uses
Metal. Other machines run on the CPU, which is slow.

## First steps

1. Open **Settings** and connect an account: sign in with the browser (Claude Console, ChatGPT, OpenRouter) or use an
   API key (Gemini, or any of the others). The provider may charge for usage.
2. Write what you want under **Create**, or pick an example under **Explore**.
3. Press **Start**. The models it needs download by themselves the first time.
4. Watch it live under **Processes** and save the result.

![A finished run: the plan, three steps on three computers, and the live journal](docs/images/process.png)

## The pages

- **Create**: type what you want or dictate it, attach files, pick the smart model and a knowledge base. Dictation is the
  one built into macOS or Windows.
- **Explore**: flows for every Hugging Face task category, with time and download estimates. Write your own in plain
  words; the smart model turns it into steps.
- **Hugging Face**: search every public model and see what runs on your computer.
- **Processes**: every run as a live graph. The *Live* tab shows what happens as it happens: a summary of the smart model's
  thinking, its plan, downloads, results and errors. Click an entry to open it.
- **Personas**: voices and characters. Only clone voices you have permission for.
- **Knowledge**: who you are, rules that always apply and reference files. Keep one per company or project.
- **Data sets**: real pictures and sounds to work with.
- **Models**: the standard model for each job.
- **Storage**: see what takes up space and clean up.
- **Tokens**: what the smart model used, by day, run, model and purpose. Costs are estimates at list prices.
- **System**: live load of graphics card, processor and memory.
- **Computers**: the computers that help this one.

The switch at the bottom of the menu chooses between **Simple** and **Advanced**. The simple view hides Models, Storage,
Tokens and System, and leaves prompts, token counts and log lines out of the live journal.

## All of Hugging Face

![Search results with memory needs](docs/images/hugging-face.png)

The **Hugging Face** page estimates the memory a model needs from its parameter count and precision. Before the first use
it measures the actual files. Turn off *Only what runs here* to see the rest and why they do not run: too large, gated, own
code, no safetensors weights, or no engine for them in this app yet.

**I'm feeling lucky** draws a random model that fits and lets the smart model make something with it.

![A random model that fits this computer](docs/images/lucky.png)

## Several computers

![The computer in the middle hands out work to two others](docs/images/cluster.png)

One computer thinks and hands out the work; others on the same network do steps for it.

1. Install the app on the other computer, open **Computers** and turn on *Let this computer help others*. Allow the
   connection if the firewall asks. Both computers need the same version of the app.
2. On the first computer, enter the code shown there. It works once.

The helper downloads the model it needs, runs the step and sends back the result and its log. By default each step goes to
whoever finishes it first. You can also give a kind of work to one computer, name a computer in your request, or interrupt
a step and start it again somewhere else. The Advanced view lists which model runs on which computer.

A helper without a screen can run `python -m hugging_face_studio.cluster`, which prints the code. Connections use TCP port
47800, are encrypted, and are accepted from local addresses only.

## Use it from Claude

The app can act as an [MCP](https://modelcontextprotocol.io) server: Claude plans the steps and your local models do them.
Under **Settings > Connect to Claude**, add it to Claude Desktop or copy the command for Claude Code. Keep the app open
while you use it. The connection is off until you turn it on.

## How it works

```
request ──► smart model (cloud) ──► plan: steps and prompts
                 ▲                          │
   hardware + standard models               ▼
                 │                 download ► run locally ► image / video / sound / 3D / text
                 └──── when needed: look at the result, continue or fix
```

There is **one standard model per job**, so the same request always meets the same workers. Change it under **Models**
and it stays changed. Name another model in your request and that one may be used too.

Models are found by parameter count, then every part is measured from its safetensors files, because the parameter count
covers only the main network. Only public models that fit your machine and use a known pipeline are offered. On NVIDIA
cards, models that exceed the video memory can still run by offloading to RAM, more slowly. Pickle files and custom
repository code are never loaded.

## Storage

Models are plain folders under `models/` in the app folder, results are under `outputs/`. Set `HUGGING_FACE_STUDIO_HOME` to move
both. The **Storage** page selects models by the time they were last used, shows how much space you get back, and
deletes them. Automatic cleanup is off until you enable it.

## Privacy

The smart model you connect receives your request, a hardware summary, the model list, the knowledge base you selected,
text from attached documents, the columns and first rows of attached tables, labels and transcripts. Small previews of
pictures and videos are sent too, unless you turn that off in Settings. Full media files and the local models stay on
your own computers. Keys are kept in the macOS Keychain or Windows Credential Manager.

A connected helper receives the files and prompts of the steps it runs. While the connection to Claude is on, Claude can
read results, see small previews unless you turned those off, and use files you name.

## Community flows

There is no server. The list is one Markdown file, [COMMUNITY.md](src/hugging_face_studio/COMMUNITY.md): entries higher in
the file are shown first. *Share* on a flow copies its entry and opens the file in GitHub's editor, which makes a pull
request. Enter `burakerenel/hugging-face-studio` under Settings to receive updates; without it the bundled list is used.

## Status

Early version, tested on an Apple M3 with 16 GB. Installing and starting the app also work on
Windows 11 with an NVIDIA GTX 1650 Ti (4 GB), where the installer picked the CUDA build of PyTorch. Making things on
Windows and NVIDIA GPUs has not been tested yet; reports are welcome. Work across computers has so far been tested between separate processes on one Mac only. The interface is in English and Turkish.

## Development

```bash
.venv/bin/pip install -e ".[local,dev]"
.venv/bin/ruff check . && .venv/bin/pytest
```

| File | Role |
|---|---|
| `hub.py`, `brands.py` | Finds and measures models; known publishers |
| `atlas.py`, `hubpage.py` | Search across all of Hugging Face, and the lucky draw |
| `pipelines.py`, `engines.py`, `engines_more.py`, `engines_open.py` | How each model family runs. Add new ones here |
| `tools.py`, `labs.py` | Built-in tools: video, sound, tables, graphs, learning |
| `planner.py`, `providers.py`, `usage.py` | Prompts and plan checks; provider clients; token log |
| `runs.py`, `runner.py`, `worker.py` | Runs, steps and the processes they run in |
| `cluster.py`, `peers.py`, `computers.py`, `clustermap.py` | Helper computers: server, client, page and map |
| `bridge.py`, `mcp_server.py`, `connect_claude.py` | Use from Claude over MCP |
| `recipes.py`, `flows.py`, `categories.py` | Examples, own and community flows, task categories |
| `gui.py`, `console.py`, `explore.py`, `insight.py`, `live.py`, `widgets.py`, `theme.py` | Interface |

## License

[Apache-2.0](LICENSE). Models have their own licenses; check them before you use the results.
