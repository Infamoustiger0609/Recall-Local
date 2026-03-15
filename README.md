# 🔍 RecallLocal — Your Memory, On Your Machine

> *"Find any file you've ever seen — just describe it, screenshot it, or search it. 100% offline, 100% private."*

**Built by [Yash Verma](https://github.com/Infamoustiger0609)**

---

## What is RecallLocal?

RecallLocal is a lightweight, always-on desktop tool that lets you find forgotten files by describing what they looked like, what they contained, or by pasting a screenshot. It runs **completely offline** — no cloud, no subscriptions, no data ever leaves your machine.

Forgot where you saved that PDF with the blue table? Can't remember the filename of that invoice from last month? Just describe it or paste a screenshot — RecallLocal finds it instantly.

### ✨ Key Features

- 🔍 **Natural language search** — "smart meter report", "Yash Verma resume", "invoice with red header"
- 🖼️ **Image search** — paste a screenshot and find visually similar documents
- 📄 **Supports PDFs, DOCX, JPG, PNG** — indexes page by page
- ⚡ **Always-on background indexing** — new files are indexed automatically
- 🔒 **100% offline & private** — no internet, no cloud, no telemetry
- 🖥️ **System tray** — runs silently in the background
- ⌨️ **Global hotkey** — press `Ctrl+Shift+F` from anywhere to search

---

## 📋 System Requirements

| Component | Requirement |
|---|---|
| OS | Windows 10/11 or macOS 11+ |
| Python | 3.11 or 3.12 |
| RAM | 8 GB minimum, 16 GB recommended |
| Disk | ~5 GB free (for models + index) |
| GPU | Optional (NVIDIA CUDA or Apple Silicon MPS) |

---

## 🖥️ Step 1 — Install System Software

These are regular software installs on your PC — NOT Python packages.

### 1. Python 3.11 or 3.12
**Required.** The entire app runs on Python.

- Download: https://python.org/downloads
- **Windows:** Use the installer and ✅ check **"Add Python to PATH"**
- **macOS:** Use the installer or run `brew install python@3.12`
- Verify install: open terminal and run `python --version`

### 2. Git
**Required** to install some packages from source.

- **Windows:** https://git-scm.com/download/win
- **macOS:** Run `xcode-select --install` in Terminal (comes pre-installed)
- Verify: `git --version`

### 3. LibreOffice
**Required for DOCX (Word file) support.** Not needed if you only search PDFs and images.

- Download: https://libreoffice.org/download/download-libreoffice/
- Install to the **default location** — the app finds it automatically:
  - Windows: `C:\Program Files\LibreOffice\`
  - macOS: `/Applications/LibreOffice.app`

### 4. Visual C++ Build Tools *(Windows only)*
**Required on Windows.** Some Python packages compile C extensions during install.

- Download: https://visualstudio.microsoft.com/visual-cpp-build-tools/
- In the installer, select **"Desktop development with C++"**
- **macOS users:** Skip this — run `xcode-select --install` instead

### 5. Ollama *(Optional — for search explanations)*
Enables the AI to explain *why* a result matches ("matches blue table on page 2").

- Download: https://ollama.com/download
- After install, open terminal and run: `ollama pull qwen2.5vl:3b`
- The app works perfectly without this — it just won't show match explanations

### 6. CUDA Toolkit *(Optional — NVIDIA GPU only)*
Makes indexing and search significantly faster. CPU works fine without it.

- Download: https://developer.nvidia.com/cuda-downloads
- Get **CUDA 12.x**
- Only needed if you have an NVIDIA GPU

---

## ⚙️ Step 2 — Project Setup

### Clone or Download the Project

```bash
git clone https://github.com/Infamoustiger0609/recalllocal.git
cd recalllocal
```

Or download the ZIP from GitHub and extract it.

### Create a Virtual Environment

```bash
# Create venv
python -m venv venv

# Activate it
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1

# Windows (Command Prompt):
venv\Scripts\activate.bat

# macOS/Linux:
source venv/bin/activate
```

You should see `(venv)` at the start of your terminal line.

> ⚠️ **Windows PowerShell users:** If activation is blocked, run this once:
> ```powershell
> Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
> ```

### Install Python Packages

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

This installs all dependencies into your venv. Takes 5-15 minutes depending on internet speed.

> ⚠️ If `torch` fails or times out, install it separately:
> ```bash
> # CPU only (recommended for most users):
> python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
>
> # NVIDIA GPU:
> python -m pip install torch --index-url https://download.pytorch.org/whl/cu121
> ```

---

## 🚀 Step 3 — First Time Setup

Run the setup script **once** before first launch:

```bash
python install.py
```

This will:
1. Create `~/.recalllocal/` directory structure
2. Copy default configuration
3. Download AI embedding models (~1.5 GB — takes 5-15 minutes)
4. Run a health check

You should see at the end:
```
✅ RecallLocal can start.
✅ Setup complete! Run: python main.py
```

> ℹ️ Models download once and are cached permanently. No internet needed after this.

---

## ▶️ Step 4 — Run RecallLocal

```bash
python main.py
```

On first launch:
- Health check runs (all green = good to go)
- Models load into memory (~1-2 minutes on first run)
- System tray icon appears (magnifying glass 🔍 in taskbar)
- Background indexing starts automatically for your watched folders

**That's it!** RecallLocal is now running in the background.

---

## 🔍 How to Search

### Using the Hotkey (Recommended)
Press **`Ctrl+Shift+F`** from anywhere on your computer.

A floating search popup appears. You can:
- **Type** a description: `"smart meter report"`, `"invoice with table"`, `"Yash Verma"`
- **Paste a screenshot**: Press `Ctrl+V` inside the popup to paste an image from clipboard
- **Drop an image**: Drag and drop an image file into the drop zone
- Press **Enter** or click **Search**

### Using the Command Line
```bash
# Text search
python main.py --search "smart meter report"

# Image search
python main.py --search-image path/to/screenshot.png

# View index stats
python main.py --stats

# Reset and rebuild index
python main.py --reset
```

---

## ⚙️ Configuration

The config file is at: `~/.recalllocal/config.yaml`

- **Windows:** `C:\Users\YourName\.recalllocal\config.yaml`
- **macOS/Linux:** `~/.recalllocal/config.yaml`

Default configuration:
```yaml
watched_folders:
  - ~/Downloads
  - ~/Desktop
  - ~/Documents
hotkey: "<ctrl>+<shift>+f"
models:
  text: sentence-transformers/all-MiniLM-L6-v2
  image: byaldi/colpali-v1.2
  ocr: easyocr/en
db_path: ~/.recalllocal/db
```

### Adding Custom Folders
```yaml
watched_folders:
  - ~/Downloads
  - ~/Desktop
  - ~/Documents
  - C:\Users\YourName\Projects      # Windows example
  - /Users/YourName/Work            # macOS example
```

### Changing the Hotkey
```yaml
hotkey: "<ctrl>+<shift>+f"      # Default
hotkey: "<ctrl>+<alt>+space"    # Alternative
hotkey: "<ctrl>+<shift>+slash"  # Another option
```

---

## 🔧 System Tray Menu

Right-click the tray icon (🔍 in taskbar) for options:

| Option | Description |
|---|---|
| Open RecallLocal | Show the search popup |
| Reindex All Files | Rescan all watched folders from scratch |
| Pause Indexing | Temporarily stop background indexing |
| Settings | View config file location |
| Quit | Shut down RecallLocal |

---

## 🍎 macOS — Extra Permission Required

pynput (the hotkey library) requires Accessibility permission on macOS.

1. Go to **System Settings → Privacy & Security → Accessibility**
2. Click the **+** button
3. Add your **Terminal app** (or the RecallLocal app)
4. Restart RecallLocal

Without this, the global hotkey (`Ctrl+Shift+F`) will not work. You can still use the tray icon to open the popup.

---

## 🪟 Windows — Troubleshooting

**Hotkey not working?**
Run PowerShell as Administrator once to confirm it's a permissions issue:
```powershell
# Right-click PowerShell → "Run as Administrator"
cd "C:\path\to\recalllocal"
.\venv\Scripts\Activate.ps1
python main.py
```

**Packages installing to wrong location?**
Make sure venv is active (`(venv)` shows in terminal) and use:
```bash
python -m pip install -r requirements.txt
```
instead of just `pip install`.

**App freezing during indexing?**
Reduce watched folders to one small folder first. CPU-based AI indexing is RAM intensive. 
Edit `~/.recalllocal/config.yaml` and set just one folder with few files to test.

---

## 🚀 Run on Startup

### Windows (Task Scheduler)
1. Open **Task Scheduler** → Create Basic Task
2. Name: `RecallLocal`
3. Trigger: **When I log on**
4. Action: **Start a program**
5. Program: `C:\path\to\recalllocal\venv\Scripts\python.exe`
6. Arguments: `main.py`
7. Start in: `C:\path\to\recalllocal\`

### macOS (LaunchAgent)
Create `~/Library/LaunchAgents/com.recalllocal.plist`:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" 
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.recalllocal</string>
    <key>ProgramArguments</key>
    <array>
        <string>/path/to/recalllocal/venv/bin/python</string>
        <string>/path/to/recalllocal/main.py</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>WorkingDirectory</key>
    <string>/path/to/recalllocal</string>
</dict>
</plist>
```
Then run: `launchctl load ~/Library/LaunchAgents/com.recalllocal.plist`

---

## 📁 Project Structure

```
recalllocal/
├── main.py           # Entry point — starts all services
├── config.py         # Configuration loading and defaults
├── indexer.py        # File watcher and page extraction pipeline
├── embedder.py       # AI embedding (CLIP / ColQwen2)
├── retriever.py      # Vector search and result ranking
├── gui.py            # Floating search popup (Tkinter)
├── hotkey.py         # Global hotkey listener (pynput)
├── tray.py           # System tray icon (pystray)
├── install.py        # First-time setup script
├── config.yaml       # Default configuration template
├── requirements.txt  # Python dependencies
└── utils/
    ├── logger.py     # Rotating file logger
    ├── preview.py    # Thumbnail generation and caching
    └── health.py     # Dependency health checker
```

---

## 🔒 Privacy

RecallLocal is designed from the ground up to be **100% private**:

- ✅ All AI models run locally on your machine
- ✅ All embeddings are stored locally in `~/.recalllocal/`
- ✅ Zero internet calls after first model download
- ✅ No telemetry, no analytics, no cloud sync
- ✅ Your files never leave your computer
- ✅ Open source — audit every line of code

---

## 🐛 Known Limitations

- **DOCX search** requires LibreOffice installed
- **CPU-only mode** is slow for large folders (use GPU for best experience)
- **ColQwen2** (best vision model) requires NVIDIA GPU — falls back to CLIP on CPU
- **Python files, code, videos** not supported in MVP (coming soon)

---

## 🤝 Contributing

Pull requests welcome! If you find a bug or want a feature:

1. Fork the repo
2. Create a branch: `git checkout -b feature/your-feature`
3. Commit changes: `git commit -m "Add your feature"`
4. Push: `git push origin feature/your-feature`
5. Open a Pull Request

---

## 📄 License

MIT License — free to use, modify and distribute.

---

## 👨‍💻 Author

**Yash Verma**
- GitHub: [@Infamoustiger0609](https://github.com/Infamoustiger0609)

---

*RecallLocal — Because your memory shouldn't depend on perfect filenames.*
