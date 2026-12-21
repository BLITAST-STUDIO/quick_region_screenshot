# QuickShot 📸

![Python](https://img.shields.io/badge/Python-3.8%2B-blue?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)
![GitHub Stars](https://img.shields.io/github/stars/BLITAST-STUDIO/quick_region_screenshot?style=social)

**QuickShot** is a lightweight, hotkey-driven screenshot utility for Windows — built for developers and AI power users who need to capture, copy, and pin screen regions in an instant.

> Capture → Clipboard → Paste into ChatGPT / Gemini / Claude. Zero friction.

![QuickShot Demo](demo.png)

---

## ✨ Features

| Hotkey | Action |
|---|---|
| `Ctrl + Shift + A` | Draw a region and capture (saves as file + clipboard) |
| `Ctrl + Shift + S` | **Instant full-screen capture** of the monitor under your mouse cursor — zero clicks, zero overlay, so SaaS hover modals and tooltips stay visible even on multi-monitor setups |
| `Ctrl + Shift + Z` | **Pin a region** to screen as a floating overlay (multi-monitor aware) |
| `Ctrl + Shift + L` | Create a LINE/app-friendly PNG copy from the latest capture |
| `Ctrl + Shift + Q` | Quit QuickShot |

- 📁 **Auto-saves** to `Pictures\QuickShots\YYYY-MM-DD\`
- 📋 **Auto-copies** the image to clipboard (with lock retry) — just `Ctrl+V` to paste
- 🖼️ **PNG by default** — preserves small text when an image file is given to AI
- 🔁 **Compatibility copy**: make a real PNG copy for apps that reject WebP drag-and-drop
- 🔔 **Toast notification** on the captured monitor with clickable folder & share-copy links
- 📌 **Pin to screen** — keep a captured region floating on top while you type prompts (drag to move; right-click, double-click, or `Esc` to close)
- 📥 **Native Win32 system tray** — capture, open the save folder (or double-click the tray icon), clean up old dated folders, toggle **Start with Windows**, and auto-recover if Explorer restarts
- 🖥️ **High-DPI & Multi-monitor aware** — Per-Monitor DPI Aware V2 prevents coordinate drift on scaled displays, and single-instance lock prevents duplicate launches

---

## 🚀 Quick Start

### Requirements

- Windows 10 / 11
- Python 3.8+

### Installation

```bash
# 1. Clone the repository
git clone https://github.com/BLITAST-STUDIO/quick_region_screenshot.git
cd quick_region_screenshot

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run QuickShot
python quick_region_screenshot.py
```

The app starts silently in the notification area (system tray) and listens for hotkeys.

> 💡 **通常起動（推奨）**: `launch_quickshot.vbs`（画面フラッシュ一切なし）または `run_quickshot.bat` をダブルクリックしてください。ターミナルを表示せず、タスクバー右端の通知領域に常駐します。
>
> **Windows 自動起動**: 通知領域のアイコンを右クリック → **Windows起動時に自動起動** にチェックを入れるだけで ON / OFF できます（CLIからも `python quick_region_screenshot.py --autostart-on` / `--autostart-off` / `--status` で操作可能）。
>
> **問題調査**: `run_quickshot_debug.bat` を使ってください。エラーを表示したままにできます。

---

## ⚙️ Configuration

Open `quick_region_screenshot.py` and edit the settings block at the top:

```python
SAVE_FORMAT       = "PNG" # "PNG", "JPEG", "WEBP"
IMAGE_QUALITY     = 80    # 1–100 (for JPEG and WEBP)
SHARE_COPY_FORMAT = "PNG" # For apps that do not accept WebP files
TOAST_DURATION_MS = 4500  # Toast display time
CLEANUP_KEEP_DAYS = 30    # Old dated folders to delete from the tray menu
```

The notification-area icon provides capture actions, **Open save folder**,
**Clean old images**, and **Start with Windows**. Cleanup asks for confirmation,
keeps today's images, and only removes dated folders older than `CLEANUP_KEEP_DAYS`.

---

## 💡 Why QuickShot?

Most screenshot tools are designed for documentation — they open editors, add markup, or sync to the cloud.

QuickShot is designed for **speed and AI workflows**:

- No editing step. Capture → Clipboard → Paste.
- Instant cursor-monitor capture keeps hover tooltips and modals intact on multi-monitor setups.
- Pin a reference image on screen while writing a prompt.

---

## 🌱 Philosophy

> Coding feels like building a waterwheel.  
> Where ancient people turned rivers and winds into steady motion,  
> I turn flows of information and AI's knowledge into working tools.  
> QuickShot is my first waterwheel.

---

## 📄 License

MIT — free to use, modify, and distribute.
