import unittest

from ultro.overlay import hover, layout
from ultro.overlay.hover import Reveal


def run(reveal: Reveal, start: float, seconds: float, step: float = 0.016) -> float:
    now = start
    while now < start + seconds:
        reveal.step(now)
        now += step
    return now


class LayoutTest(unittest.TestCase):
    def test_panel_width_is_a_share_of_the_screen_within_limits(self):
        self.assertEqual(layout.panel_width(1920), 768)
        self.assertEqual(layout.panel_width(800), layout.MIN_WIDTH)
        self.assertEqual(layout.panel_width(5120), layout.MAX_WIDTH)

    def test_closed_pill_is_a_thin_centered_line_below_the_gap(self):
        rect = layout.pill_rect(768, 0.0)
        self.assertEqual((rect.y, rect.h), (layout.GAP, layout.LINE_H))
        self.assertAlmostEqual(rect.x * 2 + rect.w, 768)  # centralizado
        self.assertAlmostEqual(rect.w, 768 * layout.CLOSED_SHARE)

    def test_open_pill_has_the_height_of_the_current_view(self):
        for view, height in layout.VIEW_HEIGHT.items():
            rect = layout.pill_rect(768, 1.0, height)
            self.assertEqual((rect.x, rect.y, rect.w, rect.h), (0, layout.GAP, 768, height), view)
        self.assertEqual(layout.window_size(768), (768, layout.GAP + layout.MAX_HEIGHT))

    def test_views_grow_from_main_to_menu_to_integrations(self):
        heights = layout.VIEW_HEIGHT
        self.assertLess(heights["main"], heights["menu"])
        self.assertLess(heights["menu"], heights["integrations"])

    def test_pill_grows_monotonically(self):
        sizes = [layout.pill_rect(768, t / 10).h for t in range(11)]
        self.assertEqual(sizes, sorted(sizes))

    def test_closed_input_region_includes_the_gap_at_the_screen_edge(self):
        rect = layout.input_rect(768, 0.0)
        self.assertTrue(rect.contains(384, 0))  # o mouse encostado na borda da tela conta
        self.assertTrue(rect.contains(384, layout.GAP + layout.LINE_H))
        self.assertFalse(rect.contains(10, 3))  # fora da linha central não conta
        self.assertFalse(rect.contains(384, layout.GAP + layout.LINE_H + layout.HOT_EXTRA))  # nem abaixo dela

    def test_open_input_region_follows_the_current_panel_height(self):
        small = layout.input_rect(768, 0.01, layout.VIEW_HEIGHT["main"])
        big = layout.input_rect(768, 1.0, layout.VIEW_HEIGHT["integrations"])
        self.assertEqual((small.w, small.h), (768, layout.GAP + layout.VIEW_HEIGHT["main"]))
        self.assertGreater(big.h, small.h)  # o vazio abaixo do painel pequeno não bloqueia cliques

    def test_terminal_makes_the_main_view_taller_only_while_a_job_runs(self):
        self.assertEqual(layout.view_height("main"), layout.VIEW_HEIGHT["main"])
        self.assertEqual(layout.view_height("main", job=True), layout.VIEW_HEIGHT["main"] + layout.TERMINAL_H)
        self.assertEqual(layout.view_height("menu", job=True), layout.VIEW_HEIGHT["menu"])  # só a tela principal tem o terminal
        for view in layout.VIEW_HEIGHT:
            for job in (False, True):
                self.assertLessEqual(layout.view_height(view, job), layout.MAX_HEIGHT)

    def test_terminal_fits_below_the_header_inside_the_main_view(self):
        rect = layout.terminal_rect(768)
        self.assertGreaterEqual(rect.y, layout.GAP + layout.HEADER_H)
        self.assertLessEqual(rect.y + rect.h, layout.GAP + layout.view_height("main", True))
        self.assertGreaterEqual(rect.h, layout.TERM_LINES * layout.TERM_LINE_H)

    def test_gear_sits_in_the_header_at_the_right(self):
        gear = layout.gear_rect(768)
        self.assertLessEqual(gear.x + gear.w, 768 - layout.PAD)
        self.assertGreaterEqual(gear.y, layout.GAP)
        self.assertLessEqual(gear.y + gear.h, layout.GAP + layout.HEADER_H)

    def test_hit_gear_works_in_every_view(self):
        gear = layout.gear_rect(768)
        for view in layout.VIEW_HEIGHT:
            self.assertEqual(layout.hit(view, 768, gear.x + 2, gear.y + 2), "gear")

    def test_hit_only_finds_what_the_current_view_shows(self):
        rows = {key: rect for key, _label, rect in layout.menu_rows(768)}
        row = rows["integrations"]
        self.assertEqual(layout.hit("menu", 768, row.x + 5, row.y + 5), "row:integrations")
        self.assertEqual(layout.hit("menu", 768, rows["pin"].x + 5, rows["pin"].y + 5), "row:pin")
        self.assertIsNone(layout.hit("main", 768, row.x + 5, row.y + 5))
        self.assertNotEqual(layout.hit("integrations", 768, row.x + 5, row.y + 5), "row:integrations")  # no lugar dela fica o "voltar"
        back = layout.back_rect()
        self.assertEqual(layout.hit("integrations", 768, back.x + 2, back.y + 2), "back")
        for key, _label, rect in layout.integration_buttons():
            self.assertEqual(layout.hit("integrations", 768, rect.x + 2, rect.y + 2), f"button:{key}")
            self.assertNotEqual(layout.hit("menu", 768, rect.x + 2, rect.y + 2), f"button:{key}")
            self.assertIsNone(layout.hit("main", 768, rect.x + 2, rect.y + 2))

    def test_everything_fits_inside_its_view(self):
        for _key, _label, rect in layout.integration_buttons():
            self.assertLessEqual(rect.y + rect.h, layout.GAP + layout.VIEW_HEIGHT["integrations"])
        rows = layout.menu_rows(768)
        self.assertLessEqual(rows[-1][2].y + rows[-1][2].h, layout.GAP + layout.VIEW_HEIGHT["menu"])
        self.assertLessEqual(rows[0][2].y + rows[0][2].h, rows[1][2].y)  # linhas não se sobrepõem
        box, row = layout.checkbox_rect(rows[0][2]), rows[0][2]
        self.assertTrue(row.contains(box.x, box.y) and row.contains(box.x + box.w - 1, box.y + box.h - 1))
        buttons = layout.integration_buttons()
        self.assertLessEqual(buttons[0][2].x + buttons[0][2].w, buttons[1][2].x)
        self.assertGreaterEqual(buttons[0][2].y, layout.back_rect().y + layout.back_rect().h)


class RevealTest(unittest.TestCase):
    def test_does_not_open_when_the_pointer_only_passes_by(self):
        reveal = Reveal()
        reveal.pointer(True, 0.0)
        now = run(reveal, 0.0, hover.OPEN_DELAY - 0.05)
        reveal.pointer(False, now)
        run(reveal, now, 1.0)
        self.assertEqual(reveal.value, 0.0)

    def test_opens_after_the_delay_and_reaches_full(self):
        reveal = Reveal()
        reveal.pointer(True, 0.0)
        run(reveal, 0.0, hover.OPEN_DELAY + hover.OPEN_SECONDS + 0.1)
        self.assertEqual(reveal.value, 1.0)

    def test_closes_after_the_delay_when_the_pointer_leaves(self):
        reveal = Reveal()
        reveal.pointer(True, 0.0)
        now = run(reveal, 0.0, 1.0)
        reveal.pointer(False, now)
        now = run(reveal, now, hover.CLOSE_DELAY - 0.1)
        self.assertEqual(reveal.value, 1.0)  # ainda dentro do atraso
        run(reveal, now, 0.1 + hover.CLOSE_SECONDS + 0.1)
        self.assertEqual(reveal.value, 0.0)

    def test_coming_back_while_open_keeps_it_open_without_waiting(self):
        reveal = Reveal()
        reveal.pointer(True, 0.0)
        now = run(reveal, 0.0, 1.0)
        reveal.pointer(False, now)
        now = run(reveal, now, 0.2)
        reveal.pointer(True, now)
        run(reveal, now, 1.0)
        self.assertEqual(reveal.value, 1.0)

    def test_pinned_stays_open_with_the_pointer_away_and_closes_when_unpinned(self):
        reveal = Reveal()
        reveal.pointer(True, 0.0)
        now = run(reveal, 0.0, 1.0)
        reveal.pinned = True
        reveal.pointer(False, now)
        now = run(reveal, now, 5.0)
        self.assertEqual(reveal.value, 1.0)
        reveal.pinned = False
        run(reveal, now, hover.CLOSE_SECONDS + 0.2)
        self.assertEqual(reveal.value, 0.0)

    def test_forced_keeps_it_open(self):
        reveal = Reveal()
        reveal.forced = True
        run(reveal, 0.0, 1.0)
        self.assertEqual(reveal.value, 1.0)

    def test_a_late_frame_does_not_skip_the_animation(self):
        reveal = Reveal()
        reveal.forced = True
        reveal.step(0.0)
        reveal.step(5.0)  # janela travada por 5 s
        self.assertLess(reveal.value, 1.0)


if __name__ == "__main__":
    unittest.main()
