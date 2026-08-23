from __future__ import annotations

import tkinter as tk
import json, os, threading, shutil, sys, socket
import ctypes
from datetime import date, timedelta

# Enable DPI awareness on Windows — prevents blurry text/icons on scaled displays
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-monitor DPI aware
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()  # Fallback for older Windows
    except Exception:
        pass

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    Image = ImageDraw = None
try:
    from PIL import ImageGrab
except Exception:
    ImageGrab = None

DATA_FILE: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tasks.json')
LOG_FILE: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'goals.log')
SINGLE_INSTANCE_PORT = 59173  # localhost port used as a mutex so only one instance runs


def _log(msg: str) -> None:
    """Append a timestamped line to goals.log. print() is invisible under
    pythonw (no console), so persistent issues must go to a file."""
    try:
        from datetime import datetime
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(f'{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n')
    except Exception:
        pass


# ── Win32 layered-window support (per-pixel alpha for the floating icon) ─────
# Tk's -transparentcolor can only hide ONE exact color, which forces ugly
# trade-offs (dark fringes OR jagged edges). A WS_EX_LAYERED window updated
# via UpdateLayeredWindow gets true per-pixel alpha: perfectly smooth
# anti-aliased edges over any background, and click-through where alpha == 0.
if sys.platform == 'win32':
    from ctypes import wintypes

    class _BLENDFUNCTION(ctypes.Structure):
        _fields_ = [('BlendOp', ctypes.c_byte),
                    ('BlendFlags', ctypes.c_byte),
                    ('SourceConstantAlpha', ctypes.c_byte),
                    ('AlphaFormat', ctypes.c_byte)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', wintypes.DWORD),
                    ('biWidth', wintypes.LONG),
                    ('biHeight', wintypes.LONG),
                    ('biPlanes', wintypes.WORD),
                    ('biBitCount', wintypes.WORD),
                    ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD),
                    ('biXPelsPerMeter', wintypes.LONG),
                    ('biYPelsPerMeter', wintypes.LONG),
                    ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [('bmiHeader', _BITMAPINFOHEADER),
                    ('bmiColors', wintypes.DWORD * 3)]

    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32

    _AC_SRC_OVER, _AC_SRC_ALPHA = 0, 1
    _ULW_ALPHA = 2
    _DIB_RGB_COLORS = 0
    _GWL_EXSTYLE = -20
    _WS_EX_LAYERED = 0x00080000
    _WS_EX_TOPMOST = 0x00000008

    _user32.GetParent.restype = wintypes.HWND
    _user32.GetParent.argtypes = [wintypes.HWND]

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        _GetWindowLong = _user32.GetWindowLongPtrW
        _SetWindowLong = _user32.SetWindowLongPtrW
    else:
        _GetWindowLong = _user32.GetWindowLongW
        _SetWindowLong = _user32.SetWindowLongW
    _GetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int]
    _GetWindowLong.restype = ctypes.c_ssize_t
    _SetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _SetWindowLong.restype = ctypes.c_ssize_t

    _gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(_BITMAPINFO),
                                        wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                        wintypes.HANDLE, wintypes.DWORD]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP

    # GDI handles are NOT guaranteed to fit in 32 bits — without these
    # declarations ctypes falls back to c_int and raises
    # 'OverflowError: int too long to convert' whenever Windows hands us a
    # handle above 0x7FFFFFFF.
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL

    _user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC,
        ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC, ctypes.POINTER(wintypes.POINT),
        wintypes.COLORREF, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD]
    _user32.UpdateLayeredWindow.restype = wintypes.BOOL

# ── Layout Constants ─────────────────────────────────────────────────────────
WINDOW_WIDTH = 290
WINDOW_HEIGHT = 420
MIN_WIDTH = 220
MIN_HEIGHT = 160
HEADER_HEIGHT = 42
TAB_HEIGHT = 30
INPUT_HEIGHT = 44
FLOAT_ICON_SIZE = 32
FLOAT_MARGIN_X = 24
FLOAT_MARGIN_Y = 60
ANIM_INTERVAL_MS = 14
DRAG_THRESHOLD = 5
MINIMIZED_HEIGHT = 44
TRAY_ICON_SIZE = 64
MAX_TASK_LENGTH = 200
UNDO_TIMEOUT_MS = 5000
MAX_UNDO_STACK = 10
ROW_DRAG_THRESHOLD = 8
REMINDER_POLL_MS = 60000  # check for overdue tasks every 60s
FI_MAG_SIZE = 48        # magnified icon size
FI_MAG_STEPS = 8        # animation steps
FI_MAG_INTERVAL = 16    # ms between frames
GENIE_FRAMES = 14       # frames for the true genie warp animation
GENIE_INTERVAL_MS = 12  # ms between genie frames (~156ms total — snappy)
GENIE_ROWS = 64         # horizontal slices used per warp frame

# Priority System
PRIORITY_COLORS = {'high': '#ef4444', 'med': '#eab308', 'low': '#22c55e'}
PRIORITY_LABELS = {'high': 'High', 'med': 'Medium', 'low': 'Low'}

# Sort System
SORT_MODES = ['manual', 'priority', 'due', 'name']
SORT_ICONS = {'manual': '⇅', 'priority': '●', 'due': '📅', 'name': 'Az'}
SORT_LABELS = {'manual': 'Manual', 'priority': 'Priority', 'due': 'Due Date', 'name': 'Name'}
PRIORITY_SORT_ORDER = {'high': 0, 'med': 1, 'low': 2, None: 3}

# Theme Palettes
THEMES = {
    'light': {
        'hdr':    '#18181b',  'mid':    '#27272a',
        'bg':     '#fafafa',  'card':   '#ffffff',  'white':  '#ffffff',
        'border': '#f4f4f5',  'dim':    '#a1a1aa',  'done':   '#d4d4d8',
        'red':    '#ef4444',  'accent': '#10b981',  'shadow': '#e4e4e7',
        'text':   '#18181b',  'z500':   '#71717a',
        'z600':   '#52525b',  'z700':   '#3f3f46',
    },
    'dark': {
        'hdr':    '#09090b',  'mid':    '#18181b',
        'bg':     '#0f0f12',  'card':   '#1c1c21',  'white':  '#ffffff',
        'border': '#27272a',  'dim':    '#71717a',  'done':   '#52525b',
        'red':    '#f87171',  'accent': '#34d399',  'shadow': '#27272a',
        'text':   '#e4e4e7',  'z500':   '#a1a1aa',
        'z600':   '#71717a',  'z700':   '#52525b',
    },
}
C = THEMES['light']

# ── Animation Helpers ────────────────────────────────────────────────────────
def animate_color(widget, to_color, steps=8):
    """Smoothly transitions a widget background color to prevent abrupt flashes."""
    if not widget.winfo_exists():
        return
    # Cancel previous animation on this widget if any to prevent conflicts
    if hasattr(widget, '_anim_after_id') and widget._anim_after_id:
        widget.after_cancel(widget._anim_after_id)
        widget._anim_after_id = None
        
    from_color = widget.cget('bg')
    if from_color.lower() == to_color.lower():
        return
        
    def step_func(s):
        if not widget.winfo_exists():
            return
        factor = s / steps
        try:
            # Linear interpolation of RGB components
            r1, g1, b1 = int(from_color[1:3], 16), int(from_color[3:5], 16), int(from_color[5:7], 16)
            r2, g2, b2 = int(to_color[1:3], 16), int(to_color[3:5], 16), int(to_color[5:7], 16)
            r = int(r1 + (r2 - r1) * factor)
            g = int(g1 + (g2 - g1) * factor)
            b = int(b1 + (b2 - b1) * factor)
            color = f"#{r:02x}{g:02x}{b:02x}"
            widget.config(bg=color)
        except Exception:
            widget.config(bg=to_color)  # fallback
            return
            
        if s < steps:
            widget._anim_after_id = widget.after(14, lambda: step_func(s + 1))
        else:
            widget._anim_after_id = None
            
    step_func(1)

SEARCH_DEBOUNCE_MS = 100


# ══════════════════════════════════════════════════════════════════════════════
# Genie-warp geometry (pure math — no Tk/PIL, unit-testable)
# ══════════════════════════════════════════════════════════════════════════════

def _bezier(p0: float, pc: float, p1: float, t: float) -> float:
    """Quadratic bezier value at t."""
    u = 1.0 - t
    return u * u * p0 + 2.0 * u * t * pc + t * t * p1


def _genie_rows(ww: int, wh: int, ax: int, ay: int, p: float,
                rows: int = GENIE_ROWS):
    """Compute the funnel-warp row layout for one genie animation frame.

    The window content (ww x wh) is sucked toward the anchor point (ax, ay)
    given in WINDOW-LOCAL coordinates. Progress p: 0 = intact window,
    1 = fully consumed by the anchor.

    Returns a list of per-row tuples (dest_y, dest_h, half_w, center_x):
    each destination horizontal slice of the warped silhouette. Sides are
    quadratic beziers with an inward-pulled control point => concave funnel.
    """
    p = max(0.0, min(1.0, p))
    # Eased progressions — the bottom accelerates into the anchor while the
    # top lags behind, producing the liquid stretch of macOS's genie.
    e_bottom = p ** 1.6
    e_top    = p ** 2.8
    e_wb     = p ** 1.25   # bottom width pinches earliest
    e_wt     = p ** 2.1    # top width narrows later

    cx_b = ww / 2 + (ax - ww / 2) * e_bottom
    cy_b = wh     + (ay - wh)     * e_bottom
    cx_t = ww / 2 + (ax - ww / 2) * e_top
    cy_t = ay * e_top

    half_b = (ww / 2) * (1.0 - e_wb) ** 1.15
    half_t = (ww / 2) * (1.0 - e_wt) ** 0.85
    # Concavity: control point pulled toward the centerline
    half_c = (half_t + half_b) / 2 * 0.62
    cx_c   = (cx_t + cx_b) / 2
    cy_c   = (cy_t + cy_b) / 2

    out = []
    span = cy_b - cy_t
    for j in range(rows):
        v = (j + 0.5) / rows
        y0 = cy_t + span * (j / rows)
        y1 = cy_t + span * ((j + 1) / rows)
        half_w = _bezier(half_t, half_c, half_b, v)
        cxc    = _bezier(cx_t, cx_c, cx_b, v)
        out.append((y0, max(1.0, y1 - y0), half_w, cxc))
    return out


def _genie_alpha(p: float) -> int:
    """Global opacity for a genie frame — stay opaque until late in the suck."""
    if p < 0.75:
        return 255
    return int(255 - (p - 0.75) / 0.25 * 70)   # fades to ~185


# ══════════════════════════════════════════════════════════════════════════════
# Data Layer — TaskStore
# ══════════════════════════════════════════════════════════════════════════════

class TaskStore:
    """Pure-data model: owns all task state, persistence, filtering, stats,
    undo, and export.  No Tkinter dependency — can be tested standalone."""

    def __init__(self, data_file: str) -> None:
        self.data_file = data_file
        store = self._load()
        self.all_lists: dict[str, list] = store['lists']
        self.current_list: str = store.get('active_list', list(self.all_lists.keys())[0])
        if self.current_list not in self.all_lists:
            self.current_list = list(self.all_lists.keys())[0]
        self.tasks: list[dict] = self.all_lists[self.current_list]
        self.nid: int = store['next_id']
        self.geometry: str | None = store.get('geometry')
        self.theme: str = store.get('theme', 'light')
        self.sort_mode: str = store.get('sort_mode', 'manual')
        if self.sort_mode not in SORT_MODES:
            self.sort_mode = 'manual'
        self.genie: bool = bool(store.get('genie', True))
        self._undo_stack: list[tuple[int, dict]] = []

    # ── Normalization / Migration ────────────────────────────────────────────
    @staticmethod
    def _normalize_task(t: dict) -> dict:
        """Ensure every task has all expected fields with sensible defaults."""
        t.setdefault('priority', None)
        t.setdefault('due', None)
        t.setdefault('notes', '')
        t.setdefault('subtasks', [])
        t.setdefault('done', False)
        t.setdefault('completed_at', None)
        t.setdefault('reminded_for', None)   # due-date this task last reminded for
        return t

    @staticmethod
    def _migrate_store(data: dict) -> dict:
        """Migrate old single-list format to multi-list format and normalize."""
        if 'lists' not in data:
            data['lists'] = {'Personal': data.pop('tasks', [])}
            data.setdefault('active_list', 'Personal')
        for name in data['lists']:
            data['lists'][name] = [TaskStore._normalize_task(t) for t in data['lists'][name]]
        return data

    # ── Persistence ──────────────────────────────────────────────────────────
    def _load(self) -> dict:
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file) as f:
                    data = json.load(f)
                if isinstance(data, list):
                    data = {'lists': {'Personal': data},
                            'next_id': max((t['id'] for t in data), default=0) + 1,
                            'geometry': None, 'active_list': 'Personal'}
                else:
                    data = self._migrate_store(data)
                return data
            except (json.JSONDecodeError, IOError, OSError) as e:
                _log(f'[load] Could not load {self.data_file}: {e}')
                bak = self.data_file + '.bak'
                if os.path.exists(bak):
                    try:
                        with open(bak) as f:
                            data = json.load(f)
                        _log('[load] Restored from backup.')
                        if isinstance(data, list):
                            data = {'lists': {'Personal': data},
                                    'next_id': max((t['id'] for t in data), default=0) + 1,
                                    'geometry': None, 'active_list': 'Personal'}
                        else:
                            data = self._migrate_store(data)
                        return data
                    except Exception as e2:
                        _log(f'[load] Backup restore also failed: {e2}')
        return {
            'lists': {
                'Personal': [
                    {'id': 1, 'text': 'Drag me from the dark header', 'done': False},
                    {'id': 2, 'text': 'Click a task to edit it', 'done': False},
                    {'id': 3, 'text': 'Check the box to complete', 'done': False},
                    {'id': 4, 'text': 'Hover a task to delete', 'done': True},
                ],
                'Work': [],
            },
            'next_id': 5,
            'geometry': None,
            'active_list': 'Personal',
        }

    def save(self, geometry: str | None = None) -> None:
        """Persist all state to disk atomically:
        1. copy current file to .bak (previous good state)
        2. write payload to a temp file
        3. os.replace() it over the real file — readers never see a partial write."""
        if geometry is not None:
            self.geometry = geometry
        self.all_lists[self.current_list] = self.tasks
        payload = {
            'lists':       self.all_lists,
            'next_id':     self.nid,
            'geometry':    self.geometry,
            'theme':       self.theme,
            'active_list': self.current_list,
            'sort_mode':   self.sort_mode,
            'genie':       self.genie,
        }
        tmp_path = self.data_file + '.tmp'
        try:
            if os.path.exists(self.data_file):
                shutil.copy2(self.data_file, self.data_file + '.bak')
            with open(tmp_path, 'w') as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, self.data_file)
        except OSError as e:
            _log(f'[save] ERROR writing {self.data_file}: {e}')

    # ── Task CRUD ────────────────────────────────────────────────────────────
    def add_task(self, text: str) -> dict:
        """Create a new task at the top of the current list and return it."""
        task = {
            'id': self.nid, 'text': text, 'done': False,
            'priority': None, 'due': None, 'notes': '',
            'subtasks': [], 'completed_at': None,
        }
        self.tasks.insert(0, task)
        self.nid += 1
        return task

    def delete_task(self, tid: int) -> tuple[int, dict] | None:
        """Remove task by ID. Returns (index, removed_task) or None.
        Undo entry records the owning list so Ctrl+Z restores it there."""
        idx = next((i for i, t in enumerate(self.tasks) if t['id'] == tid), None)
        if idx is None:
            return None
        removed = self.tasks.pop(idx)
        self._undo_stack.append((idx, removed, self.current_list))
        if len(self._undo_stack) > MAX_UNDO_STACK:
            self._undo_stack.pop(0)
        return (idx, removed)

    def toggle_done(self, task: dict) -> None:
        task['done'] = not task['done']
        if task['done']:
            task['completed_at'] = date.today().isoformat()
        else:
            task['completed_at'] = None
            task['reminded_for'] = None  # re-arm reminder if it's overdue again

    def set_priority(self, task: dict, priority: str | None) -> None:
        task['priority'] = priority

    def set_due(self, task: dict, due_str: str | None) -> None:
        task['due'] = due_str
        task['reminded_for'] = None  # new/changed due date re-arms the reminder

    def update_text(self, task: dict, text: str) -> None:
        task['text'] = text

    def save_notes(self, task: dict, notes: str) -> None:
        task['notes'] = notes

    # ── Subtasks ─────────────────────────────────────────────────────────────
    def add_subtask(self, task: dict, text: str) -> None:
        task.setdefault('subtasks', []).append({'text': text, 'done': False})

    def toggle_subtask(self, task: dict, idx: int) -> None:
        task.setdefault('subtasks', [])[idx]['done'] = not task['subtasks'][idx]['done']

    def delete_subtask(self, task: dict, idx: int) -> None:
        task.setdefault('subtasks', []).pop(idx)

    # ── List Management ──────────────────────────────────────────────────────
    def switch_list(self, name: str) -> bool:
        if name == self.current_list or name not in self.all_lists:
            return False
        self.all_lists[self.current_list] = self.tasks
        self.current_list = name
        self.tasks = self.all_lists[self.current_list]
        return True

    def add_list(self, name: str) -> bool:
        if not name or name in self.all_lists:
            return False
        self.all_lists[name] = []
        return True

    def rename_list(self, old_name: str, new_name: str) -> bool:
        if not new_name or new_name == old_name or new_name in self.all_lists:
            return False
        if old_name not in self.all_lists:
            return False
        tasks = self.all_lists.pop(old_name)
        self.all_lists[new_name] = tasks
        if self.current_list == old_name:
            self.current_list = new_name
            self.tasks = self.all_lists[new_name]
        return True

    def delete_list(self, name: str) -> bool:
        if len(self.all_lists) <= 1 or name not in self.all_lists:
            return False
        del self.all_lists[name]
        if self.current_list == name:
            self.current_list = list(self.all_lists.keys())[0]
            self.tasks = self.all_lists[self.current_list]
        return True

    def move_task(self, task: dict, target_list: str) -> bool:
        if target_list not in self.all_lists:
            return False
        try:
            self.tasks.remove(task)
        except ValueError:
            return False
        self.all_lists[target_list].insert(0, task)
        return True

    # ── Undo ─────────────────────────────────────────────────────────────────
    def push_undo(self, idx: int, task: dict, list_name: str | None = None) -> None:
        self._undo_stack.append((idx, task, list_name or self.current_list))
        if len(self._undo_stack) > MAX_UNDO_STACK:
            self._undo_stack.pop(0)

    def pop_undo(self) -> tuple[int, dict, str] | None:
        """Restore the most recently deleted task into its ORIGINAL list,
        switching current_list to that list if needed.
        Returns (index, task, list_name) or None if the stack is empty."""
        if not self._undo_stack:
            return None
        idx, task, list_name = self._undo_stack.pop()
        target = self.all_lists.get(list_name)
        if target is None:
            # Owning list was deleted after the task — fall back to current list
            _log(f'[undo] Original list "{list_name}" no longer exists; '
                 f'restoring into "{self.current_list}".')
            target = self.tasks
            list_name = self.current_list
        elif list_name != self.current_list:
            self.switch_list(list_name)
        idx = min(idx, len(target))
        target.insert(idx, task)
        return (idx, task, list_name)

    @property
    def has_undo(self) -> bool:
        return bool(self._undo_stack)

    # ── Query ────────────────────────────────────────────────────────────────
    def pending_count(self) -> int:
        return sum(1 for t in self.tasks if not t['done'])

    def pending_count_all(self) -> int:
        """Pending tasks across ALL lists (used for the tray tooltip)."""
        return sum(1 for ts in self.all_lists.values() for t in ts if not t['done'])

    def get_filtered(self, filter_mode: str, search_query: str) -> list[dict]:
        if filter_mode == 'active':
            ts = [t for t in self.tasks if not t['done']]
        elif filter_mode == 'done':
            ts = [t for t in self.tasks if t['done']]
        else:
            ts = list(self.tasks)
        q = search_query.strip().lower()
        if q:
            ts = [t for t in ts if q in t['text'].lower()]
        if self.sort_mode == 'priority':
            ts.sort(key=lambda t: PRIORITY_SORT_ORDER.get(t.get('priority'), 3))
        elif self.sort_mode == 'due':
            ts.sort(key=lambda t: t.get('due') or '9999-99-99')
        elif self.sort_mode == 'name':
            ts.sort(key=lambda t: t.get('text', '').lower())
        return ts

    def get_overdue(self, reminded_ids: set | None = None) -> list[dict]:
        """Return tasks that are due today or overdue and not yet reminded.

        Reminder state is persisted per-task via 'reminded_for' (the due-date
        string this task last reminded for), so tasks do NOT re-fire their
        reminder on every app launch. The legacy in-memory `reminded_ids`
        argument is still honored for compatibility."""
        today = date.today().isoformat()
        result = []
        for t in self.tasks:
            if t.get('done') or not t.get('due'):
                continue
            if t['due'] > today:
                continue
            if t.get('reminded_for') == t['due']:
                continue  # already reminded for this exact due date
            if reminded_ids and t['id'] in reminded_ids:
                continue
            t['reminded_for'] = t['due']  # mark now — caller persists on next save
            result.append(t)
        return result

    def compute_stats(self) -> dict:
        """Compute statistics across ALL lists."""
        today = date.today()
        week_start = today - timedelta(days=today.weekday())
        all_tasks = []
        for tasks in self.all_lists.values():
            all_tasks.extend(tasks)

        total = len(all_tasks)
        done_tasks = [t for t in all_tasks if t.get('done')]
        done_count = len(done_tasks)
        pending = total - done_count
        rate = int(done_count / total * 100) if total else 0

        done_today = 0
        done_week = 0
        completion_dates: set[str] = set()
        for t in done_tasks:
            ca = t.get('completed_at')
            if ca:
                try:
                    d = date.fromisoformat(ca)
                    completion_dates.add(ca)
                    if d == today:
                        done_today += 1
                    if d >= week_start:
                        done_week += 1
                except ValueError:
                    pass

        streak = 0
        check = today
        if today.isoformat() not in completion_dates:
            check = today - timedelta(days=1)
        while check.isoformat() in completion_dates:
            streak += 1
            check -= timedelta(days=1)

        return {
            'total': total, 'done': done_count, 'pending': pending,
            'rate': rate, 'done_today': done_today, 'done_week': done_week,
            'streak': streak,
        }

    # ── Export ────────────────────────────────────────────────────────────────
    def task_to_md(self, t: dict, indent: str = '') -> str:
        check = 'x' if t.get('done') else ' '
        line = f'{indent}- [{check}] {t["text"]}'
        pri = t.get('priority')
        if pri:
            line += f'  `{PRIORITY_LABELS.get(pri, pri)}`'
        due = t.get('due')
        if due:
            line += f'  📅 {due}'
        lines = [line]
        notes = t.get('notes', '').strip()
        if notes:
            for n_line in notes.splitlines():
                lines.append(f'{indent}  > {n_line}')
        for st in t.get('subtasks', []):
            sc = 'x' if st.get('done') else ' '
            lines.append(f'{indent}  - [{sc}] {st["text"]}')
        return '\n'.join(lines)

    def format_list_md(self, name: str | None = None) -> str:
        name = name or self.current_list
        tasks = self.all_lists.get(name, [])
        md = f'# {name}\n\n'
        if not tasks:
            md += '_No tasks._\n'
        else:
            for t in tasks:
                md += self.task_to_md(t) + '\n'
        return md

    def format_all_md(self) -> str:
        md = '# Goals — All Lists\n\n'
        for name, tasks in self.all_lists.items():
            md += f'## {name}\n\n'
            if not tasks:
                md += '_No tasks._\n\n'
            else:
                for t in tasks:
                    md += self.task_to_md(t) + '\n'
                md += '\n'
        return md


def make_tray_image():
    """Generate a 64x64 tray icon. Returns None if PIL is unavailable."""
    if Image is None or ImageDraw is None:
        return None
    img = Image.new('RGBA', (TRAY_ICON_SIZE, TRAY_ICON_SIZE), (0,0,0,0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0,0,63,63], radius=14, fill=(24,24,27,255))
    # checklist lines
    d.rectangle([14,16,28,22], fill=(255,255,255,180))
    d.rectangle([33,16,52,22], fill=(255,255,255,180))
    d.rectangle([14,29,28,35], fill=(255,255,255,180))
    d.rectangle([33,29,52,35], fill=(255,255,255,180))
    # checkmark
    d.line([(14,46),(20,52),(32,40)], fill=(16,185,129,255), width=5)
    d.rectangle([37,44,52,50], fill=(255,255,255,180))
    return img

def _feather_ramp(width: int, feather: int) -> Image.Image:
    """One-row 'L' mask: linear fade-in over `feather` px on BOTH sides,
    fully opaque in between (symmetric by construction). Used as the soft
    left/right edge mask for genie warp strips."""
    row = [255] * width
    f = max(1, min(feather, width // 2))
    for x in range(f):
        a = int(255 * x / f)
        row[x] = a
        row[width - 1 - x] = a
    img = Image.new('L', (width, 1))
    img.putdata(row)
    return img


class TodoWidget:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title('Goals')
        self.root.withdraw()
        self.visible: bool = False

        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        self.root.attributes('-alpha', 0.0)

        # ── Data layer ──
        self.store = TaskStore(DATA_FILE)

        # Apply saved theme ('glass' uses the dark palette with reduced alpha)
        global C
        palette_key = 'dark' if self.store.theme == 'glass' else self.store.theme
        C = THEMES.get(palette_key, THEMES['light'])
        self.root.configure(bg=C['hdr'])
        if self.store.geometry:
            self.root.geometry(self.store.geometry)
        else:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            x = max(0, min(sw - WINDOW_WIDTH - FLOAT_MARGIN_X, sw - 1))
            y = max(0, min(sh - WINDOW_HEIGHT - FLOAT_MARGIN_Y, sh - 1))
            self.root.geometry(f'{WINDOW_WIDTH}x{WINDOW_HEIGHT}+{x}+{y}')
        self.root.minsize(MIN_WIDTH, MIN_HEIGHT)

        self.filter: str = 'all'
        self._search_query: str = ''
        self._dx: int = 0
        self._dy: int = 0
        self._press_x: int = 0
        self._press_y: int = 0
        self._drag_active: bool = False
        self._minimized: bool = False
        self._full_h: int = WINDOW_HEIGHT
        self._rendering: bool = False
        self._animating: bool = False   # genie transition in progress
        self._last_snapshot = None      # window photo reused by show/hide warps
        self._undo_timer_id = None
        # Row reorder state
        self._reorder_task: dict | None = None
        self._reorder_start_y: int = 0
        self._reorder_active: bool = False
        self._reorder_indicator: tk.Frame | None = None
        self._menu_open: bool = False
        self._hide_counter: int = 0
        self._reminded_ids: set = set()  # task IDs already reminded
        self._expanded_id: int | None = None  # currently expanded task ID
        self._search_debounce_id = None  # debounce timer for search
        self._show_stats: bool = False   # stats panel toggle
        self._theme: str = self.store.theme   # Bug fix: initialize theme for _build()
        self._saved_geometry: str | None = None  # Bug fix: initialize for _show()
        # Differential rendering state
        self._row_cache: dict[int, dict] = {}   # task_id -> widget refs
        self._rendered_ids: list[int] = []       # ordered IDs currently shown
        self._rendered_stats: bool = False       # stats panel state at last render
        self._rendered_expanded: int | None = None  # expanded ID at last render

        self._build()
        self._render()
        self._bind_shortcuts()
        self.root.protocol('WM_DELETE_WINDOW', self.hide)
        self._start_tray()
        self._build_float_icon()
        self._register_global_hotkey()
        self._poll_auto_hide()  # start focus-loss polling
        self._check_reminders()  # start overdue reminder polling
        self.root.mainloop()

    # ── Floating Icon ────────────────────────────────────────────────────────
    def _build_float_icon(self):
        """Minimal floating dot icon rendered with TRUE per-pixel alpha via a
        Win32 layered window — perfectly smooth edges over any background,
        click-through where transparent. Falls back to color-key transparency
        (crisp but unsmoothed edges) if layered windows are unavailable."""
        self.float_icon = tk.Toplevel(self.root)
        self.float_icon.overrideredirect(True)
        self.float_icon.attributes('-topmost', True)
        self.float_icon.configure(bg='#010101')

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        # Icon position/size are tracked manually: the layered window paints
        # itself via UpdateLayeredWindow instead of Tk geometry.
        self._fi_x = sw - FLOAT_ICON_SIZE - FLOAT_MARGIN_X
        self._fi_y = sh - FLOAT_ICON_SIZE - FLOAT_MARGIN_Y

        self._fi_dragged = False
        self._fi_dx = 0
        self._fi_dy = 0
        self._fi_cur_size = FLOAT_ICON_SIZE
        self._fi_anim_id = None
        self._fi_hovering = False
        self._fi_img_cache: dict[tuple[str, int], object] = {}

        self._fi_img_normal = self._make_fi_image('#18181b')
        self._fi_img_hover  = self._make_fi_image(C['accent'])
        self._fi_cur_rgba = self._fi_img_normal

        painted = False
        if self._enable_fi_layered():
            self._fi_layered = True
            # Keep Tk's geometry record aligned with the painted surface;
            # otherwise Tk's own map/resize logic can override our window.
            self.float_icon.geometry(
                f'{FLOAT_ICON_SIZE}x{FLOAT_ICON_SIZE}+{self._fi_x}+{self._fi_y}')
            # Tk may recreate the native window on first map — repaint then
            self.float_icon.bind('<Map>', lambda e: self._update_fi_layered())
            painted = self._update_fi_layered()

        if painted:
            self._bind_float_icon(self.float_icon)
            self.float_icon.configure(cursor='hand2')
        else:
            # Layered windows unavailable or failed — degrade gracefully to
            # color-key transparency (crisp edges) rather than no icon at all.
            if self._fi_layered:
                _log('[floaticon] initial paint failed; using color-key fallback')
            self._fi_layered = False
            self._build_fi_keyed_label()

    def _build_fi_keyed_label(self) -> None:
        """Fallback surface: color-key transparency + PhotoImage label."""
        self.float_icon.attributes('-transparentcolor', '#010101')
        photo = self._make_fi_photo('#18181b')
        self._fi_lbl = tk.Label(self.float_icon, image=photo,
                                bg='#010101', cursor='hand2', bd=0)
        self._fi_lbl.pack()
        self.float_icon.geometry(
            f'{FLOAT_ICON_SIZE}x{FLOAT_ICON_SIZE}+{self._fi_x}+{self._fi_y}')
        self._bind_float_icon(self._fi_lbl)

    def _bind_float_icon(self, widget) -> None:
        """Attach press/drag/release/hover handlers to the icon surface."""
        widget.bind('<ButtonPress-1>', self._fi_press)
        widget.bind('<B1-Motion>', self._fi_drag)
        widget.bind('<ButtonRelease-1>', self._fi_release)
        widget.bind('<Enter>', lambda e: self._fi_hover(True))
        widget.bind('<Leave>', lambda e: self._fi_hover(False))

    def _make_fi_image(self, outer_color: str, size: int = None):
        """Render the dot icon as a true-alpha RGBA image.

        The anti-aliased coverage mask becomes the alpha channel directly, so
        edges blend smoothly against ANY background — no key-color fringe and
        no jagged pixels. Cached by (color, size)."""
        s = size or FLOAT_ICON_SIZE
        cache_key = (outer_color.lower(), s)
        if hasattr(self, '_fi_img_cache') and cache_key in self._fi_img_cache:
            return self._fi_img_cache[cache_key]
        scale = 8  # supersample factor
        big = s * scale
        # Parse hex color
        oc = outer_color.lstrip('#')
        r, g, b = int(oc[:2], 16), int(oc[2:4], 16), int(oc[4:6], 16)
        pad = 1 * scale            # 1px padding so curves aren't clipped
        ip = (s // 4 + 1) * scale  # inner white circle inset

        # Coverage mask -> alpha channel (this IS the smoothness)
        mask_big = Image.new('L', (big, big), 0)
        md = ImageDraw.Draw(mask_big)
        md.ellipse([pad, pad, big - pad - 1, big - pad - 1], fill=255)
        md.ellipse([ip, ip, big - ip - 1, big - ip - 1], fill=255)
        mask = mask_big.resize((s, s), Image.LANCZOS)

        # Color layer: outer circle with a soft inner white core
        col_big = Image.new('RGB', (big, big), (r, g, b))
        cd = ImageDraw.Draw(col_big)
        cd.ellipse([ip, ip, big - ip - 1, big - ip - 1], fill=(255, 255, 255))
        col = col_big.resize((s, s), Image.LANCZOS)

        out = col.convert('RGBA')
        out.putalpha(mask)
        if hasattr(self, '_fi_img_cache'):
            self._fi_img_cache[cache_key] = out
        return out

    def _make_fi_photo(self, outer_color: str, size: int = None) -> tk.PhotoImage:
        """Fallback renderer for the color-key path: crisp cutoff composite."""
        from PIL import ImageTk
        img_rgba = self._make_fi_image(outer_color, size=size)
        s = img_rgba.width
        key = (1, 1, 1)  # must match -transparentcolor '#010101'
        out = Image.new('RGB', (s, s), key)
        px_in, px_out = img_rgba.load(), out.load()
        threshold = 100  # alpha needed to survive keying
        for y in range(s):
            for x in range(s):
                r, g, b, a = px_in[x, y]
                if a >= threshold:
                    px_out[x, y] = (r, g, b)
        photo = ImageTk.PhotoImage(out)
        return photo

    # ── Layered window plumbing (true per-pixel alpha) ───────────────────────
    @staticmethod
    def _win_hwnd(tl):
        """Top-level HWND of a Tk Toplevel (overrideredirect windows have no
        WM frame; GetParent may return 0)."""
        wid = tl.winfo_id()
        hwnd = ctypes.windll.user32.GetParent(wid) if sys.platform == 'win32' else 0
        return hwnd or wid

    def _hwnd_of(self):
        return self._win_hwnd(self.float_icon)

    @staticmethod
    def _win_layered_enable(tl) -> bool:
        """Add WS_EX_LAYERED to a Toplevel. Returns True on success."""
        if sys.platform != 'win32':
            return False
        try:
            hwnd = TodoWidget._win_hwnd(tl)
            style = _GetWindowLong(hwnd, _GWL_EXSTYLE)
            if not style & _WS_EX_LAYERED:
                _SetWindowLong(hwnd, _GWL_EXSTYLE, style | _WS_EX_LAYERED)
            return True
        except Exception as e:
            _log(f'[layered] unavailable: {e}')
            return False

    def _enable_fi_layered(self) -> bool:
        """Add WS_EX_LAYERED to the float-icon window."""
        return self._win_layered_enable(self.float_icon)

    @staticmethod
    def _win_layered_paint(tl, img, x: int, y: int,
                           const_alpha: int = 255, tag: str = 'layered') -> bool:
        """Composite an RGBA PIL image onto a layered Toplevel with true alpha.
        UpdateLayeredWindow also owns the window's position and size."""
        try:
            hwnd = TodoWidget._win_hwnd(tl)
            # Tk RECREATES the native Win32 window when an overrideredirect
            # Toplevel first maps, dropping any WS_EX_LAYERED set earlier — reapply.
            if not (_GetWindowLong(hwnd, _GWL_EXSTYLE) & _WS_EX_LAYERED):
                if not TodoWidget._win_layered_enable(tl):
                    return False
            w, h = img.size
            raw = bytearray(img.convert('RGBA').tobytes('raw', 'BGRA'))
            for i in range(0, len(raw), 4):   # premultiply RGB by alpha
                a = raw[i + 3]
                if a != 255:
                    raw[i]     = raw[i]     * a // 255
                    raw[i + 1] = raw[i + 1] * a // 255
                    raw[i + 2] = raw[i + 2] * a // 255

            hdr = _BITMAPINFO()
            hdr.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            hdr.bmiHeader.biWidth = w
            hdr.bmiHeader.biHeight = -h      # negative => top-down rows
            hdr.bmiHeader.biPlanes = 1
            hdr.bmiHeader.biBitCount = 32

            hdc_screen = _user32.GetDC(0)
            try:
                hdc_mem = _gdi32.CreateCompatibleDC(hdc_screen)
                pbits = ctypes.c_void_p()
                hbmp = _gdi32.CreateDIBSection(hdc_screen, ctypes.byref(hdr),
                                               _DIB_RGB_COLORS,
                                               ctypes.byref(pbits), None, 0)
                ctypes.memmove(pbits, bytes(raw), len(raw))
                prev = _gdi32.SelectObject(hdc_mem, hbmp)

                pt_dst = wintypes.POINT(int(x), int(y))
                size = wintypes.SIZE(w, h)
                pt_src = wintypes.POINT(0, 0)
                blend = _BLENDFUNCTION(_AC_SRC_OVER, 0,
                                       max(0, min(255, int(const_alpha))),
                                       _AC_SRC_ALPHA)
                ok = _user32.UpdateLayeredWindow(
                    hwnd, hdc_screen, ctypes.byref(pt_dst),
                    ctypes.byref(size), hdc_mem, ctypes.byref(pt_src),
                    0, ctypes.byref(blend), _ULW_ALPHA)

                _gdi32.SelectObject(hdc_mem, prev)
                _gdi32.DeleteObject(hbmp)
                _gdi32.DeleteDC(hdc_mem)
            finally:
                _user32.ReleaseDC(0, hdc_screen)
            if not ok:
                raise OSError('UpdateLayeredWindow returned FALSE')
            return True
        except Exception as e:
            _log(f'[{tag}] paint failed: {e}')
            return False

    def _update_fi_layered(self) -> bool:
        """Composite the current RGBA icon onto the screen with real alpha."""
        img = getattr(self, '_fi_cur_rgba', None)
        if img is None or not self.float_icon.winfo_exists():
            return False
        ok = self._win_layered_paint(self.float_icon, img,
                                     int(self._fi_x), int(self._fi_y),
                                     const_alpha=235, tag='floaticon')
        if ok:
            # Mirror the painted rect into Tk so a later Tk-initiated
            # SetWindowPos can't clobber position or size.
            w, h = img.size
            try:
                self.float_icon.geometry(f'{w}x{h}+{int(self._fi_x)}+{int(self._fi_y)}')
            except Exception:
                pass
        return ok

    def _make_header_logo(self) -> tk.PhotoImage:
        """Draw a sun/compass logo matching the user's reference image."""
        import math
        from PIL import ImageTk
        s = 20  # final size
        scale = 4
        big = s * scale
        cx, cy = big // 2, big // 2
        # Header bg color for 'transparent' areas
        hc = C['hdr'].lstrip('#')
        bg_r, bg_g, bg_b = int(hc[:2], 16), int(hc[2:4], 16), int(hc[4:6], 16)
        img = Image.new('RGBA', (big, big), (bg_r, bg_g, bg_b, 255))
        d = ImageDraw.Draw(img)
        fg = (255, 255, 255, 255)  # white logo
        bg = (bg_r, bg_g, bg_b, 255)

        # 8 pointed rays
        r_outer = cx - 2  # ray tip radius
        r_base = int(cx * 0.55)  # ray base radius
        ray_half_w = math.radians(8)  # half-width of each ray
        for i in range(8):
            angle = math.radians(i * 45)
            tip_x = cx + r_outer * math.cos(angle)
            tip_y = cy + r_outer * math.sin(angle)
            l_x = cx + r_base * math.cos(angle - ray_half_w)
            l_y = cy + r_base * math.sin(angle - ray_half_w)
            r_x = cx + r_base * math.cos(angle + ray_half_w)
            r_y = cy + r_base * math.sin(angle + ray_half_w)
            d.polygon([(tip_x, tip_y), (l_x, l_y), (r_x, r_y)], fill=fg)

        # Outer ring
        ring_r = int(cx * 0.52)
        d.ellipse([cx-ring_r, cy-ring_r, cx+ring_r, cy+ring_r], fill=fg)
        # Gap ring (cut out)
        gap_r = int(cx * 0.40)
        d.ellipse([cx-gap_r, cy-gap_r, cx+gap_r, cy+gap_r], fill=bg)
        # Inner filled circle
        inner_r = int(cx * 0.32)
        d.ellipse([cx-inner_r, cy-inner_r, cx+inner_r, cy+inner_r], fill=fg)
        # Center hole
        hole_r = int(cx * 0.18)
        d.ellipse([cx-hole_r, cy-hole_r, cx+hole_r, cy+hole_r], fill=bg)

        img = img.resize((s, s), Image.LANCZOS)
        return ImageTk.PhotoImage(img)

    def _fi_press(self, e):
        self._fi_dragged = False
        self._fi_dx = e.x_root - (self._fi_x if self._fi_layered
                                  else self.float_icon.winfo_x())
        self._fi_dy = e.y_root - (self._fi_y if self._fi_layered
                                  else self.float_icon.winfo_y())

    def _fi_drag(self, e):
        self._fi_dragged = True
        nx = e.x_root - self._fi_dx
        ny = e.y_root - self._fi_dy
        self._fi_x, self._fi_y = nx, ny
        if self._fi_layered:
            self._update_fi_layered()
        else:
            self.float_icon.geometry(f'+{nx}+{ny}')

    def _fi_release(self, e):
        if not self._fi_dragged:
            if self.visible:
                self._hide()
            else:
                self._show()

    def _fi_hover(self, entering):
        # Layered windows hit-test per-pixel alpha: while the magnify
        # animation shifts the alpha mask under a cursor parked near the
        # rim, Tk emits spurious <Leave>/<Enter> pairs -> pulse-flicker.
        # Hysteresis: ignore duplicate <Enter>, and only accept <Leave>
        # when the pointer has genuinely left the icon rect.
        if entering and self._fi_hovering:
            return
        if not entering and self._fi_hovering:
            try:
                px = (self.float_icon.winfo_pointerx()
                      - self.float_icon.winfo_rootx())
                py = (self.float_icon.winfo_pointery()
                      - self.float_icon.winfo_rooty())
                if 0 <= px < self._fi_cur_size and 0 <= py < self._fi_cur_size:
                    return   # pointer still over the icon — spurious leave
            except Exception:
                pass
        self._fi_hovering = entering
        target = FI_MAG_SIZE if entering else FLOAT_ICON_SIZE
        if self._fi_anim_id:
            self.root.after_cancel(self._fi_anim_id)
            self._fi_anim_id = None
        self._fi_animate_to(target)

    def _fi_animate_to(self, target_size):
        """Smoothly animate the floating icon toward target_size."""
        cur = self._fi_cur_size
        if cur == target_size:
            self._fi_anim_id = None
            return
        # Step toward target
        step = max(1, abs(target_size - cur) // 3)
        new_size = cur + step if target_size > cur else cur - step
        if abs(new_size - target_size) < 2:
            new_size = target_size
        # Reposition to keep center anchored
        cx = (self._fi_x if self._fi_layered
              else self.float_icon.winfo_x()) + cur // 2
        cy = (self._fi_y if self._fi_layered
              else self.float_icon.winfo_y()) + cur // 2
        nx = cx - new_size // 2
        ny = cy - new_size // 2
        # Render at the new size
        color = C['accent'] if self._fi_hovering else '#18181b'
        if self._fi_layered:
            self._fi_x, self._fi_y = nx, ny
            self._fi_cur_rgba = self._make_fi_image(color, size=new_size)
            self._update_fi_layered()
        else:
            self._fi_img_anim = self._make_fi_photo(color, size=new_size)
            self._fi_lbl.config(image=self._fi_img_anim)
            self.float_icon.geometry(f'{new_size}x{new_size}+{nx}+{ny}')
        self._fi_cur_size = new_size
        if new_size != target_size:
            self._fi_anim_id = self.root.after(FI_MAG_INTERVAL,
                                               lambda: self._fi_animate_to(target_size))
        else:
            self._fi_anim_id = None

    # ── Persistence ──────────────────────────────────────────────────────────
    def _save(self) -> None:
        """Save tasks and window position. Updates geometry while visible so
        position is remembered even if the app is quit while the window is hidden."""
        if self.visible:
            try:
                self.store.geometry = self.root.geometry()
            except Exception:
                pass
        self.store.save()

    # ── Tray ────────────────────────────────────────────────────────────────
    def _start_tray(self) -> None:
        try:
            import pystray
            img = make_tray_image()
            menu = pystray.Menu(
                pystray.MenuItem('Show / Hide', lambda i,m: self._toggle(), default=True),
                pystray.MenuItem('Quit',        lambda i,m: self._quit_app()),
            )
            self.tray = pystray.Icon('Goals', img, 'Goals', menu)
            threading.Thread(target=self.tray.run, daemon=True).start()
        except Exception as e:
            _log(f'[tray] Tray icon unavailable: {e}')

    def _register_global_hotkey(self) -> None:
        """Register Ctrl+Shift+T as a system-wide toggle hotkey. Requires `keyboard` package."""
        try:
            import keyboard
            keyboard.add_hotkey('ctrl+shift+t', lambda: self.root.after(0, self._toggle))
        except Exception as e:
            _log(f'[hotkey] Global hotkey unavailable: {e}')

    def _update_tray_title(self) -> None:
        """Update tray icon tooltip with pending task count (across ALL lists)."""
        try:
            n = self.store.pending_count_all()
            self.tray.title = f'Goals ({n} pending)' if n else 'Goals ✓'
        except Exception:
            pass

    def _poll_auto_hide(self) -> None:
        """Poll every 100ms.

        Always: re-pin the floating dot icon above every app (lift+topmost),
        so no other window can permanently bury it — the dot only set
        -topmost once at startup, which let newly opened apps cover it.
        Auto-hide guard: hide the widget when mouse is outside AND no
        widget has focus."""
        try:
            fi = getattr(self, 'float_icon', None)
            if fi is not None and fi.winfo_exists():
                # Re-claim the topmost band only when it was actually lost;
                # re-issuing -topmost every tick churns the layered window.
                if sys.platform == 'win32':
                    hwnd = self._win_hwnd(fi)
                    if not _GetWindowLong(hwnd, _GWL_EXSTYLE) & _WS_EX_TOPMOST:
                        fi.lift()
                        fi.attributes('-topmost', True)
                else:
                    fi.lift()
                    fi.attributes('-topmost', True)
        except Exception:
            pass
        if self.visible and not self._menu_open:
            try:
                mx = self.root.winfo_pointerx()
                my = self.root.winfo_pointery()
                wx = self.root.winfo_rootx()
                wy = self.root.winfo_rooty()
                ww = self.root.winfo_width()
                wh = self.root.winfo_height()
                mouse_inside = wx <= mx <= wx + ww and wy <= my <= wy + wh
                if not mouse_inside and self.root.focus_get() is None:
                    self._hide()
            except Exception:
                pass
        self.root.after(100, self._poll_auto_hide)

    def _toggle(self) -> None:
        self.root.after(0, lambda: self._hide() if self.visible else self._show())

    # ── Genie Effect Transitions ──────────────────────────────────────────────
    def _get_fi_center(self):
        """Get the floating icon center point as the genie anchor."""
        if hasattr(self, 'float_icon') and self.float_icon.winfo_exists():
            x = self._fi_x if getattr(self, '_fi_layered', False) else self.float_icon.winfo_x()
            y = self._fi_y if getattr(self, '_fi_layered', False) else self.float_icon.winfo_y()
            return (x + self._fi_cur_size // 2,
                    y + self._fi_cur_size // 2)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        return (sw - FLOAT_MARGIN_X, sh - FLOAT_MARGIN_Y)

    def _show(self) -> None:
        """Genie effect: window emerges from the floating dot."""
        if self.visible or self._animating:
            return
        if self._minimized:
            self._toggle_minimize()

        self.root.update_idletasks()

        # Determine final position and size
        if self._saved_geometry:
            self.root.geometry(self._saved_geometry)
            self._saved_geometry = None
            self.root.update_idletasks()
            W = self.root.winfo_width()
            H = self.root.winfo_height()
            x_end = self.root.winfo_x()
            y_end = self.root.winfo_y()
        else:
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            W = max(w, WINDOW_WIDTH)
            H = max(h, WINDOW_HEIGHT)
            fi_x = self.root.winfo_screenwidth() - W - FLOAT_MARGIN_X
            fi_y = self.root.winfo_screenheight() - H - 80
            if hasattr(self, 'float_icon') and self.float_icon.winfo_exists():
                fi_x = self.float_icon.winfo_x()
                fi_y = self.float_icon.winfo_y()
            x_end = max(0, fi_x + FLOAT_ICON_SIZE - W)
            y_end = max(0, fi_y - H - 10)

        anchor_x, anchor_y = self._get_fi_center()
        target_alpha = 0.55 if self._theme == 'glass' else 0.97

        # ── True genie: warped overlay pours out of the dot, real window
        #    appears underneath on the final frame ──
        if (getattr(self.store, 'genie', True)
                and getattr(self, '_last_snapshot', None) is not None):
            self._animating = True

            def finish(ok=True):
                self.root.geometry(f'{W}x{H}+{x_end}+{y_end}')
                self.root.attributes('-alpha', target_alpha)
                self.root.deiconify()
                self.root.lift()
                self.root.attributes('-topmost', True)
                self.visible = True
                self._animating = False

            # Park the real window at its final rect (hidden until reveal)
            self.root.geometry(f'{W}x{H}+{x_end}+{y_end}')
            if self._play_genie(W, H, anchor_x, anchor_y,
                                opening=True, done=finish,
                                ox=x_end, oy=y_end):
                return
            self._animating = False

        # ── Fallback: original funnel-squash ──
        self.root.geometry(f'4x4+{anchor_x}+{anchor_y}')
        self.root.attributes('-alpha', 0.0)
        self.root.deiconify()
        self.root.lift()
        self.root.attributes('-topmost', True)
        self.visible = True

        gp = {
            'wx': x_end, 'wy': y_end, 'ww': W, 'wh': H,
            'ax': anchor_x, 'ay': anchor_y,
        }
        self._genie_step(gp, 0.0, target_alpha, 0, 18, opening=True)

    def _play_genie(self, ww: int, wh: int, ax: int, ay: int,
                    opening: bool, done, ox: int = 0, oy: int = 0) -> bool:
        """Play the true genie warp: slice the window snapshot into horizontal
        strips whose widths follow a concave bezier funnel anchored at the
        dot, compositing each frame through the layered-window pipeline.

        (ax, ay) is the anchor point in SCREEN coordinates (the floating
        icon's center); (ox, oy) is the screen origin of the window rect the
        warp plays over. The geometry math itself runs in window-LOCAL
        coordinates, so the anchor is converted once here — feeding screen
        coords straight into _genie_rows offsets every strip center by the
        window origin and smears the warp into a diagonal stair-step.

        Returns True if playback started (done(ok) fires exactly once);
        False when the environment can't support it (caller falls back)."""
        snap = getattr(self, '_last_snapshot', None)
        if snap is None or Image is None or sys.platform != 'win32':
            return False

        ov = tk.Toplevel(self.root)
        ov.overrideredirect(True)
        ov.attributes('-topmost', True)
        ov.configure(bg='#010101')
        ov.withdraw()
        if not self._win_layered_enable(ov):
            ov.destroy()
            return False

        state = {'i': 0, 'alive': True, 'mapped': False}

        def cleanup():
            try:
                ov.destroy()
            except Exception:
                pass

        def frame():
            if not state['alive'] or not ov.winfo_exists():
                return
            reported = {'fired': False}   # done() must fire exactly once
            try:
                i = state['i']
                p = i / (GENIE_FRAMES - 1)
                q = p if not opening else 1.0 - p   # opening rewinds the warp
                # SCREEN -> LOCAL: _genie_rows expects the anchor relative to
                # the window rect; without this the funnel axis points past
                # the screen edge and the strips shear into a parallelogram.
                rows = _genie_rows(ww, wh, ax - ox, ay - oy, q)

                # Bounding box of this frame's silhouette
                ys = [r[0] for r in rows] + [rows[-1][0] + rows[-1][1]]
                xs_l = [r[3] - r[2] for r in rows]
                xs_r = [r[3] + r[2] for r in rows]
                bx0, by0 = int(min(xs_l)) - 1, int(min(ys)) - 1
                bx1, by1 = int(max(xs_r)) + 1, int(max(ys)) + 1
                bw, bh = max(2, bx1 - bx0), max(2, by1 - by0)

                canvas = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
                R = len(rows)
                feather = max(2, min(6, bw // 80))
                ramp_cache: dict[int, Image.Image] = {}
                for j, (dy, dh, half_w, cx) in enumerate(rows):
                    sy0 = int(j * wh / R)
                    sy1 = max(sy0 + 1, int((j + 1) * wh / R))
                    sw = int(max(4, half_w * 2))
                    strip = snap.crop((0, sy0, ww, sy1)).resize(
                        (sw, int(dh) + 2), Image.LANCZOS)    # +2px overlaps seams
                    # Soft left/right alpha edges: hard rectangle seams and
                    # the stair-step silhouette are what made the warp look
                    # pixely. Compositing feathered strips blends them.
                    ramp = ramp_cache.get(sw)
                    if ramp is None:
                        ramp = _feather_ramp(sw, min(feather, sw // 3))
                        ramp_cache[sw] = ramp
                    strip.putalpha(ramp.resize((sw, strip.height)))
                    canvas.alpha_composite(
                        strip, (int(cx - half_w) - bx0, int(dy) - by0))

                # Anti-alias the union silhouette: blur ONLY the alpha channel
                # (content stays crisp), turning the blocky strip outline
                # into a smooth funnel edge.
                canvas.putalpha(
                    canvas.getchannel('A').filter(
                        ImageFilter.GaussianBlur(0.8)))

                # Strip coords are window-local; ULW wants a SCREEN position.
                ok = self._win_layered_paint(ov, canvas, bx0 + ox, by0 + oy,
                                             const_alpha=_genie_alpha(q),
                                             tag='genie')
                if not ok:
                    state['alive'] = False
                    reported['fired'] = True
                    done(False)
                    cleanup()
                    return
                # CRITICAL: ULW paints even *unmapped* windows — but nothing is
                # displayed until the window maps. Withdrawn-at-birth overlays
                # must be mapped after the first paint or the effect is invisible.
                if not state['mapped']:
                    ov.deiconify()
                    state['mapped'] = True
                if i < GENIE_FRAMES - 1:
                    state['i'] += 1
                    self.root.after(GENIE_INTERVAL_MS, frame)
                else:
                    state['alive'] = False
                    reported['fired'] = True
                    if opening:
                        # Reveal the real window UNDER the overlay first, then
                        # drop the overlay next tick — no dead-frame flash.
                        done(True)
                        self.root.after(80, cleanup)
                    else:
                        cleanup()
                        done(True)
            except Exception as e:
                # Fail-safe teardown: an exception mid-warp must never leave
                # the overlay parked on screen showing a stale warped frame.
                _log(f'[genie] frame {state["i"]} error: {e}')
                state['alive'] = False
                cleanup()
                if not reported['fired']:
                    done(False)

        frame()
        return True

    def _genie_step(self, gp, a0, a1, step, total, opening):
        """Fallback funnel-squash animation (used when snapshots unavailable)."""
        if opening and (not self.visible or not self.root.winfo_exists()):
            return
        if not opening and (self.visible or not self.root.winfo_exists()):
            return

        t = step / total

        wx, wy = gp['wx'], gp['wy']
        ww, wh = gp['ww'], gp['wh']
        ax, ay = gp['ax'], gp['ay']

        # Window bottom-center (start) and icon center (end)
        bot_start_x = wx + ww // 2
        bot_start_y = wy + wh

        if opening:
            # Reverse: icon → window.  Use (1-t) to go from icon to full.
            r = 1 - t
            # Bottom-center tracks from icon to window bottom
            eb = r ** 2.2            # bottom pos eases in (stays near icon early)
            ew = r ** 1.5            # width contracts
            eh = r ** 1.2            # height contracts

            # Current bottom-center position (moving from window-bottom → icon)
            bot_x = int(bot_start_x + (ax - bot_start_x) * eb)
            bot_y = int(bot_start_y + (ay - bot_start_y) * eb)

            # Current size (shrinks toward 4)
            cw = max(4, int(ww - (ww - 4) * ew))
            ch = max(4, int(wh - (wh - 4) * eh))

            # Position from bottom-center
            cx = bot_x - cw // 2
            cy = bot_y - ch
        else:
            # Close: window → icon
            eb = t ** 1.4            # bottom moves to icon steadily
            ew = t ** 1.8            # width narrows faster
            eh = t ** 3.0            # height squishes last (funnel!)

            # Current bottom-center (moving from window-bottom → icon)
            bot_x = int(bot_start_x + (ax - bot_start_x) * eb)
            bot_y = int(bot_start_y + (ay - bot_start_y) * eb)

            # Current size
            cw = max(4, int(ww - (ww - 4) * ew))
            ch = max(4, int(wh - (wh - 4) * eh))

            # Position from bottom-center
            cx = bot_x - cw // 2
            cy = bot_y - ch

        ca = a0 + (a1 - a0) * t

        self.root.geometry(f'{cw}x{ch}+{cx}+{cy}')
        self.root.attributes('-alpha', ca)

        if step < total:
            self.root.after(ANIM_INTERVAL_MS, lambda: self._genie_step(gp, a0, a1,
                                                           step + 1, total, opening))
        elif not opening:
            self.root.withdraw()
            self.root.geometry(f'{ww}x{wh}+{wx}+{wy}')

    def hide(self) -> None:
        self.root.after(0, self._hide)

    def _hide(self) -> None:
        """Genie effect: the window is photographed, then its image warps
        into the floating dot while the real window hides instantly."""
        if not self.visible or self._animating:
            return

        wx = self.root.winfo_x()
        wy = self.root.winfo_y()
        ww = self.root.winfo_width()
        wh = self.root.winfo_height()
        # Record geometry now — the save wrapper only captures it while visible
        try:
            self.store.geometry = f'{ww}x{wh}+{wx}+{wy}'
        except Exception:
            pass
        self.visible = False
        self._save()

        anchor_x, anchor_y = self._get_fi_center()

        # ── True genie: photograph the window, hide it, warp the photo ──
        if (getattr(self.store, 'genie', True)
                and Image is not None and ImageGrab is not None
                and ww > 8 and wh > 8):
            try:
                snap = ImageGrab.grab((wx, wy, wx + ww, wy + wh)).convert('RGBA')
                self._last_snapshot = snap
            except Exception as e:
                _log(f'[genie] snapshot failed: {e}')

            if getattr(self, '_last_snapshot', None) is not None:
                self._animating = True

                def finish(ok=True):
                    self.root.withdraw()
                    self.root.geometry(f'{ww}x{wh}+{wx}+{wy}')
                    self._animating = False

                # Hide the real window first — the overlay takes over visually
                self.root.withdraw()
                if self._play_genie(ww, wh, anchor_x, anchor_y,
                                    opening=False, done=finish,
                                    ox=wx, oy=wy):
                    return
                # Playback refused: restore the window (still visible)
                self._animating = False
                self.root.deiconify()
                self.visible = True

        # ── Fallback: original funnel-squash ──
        current_alpha = 0.55 if self._theme == 'glass' else 0.97
        gp = {
            'wx': wx, 'wy': wy, 'ww': ww, 'wh': wh,
            'ax': anchor_x, 'ay': anchor_y,
        }
        self._genie_step(gp, current_alpha, 0.0, 0, 18, opening=False)

    def _quit_app(self) -> None:
        """Thread-safe quit entry point. Safe to call from pystray's background thread.
        Schedules the actual teardown on the Tk main thread via after()."""
        try:
            self.root.after(0, self._do_quit)
        except Exception:
            pass  # mainloop already gone — nothing to do

    def _do_quit(self) -> None:
        """Actual teardown — always runs on the main thread (called via after())."""
        try:
            self._save()
        except Exception:
            pass
        try:
            self.tray.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # ── Keyboard Shortcuts ───────────────────────────────────────────────────
    def _bind_shortcuts(self):
        self.root.bind('<Control-n>', lambda e: self._focus_add())
        self.root.bind('<Control-N>', lambda e: self._focus_add())
        self.root.bind('<Escape>',    lambda e: self._on_escape())
        self.root.bind('<Delete>',    lambda e: self._delete_focused())
        self.root.bind('<Control-z>', lambda e: self._undo_delete())
        self.root.bind('<Control-Z>', lambda e: self._undo_delete())
        self.root.bind('<Control-f>', lambda e: self._search_entry.focus_set())
        self.root.bind('<Control-F>', lambda e: self._search_entry.focus_set())
        self.root.bind('<Control-e>', lambda e: self._export_list_md())
        self.root.bind('<Control-E>', lambda e: self._export_list_md())
        self.root.bind('<Control-g>', lambda e: self._toggle_genie())
        self.root.bind('<Control-G>', lambda e: self._toggle_genie())

    def _toggle_genie(self) -> None:
        """Ctrl+G: switch between the true genie warp and the classic
        funnel-squash. Persisted across restarts."""
        self.store.genie = not getattr(self.store, 'genie', True)
        self._save()
        state = 'ON' if self.store.genie else 'OFF'
        _log(f'[genie] toggled {state}')
        self._toast(f'Genie animation: {state}')

    def _toast(self, text: str, ms: int = 1300) -> None:
        """Small transient accent-colored notice near the widget header."""
        t = tk.Toplevel(self.root)
        t.overrideredirect(True)
        t.attributes('-topmost', True)
        t.configure(bg=C['accent'])
        x = self.root.winfo_x() + 16
        y = self.root.winfo_y() + HEADER_HEIGHT + 8
        t.geometry(f'+{x}+{y}')
        tk.Label(t, text=text, bg=C['accent'], fg=C['white'],
                 font=('Segoe UI', 9, 'bold'), padx=12, pady=5).pack()
        t.after(ms, t.destroy)

    def _on_escape(self):
        """Escape clears search first, then hides window."""
        if hasattr(self, '_search_var') and self._search_var.get():
            self._search_var.set('')
        else:
            self._hide()

    def _focus_add(self):
        self.ae.focus_set()

    def _delete_task(self, tid: int) -> None:
        """Central delete: removes task by ID, pushes to undo stack, saves & re-renders."""
        if self.store.delete_task(tid):
            self._save()
            self._render()
            self._show_undo_bar()

    def _delete_focused(self):
        focused = self.root.focus_get()
        if focused and hasattr(focused, '_task_id'):
            self._delete_task(focused._task_id)

    # ── Drag / Resize / Minimize ─────────────────────────────────────────────
    def _drag_start(self, e: tk.Event) -> None:
        """Record press position. Actual drag only starts after threshold is exceeded."""
        self._press_x = e.x_root
        self._press_y = e.y_root
        self._dx = e.x_root - self.root.winfo_x()
        self._dy = e.y_root - self.root.winfo_y()
        self._drag_active = False

    def _drag_move(self, e: tk.Event) -> None:
        """Move window, but only after mouse has moved ≥ DRAG_THRESHOLD pixels.
        This allows close/minimize button clicks to pass through without starting a drag."""
        if not self._drag_active:
            moved = abs(e.x_root - self._press_x) + abs(e.y_root - self._press_y)
            if moved < DRAG_THRESHOLD:
                return
            self._drag_active = True
        self.root.geometry(f'+{e.x_root - self._dx}+{e.y_root - self._dy}')
        pass  # geometry tracked by store

    def _resize_start(self, e: tk.Event) -> None:
        self._rw = self.root.winfo_width()
        self._rh = self.root.winfo_height()
        self._rx = e.x_root
        self._ry = e.y_root

    def _resize_move(self, e: tk.Event) -> None:
        new_w = max(MIN_WIDTH,  self._rw + e.x_root - self._rx)
        new_h = max(MIN_HEIGHT, self._rh + e.y_root - self._ry)
        self.root.geometry(f'{new_w}x{new_h}')
        pass  # geometry tracked by store

    def _toggle_minimize(self) -> None:
        if self._minimized:
            self.root.geometry(f'{self.root.winfo_width()}x{self._full_h}')
            self._minimized = False
        else:
            self._full_h = self.root.winfo_height()
            self.root.geometry(f'{self.root.winfo_width()}x{MINIMIZED_HEIGHT}')
            self._minimized = True

    # ── Theme ────────────────────────────────────────────────────────────────
    def _toggle_theme(self) -> None:
        """Cycle themes: light → dark → transparent (semi-transparent dark) → light."""
        global C
        cycle = ['light', 'dark', 'glass']
        idx = cycle.index(self._theme) if self._theme in cycle else 0
        self._theme = cycle[(idx + 1) % len(cycle)]
        # Glass uses dark palette with reduced alpha
        palette_key = 'dark' if self._theme == 'glass' else self._theme
        C = THEMES[palette_key]
        self.root.configure(bg=C['hdr'])
        # Set window transparency
        if self._theme == 'glass':
            self.root.attributes('-alpha', 0.55)
        else:
            self.root.attributes('-alpha', 0.97)
        # Destroy all root children except float_icon Toplevel
        fi = getattr(self, 'float_icon', None)
        for w in self.root.winfo_children():
            if w is not fi:
                w.destroy()
        self._build()
        self._render()
        # Regenerate float icon images for new theme
        if fi and fi.winfo_exists():
            self._fi_img_cache.clear()  # invalidate cache for new accent color
            self._fi_img_normal = self._make_fi_image('#18181b')
            self._fi_img_hover  = self._make_fi_image(C['accent'])
            if getattr(self, '_fi_layered', False):
                self._fi_cur_rgba = (self._fi_img_hover if self._fi_hovering
                                     else self._fi_img_normal)
                self._update_fi_layered()
            else:
                photo = (self._make_fi_photo(C['accent']) if self._fi_hovering
                         else self._make_fi_photo('#18181b'))
                self._fi_lbl.config(image=photo)
        self._save()

    # ── Build ────────────────────────────────────────────────────────────────
    def _build(self):
        # Header
        hdr = tk.Frame(self.root, bg=C['hdr'], height=42)
        hdr.pack(fill='x'); hdr.pack_propagate(False)
        for w in [hdr]:
            w.bind('<ButtonPress-1>', self._drag_start)
            w.bind('<B1-Motion>',     self._drag_move)

        # Sun logo + title
        self._hdr_logo_img = self._make_header_logo()
        logo_lbl = tk.Label(hdr, image=self._hdr_logo_img, bg=C['hdr'], padx=10)
        logo_lbl.pack(side='left', fill='y')
        logo_lbl.bind('<ButtonPress-1>', self._drag_start)
        logo_lbl.bind('<B1-Motion>',     self._drag_move)
        title_lbl = tk.Label(hdr, text='Goals', bg=C['hdr'], fg=C['white'],
                             font=('Segoe UI', 10, 'bold'), cursor='arrow')
        title_lbl.pack(side='left', fill='y')
        title_lbl.bind('<ButtonPress-1>', self._drag_start)
        title_lbl.bind('<B1-Motion>',     self._drag_move)

        # Theme icon reflects current state
        theme_icon = {'light': '◐', 'dark': '◑', 'glass': '◎'}.get(self._theme, '◐')
        for txt, side, fn, hc in [
            ('✕','right',  self._hide,            C['red']),
            (theme_icon,'right',  self._toggle_theme,    C['accent']),
            ('≡','right',  self._toggle_stats,    C['accent']),
        ]:
            lbl = tk.Label(hdr, text=txt, bg=C['hdr'], fg=C['z500'],
                           font=('Segoe UI', 11), padx=10, cursor='hand2')
            lbl.pack(side=side, fill='y')
            lbl.bind('<Button-1>', lambda e, f=fn: f())
            lbl.bind('<Enter>', lambda e, b=lbl, hcl=hc: b.config(fg=hcl))
            lbl.bind('<Leave>', lambda e, b=lbl: b.config(fg=C['z500']))

        self.badge = tk.Label(hdr, text='', bg=C['hdr'], fg=C['z600'], font=('Segoe UI',8,'bold'), padx=4)
        self.badge.pack(side='right')

        # List selector pills
        lf = tk.Frame(self.root, bg=C['mid'], height=26)
        lf.pack(fill='x'); lf.pack_propagate(False)
        for name in self.store.all_lists:
            active = name == self.store.current_list
            pill = tk.Label(lf, text=name, bg=C['accent'] if active else C['mid'],
                            fg=C['white'] if active else C['z500'],
                            font=('Segoe UI', 7, 'bold'), padx=10, cursor='hand2')
            pill.pack(side='left', fill='y', padx=(2,0))
            pill.bind('<Button-1>', lambda e, n=name: self._switch_list(n))
            pill.bind('<Button-3>', lambda e, n=name: self._list_context_menu(e, n))
        # Add list button
        add_pill = tk.Label(lf, text='+', bg=C['mid'], fg=C['z500'],
                            font=('Segoe UI', 9, 'bold'), padx=8, cursor='hand2')
        add_pill.pack(side='left', fill='y')
        add_pill.bind('<Button-1>', lambda e: self._add_list_dialog())

        # Tabs (Sleek Segmented Controls)
        tf = tk.Frame(self.root, bg=C['hdr'], height=30)
        tf.pack(fill='x'); tf.pack_propagate(False)
        self.tabs = {}
        for n in ['all','active','done']:
            b = tk.Label(tf, text=n.capitalize(), bg=C['hdr'], fg=C['z500'],
                         font=('Segoe UI',8,'bold'), padx=14, cursor='hand2')
            b.pack(side='left', fill='y')
            b.bind('<Button-1>', lambda e, n=n: self._set_filter(n))
            self.tabs[n] = b
        self._update_tabs()

        # Sort toggle button (right side of tab bar)
        sort_icon = SORT_ICONS.get(self.store.sort_mode, '⇅')
        sort_tip = SORT_LABELS.get(self.store.sort_mode, 'Manual')
        is_sorted = self.store.sort_mode != 'manual'
        self._sort_btn = tk.Label(tf, text=sort_icon, bg=C['hdr'],
                                  fg=C['accent'] if is_sorted else C['z500'],
                                  font=('Segoe UI', 8, 'bold'), padx=10, cursor='hand2')
        self._sort_btn.pack(side='right', fill='y')
        self._sort_btn.bind('<Button-1>', lambda e: self._cycle_sort())
        self._sort_btn.bind('<Enter>', lambda e: self._sort_btn.config(fg=C['accent']))
        self._sort_btn.bind('<Leave>', lambda e: self._sort_btn.config(
            fg=C['accent'] if self.store.sort_mode != 'manual' else C['z500']))

        tk.Frame(self.root, bg=C['border'], height=1).pack(fill='x')

        # Search bar (always visible)
        self._search_bar = tk.Frame(self.root, bg=C['card'])
        self._search_var = tk.StringVar()
        self._search_var.trace_add('write', lambda *_: self._on_search_changed())
        tk.Label(self._search_bar, text='🔍', bg=C['card'], fg=C['dim'],
                 font=('Segoe UI', 9), padx=8).pack(side='left')
        self._search_entry = tk.Entry(self._search_bar, textvariable=self._search_var,
                                       bg=C['card'], fg=C['text'], relief='flat',
                                       font=('Segoe UI', 9), insertbackground=C['text'])
        self._search_entry.pack(side='left', fill='x', expand=True, pady=4)
        self._search_bar.pack(fill='x')
        tk.Frame(self.root, bg=C['border'], height=1).pack(fill='x')

        # ── Bottom elements packed FIRST (from bottom up) so they keep
        #    their space even when the window is resized very small. ──

        # Resize grip (bottommost)
        g = tk.Label(self.root, text='⠿', bg=C['hdr'], fg=C['z700'], font=('Segoe UI',9), cursor='sizing')
        g.pack(side='bottom', fill='x')
        g.bind('<ButtonPress-1>', self._resize_start)
        g.bind('<B1-Motion>',     self._resize_move)

        # Premium Add Task Input Bar
        af = tk.Frame(self.root, bg=C['card'], height=44)
        af.pack(side='bottom', fill='x'); af.pack_propagate(False)
        tk.Label(af, text='+', bg=C['card'], fg=C['dim'], font=('Segoe UI',15), padx=12).pack(side='left')
        self.av = tk.StringVar()
        self.ae = tk.Entry(af, textvariable=self.av, bg=C['card'], fg=C['text'],
                           relief='flat', font=('Segoe UI',10), insertbackground=C['text'])
        self.ae.pack(side='left', fill='both', expand=True)
        self.ae.bind('<Return>', self._on_add_return)
        
        go = tk.Label(af, text='↵', bg=C['hdr'], fg=C['white'], font=('Segoe UI',12), width=3, cursor='hand2')
        go.pack(side='right', fill='y')
        go.bind('<Button-1>', lambda e: self._add())
        go.bind('<Enter>', lambda e: go.config(bg=C['mid']))
        go.bind('<Leave>', lambda e: go.config(bg=C['hdr']))

        self._input_sep = tk.Frame(self.root, bg=C['border'], height=1)
        self._input_sep.pack(side='bottom', fill='x')

        # Undo bar (hidden by default — shown between body and input on delete)
        self._undo_bar = tk.Frame(self.root, bg=C['accent'], height=32)
        self._undo_bar.pack_propagate(False)
        self._undo_lbl = tk.Label(self._undo_bar, text='Task deleted', bg=C['accent'],
                                   fg=C['white'], font=('Segoe UI',9), padx=10)
        self._undo_lbl.pack(side='left', fill='y')
        ub = tk.Label(self._undo_bar, text='Undo', bg=C['accent'], fg=C['white'],
                      font=('Segoe UI',9,'bold'), padx=10, cursor='hand2')
        ub.pack(side='right', fill='y')
        ub.bind('<Button-1>', lambda e: self._undo_delete())
        # Not packed yet — shown on delete

        # ── Body fills remaining middle space ──
        body = tk.Frame(self.root, bg=C['bg'])
        body.pack(fill='both', expand=True)
        self.body_frame = body
        self.cv = tk.Canvas(body, bg=C['bg'], highlightthickness=0, bd=0)
        self.tf2 = tk.Frame(self.cv, bg=C['bg'])
        self.tf2.bind('<Configure>', lambda e: self.cv.configure(scrollregion=self.cv.bbox('all')))
        self._win = self.cv.create_window((0,0), window=self.tf2, anchor='nw')
        self.cv.bind('<Configure>', lambda e: self.cv.itemconfig(self._win, width=e.width))
        self.cv.pack(fill='both', expand=True)
        for w in [self.cv, self.tf2]:
            w.bind('<MouseWheel>', self._on_mousewheel)
            w.bind('<Button-4>',   self._on_mousewheel)
            w.bind('<Button-5>',   self._on_mousewheel)

    # ── List Management ──────────────────────────────────────────────────────
    def _switch_list(self, name: str) -> None:
        """Switch to a different task list."""
        if self.store.switch_list(name):
            self._expanded_id = None
            self._save()
            self._rebuild_ui()

    def _rebuild_ui(self) -> None:
        """Full UI rebuild (used after list switch/add/delete)."""
        # Invalidate differential rendering cache
        self._row_cache.clear()
        self._rendered_ids.clear()
        fi = getattr(self, 'float_icon', None)
        for w in self.root.winfo_children():
            if w is not fi:
                w.destroy()
        self._build()
        self._render()

    def _add_list_dialog(self) -> None:
        """Show a small popup to create a new list."""
        dlg = tk.Toplevel(self.root)
        dlg.overrideredirect(True)
        dlg.attributes('-topmost', True)
        dlg.configure(bg=C['card'])
        dlg.geometry(f'200x36+{self.root.winfo_x()+40}+{self.root.winfo_y()+70}')
        var = tk.StringVar()
        ent = tk.Entry(dlg, textvariable=var, bg=C['border'], fg=C['text'],
                       relief='flat', font=('Segoe UI', 9), insertbackground=C['text'])
        ent.pack(fill='both', expand=True, padx=6, pady=6)
        ent.focus_set()
        def _create(e=None):
            name = var.get().strip()[:20]
            if self.store.add_list(name):
                dlg.destroy()
                self._switch_list(name)
            else:
                dlg.destroy()
        ent.bind('<Return>', _create)
        ent.bind('<Escape>', lambda e: dlg.destroy())
        self._menu_open = True
        dlg.bind('<Destroy>', lambda e: setattr(self, '_menu_open', False))

    def _list_context_menu(self, e, name: str) -> None:
        """Right-click menu on a list pill: rename / delete."""
        menu = tk.Menu(self.root, tearoff=0, bg=C['card'], fg=C['text'],
                       font=('Segoe UI', 9), activebackground=C['border'])
        menu.add_command(label='✏ Rename', command=lambda: self._rename_list_dialog(name))
        if len(self.store.all_lists) > 1:
            menu.add_command(label='🗑 Delete', foreground=C['red'],
                             command=lambda: self._delete_list(name))
        menu.add_separator()
        menu.add_command(label='📝 Export list', command=lambda: self._export_list_md(name))
        menu.add_command(label='📚 Export all lists', command=lambda: self._export_all_md())
        self._menu_open = True
        menu.bind('<Unmap>', lambda e: self.root.after(300, self._close_menu))
        menu.tk_popup(e.x_root, e.y_root)
        self.root.after(10000, self._close_menu)

    def _rename_list_dialog(self, old_name: str) -> None:
        """Popup to rename a list."""
        dlg = tk.Toplevel(self.root)
        dlg.overrideredirect(True)
        dlg.attributes('-topmost', True)
        dlg.configure(bg=C['card'])
        dlg.geometry(f'200x36+{self.root.winfo_x()+40}+{self.root.winfo_y()+70}')
        var = tk.StringVar(value=old_name)
        ent = tk.Entry(dlg, textvariable=var, bg=C['border'], fg=C['text'],
                       relief='flat', font=('Segoe UI', 9), insertbackground=C['text'])
        ent.pack(fill='both', expand=True, padx=6, pady=6)
        ent.focus_set()
        ent.select_range(0, 'end')
        def _rename(e=None):
            new_name = var.get().strip()[:20]
            if self.store.rename_list(old_name, new_name):
                dlg.destroy()
                self._save()
                self._rebuild_ui()
            else:
                dlg.destroy()
        ent.bind('<Return>', _rename)
        ent.bind('<Escape>', lambda e: dlg.destroy())
        self._menu_open = True
        dlg.bind('<Destroy>', lambda e: setattr(self, '_menu_open', False))

    def _delete_list(self, name: str) -> None:
        """Delete a list (cannot delete the last one)."""
        if self.store.delete_list(name):
            self._save()
            self._rebuild_ui()

    def _move_task_to_list(self, task: dict, target_list: str) -> None:
        """Move a task from the current list to another list."""
        self._menu_open = False
        if self.store.move_task(task, target_list):
            self._save()
            self._render()
            self._show_move_toast(task['text'], target_list)

    def _show_move_toast(self, task_text: str, target: str) -> None:
        """Brief toast confirming a task was moved."""
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes('-topmost', True)
        popup.configure(bg=C['accent'])
        display = task_text[:25] + '…' if len(task_text) > 25 else task_text
        pw, ph = 260, 36
        popup.geometry(f'{pw}x{ph}+{self.root.winfo_x() + 15}+{self.root.winfo_y() + 50}')
        tk.Label(popup, text=f'→ Moved to {target}', bg=C['accent'], fg=C['white'],
                 font=('Segoe UI', 9, 'bold'), padx=12).pack(fill='both', expand=True)
        popup.after(2500, popup.destroy)
        popup.bind('<Button-1>', lambda e: popup.destroy())

    # ── Export ─────────────────────────────────────────────────────────────
    def _export_list_md(self, name: str | None = None) -> None:
        """Export a single list to markdown file."""
        from tkinter import filedialog
        name = name or self.store.current_list
        md = self.store.format_list_md(name)
        safe_name = name.replace(' ', '_').lower()
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title=f'Export "{name}"',
            initialfile=f'{safe_name}.md',
            defaultextension='.md',
            filetypes=[('Markdown', '*.md'), ('Text', '*.txt'), ('All', '*.*')],
        )
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(md)
            self._show_export_toast(path)

    def _export_all_md(self) -> None:
        """Export all lists to a single markdown file."""
        from tkinter import filedialog
        md = self.store.format_all_md()
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title='Export all lists',
            initialfile='goals_all.md',
            defaultextension='.md',
            filetypes=[('Markdown', '*.md'), ('Text', '*.txt'), ('All', '*.*')],
        )
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(md)
            self._show_export_toast(path)

    def _show_export_toast(self, path: str) -> None:
        """Brief toast notification confirming export."""
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes('-topmost', True)
        popup.configure(bg=C['accent'])
        fname = os.path.basename(path)
        pw, ph = 240, 36
        popup.geometry(f'{pw}x{ph}+{self.root.winfo_x() + 20}+{self.root.winfo_y() + 50}')
        tk.Label(popup, text=f'✓ Exported to {fname}', bg=C['accent'], fg=C['white'],
                 font=('Segoe UI', 9, 'bold'), padx=12).pack(fill='both', expand=True)
        popup.after(3000, popup.destroy)
        popup.bind('<Button-1>', lambda e: popup.destroy())

    # ── Undo ─────────────────────────────────────────────────────────────────
    def _show_undo_bar(self) -> None:
        """Show the undo toast bar. Auto-dismisses after UNDO_TIMEOUT_MS."""
        if self._undo_timer_id:
            self.root.after_cancel(self._undo_timer_id)
        self._undo_bar.pack(fill='x', before=self._input_sep)
        self._undo_timer_id = self.root.after(UNDO_TIMEOUT_MS, self._dismiss_undo)

    def _dismiss_undo(self) -> None:
        """Hide the undo bar."""
        if self._undo_timer_id:
            self.root.after_cancel(self._undo_timer_id)
            self._undo_timer_id = None
        self._undo_bar.pack_forget()

    def _undo_delete(self) -> None:
        """Restore the most recently deleted task — back into its ORIGINAL
        list, following the view there if pop_undo had to switch lists."""
        prev_list = self.store.current_list
        res = self.store.pop_undo()
        if res:
            self._dismiss_undo()
            self._save()
            if self.store.current_list != prev_list:
                # Undo restored into another list — rebuild to show it
                self._expanded_id = None
                self._rebuild_ui()
            else:
                self._render()

    # ── Priority ─────────────────────────────────────────────────────────────
    def _set_priority(self, task: dict, priority: str | None) -> None:
        """Set a task's priority and re-render."""
        self._menu_open = False
        self.store.set_priority(task, priority)
        self._save()
        self._render()

    def _set_due(self, task: dict, due_str: str | None) -> None:
        """Set a task's due date (ISO format string or None) and re-render."""
        self._menu_open = False
        self.store.set_due(task, due_str)
        if due_str is None:
            self._reminded_ids.discard(task['id'])
        self._save()
        self._render()

    def _check_reminders(self) -> None:
        """Poll for overdue tasks and show a reminder toast.
        get_overdue() marks tasks via persisted 'reminded_for', so save if
        anything fired to avoid re-notifying on next launch."""
        due_tasks = self.store.get_overdue()
        for t in due_tasks:
            self._show_reminder(t)
        if due_tasks:
            self._save()
        self.root.after(REMINDER_POLL_MS, self._check_reminders)

    def _show_reminder(self, task: dict) -> None:
        """Show a small reminder popup for an overdue/due-today task."""
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes('-topmost', True)
        popup.configure(bg=C['hdr'])
        sw = self.root.winfo_screenwidth()
        pw, ph = 280, 60
        popup.geometry(f'{pw}x{ph}+{sw - pw - 30}+30')
        tk.Label(popup, text='⏰ Task Due!', bg=C['hdr'], fg='#ef4444',
                 font=('Segoe UI', 10, 'bold'), anchor='w', padx=12, pady=4).pack(fill='x')
        tk.Label(popup, text=task['text'][:40], bg=C['hdr'], fg=C['white'],
                 font=('Segoe UI', 9), anchor='w', padx=12).pack(fill='x')
        popup.after(6000, popup.destroy)
        popup.bind('<Button-1>', lambda e: popup.destroy())

    # ── Statistics ─────────────────────────────────────────────────────────
    def _toggle_stats(self) -> None:
        """Toggle the statistics panel visibility."""
        self._show_stats = not self._show_stats
        self._render()

    def _build_stats_panel(self) -> None:
        """Render a compact stats panel at the top of the task list."""
        s = self.store.compute_stats()
        panel = tk.Frame(self.tf2, bg=C['card'], padx=14, pady=10)
        panel.pack(fill='x', pady=(0, 1))

        # Title row
        tk.Label(panel, text='Statistics', bg=C['card'], fg=C['text'],
                 font=('Segoe UI', 9, 'bold'), anchor='w').pack(fill='x')
        tk.Frame(panel, bg=C['border'], height=1).pack(fill='x', pady=(4, 8))

        # Metric cards row
        metrics_f = tk.Frame(panel, bg=C['card'])
        metrics_f.pack(fill='x')

        metrics = [
            ('🟢', str(s['done_today']), 'Today'),
            ('📅', str(s['done_week']),  'This week'),
            ('✅', str(s['done']),       'Completed'),
            ('📋', str(s['pending']),    'Pending'),
        ]
        for emoji, value, label in metrics:
            mf = tk.Frame(metrics_f, bg=C['card'])
            mf.pack(side='left', expand=True, fill='x')
            tk.Label(mf, text=emoji, bg=C['card'], font=('Segoe UI', 8)).pack()
            tk.Label(mf, text=value, bg=C['card'], fg=C['text'],
                     font=('Segoe UI', 12, 'bold')).pack()
            tk.Label(mf, text=label, bg=C['card'], fg=C['dim'],
                     font=('Segoe UI', 7)).pack()

        tk.Frame(panel, bg=C['border'], height=1).pack(fill='x', pady=(8, 6))

        # Completion rate bar
        rate_f = tk.Frame(panel, bg=C['card'])
        rate_f.pack(fill='x')
        tk.Label(rate_f, text=f'Completion rate', bg=C['card'], fg=C['dim'],
                 font=('Segoe UI', 7), anchor='w').pack(side='left')
        tk.Label(rate_f, text=f'{s["rate"]}%', bg=C['card'], fg=C['accent'],
                 font=('Segoe UI', 7, 'bold'), anchor='e').pack(side='right')

        # Progress bar
        bar_bg = tk.Frame(panel, bg=C['border'], height=6)
        bar_bg.pack(fill='x', pady=(2, 6))
        bar_bg.update_idletasks()
        bar_w = max(bar_bg.winfo_width(), 200)
        fill_w = max(1, int(bar_w * s['rate'] / 100)) if s['rate'] > 0 else 0
        if fill_w > 0:
            bar_fill = tk.Frame(bar_bg, bg=C['accent'], height=6, width=fill_w)
            bar_fill.place(x=0, y=0, height=6, width=fill_w)

        # Streak
        if s['streak'] > 0:
            streak_f = tk.Frame(panel, bg=C['card'])
            streak_f.pack(fill='x')
            tk.Label(streak_f, text='🔥', bg=C['card'],
                     font=('Segoe UI', 9)).pack(side='left')
            tk.Label(streak_f, text=f'{s["streak"]} day streak',
                     bg=C['card'], fg=C['text'],
                     font=('Segoe UI', 8, 'bold')).pack(side='left', padx=(2, 0))

    def _close_menu(self) -> None:
        """Reset menu-open flag so auto-hide can resume."""
        self._menu_open = False

    # ── Sort / Filter / Render ────────────────────────────────────────────────
    def _cycle_sort(self) -> None:
        """Cycle through sort modes: manual → priority → due → name → manual."""
        idx = SORT_MODES.index(self.store.sort_mode) if self.store.sort_mode in SORT_MODES else 0
        self.store.sort_mode = SORT_MODES[(idx + 1) % len(SORT_MODES)]
        self._save()
        self._rebuild_ui()

    def _set_filter(self, f: str) -> None:
        self.filter = f
        self._update_tabs()
        self._render()

    def _update_tabs(self) -> None:
        for n, b in self.tabs.items():
            b.config(fg=C['white'] if n == self.filter else C['z500'],
                     bg=C['mid'] if n == self.filter else C['hdr'])

    def _on_search_changed(self) -> None:
        """Called when search text changes — debounced re-render with filter."""
        if self._search_debounce_id:
            self.root.after_cancel(self._search_debounce_id)
        def _do_search():
            self._search_debounce_id = None
            self._search_query = self._search_var.get()
            self._render()
        self._search_debounce_id = self.root.after(SEARCH_DEBOUNCE_MS, _do_search)

    @staticmethod
    def _task_visual_key(t: dict, expanded_id: int | None) -> tuple:
        """Return a hashable key representing the visual state of a task row."""
        return (
            t.get('done'),
            t.get('text'),
            t.get('priority'),
            t.get('due'),
            expanded_id == t['id'],
            len(t.get('subtasks', [])),
            sum(1 for s in t.get('subtasks', []) if s.get('done')),
        )

    def _render(self) -> None:
        """Smart render: updates only changed rows when the task list structure
        hasn't changed. Falls back to full rebuild for structural changes.
        Guarded against re-entrant calls."""
        if self._rendering:
            return
        self._rendering = True
        try:
            p = sum(1 for t in self.store.tasks if not t['done'])
            self.badge.config(text=f'{p} left' if p else '')
            self._update_tray_title()

            ts = self.store.get_filtered(self.filter, self._search_query)
            new_ids = [t['id'] for t in ts]

            # Determine if in-place update is possible
            structure_same = (
                new_ids == self._rendered_ids
                and self._show_stats == self._rendered_stats
                and self._expanded_id == self._rendered_expanded
            )

            if structure_same and new_ids:
                # ── Fast path: only update changed rows in-place ──
                for t in ts:
                    old_key = self._row_cache.get(t['id'], {}).get('_vkey')
                    new_key = self._task_visual_key(t, self._expanded_id)
                    if old_key != new_key:
                        self._update_row_inplace(t)
                        self._row_cache[t['id']]['_vkey'] = new_key
            else:
                # ── Full rebuild ──
                for w in self.tf2.winfo_children():
                    w.destroy()
                self._row_cache.clear()

                if self._show_stats:
                    self._build_stats_panel()

                if not ts:
                    empty_msg = 'Stats only \u2014 no tasks match filter' if self._show_stats else 'Nothing here  \u2713'
                    tk.Label(self.tf2, text=empty_msg, bg=C['bg'], fg=C['dim'],
                             font=('Segoe UI', 10), pady=30).pack()
                else:
                    for t in ts:
                        self._row(t)

                self._rendered_ids = new_ids
                self._rendered_stats = self._show_stats
                self._rendered_expanded = self._expanded_id
        finally:
            self._rendering = False

    def _update_row_inplace(self, task: dict) -> None:
        """Update an existing row's widgets without destroying/recreating it."""
        tid = task['id']
        cache = self._row_cache.get(tid)
        if not cache or not cache['row'].winfo_exists():
            return

        done = task['done']
        priority = task.get('priority')
        row = cache['row']

        # ── Checkbox ──
        cache['cb'].config(
            text='\u2611' if done else '\u2610',
            fg=C['accent'] if done else C['dim'],
            padx=10 if not priority else 8,
        )

        # ── Text ──
        cache['ev'].set(task['text'])
        cache['ent'].config(
            fg=C['done'] if done else C['text'],
            font=('Segoe UI', 9) + (('overstrike',) if done else ()),
        )

        # ── Priority stripe ──
        old_pri = cache.get('_priority')
        if priority != old_pri:
            # Remove old stripe
            if cache.get('dot') and cache['dot'].winfo_exists():
                cache['dot'].destroy()
                cache['dot'] = None
            # Add new stripe
            if priority and priority in PRIORITY_COLORS:
                dot = tk.Frame(row, bg=PRIORITY_COLORS[priority], width=4)
                dot.pack(side='left', fill='y', before=cache['cb'])
                dot.pack_propagate(False)
                cache['dot'] = dot
            cache['_priority'] = priority

        # ── Due date label ──
        if cache.get('due_lbl') and cache['due_lbl'].winfo_exists():
            cache['due_lbl'].destroy()
            cache['due_lbl'] = None
        due_str = task.get('due')
        if due_str and not done:
            try:
                due_d = date.fromisoformat(due_str)
                today = date.today()
                diff = (due_d - today).days
                if diff < 0:
                    due_fg, due_txt = '#ef4444', f'{-diff}d overdue'
                elif diff == 0:
                    due_fg, due_txt = '#f97316', 'Today'
                elif diff == 1:
                    due_fg, due_txt = C['dim'], 'Tomorrow'
                else:
                    due_fg, due_txt = C['dim'], due_d.strftime('%b %d')
                due_lbl = tk.Label(row, text=due_txt, bg=C['card'], fg=due_fg,
                                   font=('Segoe UI', 7), padx=6, pady=8)
                due_lbl.pack(side='right')
                cache['due_lbl'] = due_lbl
            except Exception:
                pass

    def _row(self, task: dict) -> None:
        """Build one task row and cache widget references for differential updates."""
        row = tk.Frame(self.tf2, bg=C['card'], pady=0)
        row.pack(fill='x', pady=(0,1))
        done = task['done']
        priority = task.get('priority')

        # Priority color stripe
        dot_widget = None
        if priority and priority in PRIORITY_COLORS:
            dot_widget = tk.Frame(row, bg=PRIORITY_COLORS[priority], width=4)
            dot_widget.pack(side='left', fill='y')
            dot_widget.pack_propagate(False)
        
        cb = tk.Label(row, text='☑' if done else '☐', bg=C['card'],
                      fg=C['accent'] if done else C['dim'],
                      font=('Segoe UI',13), padx=10 if not priority else 8, pady=8, cursor='hand2')
        cb.pack(side='left')
        
        ev = tk.StringVar(value=task['text'])
        ent = tk.Entry(row, textvariable=ev, bg=C['card'],
                       fg=C['done'] if done else C['text'],
                       relief='flat', font=('Segoe UI',9)+( ('overstrike',) if done else ()),
                       insertbackground=C['text'], bd=0)
        ent.pack(side='left', fill='x', expand=True, pady=8, ipady=1)
        ent._task_id = task['id']

        # Due date label (right side)
        due_lbl_ref = None
        due_str = task.get('due')
        if due_str and not done:
            try:
                due_d = date.fromisoformat(due_str)
                today = date.today()
                diff = (due_d - today).days
                if diff < 0:
                    due_fg, due_txt = '#ef4444', f'{-diff}d overdue'
                elif diff == 0:
                    due_fg, due_txt = '#f97316', 'Today'
                elif diff == 1:
                    due_fg, due_txt = C['dim'], 'Tomorrow'
                else:
                    due_fg, due_txt = C['dim'], due_d.strftime('%b %d')
                due_lbl_ref = tk.Label(row, text=due_txt, bg=C['card'], fg=due_fg,
                                       font=('Segoe UI', 7), padx=6, pady=8)
                due_lbl_ref.pack(side='right')
            except Exception:
                pass

        db = tk.Label(row, text='✕', bg=C['card'], fg=C['shadow'],
                      font=('Segoe UI',9), padx=10, cursor='hand2')

        # Store in cache for differential rendering
        self._row_cache[task['id']] = {
            'row': row, 'cb': cb, 'ent': ent, 'ev': ev,
            'dot': dot_widget, 'db': db, 'due_lbl': due_lbl_ref,
            '_priority': priority,
            '_vkey': self._task_visual_key(task, self._expanded_id),
        }

        # Double-click to expand/collapse notes & subtasks
        def _toggle_expand(e):
            if self._expanded_id == task['id']:
                self._expanded_id = None
            else:
                self._expanded_id = task['id']
            self._render()
        ent.bind('<Double-Button-1>', _toggle_expand)

        # Hover: show delete button + animate row background.
        # Use bounding-box check on Leave to prevent flicker when cursor
        # moves between child widgets (row → delete button, etc).
        hover_widgets = [row, cb, ent, db]  # dot_widget excluded: keeps its priority color
        def _mouse_in_row() -> bool:
            """Return True if the pointer is still inside the row's bounding box."""
            try:
                mx = row.winfo_pointerx()
                my = row.winfo_pointery()
                rx = row.winfo_rootx()
                ry = row.winfo_rooty()
                return rx <= mx <= rx + row.winfo_width() and ry <= my <= ry + row.winfo_height()
            except Exception:
                return False
        def on_e(e: tk.Event) -> None:
            db.pack(side='right')
            for w in hover_widgets:
                animate_color(w, C['border'], steps=6)
        def on_l(e: tk.Event) -> None:
            # Delay slightly so the pointer has time to land on a sibling widget
            row.after(20, _deferred_leave)
        def _deferred_leave() -> None:
            if not row.winfo_exists():
                return
            if _mouse_in_row():
                return  # still inside — don't hide
            db.pack_forget()
            for w in hover_widgets:
                animate_color(w, C['card'], steps=6)
                
        for w in (row, cb, db):
            w.bind('<Enter>', on_e)
            w.bind('<Leave>', on_l)

        # Right-click context menu for priority
        def _show_priority_menu(e):
            menu = tk.Menu(self.root, tearoff=0, bg=C['card'], fg=C['text'],
                           font=('Segoe UI',9), activebackground=C['border'])
            for pkey, plabel in [('high', PRIORITY_LABELS['high']),
                                  ('med',  PRIORITY_LABELS['med']),
                                  ('low',  PRIORITY_LABELS['low'])]:
                menu.add_command(label='●  ' + plabel, foreground=PRIORITY_COLORS[pkey],
                                 command=lambda p=pkey: self._set_priority(task, p))
            menu.add_separator()
            menu.add_command(label='✖ None', command=lambda: self._set_priority(task, None))
            menu.add_separator()
            # Due date submenu
            due_menu = tk.Menu(menu, tearoff=0, bg=C['card'], fg=C['text'],
                               font=('Segoe UI', 9), activebackground=C['border'])
            today = date.today()
            for label, delta in [('Today', 0), ('Tomorrow', 1),
                                  ('In 3 days', 3), ('Next week', 7)]:
                d = (today + timedelta(days=delta)).isoformat()
                due_menu.add_command(label=label,
                                     command=lambda ds=d: self._set_due(task, ds))
            due_menu.add_separator()
            due_menu.add_command(label='✖ Clear', command=lambda: self._set_due(task, None))
            menu.add_cascade(label='📅 Due date', menu=due_menu)
            # Move to list submenu
            other_lists = [n for n in self.store.all_lists if n != self.store.current_list]
            if other_lists:
                menu.add_separator()
                move_menu = tk.Menu(menu, tearoff=0, bg=C['card'], fg=C['text'],
                                    font=('Segoe UI', 9), activebackground=C['border'])
                for ln in other_lists:
                    move_menu.add_command(label=ln,
                                          command=lambda tgt=ln: self._move_task_to_list(task, tgt))
                menu.add_cascade(label='📦 Move to', menu=move_menu)
            menu.add_separator()
            menu.add_command(label='🗑 Delete', foreground=C['red'],
                             command=lambda: self._delete_task(task['id']))
            self._menu_open = True
            menu.bind('<Unmap>', lambda e: self.root.after(300, self._close_menu))
            menu.tk_popup(e.x_root, e.y_root)
            # Safety fallback: reset flag after 10s even if Unmap never fires
            self.root.after(10000, self._close_menu)
        for w in (row, cb, ent):
            w.bind('<Button-3>', _show_priority_menu)

        # ── Expanded detail panel (notes + subtasks) ─────────────────────────
        if self._expanded_id == task['id']:
            detail = tk.Frame(self.tf2, bg=C['card'], padx=16, pady=6)
            detail.pack(fill='x', pady=(0,1))

            # Notes section
            tk.Label(detail, text='Notes', bg=C['card'], fg=C['dim'],
                     font=('Segoe UI', 7, 'bold'), anchor='w').pack(fill='x')
            notes_txt = tk.Text(detail, bg=C['border'], fg=C['text'], relief='flat',
                                font=('Segoe UI', 8), height=3, wrap='word',
                                insertbackground=C['text'], bd=0, padx=6, pady=4)
            notes_txt.insert('1.0', task.get('notes', ''))
            notes_txt.pack(fill='x', pady=(2,6))
            def _save_notes(e=None, t=task, w=notes_txt):
                self.store.save_notes(t, w.get('1.0', 'end-1c'))
                self._save()
            notes_txt.bind('<FocusOut>', _save_notes)

            # Subtasks section
            tk.Label(detail, text='Subtasks', bg=C['card'], fg=C['dim'],
                     font=('Segoe UI', 7, 'bold'), anchor='w').pack(fill='x')
            subtasks = task.get('subtasks', [])
            for si, st in enumerate(subtasks):
                sf = tk.Frame(detail, bg=C['card'])
                sf.pack(fill='x', pady=1)
                s_done = st.get('done', False)
                s_cb = tk.Label(sf, text='☑' if s_done else '☐', bg=C['card'],
                                fg=C['accent'] if s_done else C['dim'],
                                font=('Segoe UI', 10), padx=4, cursor='hand2')
                s_cb.pack(side='left')
                s_lbl = tk.Label(sf, text=st['text'], bg=C['card'],
                                 fg=C['done'] if s_done else C['text'],
                                 font=('Segoe UI', 8) + (('overstrike',) if s_done else ()),
                                 anchor='w')
                s_lbl.pack(side='left', fill='x', expand=True)
                s_del = tk.Label(sf, text='✕', bg=C['card'], fg=C['shadow'],
                                 font=('Segoe UI', 7), padx=4, cursor='hand2')
                s_del.pack(side='right')
                def _toggle_sub(e, idx=si, t=task):
                    self.store.toggle_subtask(t, idx)
                    self._save(); self._render()
                def _del_sub(e, idx=si, t=task):
                    self.store.delete_subtask(t, idx)
                    self._save(); self._render()
                s_cb.bind('<Button-1>', _toggle_sub)
                s_del.bind('<Button-1>', _del_sub)

            # Add subtask input
            add_sf = tk.Frame(detail, bg=C['card'])
            add_sf.pack(fill='x', pady=(4,2))
            tk.Label(add_sf, text='+', bg=C['card'], fg=C['dim'],
                     font=('Segoe UI', 9), padx=4).pack(side='left')
            sub_var = tk.StringVar()
            sub_ent = tk.Entry(add_sf, textvariable=sub_var, bg=C['border'],
                               fg=C['text'], relief='flat', font=('Segoe UI', 8),
                               insertbackground=C['text'], bd=0)
            sub_ent.pack(side='left', fill='x', expand=True, padx=(0,4), ipady=2)
            def _add_subtask(e=None, t=task, v=sub_var):
                txt = v.get().strip()[:100]
                if not txt: return
                self.store.add_subtask(t, txt)
                self._save(); self._render()
            sub_ent.bind('<Return>', _add_subtask)

        # Checkbox: press/release for toggle, drag for reorder
        def cb_press(e, t=task):
            self._reorder_task = t
            self._reorder_start_y = e.y_root
            self._reorder_active = False
        def cb_motion(e):
            if self._reorder_task is None or self.filter != 'all' or self.store.sort_mode != 'manual':
                return
            dy = abs(e.y_root - self._reorder_start_y)
            if not self._reorder_active and dy > ROW_DRAG_THRESHOLD:
                self._reorder_active = True
                self._create_reorder_indicator()
            if self._reorder_active:
                self._update_reorder_indicator(e.y_root)
        def cb_release(e, t=task):
            if self._reorder_active:
                self._finish_reorder(e.y_root)
            else:
                # Normal toggle
                self.store.toggle_done(t)
                self._save()
                self._render()
            self._reorder_task = None
            self._reorder_active = False
        cb.bind('<ButtonPress-1>', cb_press)
        cb.bind('<B1-Motion>', cb_motion)
        cb.bind('<ButtonRelease-1>', cb_release)

        def save_t(e, t=task, v=ev):
            s = v.get().strip()[:MAX_TASK_LENGTH]
            if s: 
                self.store.update_text(t, s)
                self._save()
        def delete(e, tid=task['id']):
            self._delete_task(tid)

        ent.bind('<FocusOut>', save_t)
        ent.bind('<Return>', lambda e, en=ent: (save_t(e), en.master.focus()))
        db.bind('<Button-1>', delete)
        db.bind('<Enter>', lambda e: db.config(fg=C['red']))
        db.bind('<Leave>', lambda e: db.config(fg=C['shadow']))
        for w in (row, cb, ent, db):
            w.bind('<MouseWheel>', self._on_mousewheel)
            w.bind('<Button-4>',   self._on_mousewheel)
            w.bind('<Button-5>',   self._on_mousewheel)

    def _create_reorder_indicator(self) -> None:
        """Create a thin accent-colored line to show drop target."""
        if self._reorder_indicator and self._reorder_indicator.winfo_exists():
            self._reorder_indicator.destroy()
        self._reorder_indicator = tk.Frame(self.tf2, bg=C['accent'], height=2)

    def _visible_task_rows(self) -> list[tk.Frame]:
        """Return the currently displayed task-row frames, ordered top to bottom.
        Derived from the row cache so stats panels, expanded detail frames and
        empty-state labels are never mistaken for task rows during reorder."""
        rows = []
        for cache in self._row_cache.values():
            r = cache.get('row')
            if r is not None and r.winfo_exists():
                rows.append(r)
        rows.sort(key=lambda w: w.winfo_y())
        return rows

    def _update_reorder_indicator(self, y_root: int) -> None:
        """Position the insertion indicator between rows based on cursor y."""
        if not self._reorder_indicator:
            return
        rows = self._visible_task_rows()
        if not rows:
            return
        # Find insertion index
        target_idx = len(rows)
        tf2_y = self.tf2.winfo_rooty()
        for i, row in enumerate(rows):
            row_mid = tf2_y + row.winfo_y() + row.winfo_height() // 2
            if y_root < row_mid:
                target_idx = i
                break
        # Place indicator
        self._reorder_indicator.pack_forget()
        if target_idx < len(rows):
            self._reorder_indicator.pack(fill='x', before=rows[target_idx])
        else:
            self._reorder_indicator.pack(fill='x')

    def _finish_reorder(self, y_root: int) -> None:
        """Complete the reorder: move task in self.tasks and re-render."""
        if self._reorder_indicator and self._reorder_indicator.winfo_exists():
            self._reorder_indicator.destroy()
            self._reorder_indicator = None
        task = self._reorder_task
        if task is None or task not in self.store.tasks:
            return
        old_idx = self.store.tasks.index(task)
        # Calculate target index same as _update_reorder_indicator (cache-based,
        # so only actual task rows are considered — not detail/stats frames)
        rows = self._visible_task_rows()
        target_idx = len(rows)
        tf2_y = self.tf2.winfo_rooty()
        for i, row in enumerate(rows):
            row_mid = tf2_y + row.winfo_y() + row.winfo_height() // 2
            if y_root < row_mid:
                target_idx = i
                break
        if target_idx != old_idx:
            self.store.tasks.pop(old_idx)
            if target_idx > old_idx:
                target_idx -= 1
            self.store.tasks.insert(target_idx, task)
            self._save()
            self._render()

    def _on_mousewheel(self, e: tk.Event) -> None:
        """Cross-platform scroll handler: Windows uses e.delta, Linux uses e.num."""
        if e.num == 4:
            self.cv.yview_scroll(-1, 'units')
        elif e.num == 5:
            self.cv.yview_scroll(1, 'units')
        elif sys.platform == 'darwin':
            self.cv.yview_scroll(-1 * e.delta, 'units')
        else:
            self.cv.yview_scroll(-1 * (e.delta // 120), 'units')

    def _on_add_return(self, event):
        self._add()
        return 'break'

    def _add(self) -> None:
        txt = self.av.get().strip()[:MAX_TASK_LENGTH]  # Truncate to prevent layout-breaking long strings
        if not txt: return
        self.store.add_task(txt)
        self.av.set('')
        self._save()
        if self.filter == 'done':
            self._set_filter('all')
        else:
            self._render()
        self.root.after(10, self.ae.focus_set)

_instance_lock = None

def _ensure_single_instance():
    """Prevent multiple instances by binding to a fixed localhost port."""
    global _instance_lock
    try:
        _instance_lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        _instance_lock.bind(('127.0.0.1', SINGLE_INSTANCE_PORT))
        _instance_lock.listen(1)
    except OSError:
        sys.exit(0)  # Another instance is already running

if __name__ == '__main__':
    _ensure_single_instance()
    TodoWidget()
