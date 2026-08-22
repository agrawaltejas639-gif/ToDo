# Goals — a minimal desktop todo widget for Windows

An always-available, keyboard-friendly todo widget that lives in your system
tray. Press `Ctrl+Shift+T` (or click the floating dot) and a sleek task list
slides in from a genie animation — capture a task in seconds and get back to
work.

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Platform](https://img.shields.io/badge/platform-Windows-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

## Features

- ⚡ **Quick capture** — type and hit Enter; the widget auto-hides when your mouse leaves
- 🗂️ **Multiple lists** — create, rename, delete, and move tasks between them
- 🔴🟡🟢 **Priorities** — right-click any task for high/med/low color stripes
- 📅 **Due dates** — Today / Tomorrow / custom, with overdue reminders and a tray tooltip
- 📝 **Notes & subtasks** — click a task to expand an inline detail panel
- 📊 **Stats panel** — completion rate, done today/this week, day streak 🔥
- ↩️ **Undo deletes** — 5-second undo bar, 10-deep stack, restores into the original list
- 🔍 **Debounced search** + filter tabs (All / Active / Done)
- ⇅ **Sort modes** — manual (drag to reorder), priority, due date, name
- 🌗 **Themes** — light, dark, and semi-transparent "glass"
- 📤 **Markdown export** — per-list or everything, via `Ctrl+E`
- 🖥️ **System tray icon** with pending-count tooltip and per-monitor DPI awareness

## Setup

```bat
:: one-time install + launch
Install_and_Launch.bat
```

or manually:

```bat
python -m pip install pystray pillow keyboard
pythonw todo_widget.pyw
```

Core features work with zero dependencies; `pillow`, `pystray`, and
`keyboard` are optional extras (tray icon, global hotkey, smooth icons).

## Keyboard shortcuts

| Key | Action |
|---|---|
| `Ctrl+Shift+T` | Show / hide (global) |
| `Ctrl+N` | Focus the new-task input |
| `Ctrl+F` | Search |
| `Ctrl+Z` | Undo last delete |
| `Ctrl+E` | Export list to Markdown |
| `Delete` | Delete focused task |
| `Esc` | Clear search, then hide |

## Data & privacy

All tasks are stored locally in `tasks.json` (auto-backed up to
`tasks.json.bak`, written atomically). Nothing ever leaves your machine —
this file is git-ignored on purpose.

## Running tests

```bat
python -m unittest test_taskstore -v
```

## License

MIT
