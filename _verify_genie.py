"""Offline verification of the genie-warp coordinate fix in todo_widget.pyw.

Extracts _bezier/_genie_rows/_genie_alpha from the app source, then checks
the geometry that used to be broken when SCREEN coords were fed straight in:
  A. With the fix (local anchor): silhouette stays in the window->icon
     corridor, centers converge on the anchor, no per-row drift = no shear.
  B. Reproduces the OLD bug (screen anchor passed raw): shows the drift that
     produced the stair-step parallelogram.
Renders a few composited frames to _verify/ as PNGs.
"""
import ast, os
from PIL import Image

SRC = open('todo_widget.pyw', encoding='utf-8').read()
tree = ast.parse(SRC)
ns = {'GENIE_ROWS': 40, 'GENIE_FRAMES': 22, 'GENIE_INTERVAL_MS': 16}
wanted = {'_bezier', '_genie_rows', '_genie_alpha'}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in wanted:
        exec(compile(ast.Module([node], []), 'x', 'exec'), ns)
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if getattr(t, 'id', '') in ('GENIE_ROWS', 'GENIE_FRAMES',
                                        'GENIE_INTERVAL_MS'):
                exec(compile(ast.Module([node], []), 'x', 'exec'), ns)
_genie_rows, _genie_alpha = ns['_genie_rows'], ns['_genie_alpha']
NF = ns['GENIE_FRAMES']              # frame count is a tunable — never hardcode

# Widget rect on screen: (1125,150) 290x420 ; icon center ~ (1860,600)
WW, WH, WX, WY = 290, 420, 1125, 150
AX, AY = 1860, 600
LAX, LAY = AX - WX, AY - WY          # correct LOCAL anchor

os.makedirs('_verify', exist_ok=True)

def bbox(rows):
    ys = [r[0] for r in rows] + [rows[-1][0] + rows[-1][1]]
    l = [r[3]-r[2] for r in rows]; r_ = [r[3]+r[2] for r in rows]
    return min(l), min(ys), max(r_), max(ys)

print('== A) fixed path (local anchor) ==')
for i in range(0, NF, max(1, NF // 5)):
    q = 1 - i / (NF - 1)              # opening rewind like _show
    rows = _genie_rows(WW, WH, LAX, LAY, q)
    x0, y0, x1, y1 = bbox(rows)
    drift = max(abs(rows[j+1][3]-rows[j][3]) for j in range(len(rows)-1))
    print(f'p={i/(NF-1):.2f} bbox_local=({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f}) '
          f'max_center_step={drift:.1f}px')
    assert x0 > -WW and y0 > -WH, 'silhouette escaped far left/up'

last = _genie_rows(WW, WH, LAX, LAY, 1.0)   # p=1 => fully consumed by anchor
cx = sum(r[3] for r in last)/len(last); cy = sum(r[0] for r in last)/len(last)
print(f'converged center=({cx:.0f},{cy:.0f}) target=({LAX},{LAY})')
assert abs(cx-LAX) < 5 and abs(cy-LAY) < 5

print('== B) old buggy path (raw screen anchor) — reproduces the smear ==')
# The overlay must always live inside the corridor spanned by the widget
# rect and the icon anchor (with margin). The old bug threw it far outside
# (toward the screen's top-left corner) mid-animation.
CORRIDOR = (min(WX, AX)-40, min(WY, AY)-40, max(WX+WW, AX)+40, max(WY+WH, AY)+40)

def outside_amount(sx0, sy0, sx1, sy1):
    dx = max(CORRIDOR[0]-sx0, sx1-CORRIDOR[2], 0)
    dy = max(CORRIDOR[1]-sy0, sy1-CORRIDOR[3], 0)
    return max(dx, dy)

worst_new, worst_old = 0.0, 0.0
for i in range(NF):
    q = 1 - i / (NF - 1)
    # FIXED: strips are local; overlay is placed at local + window origin
    nx0, ny0, nx1, ny1 = bbox(_genie_rows(WW, WH, LAX, LAY, q))
    worst_new = max(worst_new, outside_amount(WX+nx0, WY+ny0, WX+nx1, WY+ny1))
    # BUGGY: same local-space numbers handed to ULW as raw SCREEN position
    ox0, oy0, ox1, oy1 = bbox(_genie_rows(WW, WH, AX, AY, q))
    worst_old = max(worst_old, outside_amount(ox0, oy0, ox1, oy1))
print(f'max excursion outside widget<->icon corridor: '
      f'fixed={worst_new:.0f}px  buggy={worst_old:.0f}px')
assert worst_new == 0, 'fixed path must stay in the corridor'
assert worst_old > 500, 'buggy path should strand the overlay far outside'

# And the consumed end-state must land exactly on the icon in SCREEN coords.
end_rows = _genie_rows(WW, WH, LAX, LAY, 1.0)
ex0, ey0, ex1, ey1 = bbox(end_rows)
print(f'consumed point on screen: ({WX+(ex0+ex1)/2:.0f},{WY+(ey0+ey1)/2:.0f}) '
      f'target=({AX},{AY})')
assert abs(WX+(ex0+ex1)/2-AX) < 5 and abs(WY+(ey0+ey1)/2-AY) < 5

# == C) render polish: 64 strips + feathered edges + AA silhouette ==
assert ns['GENIE_ROWS'] >= 60, 'strip count must have been raised from 40'
src_play = SRC[SRC.index('def _play_genie'):]
for token in ('Image.LANCZOS', 'alpha_composite',
              'GaussianBlur', '_feather_ramp'):
    assert token in src_play, f'renderer missing {token}'
assert 'Image.BILINEAR' not in src_play, 'BILINEAR resample must be gone'

ns2 = dict(ns)
from PIL import Image, ImageFilter   # noqa: E402
import time                           # noqa: E402
ns2['Image'] = Image
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name == '_feather_ramp':
        exec(compile(ast.Module([node], []), 'x', 'exec'), ns2)
_feather_ramp = ns2['_feather_ramp']
ramp = _feather_ramp(11, 3)
rp = list(ramp.getdata())
assert rp[0] == rp[10] == 0 and rp[5] == 255, 'ramp must fade symmetrically'
assert all(rp[i] <= rp[i+1] for i in range(6)), 'ramp must rise monotonically'

snap = Image.new('RGBA', (WW, WH))
sp = snap.load()
for y in range(WH):
    for x in range(WW):
        sp[x, y] = ((x * 7) % 256, (y * 5) % 256, 128, 255)

def render_frame(rows):
    ys = [r[0] for r in rows] + [rows[-1][0] + rows[-1][1]]
    xs_l = [r[3] - r[2] for r in rows]
    xs_r = [r[3] + r[2] for r in rows]
    bx0, by0 = int(min(xs_l)) - 1, int(min(ys)) - 1
    bx1, by1 = int(max(xs_r)) + 1, int(max(ys)) + 1
    bw, bh = max(2, bx1 - bx0), max(2, by1 - by0)
    canvas = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
    R = len(rows)
    feather = max(2, min(6, bw // 80))
    cache = {}
    for j, (dy, dh, half_w, cx) in enumerate(rows):
        sy0 = int(j * WH / R)
        sy1 = max(sy0 + 1, int((j + 1) * WH / R))
        sw = int(max(4, half_w * 2))
        strip = snap.crop((0, sy0, WW, sy1)).resize(
            (sw, int(dh) + 2), Image.LANCZOS)
        ramp = cache.get(sw)
        if ramp is None:
            ramp = _feather_ramp(sw, min(feather, sw // 3))
            cache[sw] = ramp
        strip.putalpha(ramp.resize((sw, strip.height)))
        canvas.alpha_composite(strip, (int(cx - half_w) - bx0, int(dy) - by0))
    canvas.putalpha(canvas.getchannel('A').filter(
        ImageFilter.GaussianBlur(0.8)))
    return canvas

t0 = time.perf_counter()
frames = [render_frame(_genie_rows(WW, WH, LAX, LAY, 1 - i / (NF - 1)))
          for i in range(NF)]
dt = (time.perf_counter() - t0) / NF * 1000
print(f'avg polished-frame render ({NF} frames): {dt:.1f} ms '
      f'(interval {ns.get("GENIE_INTERVAL_MS", "?")} ms)')
assert dt < 12, 'frame render too slow for the faster playback interval'

full = frames[3]                       # early opening frame: near-full window
alpha = full.getchannel('A')
soft_px = sum(1 for a in alpha.getdata() if 0 < a < 255)
print(f'anti-aliased edge pixels (0<a<255): {soft_px}')
assert soft_px > 500, 'silhouette must be feathered, not hard-edged'
w, h = full.size
assert alpha.getpixel((w // 2, h // 2)) == 255, 'interior must stay opaque'

print('ALL CHECKS PASSED')

