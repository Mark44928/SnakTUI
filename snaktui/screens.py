"""All Textual screens for SnakTUI."""

from __future__ import annotations

import contextlib
import math
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Container, Horizontal, ScrollableContainer, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen, Screen
from textual.widgets import Static

from .badges import badges_for
from .board import A11Y_FOOD_GLYPHS, FOOD_GLYPHS, SnakeBoard
from .game import LEVEL_EVERY, Game
from .models import (
    DIFFICULTIES,
    DIFFICULTY_ORDER,
    SPRINT_SECONDS,
    Direction,
    EventKind,
    FoodKind,
    GameConfig,
    GameStatus,
    RunStats,
    daily_label,
)
from .storage import ARENA_LABELS, ARENA_SIZES, Store, make_share_code
from .theme import SWATCHES, THEME_ORDER, THEMES, Palette, blend, darken

if TYPE_CHECKING:
    from .app import SnakTUI

MENU_WIDTH = 42
# HUD layout breakpoints (terminal width in columns) — were bare magic numbers.
HUD_SHOW_LOGO = 64  # at/above this width, show the SNAKTUI wordmark
HUD_SHOW_TIME = 72  # at/above this width, show the elapsed-time stat
HUD_SHOW_LEVEL_BAR = 80  # at/above this width, show the next-level bar
HUD_HINTS_COMPACT = 60  # below this width, show the compact hint set
HUD_HINTS_FULL = 90  # at/above this width, show the full hint set
LOGO = (
    " █▀▀ █▄ █ ▄▀█ █▄▀ ▀█▀ █ █ █",
    " ▄██ █ ▀█ █▀█ █ █  █  █▀█ █",
)
EFFECT_ORDER = (FoodKind.SPEED, FoodKind.SLOW, FoodKind.GHOST, FoodKind.FRENZY, FoodKind.MAGNET)
EFFECT_GLYPHS = {
    FoodKind.SPEED: "▲",
    FoodKind.SLOW: "◈",
    FoodKind.GHOST: "○",
    FoodKind.FRENZY: "✦",
    FoodKind.MAGNET: "✚",
}
FOOD_ROWS = (
    (FoodKind.APPLE, "Apple", "+10", "every run"),
    (FoodKind.GOLDEN, "Golden", "+50", "timed / rare"),
    (FoodKind.SPEED, "Speed", "+15", "boost 6s"),
    (FoodKind.SLOW, "Slow", "+15", "slow-mo 6s"),
    (FoodKind.GHOST, "Ghost", "+20", "phase 5s"),
    (FoodKind.FRENZY, "Frenzy", "+25", "2x pts 6s"),
    (FoodKind.MAGNET, "Magnet", "+20", "pulls apples 8s"),
    (FoodKind.PRUNE, "Prune", "+20", "cuts tail -3"),
)


def format_time(seconds: float) -> str:
    minutes = int(seconds) // 60
    secs = int(seconds) % 60
    return f"{minutes:02d}:{secs:02d}"


def render_interval(speed: float) -> float:
    """Seconds between arena repaints for a given move speed (pure).

    Repaints about 2.5x per snake move so motion reads smooth, clamped to a
    10-24 fps band. Slow runs stop burning CPU at the loop's fixed 20 fps;
    the base clock still bounds the top, so this only ever lowers the repaint
    rate. Pure (no Textual) so it stays unit-testable.
    """

    return max(1.0 / 24.0, min(1.0 / 10.0, 0.4 / max(1.0, speed)))


def smooth_fps(prev: float, inst: float, alpha: float = 0.15) -> float:
    """Exponentially smoothed frames-per-second estimate (pure, testable)."""

    if prev <= 0.0:
        return inst
    return prev + (inst - prev) * alpha


def bar_chars(ascii_mode: bool) -> tuple[str, str]:
    """Filled/empty characters for the HUD combo and level progress bars."""

    return ("#", "-") if ascii_mode else ("█", "░")


def swipe_direction(dx: int, dy: int) -> Direction | None:
    """Map a drag delta to a turn. Pure (no Textual) so it stays testable.

    A sub-2-cell wobble is touch jitter, not a steer; the dominant axis wins
    so diagonal drags still commit to one direction.
    """

    if max(abs(dx), abs(dy)) < 2:
        return None
    if abs(dx) >= abs(dy):
        return Direction.RIGHT if dx > 0 else Direction.LEFT
    return Direction.DOWN if dy > 0 else Direction.UP


def app_of(screen: Screen) -> SnakTUI:
    return screen.app  # type: ignore[return-value]


def a11y_glyphs(app: object) -> dict[FoodKind, str]:
    settings = getattr(app, "settings", None)
    if getattr(settings, "a11y", False):
        return A11Y_FOOD_GLYPHS
    return FOOD_GLYPHS


def gradient_text(
    value: str,
    start: str,
    end: str,
    *,
    bold: bool = False,
    offset: float = 0.0,
) -> Text:
    result = Text()
    span = max(1, len(value) - 1)
    for index, char in enumerate(value):
        color = blend(start, end, (index / span + offset) % 1.0)
        result.append(char, style=f"bold {color}" if bold else color)
    return result


def label_value(
    label: str,
    value: str,
    palette: Palette,
    *,
    label_width: int = 7,
) -> Text:
    line = Text()
    line.append(f"{label:<{label_width}}", style=palette.dim)
    line.append(value, style=f"bold {palette.text}")
    return line


class MenuScreen(Screen):
    """Animated main menu."""

    def __init__(self) -> None:
        super().__init__()
        self.index = 0
        self._time = 0.0
        self._timer = None
        self.items: list[tuple[str, str]] = []

    def compose(self) -> ComposeResult:
        # VerticalScroll keeps the whole menu reachable on short terminals
        # instead of letting the bottom rows clip off-screen.
        with VerticalScroll(id="menu-root"):
            with Vertical(id="menu-box"):
                yield Static(id="menu-status")
                yield Static(id="menu-logo")
                yield Static(id="menu-tagline")
                yield Static(id="menu-rule")
                yield Static(id="menu-list")
                yield Static(id="menu-footer")

    def on_mount(self) -> None:
        self._refresh_values()
        self._refresh_logo()
        self._refresh_rule()
        self._refresh_list()
        self._timer = self.set_interval(0.09, self._animate)

    def on_unmount(self) -> None:
        if self._timer is not None:
            self._timer.stop()

    def on_screen_resume(self) -> None:
        # A modal may have changed the theme or difficulty; re-read the store.
        self._refresh_values()
        self._refresh_list()
        self._refresh_logo()

    def on_resize(self, event: events.Resize) -> None:
        # The menu text is authored at a fixed width; shrink it to fit the box
        # on narrow terminals so rows never get clipped mid-label.
        if self.is_mounted:
            self._refresh_rule()
            self._refresh_list()

    def _menu_content_width(self) -> int:
        terminal = self.app.size.width or 80
        return max(20, min(MENU_WIDTH, terminal - 8))

    # -- rendering ---------------------------------------------------
    def _refresh_values(self) -> None:
        app = app_of(self)
        palette = app.palette
        difficulty = DIFFICULTIES[app.settings.difficulty]
        high = app.store.high_score
        self.items = [
            ("PLAY", ""),
            ("DAILY CHALLENGE", daily_label()),
            ("SPRINT", f"{SPRINT_SECONDS:.0f}s"),
            ("DIFFICULTY", difficulty.label),
            ("THEME", palette.label),
            ("SETTINGS", f"wrap {'on' if app.settings.wrap else 'off'}"),
            ("HIGH SCORES", f"best {high:,}"),
            ("HOW TO PLAY", ""),
            ("QUIT", ""),
        ]

        status = Text()
        status.append("BEST ", style=palette.dim)
        status.append(f"{high:,}", style=f"bold {palette.golden}")
        status.append("   ·   ", style=palette.frame_dim)
        status.append(f"RUNS {app.store.total_runs}", style=palette.text)
        status.append("   ·   ", style=palette.frame_dim)
        status.append(difficulty.label.upper(), style=f"bold {palette.accent2}")
        status.append("   ·   ", style=palette.frame_dim)
        status.append(palette.label.upper(), style=f"bold {palette.accent}")
        self.query_one("#menu-status", Static).update(status)

        tagline = Text()
        tagline.append("N E O N   S E R P E N T", style=f"bold {palette.accent}")
        tagline.append("   ·   TEXTUAL ARCADE", style=palette.dim)
        self.query_one("#menu-tagline", Static).update(tagline)

        footer = Text()
        footer.append("↑↓  ", style=f"bold {palette.accent2}")
        footer.append("move    ", style=palette.dim)
        footer.append("ENTER  ", style=f"bold {palette.accent2}")
        footer.append("select\n", style=palette.dim)
        footer.append("D  ", style=f"bold {palette.accent2}")
        footer.append("difficulty    ", style=palette.dim)
        footer.append("T  ", style=f"bold {palette.accent2}")
        footer.append("theme    ", style=palette.dim)
        footer.append("P  ", style=f"bold {palette.accent2}")
        footer.append("picker    ", style=palette.dim)
        footer.append("Y  ", style=f"bold {palette.accent2}")
        footer.append("daily    ", style=palette.dim)
        footer.append("Q  ", style=f"bold {palette.accent2}")
        footer.append("quit", style=palette.dim)
        self.query_one("#menu-footer", Static).update(footer)

    def _refresh_logo(self) -> None:
        palette = app_of(self).palette
        logo = Text()
        shimmer = 0.5 + 0.5 * math.sin(self._time * 2.4)
        for row_index, row in enumerate(LOGO):
            if row_index:
                logo.append("\n")
            span = max(1, len(row) - 1)
            for index, char in enumerate(row):
                color = blend(palette.snake_body, palette.accent, index / span)
                color = blend(color, "#ffffff", 0.1 + shimmer * 0.18)
                logo.append(char, style=f"bold {color}")
        self.query_one("#menu-logo", Static).update(logo)

    def _refresh_rule(self) -> None:
        palette = app_of(self).palette
        rule = Text()
        rule.append("◆", style=palette.frame_dim)
        span = self._menu_content_width() - 2
        position = int((span - 3) * abs(math.sin(self._time * 0.9)))
        for index in range(span):
            if position <= index < position + 3:
                color = palette.snake_head if index == position + 2 else palette.snake_body
                if index == position:
                    color = palette.snake_tail
                rule.append("█", style=f"bold {color}")
            else:
                rule.append("─", style=darken(palette.frame, 0.6))
        rule.append("◆", style=palette.frame_dim)
        self.query_one("#menu-rule", Static).update(rule)

    def _refresh_list(self) -> None:
        palette = app_of(self).palette
        lines: list[Text] = []
        value_width = 12
        label_width = max(10, self._menu_content_width() - 3 - value_width)
        for position, (label, value) in enumerate(self.items):
            selected = position == self.index
            background = blend(palette.bg_a, palette.accent, 0.24 if selected else 0.0)
            if selected:
                marker_style = f"bold {palette.accent} on {background}"
                label_style = f"bold {palette.text} on {background}"
                value_style = f"bold {palette.accent2} on {background}"
            else:
                unselected = blend(palette.dim, palette.text, 0.38)
                marker_style = f"{unselected} on {background}"
                label_style = f"{unselected} on {background}"
                value_style = f"{palette.dim} on {background}"

            line = Text()
            line.append(" ▶ " if selected else "   ", style=marker_style)
            line.append(f"{label:<{label_width}}", style=label_style)
            line.append(f"{value:>{value_width}}", style=value_style)
            lines.append(line)
        body = Text()
        for index, line in enumerate(lines):
            body.append_text(line)
            if index < len(lines) - 1:
                body.append("\n")
        self.query_one("#menu-list", Static).update(body)

    def _animate(self) -> None:
        self._time += 0.09
        self._refresh_logo()
        self._refresh_rule()

    # -- actions -----------------------------------------------------
    def _cycle_difficulty(self, step: int = 1) -> None:
        app = app_of(self)
        order = DIFFICULTY_ORDER
        position = order.index(app.settings.difficulty)
        app.apply_settings(difficulty=order[(position + step) % len(order)])
        self._refresh_values()
        self._refresh_list()

    def _cycle_theme(self, step: int = 1) -> None:
        app = app_of(self)
        order = THEME_ORDER
        position = order.index(app.settings.theme)
        app.apply_settings(theme=order[(position + step) % len(order)])
        self._refresh_values()
        self._refresh_list()
        self._refresh_logo()

    def activate(self) -> None:
        item = self.items[self.index][0]
        if item == "PLAY":
            app_of(self).new_game()
        elif item == "DAILY CHALLENGE":
            app_of(self).new_game(daily=True)
        elif item == "SPRINT":
            app_of(self).new_game(sprint=True)
        elif item == "DIFFICULTY":
            self._cycle_difficulty()
        elif item == "THEME":
            self._cycle_theme()
        elif item == "SETTINGS":
            self.app.push_screen(SettingsScreen(app_of(self).store))
        elif item == "HIGH SCORES":
            self.app.push_screen(HighScoresScreen(app_of(self).store))
        elif item == "HOW TO PLAY":
            self.app.push_screen(HelpScreen())
        elif item == "QUIT":
            self.app.exit()

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key in ("up", "k"):
            self.index = (self.index - 1) % len(self.items)
            self._refresh_list()
        elif key in ("down", "j"):
            self.index = (self.index + 1) % len(self.items)
            self._refresh_list()
        elif key in ("enter", "space"):
            self.activate()
        elif key == "d":
            self._cycle_difficulty()
        elif key == "t":
            self._cycle_theme()
        elif key == "s":
            self.app.push_screen(SettingsScreen(app_of(self).store))
        elif key == "h":
            self.app.push_screen(HelpScreen())
        elif key in ("g", "l"):
            self.app.push_screen(HighScoresScreen(app_of(self).store))
        elif key == "p":
            self.app.push_screen(ThemeScreen(app_of(self).store))
        elif key == "y":
            app_of(self).new_game(daily=True)
        elif key == "q":
            self.app.exit()
        else:
            return
        event.stop()


class GameScreen(Screen):
    """The playable arena."""

    BINDINGS = [
        ("space", "toggle_pause", "Pause"),
        ("p", "toggle_pause", "Pause"),
        ("escape", "toggle_pause", "Pause"),
        ("q", "quit_to_menu", "Menu"),
        ("r", "restart_run", "Restart"),
        ("m", "toggle_sound", "Sound"),
    ]

    def __init__(self, config: GameConfig, store: Store) -> None:
        super().__init__()
        self.config = config
        self.store = store
        self.game = Game(config)
        self.ghost = store.matching_ghost(config)
        self.palette: Palette | None = None
        # (button, screen_x, screen_y) of the press that began a drag/swipe.
        self._drag_start: tuple[int, int, int] | None = None
        self._timer = None
        self._last_tick = 0.0
        self._hud_acc = 0.0
        self._finish_at: float | None = None
        self._finished = False
        self._board: SnakeBoard | None = None
        # Perf + FPS-overlay state. _render_acc throttles arena repaints to the
        # move rate; _hud_widget/_hint_widget cache the Static refs so the HUD
        # refresh stops paying for a query_one tree walk every tick.
        self._render_acc = 0.0
        self._fps = 0.0
        self._last_render = 0.0
        self._hud_widget: Static | None = None
        self._hint_widget: Static | None = None

    def compose(self) -> ComposeResult:
        app = app_of(self)
        palette = app.palette
        self.palette = palette
        show_sidebar = (self.app.size.width or 80) >= 76
        yield Static(id="hud")
        with Horizontal(id="game-body"):
            board = SnakeBoard(self.game, palette, ghost=self.ghost)
            self._board = board
            yield board
            if show_sidebar:
                sidebar = Static(id="sidebar")
                sidebar.styles.height = self.game.height + 2
                yield sidebar
        yield Static(id="hint")

    def on_mount(self) -> None:
        self._last_tick = time.monotonic()
        self._last_render = time.monotonic()
        # Cache the always-present HUD Statics once; compose() has already run.
        self._hud_widget = self.query_one("#hud", Static)
        self._hint_widget = self.query_one("#hint", Static)
        self._update_hud()
        self._timer = self.set_interval(1 / 20, self._tick)
        if self.app.size.width < 34 or self.app.size.height < 14:
            self.app.notify("Terminal is small — resize for the full arena", timeout=3)

    def on_resize(self, event: events.Resize) -> None:
        # Re-derive sidebar presence on resize; compose() runs once, so the
        # sidebar was previously stuck at whatever width the game started at.
        show_sidebar = event.size.width >= 76
        sidebar = self.query_optional_one("#sidebar")
        body = self.query_one("#game-body", Horizontal)
        if show_sidebar and sidebar is None:
            mounted = Static(id="sidebar")
            mounted.styles.height = self.game.height + 2
            body.mount(mounted)
            self._update_hud()
        elif not show_sidebar and sidebar is not None:
            sidebar.remove()
            self._update_hud()

    def on_unmount(self) -> None:
        if self._timer is not None:
            self._timer.stop()

    # -- main loop ---------------------------------------------------
    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last_tick))
        self._last_tick = now
        game = self.game
        if game.paused:
            return

        game.update(dt)
        game_events = game.drain_events()
        for event in game_events:
            self._handle_event(event)

        # Adaptive arena repaint: throttle to ~2.5x the move rate and skip
        # frames that cannot have changed (ready countdown / a finished run
        # with no live particles). The base 20 Hz clock bounds the top end, so
        # this only ever lowers the repaint rate — a real CPU win on slow runs.
        if self._board is not None:
            self._render_acc += dt
            animating = bool(game.particles) or bool(game.popups) or game.flash > 0
            idle = (game.is_ready or game.game_over) and not animating
            if not idle and self._render_acc >= render_interval(game.current_speed):
                self._render_acc = 0.0
                self._board.refresh()
                self._note_render(now)

        self._hud_acc += dt
        if self._hud_acc >= 0.12:
            self._hud_acc = 0.0
            self._update_hud()

        if game.game_over and self._finish_at is None:
            self._finish_at = now + 1.05
        if self._finish_at is not None and now >= self._finish_at:
            self._finish_run()

    def _note_render(self, now: float) -> None:
        """Track a smoothed render-FPS estimate from the repaint interval."""

        if self._last_render > 0.0:
            inst = 1.0 / max(1e-3, now - self._last_render)
            self._fps = smooth_fps(self._fps, inst)
        self._last_render = now

    def _handle_event(self, event: EventKind) -> None:
        if not self.config.sound:
            return
        if event in (EventKind.GOLDEN, EventKind.POWER, EventKind.LEVEL, EventKind.DEATH):
            with contextlib.suppress(Exception):
                self.app.bell()

    def _persist_run(self) -> RunStats:
        self._finished = True
        if self._timer is not None:
            self._timer.stop()
        return app_of(self).complete_run(self.game)

    def _finish_run(self) -> None:
        if self._finished:
            return
        stats = self._persist_run()
        self.app.switch_screen(GameOverScreen(stats))

    # -- rendering ---------------------------------------------------
    def _update_hud(self) -> None:
        if not self.is_mounted:
            return
        palette = self.palette or app_of(self).palette
        width = self.app.size.width or 80
        game = self.game
        hud = self._hud_widget if self._hud_widget is not None else self.query_one("#hud", Static)
        sidebar = self.query_optional_one("#sidebar")
        hint = self._hint_widget if self._hint_widget is not None else self.query_one("#hint", Static)

        line_one = Text()
        if width >= HUD_SHOW_LOGO:
            line_one.append("◆ ", style=f"bold {palette.accent}")
            line_one.append("SNAKTUI", style=f"bold {palette.accent2}")
            line_one.append("   ", style="")
        stats = [
            ("SCORE", f"{game.score:,}"),
            ("BEST", f"{max(self.store.high_score, game.score):,}"),
            ("LVL", f"{game.level:02d}"),
            ("LEN", f"{game.length:02d}"),
            ("SPD", f"{game.current_speed:.0f}"),
        ]
        if width >= HUD_SHOW_TIME:
            stats.append(("TIME", format_time(game.elapsed)))
        if app_of(self).settings.show_fps and self._fps > 0:
            stats.append(("FPS", f"{self._fps:.0f}"))
        for label, value in stats:
            line_one.append(f"{label} ", style=palette.dim)
            line_one.append(value, style=f"bold {palette.text}")
            if label == "BEST" and game.score > self.store.high_score and game.score > 0:
                line_one.append(" ★", style=f"bold {palette.golden}")
            line_one.append("  ", style="")

        line_two = Text()
        if game.combo >= 2:
            line_two.append(f"COMBO x{game.multiplier} ", style=f"bold {palette.accent}")
            line_two.append_text(self._combo_bar(palette, width=10))
            line_two.append("  ", style="")
        # Level progress: a small bar toward the next level (v1.1.0)
        if width >= HUD_SHOW_LEVEL_BAR:
            line_two.append("NEXT ", style=palette.dim)
            line_two.append_text(self._level_bar(palette, width=8))
            line_two.append("  ", style="")
        for kind in EFFECT_ORDER:
            remaining = game.effect_remaining(kind)
            if remaining > 0:
                line_two.append(EFFECT_GLYPHS[kind] + " ", style=f"bold {palette.role(kind.value)}")
                line_two.append(f"{remaining:3.1f}s  ", style=palette.role(kind.value))
        flags = []
        if self.config.daily:
            flags.append("DAILY")
        if self.config.maze:
            flags.append("MAZE")
        if game.sprint:
            flags.append(f"SPRINT {format_time(game.sprint_remaining)}")
        flags.append("WRAP" if self.config.wrap else "WALLS")
        if self.config.obstacles or self.config.maze:
            # Maze walls are hazards too — never advertise a walled run "safe".
            flags.append("HAZ")
        if self.ghost is not None:
            flags.append("GHOST")
        if not self.app.settings.sound:
            flags.append("MUTE")
        if game.is_ready:
            flags.append("READY")
        line_two.append(" · ".join(flags) + "   ", style=palette.frame_dim)
        if game.paused:
            line_two.append("⏸ PAUSED", style=f"bold {palette.golden}")
            line_two.append("   ", style="")
        elif game.combo < 2 and not game.game_over:
            line_two.append("eat fast for combos", style=palette.dim)

        hud.update(Text.assemble(line_one, "\n", line_two))

        if sidebar is not None:
            self._last_sidebar = self._sidebar_text(palette)
            sidebar.update(self._last_sidebar)

        hint_text = Text()
        if width < HUD_HINTS_COMPACT:
            hints = [
                ("WASD", "move"),
                ("SPACE", "pause"),
                ("Q", "menu"),
            ]
        elif width < HUD_HINTS_FULL:
            hints = [
                ("↑↓←→", "move"),
                ("SPACE", "pause"),
                ("Q", "menu"),
                ("M", "sound"),
            ]
        else:
            hints = [
                ("↑↓←→/WASD", "move"),
                ("SPACE", "pause"),
                ("R", "restart"),
                ("Q", "menu"),
                ("M", "sound"),
            ]
        if game.paused:
            hint_text.append("⏸ PAUSED — SPACE to resume · Q to quit", style=f"bold {palette.golden}")
        else:
            for index, (key, action) in enumerate(hints):
                hint_text.append(key + "  ", style=f"bold {palette.accent2}")
                hint_text.append(action, style=palette.dim)
                if index < len(hints) - 1:
                    hint_text.append("   ·   ", style=palette.frame_dim)
        hint.update(Text.assemble(hint_text))

    def _combo_bar(self, palette: Palette, width: int) -> Text:
        game = self.game
        window = max(0.001, game.difficulty.combo_window)
        ratio = max(0.0, min(1.0, game.combo_timer / window))
        filled = round(ratio * width)
        on, off = bar_chars(app_of(self).settings.ascii_mode)
        bar = Text()
        bar.append(on * filled, style=f"bold {palette.accent}")
        bar.append(off * (width - filled), style=palette.frame_dim)
        return bar

    def _level_bar(self, palette: Palette, width: int) -> Text:
        """Progress toward the next level (apples eaten this level)."""

        eaten = self.game.apples_eaten % LEVEL_EVERY
        ratio = max(0.0, min(1.0, eaten / LEVEL_EVERY))
        filled = round(ratio * width)
        on, off = bar_chars(app_of(self).settings.ascii_mode)
        bar = Text()
        bar.append(on * filled, style=f"bold {palette.golden}")
        bar.append(off * (width - filled), style=palette.frame_dim)
        return bar

    def _sidebar_text(self, palette: Palette) -> Text:
        game = self.game
        best = max(self.store.high_score, game.score)
        text = Text()
        text.append("◆ RUN STATE\n", style=f"bold {palette.accent}")
        rate = game.food_eaten / (game.elapsed / 60) if game.elapsed >= 1 else 0.0
        target = self.store.high_score
        pb = f"{game.score / target * 100:.0f}%" if target else "—"
        for label, value in (
            ("SCORE", f"{game.score:,}"),
            ("BEST", f"{best:,}"),
            ("LEVEL", f"{game.level}  next {game.apples_to_next_level}/{LEVEL_EVERY}"),
            ("BODY", f"{game.length}"),
            ("TIME", format_time(game.elapsed)),
            ("PACE", f"{rate:.1f}/min"),
            ("SPEED", f"{game.base_speed:.1f}→{game.current_speed:.1f}/s"),
            ("PB", pb),
        ):
            text.append_text(label_value(label, value, palette))
            if label == "BEST" and game.score > self.store.high_score and game.score > 0:
                text.append(" ★", style=f"bold {palette.golden}")
            text.append("\n")

        text.append("\n")
        text.append("COMBO  ", style=f"bold {palette.accent}")
        if game.combo >= 2:
            text.append(f"x{game.multiplier}", style=f"bold {palette.accent}")
        else:
            text.append("—", style=palette.dim)
        text.append("\n")
        text.append_text(self._combo_bar(palette, width=16))
        text.append("\n\n")

        text.append("BOOSTS\n", style=f"bold {palette.accent}")
        active = False
        for kind in EFFECT_ORDER:
            remaining = game.effect_remaining(kind)
            if remaining > 0:
                active = True
                text.append(EFFECT_GLYPHS[kind] + " ", style=f"bold {palette.role(kind.value)}")
                text.append(f"{kind.value:<6}", style=palette.text)
                text.append(f"{remaining:4.1f}s\n", style=palette.role(kind.value))
        if not active:
            text.append("— none —\n", style=palette.dim)

        text.append("\n")
        text.append("MODE  ", style=f"bold {palette.accent}")
        mode = "wrap" if self.config.wrap else "walls"
        mode += " · haz" if (self.config.obstacles or self.config.maze) else " · safe"
        mode += " · grid" if self.config.grid else ""
        if self.config.maze:
            mode += " · maze"
        if game.sprint:
            mode += " · sprint"
        text.append(mode + "\n", style=palette.text)
        text.append("SOUND ", style=f"bold {palette.accent}")
        text.append(
            "on\n" if self.app.settings.sound else "muted\n",
            style=palette.text,
        )
        text.append("FOOD  ", style=f"bold {palette.accent}")
        legend = a11y_glyphs(self.app)
        for kind in (
            FoodKind.APPLE,
            FoodKind.GOLDEN,
            FoodKind.SPEED,
            FoodKind.SLOW,
            FoodKind.GHOST,
            FoodKind.FRENZY,
            FoodKind.MAGNET,
        ):
            text.append(legend[kind], style=f"bold {palette.role(kind.value)}")
        text.append("▓", style=f"bold {palette.obstacle}")

        if game.height >= 20:
            tip = "chain apples"
            if game.effect_remaining(FoodKind.GHOST) > 0:
                tip = "phase walls"
            elif game.effect_remaining(FoodKind.FRENZY) > 0:
                tip = "double points"
            elif game.effect_remaining(FoodKind.SPEED) > 0:
                tip = "fast tempo"
            elif game.effect_remaining(FoodKind.SLOW) > 0:
                tip = "easy turns"
            text.append("\n\n")
            text.append("TIP  ", style=f"bold {palette.accent}")
            text.append(tip, style=palette.dim)
        return text

    def query_optional_one(self, selector: str) -> Static | None:
        try:
            return self.query_one(selector, Static)
        except NoMatches:
            return None

    # -- touch / mouse steering (Termux taps) -----------------------
    # Textual has no touch/pan events: a swipe arrives as MouseDown then
    # MouseUp. Coordinates are kept in screen space because event.x/y are
    # relative to whichever widget sits under the cursor, which can differ
    # between press and release.
    def on_mouse_down(self, event: events.MouseDown) -> None:
        self._drag_start = (event.button, event.screen_x, event.screen_y)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        start, self._drag_start = self._drag_start, None
        if start is None or start[0] != event.button:
            return
        direction = swipe_direction(event.screen_x - start[1], event.screen_y - start[2])
        if direction is not None and self.game.turn(direction):
            event.stop()

    # -- input & actions --------------------------------------------
    def on_key(self, event: events.Key) -> None:
        mapping = {
            "up": Direction.UP,
            "w": Direction.UP,
            "down": Direction.DOWN,
            "s": Direction.DOWN,
            "left": Direction.LEFT,
            "a": Direction.LEFT,
            "right": Direction.RIGHT,
            "d": Direction.RIGHT,
        }
        direction = mapping.get(event.key)
        if direction is not None:
            self.game.turn(direction)
            event.stop()

    def action_toggle_pause(self) -> None:
        status = self.game.toggle_pause()
        self._update_hud()
        if self._board is not None:
            self._board.refresh()
        if status is GameStatus.PAUSED:
            self._last_tick = time.monotonic()

    def action_quit_to_menu(self) -> None:
        if self.game.game_over and not self._finished:
            self._persist_run()
        app_of(self).show_menu()

    def action_restart_run(self) -> None:
        if self.game.game_over and not self._finished:
            self._persist_run()
        # Restart must keep the run's format: same Daily seed, same Sprint clock.
        app_of(self).new_game(
            daily=self.config.daily,
            sprint=self.config.sprint_seconds is not None,
        )

    def action_toggle_sound(self) -> None:
        app = app_of(self)
        app.apply_settings(sound=not app.settings.sound)
        self.config = replace(self.config, sound=app.settings.sound)
        self._update_hud()


class GameOverScreen(Screen):
    """Results after a run ends."""

    def __init__(self, stats: RunStats) -> None:
        super().__init__()
        self.stats = stats
        self.index = 0
        self.share_code = make_share_code(
            stats.score, stats.level, stats.length, stats.difficulty,
            stats.theme, stats.daily, stats.seed,
        )

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="modal-root"):
            with Vertical(classes="modal-box gameover-box"):
                yield Static(id="gameover-title")
                yield Static(id="gameover-reason")
                yield Static(id="gameover-stats")
                yield Static(id="gameover-code")
                yield Static(id="gameover-actions")
                yield Static(id="gameover-hint")

    def on_mount(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        palette = app_of(self).palette
        stats = self.stats
        if stats.new_high_score:
            title = gradient_text("★  NEW HIGH SCORE  ★", palette.golden, palette.apple, bold=True)
        else:
            title = gradient_text("G A M E   O V E R", palette.danger, palette.accent, bold=True)
        self.query_one("#gameover-title", Static).update(title)

        reason = Text(stats.reason, style=f"bold {palette.text}")
        self.query_one("#gameover-reason", Static).update(reason)

        body = Text()
        pace = stats.food_eaten / (stats.elapsed / 60) if stats.elapsed >= 1 else 0.0
        rows = [
            ("SCORE", f"{stats.score:,}"),
            ("PERSONAL BEST", f"{stats.best:,}"),
            ("LEVEL", str(stats.level)),
            ("LENGTH", str(stats.length)),
            ("FOOD EATEN", str(stats.food_eaten)),
            ("MAX COMBO", f"x{stats.max_combo}"),
            ("TIME", format_time(stats.elapsed)),
            ("PACE", f"{pace:.1f}/min"),
            ("DIFFICULTY", stats.difficulty),
            ("THEME", stats.theme),
        ]
        # One MODE row for every tagged run type: Daily, Maze, Sprint.
        mode_parts = ["DAILY"] if stats.daily else []
        if stats.mode:
            mode_parts.append(stats.mode)
        if mode_parts:
            rows.append(("MODE", " · ".join(mode_parts)))
        if stats.daily:
            rows.append(("SEED", str(stats.seed)))
        width = 22
        for label, value in rows:
            body.append(f"{label:<14}", style=palette.dim)
            body.append(f"{value:>{width - 14}}", style=f"bold {palette.text}")
            body.append("\n")
        self.query_one("#gameover-stats", Static).update(body)

        # The label sits on its own line so the raw code below it is a clean,
        # isolated token: selecting or copying it never drags the "RUN CODE"
        # label or any styling into the clipboard ("no leaked TUI visuals").
        code = Text()
        code.append("RUN CODE", style=palette.dim)
        code.append("\n")
        code.append(self.share_code, style=f"bold {palette.accent2}")
        self.query_one("#gameover-code", Static).update(code)

        actions = ["PLAY AGAIN", "HIGH SCORES", "MAIN MENU"]
        listing = Text()
        for position, label in enumerate(actions):
            selected = position == self.index
            if selected:
                background = blend(palette.bg_a, palette.accent, 0.24)
                line_style = f"bold {palette.text} on {background}"
                marker_style = f"bold {palette.accent} on {background}"
                prefix = " ▶ "
            else:
                line_style = palette.dim
                marker_style = palette.frame_dim
                background = palette.bg_a
                prefix = "   "
            listing.append(prefix, style=marker_style)
            listing.append(f"{label:<24}", style=line_style)
            listing.append(
                " ",
                style=f"on {background}" if selected else "",
            )
            listing.append("\n", style=line_style)
        self.query_one("#gameover-actions", Static).update(listing)

        hint = Text()
        hint.append("↑↓  ", style=f"bold {palette.accent2}")
        hint.append("choose   ", style=palette.dim)
        hint.append("ENTER  ", style=f"bold {palette.accent2}")
        hint.append("select   ", style=palette.dim)
        hint.append("R  ", style=f"bold {palette.accent2}")
        hint.append("replay   ", style=palette.dim)
        hint.append("C  ", style=f"bold {palette.accent2}")
        hint.append("copy code   ", style=palette.dim)
        hint.append("M  ", style=f"bold {palette.accent2}")
        hint.append("menu", style=palette.dim)
        self.query_one("#gameover-hint", Static).update(hint)

    def activate(self) -> None:
        app = app_of(self)
        if self.index == 0:
            app.new_game(daily=self.stats.daily, sprint=self.stats.sprint)
        elif self.index == 1:
            self.app.push_screen(HighScoresScreen(app.store))
        else:
            app.show_menu()

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key in ("up", "k"):
            self.index = (self.index - 1) % 3
            self._refresh()
        elif key in ("down", "j"):
            self.index = (self.index + 1) % 3
            self._refresh()
        elif key in ("enter", "space"):
            self.activate()
        elif key == "r":
            app_of(self).new_game(daily=self.stats.daily, sprint=self.stats.sprint)
        elif key == "c":
            self.app.copy_to_clipboard(self.share_code)
            self.app.notify("Run code copied", timeout=2)
        elif key in ("m", "q", "escape"):
            app_of(self).show_menu()
        elif key == "l":
            self.app.push_screen(HighScoresScreen(app_of(self).store))
        else:
            return
        event.stop()


class SettingsScreen(ModalScreen):
    """Live settings editor."""

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.index = 0
        self.message = ""

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="modal-root"):
            with Vertical(classes="modal-box settings-box"):
                yield Static(id="settings-title")
                yield Static(id="settings-list")
                yield Static(id="settings-message")
                yield Static(id="settings-hint")

    def on_mount(self) -> None:
        self._refresh()

    def on_screen_resume(self) -> None:
        self._refresh()

    def _options(self) -> list[tuple[str, str]]:
        settings = app_of(self).settings
        palette = app_of(self).palette
        difficulty = DIFFICULTIES[settings.difficulty]
        return [
            ("Theme", palette.label),
            ("Difficulty", difficulty.label),
            ("Wrap walls", "on" if settings.wrap else "off"),
            ("Hazards", "on" if settings.obstacles else "off"),
            ("Maze walls", "on" if settings.maze else "off"),
            ("Grid", "on" if settings.grid else "off"),
            ("Sound", "on" if settings.sound else "off"),
            ("Low graphics", "on" if settings.low_gfx else "off"),
            ("Accessibility", "on" if settings.a11y else "off"),
            ("ASCII mode", "on" if settings.ascii_mode else "off"),
            ("FPS overlay", "on" if settings.show_fps else "off"),
            ("Arena", ARENA_LABELS[settings.arena]),
            ("Browse themes", "picker"),
            ("Edit palette", "editor"),
            ("Reset high scores", ""),
            ("Back", ""),
        ]

    def _refresh(self) -> None:
        palette = app_of(self).palette
        title = Text()
        title.append("◆ ", style=f"bold {palette.accent}")
        title.append("SETTINGS", style=f"bold {palette.text}")
        self.query_one("#settings-title", Static).update(title)

        listing = Text()
        listing.append("Theme   ", style=palette.dim)
        for color in (palette.accent, palette.accent2, palette.golden, palette.speed, palette.danger):
            listing.append("███", style=color)
        listing.append("  " + palette.label, style=palette.dim)
        listing.append("\n\n")
        for position, (label, value) in enumerate(self._options()):
            selected = position == self.index
            if selected:
                background = blend(palette.bg_a, palette.accent, 0.24)
                label_style = f"bold {palette.text} on {background}"
                value_style = f"bold {palette.accent2} on {background}"
                marker_style = f"bold {palette.accent} on {background}"
                marker = " ▶ "
            else:
                label_style = palette.danger if label.startswith("Reset") else palette.dim
                value_style = palette.frame_dim
                marker_style = palette.frame_dim
                marker = "   "
            listing.append(marker, style=marker_style)
            listing.append(f"{label:<22}", style=label_style)
            listing.append(f"{value:<10}", style=value_style)
            listing.append(
                " " * 3,
                style=f"on {background}" if selected else "",
            )
            listing.append("\n", style=value_style)
        self.query_one("#settings-list", Static).update(listing)

        message = Text(self.message, style=palette.golden)
        self.query_one("#settings-message", Static).update(message)

        hint = Text()
        for key, action in (
            ("↑↓  ", "move"),
            ("←→  ", "change"),
            ("ENTER  ", "toggle"),
            ("ESC  ", "back"),
        ):
            hint.append(key, style=f"bold {palette.accent2}")
            hint.append(f"{action}   ", style=palette.dim)
        self.query_one("#settings-hint", Static).update(hint)

    def _change(self, step: int) -> None:
        app = app_of(self)
        label = self._options()[self.index][0]
        self.message = ""
        if label == "Theme":
            order = THEME_ORDER
            position = order.index(app.settings.theme)
            app.apply_settings(theme=order[(position + step) % len(order)])
        elif label == "Difficulty":
            order = DIFFICULTY_ORDER
            position = order.index(app.settings.difficulty)
            app.apply_settings(difficulty=order[(position + step) % len(order)])
        elif label == "Wrap walls":
            app.apply_settings(wrap=not app.settings.wrap)
        elif label == "Hazards":
            app.apply_settings(obstacles=not app.settings.obstacles)
        elif label == "Maze walls":
            app.apply_settings(maze=not app.settings.maze)
        elif label == "Grid":
            app.apply_settings(grid=not app.settings.grid)
        elif label == "Sound":
            app.apply_settings(sound=not app.settings.sound)
        elif label == "Low graphics":
            app.apply_settings(low_gfx=not app.settings.low_gfx)
        elif label == "Accessibility":
            app.apply_settings(a11y=not app.settings.a11y)
        elif label == "ASCII mode":
            app.apply_settings(ascii_mode=not app.settings.ascii_mode)
        elif label == "FPS overlay":
            app.apply_settings(show_fps=not app.settings.show_fps)
        elif label == "Arena":
            position = ARENA_SIZES.index(app.settings.arena)
            app.apply_settings(arena=ARENA_SIZES[(position + step) % len(ARENA_SIZES)])
        self._refresh()

    def activate(self) -> None:
        label = self._options()[self.index][0]
        if label == "Back":
            self.dismiss()
        elif label == "Browse themes":
            self.app.push_screen(ThemeScreen(self.store))
        elif label == "Edit palette":
            self.app.push_screen(PaletteEditorScreen(self.store))
        elif label == "Reset high scores":
            self.store.reset_scores()
            self.message = "High scores cleared."
            self._refresh()
        else:
            self._change(1)

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key in ("up", "k"):
            self.index = (self.index - 1) % len(self._options())
            self.message = ""
            self._refresh()
        elif key in ("down", "j"):
            self.index = (self.index + 1) % len(self._options())
            self.message = ""
            self._refresh()
        elif key in ("left", "h"):
            self._change(-1)
        elif key in ("right", "l"):
            self._change(1)
        elif key in ("enter", "space"):
            self.activate()
        elif key in ("escape", "backspace", "q"):
            self.dismiss()
        else:
            return
        event.stop()


class ThemeScreen(ModalScreen):
    """Palette picker with live preview; Esc restores the original theme."""

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.index = 0
        self.original = ""

    def compose(self) -> ComposeResult:
        with Container(classes="modal-root"):
            with Vertical(classes="modal-box theme-box"):
                yield Static(id="theme-title")
                yield Static(id="theme-list")
                yield Static(id="theme-preview")
                yield Static(id="theme-hint")

    def on_mount(self) -> None:
        app = app_of(self)
        self.original = app.settings.theme
        try:
            self.index = THEME_ORDER.index(app.settings.theme)
        except ValueError:
            self.index = 0
        self._refresh()

    def _move(self, step: int) -> None:
        self.index = (self.index + step) % len(THEME_ORDER)
        app_of(self).apply_settings(theme=THEME_ORDER[self.index])
        self._refresh()

    def _refresh(self) -> None:
        app = app_of(self)
        palette = app.palette
        active = app.settings.theme

        title = Text()
        title.append("◆ ", style=f"bold {palette.accent}")
        title.append("THEMES", style=f"bold {palette.text}")
        title.append(f"  {self.index + 1}/{len(THEME_ORDER)}", style=palette.dim)
        self.query_one("#theme-title", Static).update(title)

        listing = Text()
        for position, key in enumerate(THEME_ORDER):
            themed = THEMES[key]
            selected = position == self.index
            listing.append(" ▶ " if selected else "   ", style=f"bold {palette.accent}")
            for color in (themed.accent, themed.accent2, themed.golden, themed.speed, themed.danger):
                listing.append("███", style=color)
            style = f"bold {palette.text}" if selected else palette.dim
            listing.append(f"  {themed.label:<15}", style=style)
            if key == active:
                listing.append("live", style=f"bold {palette.accent2}" if selected else palette.accent2)
            listing.append("\n")
        self.query_one("#theme-list", Static).update(listing)

        themed = THEMES[THEME_ORDER[self.index]]
        preview = Text()
        preview.append("snake  ", style=themed.dim)
        for i in range(22):
            preview.append("█", style=themed.snake_gradient(i, 22))
        preview.append("\n       ", style=themed.dim)
        for glyph, color, label in (
            ("● ", themed.apple, "apple"),
            ("● ", themed.golden, "golden"),
            ("● ", themed.speed, "speed"),
            ("● ", themed.slow, "slow"),
            ("●", themed.danger, "danger"),
        ):
            preview.append(glyph, style=color)
            preview.append(f" {label}   ", style=themed.dim)
        preview.append("\n       ")
        preview.append("text  ", style=themed.text)
        preview.append("dim  ", style=themed.dim)
        preview.append("frame  ", style=themed.frame)
        preview.append("accent", style=f"bold {themed.accent}")
        self.query_one("#theme-preview", Static).update(preview)

        hint = Text()
        for keys, action in (
            ("↑↓  ", "preview"),
            ("←→  ", "±3"),
            ("ENTER  ", "apply"),
            ("ESC  ", "cancel"),
        ):
            hint.append(keys, style=f"bold {palette.accent2}")
            hint.append(f"{action}   ", style=palette.dim)
        self.query_one("#theme-hint", Static).update(hint)

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key in ("up", "k"):
            self._move(-1)
        elif key in ("down", "j"):
            self._move(1)
        elif key in ("left", "h"):
            self._move(-3)
        elif key in ("right", "l"):
            self._move(3)
        elif key in ("enter", "space"):
            app_of(self).apply_settings(theme=THEME_ORDER[self.index])
            self.dismiss()
        elif key in ("escape", "backspace", "q"):
            app_of(self).apply_settings(theme=self.original)
            self.dismiss()
        else:
            return
        event.stop()


PALETTE_ROLES = (
    ("Background A", "bg_a"),
    ("Background B", "bg_b"),
    ("Frame", "frame"),
    ("Snake head", "snake_head"),
    ("Snake body", "snake_body"),
    ("Snake tail", "snake_tail"),
    ("Apple", "apple"),
    ("Golden", "golden"),
    ("Accent", "accent"),
    ("Text", "text"),
    ("Danger", "danger"),
)


class PaletteEditorScreen(ModalScreen):
    """Cycle palette swatches and save the result as a custom theme."""

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.index = 0

    def compose(self) -> ComposeResult:
        with Container(classes="modal-root"):
            with Vertical(classes="modal-box theme-box"):
                yield Static(id="palette-title")
                yield Static(id="palette-list")
                yield Static(id="palette-preview")
                yield Static(id="palette-hint")

    def on_mount(self) -> None:
        self.working = app_of(self).palette
        self._refresh()

    def _refresh(self) -> None:
        palette = app_of(self).palette
        title = Text()
        title.append("◆ ", style=f"bold {palette.accent}")
        title.append("PALETTE EDITOR", style=f"bold {palette.text}")
        self.query_one("#palette-title", Static).update(title)

        listing = Text()
        for position, (label, attr) in enumerate(PALETTE_ROLES):
            selected = position == self.index
            listing.append(" ▶ " if selected else "   ", style=f"bold {palette.accent}")
            listing.append("███ ", style=getattr(self.working, attr))
            listing.append(f"{label:<14}", style=f"bold {palette.text}" if selected else palette.dim)
            listing.append(getattr(self.working, attr) + "\n", style=palette.frame_dim)
        self.query_one("#palette-list", Static).update(listing)

        preview = Text()
        preview.append("\n  snake  ", style=self.working.dim)
        for i in range(20):
            preview.append("█", style=self.working.snake_gradient(i, 20))
        preview.append("\n  foods  ", style=self.working.dim)
        for attr in ("apple", "golden", "accent", "text", "danger"):
            preview.append("██ ", style=getattr(self.working, attr))
        preview.append("\n")
        self.query_one("#palette-preview", Static).update(preview)

        hint = Text()
        for keys, action in (
            ("↑↓  ", "row"),
            ("←→  ", "color"),
            ("S  ", "save"),
            ("ESC  ", "cancel"),
        ):
            hint.append(keys, style=f"bold {palette.accent2}")
            hint.append(f"{action}   ", style=palette.dim)
        self.query_one("#palette-hint", Static).update(hint)

    def _cycle(self, step: int) -> None:
        attr = PALETTE_ROLES[self.index][1]
        current = getattr(self.working, attr)
        try:
            position = SWATCHES.index(current)
        except ValueError:
            position = 0
        color = SWATCHES[(position + step) % len(SWATCHES)]
        self.working = replace(self.working, **{attr: color})
        self._refresh()

    def _save(self) -> None:
        app = app_of(self)
        used = {t.get("key") for t in self.store.custom_themes}
        n = 1
        while f"custom-{n}" in used or f"custom-{n}" in THEMES:
            n += 1
        palette = replace(self.working, key=f"custom-{n}", label=f"Custom {n}")
        self.store.save_custom_theme(palette)
        app.apply_settings(theme=palette.key)
        self.dismiss()

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key in ("up", "k"):
            self.index = (self.index - 1) % len(PALETTE_ROLES)
            self._refresh()
        elif key in ("down", "j"):
            self.index = (self.index + 1) % len(PALETTE_ROLES)
            self._refresh()
        elif key in ("left", "h"):
            self._cycle(-1)
        elif key in ("right", "l"):
            self._cycle(1)
        elif key == "s":
            self._save()
        elif key in ("escape", "backspace", "q"):
            self.dismiss()
        else:
            return
        event.stop()


class HighScoresScreen(ModalScreen):
    """Local leaderboard."""

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="modal-root"):
            with Vertical(classes="modal-box scores-box"):
                yield Static(id="scores-title")
                yield Static(id="scores-table")
                yield Static(id="scores-badges")
                yield Static(id="scores-hint")

    def on_mount(self) -> None:
        palette = app_of(self).palette
        title = Text()
        title.append("★ ", style=f"bold {palette.golden}")
        title.append("HALL OF FAME", style=f"bold {palette.text}")
        self.query_one("#scores-title", Static).update(title)
        self._render_table()

    def _render_table(self) -> None:
        palette = app_of(self).palette
        scores = self.store.scores
        table = Text()
        if not scores:
            table.append("\n  No runs yet — the arena awaits.\n", style=palette.text)
            table.append("  Play a run and claim the top spot.\n", style=palette.dim)
        else:
            table.append(
                f"{'#':<3}{'SCORE':>8}  {'LVL':>3}  {'LEN':>3}  {'MODE':<8}  DATE\n",
                style=f"bold {palette.accent}",
            )
            for rank, entry in enumerate(scores, start=1):
                top = rank == 1
                table.append(f"{rank:<3}", style=f"bold {palette.golden}" if top else palette.dim)
                table.append(f"{entry.score:>8,}", style=f"bold {palette.golden if top else palette.text}")
                table.append(f"  {entry.level:>3}", style=palette.text)
                table.append(f"  {entry.length:>3}", style=palette.text)
                mode = "DAILY" if entry.daily else entry.difficulty[:8]
                table.append(f"  {mode:<8}", style=palette.accent2)
                table.append(f"  {entry.date}\n", style=palette.dim)
        self.query_one("#scores-table", Static).update(table)
        badges = badges_for(scores, self.store.total_runs)
        chips = Text()
        chips.append("\n  ACHIEVEMENTS\n", style=f"bold {palette.accent2}")
        if not badges:
            chips.append("  First bite earns the first badge.\n", style=palette.dim)
        else:
            for index, badge in enumerate(badges):
                if index:
                    chips.append("  ·  ", style=palette.dim)
                chips.append(f"[{badge.title}]", style=f"bold {palette.golden}")
            chips.append("\n")
        self.query_one("#scores-badges", Static).update(chips)
        hint = Text("ESC / Q  back", style=palette.dim)
        self.query_one("#scores-hint", Static).update(hint)

    def on_key(self, event: events.Key) -> None:
        if event.key in ("escape", "q", "enter", "space", "backspace"):
            self.dismiss()
            event.stop()


class HelpScreen(ModalScreen):
    """Controls, food and scoring reference."""

    def compose(self) -> ComposeResult:
        with Container(classes="modal-root"):
            with Vertical(classes="modal-box tall"):
                yield Static(id="help-title")
                with ScrollableContainer(id="help-scroll"):
                    yield Static(id="help-body")
                yield Static(id="help-hint")

    def on_mount(self) -> None:
        palette = app_of(self).palette
        title = Text()
        title.append("? ", style=f"bold {palette.accent}")
        title.append("HOW TO PLAY", style=f"bold {palette.text}")
        self.query_one("#help-title", Static).update(title)

        body = Text()
        body.append("CONTROLS\n", style=f"bold {palette.accent}")
        controls = (
            ("↑ ↓ ← → / WASD", "steer the snake"),
            ("DRAG / SWIPE", "steer on touch screens"),
            ("SPACE / P / ESC", "pause & resume"),
            ("R", "restart the run"),
            ("M", "toggle sound"),
            ("Q", "quit to the menu"),
        )
        for keys, description in controls:
            body.append(f"  {keys:<18}", style=f"bold {palette.text}")
            body.append(f"{description}\n", style=palette.dim)

        body.append("\nFOOD & POWER-UPS\n", style=f"bold {palette.accent}")
        legend = a11y_glyphs(self.app)
        for kind, name, score, note in FOOD_ROWS:
            body.append(f"  {legend[kind]} ", style=f"bold {palette.role(kind.value)}")
            body.append(f"{name:<10}", style=f"bold {palette.text}")
            body.append(f"{score:>4}  ", style=palette.accent2)
            body.append(f"{note}\n", style=palette.dim)
        body.append("  ▓ ", style=f"bold {palette.obstacle}")
        body.append(f"{'Hazard':<10}", style=f"bold {palette.text}")
        body.append("       appears as levels climb\n", style=palette.dim)

        body.append("\nSCORING\n", style=f"bold {palette.accent}")
        for line in (
            "Eat fast to build combos — the multiplier caps at x5.",
            "Level up every 4 apples. Golden food is rare and worth +50.",
            "Speed / Slow / Ghost / Frenzy / Magnet grant timed effects; Ghost phases through walls.",
            "Prune is instant — it shears up to 3 tail segments for breathing room.",
        ):
            body.append(f"  · {line}\n", style=palette.dim)

        body.append("\nGAME MODES\n", style=f"bold {palette.accent}")
        for line in (
            "Maze walls (Settings) carve short wall clusters into the arena.",
            "Walls never touch the border ring and never seal a region off,",
            "so every apple stays reachable. The HUD tags the run MAZE.",
            "Sprint (menu, or snaktui --sprint) is a timed run: the clock",
            "burns only while playing, and hitting zero clears the run.",
            "On touch screens, drag or swipe anywhere to steer.",
        ):
            body.append(f"  · {line}\n", style=palette.dim)
        self.query_one("#help-body", Static).update(body)

        hint = Text("↑↓ / PgUp PgDn  scroll    ESC / Q  back", style=palette.dim)
        self.query_one("#help-hint", Static).update(hint)

    def on_key(self, event: events.Key) -> None:
        if event.key in ("escape", "q", "enter", "space", "backspace"):
            self.dismiss()
            event.stop()

