# Hugging Face Studio

English · [Deutsch](docs/README.de.md) · [Türkçe](docs/README.tr.md) · [简体中文](docs/README.zh-CN.md) · [Español](docs/README.es.md) · [Français](docs/README.fr.md) · [Português (Brasil)](docs/README.pt-BR.md) · [日本語](docs/README.ja.md) · [한국어](docs/README.ko.md) · [Русский](docs/README.ru.md) · [العربية](docs/README.ar.md) · [हिन्दी](docs/README.hi.md)

**Say what you want. Your computer makes it.**

A smart model (Claude, GPT, Gemini, Grok, GLM or your own in Ollama) plans the work and writes the prompts. Small open models from Hugging Face,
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

### macOS app (Apple Silicon)

Download `Hugging-Face-Studio-<version>-macOS-arm64.dmg` from the
[latest release](https://github.com/burakerenel/hugging-face-studio/releases/latest), open it and drag the app into
Applications. The first start opens a Terminal window that installs PyTorch and the other libraries (a few GB, a few
minutes) into `~/Library/Application Support/Hugging Face Studio/source`; the app opens when it is done. Models and
results are kept in that folder. Later versions come through the update button in the app; a newer download of the
disk image keeps opening the installation that is already there.

The app is not signed with an Apple Developer certificate, so macOS stops the first start with a warning that it
cannot check the app. To open it anyway:

- macOS 15 and later: try to open the app once, then open **System Settings > Privacy & Security**, scroll down and
  click **Open Anyway** next to the message about Hugging Face Studio.
- macOS 14 and earlier: Control-click (or right-click) the app in Applications, choose **Open**, then **Open** again.
- Or in Terminal: `xattr -dr com.apple.quarantine "/Applications/Hugging Face Studio.app"`

The update button works for this installation too. It uses Git: on a Mac without it, macOS offers to install the
Command Line Tools the first time, and the update can be started again after that.

To build the disk image yourself: `pip install PySide6 && python scripts/build_dmg.py`

### From source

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
   API key (Gemini, Grok, Z.ai and others). *Add another service* lists the OpenAI-compatible services from the catalog
   that OpenCode uses, [models.dev](https://models.dev). The provider may charge for usage.
   Ollama and LM Studio need no account: the planning then happens on your own computer too. Take a large model; small
   ones often fail at planning.
2. Write what you want under **Create**, or pick an example under **Explore**.
3. Press **Start**. The models it needs download by themselves the first time.
4. Watch it live under **Processes**. **Save as** offers the formats that suit the result, such as MP3, FLAC or M4A for
   a song.

![A finished run: the plan, three steps on three computers, and the live journal](docs/images/process.png)

## The pages

- **Create**: type what you want or dictate it, attach files, pick the smart model and a knowledge base. Dictation is the
  one built into macOS or Windows. Under the text you can pick a flow to follow and the computer that does the work.
  Finished work becomes a **favorite**: the same tasks with the same models, for something new.
  **Models** is empty at first: the smart model picks one for each job on the spot. Pick one yourself and that job uses
  only yours. Name a model in the request ("use suno/bark") and the smart model tries to use it; if this app cannot run
  it, it says so and makes nothing.
- **Series**: write an idea, get a story in episodes, and make them one by one or all in a row. The characters and the
  look stay the same, and every episode opens with the last frame of the one before it. Join them into one video.
- **Change a model afterwards**: press the arrows on a box of a finished or stopped run, pick another model and run it
  again. Only that step and what depends on it is made anew, and the choice can be remembered for next time.
- **Explore**: flows for every Hugging Face task category, with time and download estimates. Write your own in plain
  words; the smart model turns it into steps.
- **Hugging Face**: search every public model and see what runs on your computer. Filter by task and language.
- **Processes**: every run as a live graph. Zoom with the buttons, with Ctrl/⌘ and the wheel or by pinching, and drag the
  empty area to move around; long runs shrink to fit. The *Live* tab shows what happens as it happens: a summary of the smart model's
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
47800 and are encrypted. Only local addresses and [Tailscale](https://tailscale.com) (100.64.0.0/10) are answered.

When other computers are connected, the plan is shown **before the work starts**: who does what, how long it takes, and why
a computer cannot do a step, for example because the model needs more memory than its graphics card has. You can give
each step to another computer there.

### Renting out a computer

A computer with a public address, such as a server, can work for other people. Turn on *Rent this computer out* under
**Computers**, or use the command line:

```bash
python -m hugging_face_studio.cluster prices --hour 0.5 --million-io 0.2 --gigabyte 0.05 --thousand-tokens 0.01
python -m hugging_face_studio.cluster add Ada --credit 10 --address 203.0.113.5   # prints the key, once
python -m hugging_face_studio.cluster --public                                    # starts the server
python -m hugging_face_studio.cluster users                                       # use, cost and credit of everybody
```

The user pastes the key on their **Computers** page. You see for each user the computing time, disk operations (IOPS) and
what they cost, traffic, tokens, what was paid per 1,000 tokens, and the credit left. Without credit, work stops. The user
sees their own credit, and a price before work starts.

- Credit is a number. Payments happen outside the app.
- Give keys only to people you trust: their files are opened on your computer, and you can see what they send. Run it
  under an account of its own or in a virtual machine, open only TCP port 47800, and keep the app up to date.
- Users can send work, nothing else. They see no other users, files or addresses.
- macOS does not tell disk operations, so they cost nothing there. Tokens are counted for language models.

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

Pictures follow the hardware. Where it runs well, [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo)
draws them: about 28 GB of memory in 16-bit, so a Mac with 48 GB or more, or an NVIDIA card with 16 GB or more.
[Qwen-Image](https://huggingface.co/Qwen/Qwen-Image), best at text in pictures, needs about 65 GB in 16-bit. Where the
16-bit weights do not fit, a quantized transformer in GGUF format is used instead: Z-Image Turbo at 8 bits on a 32 GB
Mac or a 12 GB card, Qwen-Image at 4 bits on a 64 GB Mac or a 24 GB card and at 8 bits on a 32 GB card. Smaller
machines keep DreamShaper. Both large models and their [GGUF files](https://huggingface.co/unsloth) are Apache-2.0.

Models are found by parameter count, then every part is measured from its safetensors files, because the parameter count
covers only the main network. Only public models that fit your machine and use a known pipeline are offered. On NVIDIA
cards, models that exceed the video memory can still run by offloading to RAM, more slowly. Pickle files and custom
repository code are never loaded.

## It learns from finished work

When the same request comes again, the plan that worked is used once more: no smart model, no tokens. If it fails this
time, the smart model takes over. For new requests the smart model is told which models failed on this computer before and
what helped. All of this stays in `experience.json` on your computer and can be turned off or deleted in Settings.

**Share your experience** in Settings writes a report of models, errors, what helped and speed, shows it to you and opens
it as an issue on GitHub. Nothing is sent by itself. It contains no requests, file names or computer names.

## Updates

The app looks for a new [release](https://github.com/burakerenel/hugging-face-studio/releases) twice a day and shows a button
at the bottom. One click closes the app, updates it and opens it again. If installing fails it goes back to the version
before. Your files and settings stay, and a folder with changes of your own is left alone. This needs an installation made
with Git. The check can be turned off in Settings.

For maintainers: raise `__version__` in `src/hugging_face_studio/__init__.py`, push, and publish a release on GitHub with
the matching tag, such as `v0.2.0`. Pushing the tag also runs the **Build macOS DMG** workflow, which attaches the
disk image to that release. For a release that already exists, run the workflow by hand with its tag.

## Storage

Models are plain folders under `models/` in the app folder, results are under `outputs/`. Set `HUGGING_FACE_STUDIO_HOME` to move
both. The **Storage** page selects models by the time they were last used, shows how much space you get back, and
deletes them. Automatic cleanup is off until you enable it.

## Privacy

The smart model you connect receives your request, a hardware summary, the model list, the knowledge base you selected,
text from attached documents, the columns and first rows of attached tables, labels and transcripts. Small previews of
pictures and videos are sent too, unless you turn that off in Settings. Full media files and the local models stay on
your own computers. Keys and the optional Hugging Face token, which only downloads use, are kept in the macOS Keychain
or Windows Credential Manager.

A connected helper receives the files and prompts of the steps it runs. The owner of a rented computer can read them. While the connection to Claude is on, Claude can
read results, see small previews unless you turned those off, and use files you name.

## Community flows

There is no server. The list is one Markdown file, [COMMUNITY.md](src/hugging_face_studio/COMMUNITY.md): entries higher in
the file are shown first. *Share* on a flow copies its entry and opens the file in GitHub's editor, which makes a pull
request. Enter `burakerenel/hugging-face-studio` under Settings to receive updates; without it the bundled list is used.

## Status

Early version, developed on an Apple M3 with 16 GB. Installing and starting the app also work on Windows 11 with an NVIDIA
GTX 1650 Ti (4 GB), where the installer picked the CUDA build of PyTorch. Making things on Windows and NVIDIA GPUs has
hardly been tested; reports are welcome. Renting out has been tested between separate processes on one Mac, not on a
server on the internet. The services besides Claude, GPT, Gemini and OpenRouter have been tested against a stand-in, not
with real accounts. The interface is in English and Turkish.

## Development

```bash
.venv/bin/pip install -e ".[local,dev]"
.venv/bin/ruff check . && .venv/bin/pytest
```

| File | Role |
|---|---|
| `hub.py`, `brands.py` | Finds and measures models; known publishers |
| `series.py`, `seriespage.py` | Series: episodes that go on where the last one ended |
| `redo.py` | Run an earlier pipeline again with other models |
| `atlas.py`, `hubpage.py` | Search across all of Hugging Face, and the lucky draw |
| `pipelines.py`, `engines.py`, `engines_more.py`, `engines_open.py` | How each model family runs. Add new ones here |
| `tools.py`, `labs.py` | Built-in tools: video, sound, tables, graphs, learning |
| `planner.py`, `providers.py`, `compatible.py`, `usage.py` | Prompts and plan checks; provider clients; token log |
| `experience.py`, `favorites.py`, `flowpicker.py` | Learned plans and lessons; favorites and how they are picked |
| `preview.py`, `export.py`, `update.py`, `identity.py` | Plan before the start; formats; updates from GitHub; name and icon of the app |
| `runs.py`, `runner.py`, `worker.py` | Runs, steps and the processes they run in |
| `cluster.py`, `peers.py`, `computers.py`, `clustermap.py` | Helper computers: server, client, page and map |
| `rent.py`, `rentcard.py` | Renting out: keys, prices, credit and ledger |
| `bridge.py`, `mcp_server.py`, `connect_claude.py` | Use from Claude over MCP |
| `recipes.py`, `flows.py`, `categories.py` | Examples, own and community flows, task categories |
| `gui.py`, `console.py`, `explore.py`, `insight.py`, `live.py`, `widgets.py`, `theme.py` | Interface |

## License

[Apache-2.0](LICENSE). Models have their own licenses; check them before you use the results.
