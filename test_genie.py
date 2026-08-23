"""Unit tests for the pure genie-warp geometry (_bezier/_genie_rows/_genie_alpha).

Run:  python -m unittest test_genie -v
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader('todo_widget', os.path.join(HERE, 'todo_widget.pyw'))
_spec = importlib.util.spec_from_loader('todo_widget', _loader)
tw = importlib.util.module_from_spec(_spec)
sys.modules['todo_widget'] = tw
_loader.exec_module(tw)

W, H = 290, 420          # typical widget size
AX, AY = W - 40, H + 60  # anchor somewhere below-right (like the dot)


class TestBezier(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(tw._bezier(0, 5, 10, 0), 0)
        self.assertAlmostEqual(tw._bezier(0, 5, 10, 1), 10)

    def test_control_pulls_midpoint(self):
        # t=0.5 lands at the average of control and endpoints midpoint
        mid = tw._bezier(0, 10, 0, 0.5)
        self.assertEqual(mid, 5)


class TestGenieRows(unittest.TestCase):
    def rows(self, p):
        return tw._genie_rows(W, H, AX, AY, p)

    def test_returns_expected_shape(self):
        rows = self.rows(0.5)
        self.assertEqual(len(rows), tw.GENIE_ROWS)
        for y0, dh, half_w, cx in rows:
            self.assertGreater(dh, 0)
            self.assertGreater(half_w, 0)

    def test_p_zero_is_intact_window(self):
        rows = self.rows(0.0)
        top = rows[0]
        bottom = rows[-1]
        # Full width at both edges (rows sample mid-band, so allow tiny
        # bezier concavity pull-in near the sampled v)
        self.assertGreater(top[2], W / 2 * 0.99)
        self.assertGreater(bottom[2], W / 2 * 0.99)
        # Rows tile the whole window vertically
        self.assertAlmostEqual(top[0], 0, places=6)
        self.assertAlmostEqual(bottom[0] + bottom[1], H, places=6)
        # Centers on window midline
        for _, _, _, cx in rows:
            self.assertAlmostEqual(cx, W / 2, places=6)

    def test_p_one_converges_to_anchor(self):
        rows = self.rows(1.0)
        for _, _, half_w, cx in rows:
            self.assertLess(half_w, 1e-6)
            self.assertAlmostEqual(cx, AX, places=6)
        # Everything sits at the anchor height
        for y0, _, _, _ in rows:
            self.assertAlmostEqual(y0, AY, places=6)

    def test_width_shrinks_monotonically_with_progress(self):
        prev = self.rows(0.0)[-1][2]
        for step in range(1, 11):
            cur = self.rows(step / 10)[-1][2]
            self.assertLessEqual(cur, prev + 1e-9)
            prev = cur

    def test_top_lags_bottom_during_suck(self):
        """Mid-animation, the bottom edge must be closer to the anchor than the top."""
        rows = self.rows(0.5)
        bottom_y = rows[-1][0] + rows[-1][1]
        top_y = rows[0][0]
        dist_bottom = abs((AY) - bottom_y)
        dist_top = abs((AY) - top_y)
        self.assertLess(dist_bottom, dist_top,
                        'bottom should reach the anchor before the top')

    def test_progress_clamped(self):
        # Should not raise for out-of-range p
        self.rows(-0.5)
        self.rows(1.7)


class TestGenieAlpha(unittest.TestCase):
    def test_opaque_early(self):
        self.assertEqual(tw._genie_alpha(0.0), 255)
        self.assertEqual(tw._genie_alpha(0.74), 255)

    def test_fades_late_but_stays_visible(self):
        a = tw._genie_alpha(1.0)
        self.assertGreaterEqual(a, 150)
        self.assertLess(a, 255)


if __name__ == '__main__':
    unittest.main(verbosity=2)
