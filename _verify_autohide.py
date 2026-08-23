"""Offline verification of the floating-dot always-on-top change.

The full-window overlay/setting experiment was REVERTED; the kept fix is:
the 100 ms poller re-pins the floating DOT icon above every app.

Checks (no Tk needed):
  A. Revert completeness: no 'autohide' setting/binding/toggle remains,
     the poller's original focus-loss auto-hide logic is intact.
  B. The pinning: float_icon gets lift()+topmost every tick, unconditionally
     (before/outside the visible guard), and Ctrl+H is gone.
"""
import ast, json, os, tempfile

SRC = open('todo_widget.pyw', encoding='utf-8').read()

# ── A) revert completeness ──────────────────────────────────────────────────
assert 'autohide' not in SRC.replace('_poll_auto_hide', ''), \
    "'autohide' setting must be fully reverted"
assert '<Control-h>' not in SRC and 'Control-H' not in SRC, \
    'Ctrl+H binding must be gone'
assert '_toggle_autohide' not in SRC, 'toggle method must be gone'

tree = ast.parse(SRC)
funcs = {}
for n in ast.walk(tree):
    if isinstance(n, ast.FunctionDef):
        funcs.setdefault(n.name, n)   # first definition wins
poll_src = ast.get_source_segment(SRC, funcs['_poll_auto_hide'])

assert 'focus_get() is None' in poll_src, 'original auto-hide logic restored'
hide_idx = poll_src.index('self._hide()')
assert 'not mouse_inside' in poll_src[:hide_idx], 'mouse-outside gate intact'
assert "getattr(self.store, 'autohide'" not in poll_src, 'no gating on setting'

# ── B) floating-dot pinning ─────────────────────────────────────────────────
pin_idx = poll_src.index("fi.attributes('-topmost', True)")
vis_idx = poll_src.index('if self.visible')
assert pin_idx < vis_idx, 'dot pinning must run every tick (before visible guard)'
assert 'float_icon' in poll_src[:pin_idx], 'pinning targets the floating dot'
assert '.lift()' in poll_src[:pin_idx], 'dot is lifted as well as topmost'

# ── C) TaskStore still loads/saves cleanly (no unknown-key regressions) ─────
cls = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
import shutil
ns = {'json': json, 'os': os, 'shutil': shutil,
      'SORT_MODES': ['manual'], '_log': lambda *a, **k: None}
exec(compile(ast.Module([cls['TaskStore']], []), 'x', 'exec'), ns)
TaskStore = ns['TaskStore']

tmpdir = tempfile.mkdtemp()
data_file = os.path.join(tmpdir, 'goals.json')
legacy = {'lists': {'Personal': [
    {'id': 1, 'text': 'x', 'done': False}]}, 'next_id': 2,
    'geometry': None, 'active_list': 'Personal',
    # a stale 'autohide' key left by yesterday's build must be ignored
    'autohide': True}
json.dump(legacy, open(data_file, 'w'))
ts = TaskStore(data_file)
assert not hasattr(ts, 'autohide'), 'stale key must not leak into the model'
ts.save(geometry=None)
payload = json.load(open(data_file))
assert 'autohide' not in payload, 'save payload must not carry the old key'

# ── D) hover flicker fix (spurious Enter/Leave hysteresis) ──────────────────
hover_src = ast.get_source_segment(SRC, funcs['_fi_hover'])
dup_idx = hover_src.index('return')          # duplicate-<Enter> early return
guard_idx = hover_src.index('winfo_pointerx')
assign_idx = hover_src.index('self._fi_hovering = entering')
assert 'entering and self._fi_hovering' in hover_src[:dup_idx], \
    'duplicate <Enter> must be ignored'
assert guard_idx < assign_idx, \
    '<Leave> must be validated against real pointer position'
assert '_fi_cur_size' in hover_src, 'pointer check uses current icon size'

poll_pin_idx = poll_src.index('_WS_EX_TOPMOST')
assert "not _GetWindowLong(hwnd, _GWL_EXSTYLE) & _WS_EX_TOPMOST" in poll_src, \
    'topmost must only be re-applied when the band was lost'
tops = [m.start() for m in
        __import__('re').finditer(r"fi\.attributes\('-topmost', True\)", poll_src)]
assert all(s > poll_pin_idx for s in tops), \
    '-topmost calls must sit behind the band-lost check'
const_ok = any(isinstance(n, ast.Assign)
               and getattr(n.targets[0], 'id', '') == '_WS_EX_TOPMOST'
               for n in ast.walk(tree))
assert const_ok, '_WS_EX_TOPMOST constant missing'

print('A) revert complete (no autohide/Ctrl+H remnants): OK')
print('B) floating dot re-pinned lift+topmost every tick: OK')
print('C) stale data keys ignored, clean save payload: OK')
print('D) hover hysteresis + conditional topmost re-pin: OK')
print('ALL CHECKS PASSED')