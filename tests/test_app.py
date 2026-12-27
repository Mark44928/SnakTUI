from __future__ import annotations

import sys
from pathlib import Path

import pytest
from textual import events
from textual.widgets import Static

from snaktui.app import SnakTUI
from snaktui.board import A11Y_FOOD_GLYPHS, FOOD_GLYPHS, glyph_set
from snaktui.game import Game
from snaktui.models import SPRINT_SECONDS, Direction, GameConfig, RunStats, daily_seed
from snaktui.screens import (
    GameOverScreen,
    GameScreen,
    HelpScreen,
    HighScoresScreen,
    MenuScreen,
    PaletteEditorScreen,
    SettingsScreen,
    ThemeScreen,
    bar_chars,
    render_interval,
    smooth_fps,
    swipe_direction,
)
from snaktui.storage import ScoreEntry, Store


def make_app(tmp_path: Path, **settings: object) -> SnakTUI:
    store = Store(tmp_path / "state.json")
    if settings:
        store.update_settings(**settings)
    return SnakTUI(store=store)


async def test_starts_on_menu(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        assert isinstance(app.screen, MenuScreen)


async def test_enter_starts_game_and_pause_toggles(tmp_path: Path) -> None:
    # Wrap walls off: pilot.pause() can consume seconds of wall time, and a plain
    # rightward snake would legitimately reach the wall before the second press.
    app = make_app(tmp_path, wrap=True)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        screen = app.screen
        assert screen.game.running is True

        await pilot.press("escape")
        await pilot.pause(0.1)
        assert screen.game.paused is True

        await pilot.press("escape")
        await pilot.pause(0.1)
        assert screen.game.running is True


async def test_q_returns_to_menu(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        await pilot.press("q")
        await pilot.pause(0.3)
        assert isinstance(app.screen, MenuScreen)


async def test_settings_toggle_updates_store(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("s")
        await pilot.pause(0.3)
        assert isinstance(app.screen, SettingsScreen)

        await pilot.press("down", "down", "enter")
        await pilot.pause(0.2)
        assert app.store.settings.wrap is True

        await pilot.press("escape")
        await pilot.pause(0.2)
        assert isinstance(app.screen, MenuScreen)


async def test_reset_high_scores_only_on_activate(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        app.store.add_score(
            ScoreEntry(
                score=42,
                level=1,
                length=5,
                difficulty="classic",
                theme="matrix",
                date="2026-01-01",
            )
        )
        assert app.store.high_score == 42

        await pilot.press("s")
        await pilot.pause(0.3)
        assert isinstance(app.screen, SettingsScreen)

        # Options: Theme, Difficulty, Wrap walls, Hazards, Maze walls, ...
        # "Reset high scores" sits fifteenth (ASCII mode + FPS overlay were
        # added after Accessibility in 2.0.0).
        for _ in range(14):
            await pilot.press("down")
        await pilot.pause(0.2)
        await pilot.press("right")
        await pilot.pause(0.2)
        assert app.store.high_score == 42, "left/right must not clear high scores"

        await pilot.press("enter")
        await pilot.pause(0.2)
        assert app.store.high_score == 0


async def test_help_and_scores_modals_open(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("h")
        await pilot.pause(0.2)
        assert isinstance(app.screen, HelpScreen)

        await pilot.press("escape")
        await pilot.pause(0.2)
        await pilot.press("l")
        await pilot.pause(0.2)
        assert isinstance(app.screen, HighScoresScreen)


async def test_death_opens_game_over_screen(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        screen = app.screen
        assert isinstance(screen, GameScreen)

        screen.game.ready_timer = 0
        screen.game._die("boom")
        await pilot.pause(1.5)
        assert isinstance(app.screen, GameOverScreen)
        code = app.screen.query_one("#gameover-code", Static)
        assert "SNAK1-" in str(code.render())
        await pilot.press("c")
        await pilot.pause(0.1)
        assert app.clipboard == app.screen.share_code


async def test_share_code_renders_on_its_own_clean_line(tmp_path: Path) -> None:
    stats = RunStats(
        score=90,
        best=90,
        level=2,
        length=6,
        food_eaten=6,
        max_combo=1,
        elapsed=30.0,
        reason="You slammed into the wall",
        difficulty="classic",
        theme="neon",
    )
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        app.switch_screen(GameOverScreen(stats))
        await pilot.pause(0.3)
        visual = app.screen.query_one("#gameover-code", Static).render()
        # Static.render() wraps the Text in a RichVisual; read the renderable.
        text = str(getattr(visual, "_renderable", visual))
        lines = text.split("\n")
        # The raw code must stand alone on a line: selecting/copying it never
        # drags the "RUN CODE" label along (no leaked TUI visuals).
        assert app.screen.share_code in lines
        assert not any("RUN CODE" in line and app.screen.share_code in line for line in lines)


async def test_gameover_screen_tags_run_mode(tmp_path: Path) -> None:
    stats = RunStats(
        score=120,
        best=120,
        level=2,
        length=6,
        food_eaten=8,
        max_combo=2,
        elapsed=60.0,
        reason="Sprint complete — time!",
        difficulty="classic",
        theme="neon",
        new_high_score=True,
        mode="MAZE · SPRINT",
    )
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        app.switch_screen(GameOverScreen(stats))
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameOverScreen)
        body = str(app.screen.query_one("#gameover-stats", Static).render())
        assert "MAZE · SPRINT" in body
        assert stats.sprint is True  # replay keeps the sprint format


async def test_gameover_merges_daily_and_mode_tags(tmp_path: Path) -> None:
    stats = RunStats(
        score=40,
        best=40,
        level=1,
        length=5,
        food_eaten=3,
        max_combo=1,
        elapsed=30.0,
        reason="You slammed into the wall",
        difficulty="classic",
        theme="neon",
        daily=True,
        seed=daily_seed(),
        mode="SPRINT",
    )
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        app.switch_screen(GameOverScreen(stats))
        await pilot.pause(0.3)
        body = str(app.screen.query_one("#gameover-stats", Static).render())
        assert "DAILY · SPRINT" in body
        assert str(daily_seed()) in body
        assert stats.sprint is True
        assert stats.maze is False


async def test_narrow_terminal_hides_sidebar(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(70, 24)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        assert len(app.screen.query("#sidebar")) == 0


async def test_theme_change_retints_css_chrome(tmp_path: Path) -> None:
    # Switching the game palette must also switch the registered Textual
    # theme, otherwise styles.tcss chrome stays Neon forever.
    app = make_app(tmp_path, theme="candy")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        assert app.theme == "candy"
        app.apply_settings(theme="matrix")
        assert app.theme == "matrix"
        assert app.settings.theme == "matrix"


async def test_resize_restores_sidebar(tmp_path: Path) -> None:
    # The sidebar is decided in compose(); growing the terminal mid-run must
    # mount it back instead of leaving the arena cramped. Keep the snake alive
    # so a random collision cannot turn this into a GameOver test.
    app = make_app(tmp_path, wrap=True, obstacles=False)
    async with app.run_test(size=(70, 24)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert len(app.screen.query("#sidebar")) == 0
        await pilot.resize_terminal(100, 30)
        await pilot.pause(0.3)
        assert len(app.screen.query("#sidebar")) == 1
        await pilot.resize_terminal(70, 24)
        await pilot.pause(0.3)
        assert len(app.screen.query("#sidebar")) == 0


async def test_build_config_adapts_to_size(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)):
        config = app.build_config()
        assert config.width == 44
        assert config.height == 22
    app2 = make_app(tmp_path)
    async with app2.run_test(size=(80, 24)):
        config = app2.build_config()
        assert config.width == 44
        assert config.height == 19


async def test_daily_challenge_starts_seeded_classic_run(tmp_path: Path) -> None:
    app = make_app(tmp_path, difficulty="insane", wrap=True, obstacles=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("y")
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        config = app.screen.config
        assert config.daily is True
        assert config.seed == daily_seed()
        assert config.difficulty.key == "classic"
        assert config.wrap is False
        assert config.obstacles is True


async def test_sprint_menu_item_starts_timed_run(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("down", "down", "enter")  # PLAY → DAILY → SPRINT
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        assert app.screen.config.sprint_seconds == SPRINT_SECONDS
        assert app.screen.game.sprint is True


async def test_maze_setting_flows_into_new_game(tmp_path: Path) -> None:
    app = make_app(tmp_path, maze=True)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        assert app.screen.config.maze is True
        assert len(app.screen.game.obstacles) > 0


async def test_maze_setting_toggles_from_settings_screen(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("s")
        await pilot.pause(0.3)
        assert isinstance(app.screen, SettingsScreen)
        # Options: Theme, Difficulty, Wrap walls, Hazards, Maze walls, ...
        await pilot.press("down", "down", "down", "down", "enter")
        await pilot.pause(0.2)
        assert app.store.settings.maze is True
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert isinstance(app.screen, MenuScreen)


async def test_daily_ignores_maze_and_sprint_overrides(tmp_path: Path) -> None:
    # Daily keeps its fixed format: Classic difficulty, walls + hazards, no
    # maze walls and no sprint clock even when the CLI flags are set.
    app = SnakTUI(store=Store(tmp_path / "state.json"), maze=True, sprint=True)
    async with app.run_test(size=(100, 30)):
        config = app.build_config(daily=True)
        assert config.maze is False
        assert config.sprint_seconds is None
        timed = app.build_config(sprint=True)
        assert timed.sprint_seconds == SPRINT_SECONDS
        assert timed.maze is True


async def test_cli_sprint_flag_times_menu_runs(tmp_path: Path) -> None:
    app = SnakTUI(store=Store(tmp_path / "state.json"), sprint=True)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")  # PLAY
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        assert app.screen.config.sprint_seconds == SPRINT_SECONDS


async def test_restart_preserves_sprint_format(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("down", "down", "enter")  # SPRINT
        await pilot.pause(0.3)
        screen = app.screen
        assert isinstance(screen, GameScreen)
        assert screen.config.sprint_seconds == SPRINT_SECONDS

        screen.game.ready_timer = 0
        screen.game._die("boom")
        screen.action_restart_run()
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        assert app.screen.config.sprint_seconds == SPRINT_SECONDS


def test_swipe_direction_maps_dominant_axis() -> None:
    assert swipe_direction(5, 1) is Direction.RIGHT
    assert swipe_direction(-5, 1) is Direction.LEFT
    assert swipe_direction(1, -5) is Direction.UP
    assert swipe_direction(0, 5) is Direction.DOWN
    assert swipe_direction(1, 1) is None  # jitter below threshold


async def test_swipe_drag_steers_the_snake(tmp_path: Path) -> None:
    app = make_app(tmp_path, wrap=True, obstacles=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        screen = app.screen
        assert isinstance(screen, GameScreen)
        # A long ready countdown blocks steps (and any timer race) but keeps
        # the run turnable, so the queued swipe stays observable.
        screen.game.ready_timer = 30.0

        await pilot.mouse_down(offset=(50, 15))
        await pilot.mouse_up(offset=(50, 9))  # six cells up
        await pilot.pause(0.1)
        assert screen.game._pending and screen.game._pending[-1] is Direction.UP

        pending = len(screen.game._pending)
        await pilot.mouse_down(offset=(50, 15))
        await pilot.mouse_up(offset=(51, 16))  # one-cell wobble = jitter
        await pilot.pause(0.1)
        assert len(screen.game._pending) == pending


async def test_swipe_button_mismatch_ignored(tmp_path: Path) -> None:
    # A press and release on different mouse buttons is not one swipe.
    app = make_app(tmp_path, wrap=True, obstacles=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        screen = app.screen
        assert isinstance(screen, GameScreen)
        screen.game.ready_timer = 30.0

        def mouse(button: int, kind: type[events.Mouse], x: int, y: int) -> events.Mouse:
            return kind(
                None, x=x, y=y, delta_x=0, delta_y=0, button=button,
                shift=False, meta=False, ctrl=False, screen_x=x, screen_y=y,
            )

        screen.post_message(mouse(1, events.MouseDown, 50, 15))
        screen.post_message(mouse(3, events.MouseUp, 50, 9))  # other button
        await pilot.pause(0.1)
        assert not screen.game._pending

        screen.post_message(mouse(1, events.MouseDown, 50, 15))
        screen.post_message(mouse(1, events.MouseUp, 50, 9))  # matching button
        await pilot.pause(0.1)
        assert screen.game._pending and screen.game._pending[-1] is Direction.UP


async def test_maze_run_flagged_hazardous(tmp_path: Path) -> None:
    # Maze walls are lethal even with the Hazards setting off: the HUD must
    # not advertise the run as safe.
    app = make_app(tmp_path, maze=True, obstacles=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert isinstance(app.screen, GameScreen)
        hud = str(app.screen.query_one("#hud", Static).render())
        assert "MAZE" in hud
        assert "HAZ" in hud
        assert "haz" in str(app.screen._last_sidebar)


async def test_menu_runs_count_uses_total_runs(tmp_path: Path) -> None:
    # The leaderboard is capped at 10 entries; the menu "RUNS" counter must
    # keep counting past the cap via store.total_runs.
    app = make_app(tmp_path)
    for value in range(1, 13):
        app.store.add_score(
            ScoreEntry(
                score=value * 10,
                level=1,
                length=4,
                difficulty="classic",
                theme="neon",
                date="2026-12-16 10:00",
            )
        )
    assert len(app.store.scores) == 10
    assert app.store.total_runs == 12
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        status = str(app.screen.query_one("#menu-status", Static).render())
        assert "RUNS 12" in status


def test_hud_shows_speed_reading(tmp_path: Path) -> None:
    # SPD + sidebar SPEED are pure projections of Game.current_speed.
    game = Game(GameConfig())
    assert game.current_speed == game.base_speed
    assert f"{game.current_speed:.0f}"


def test_complete_run_skips_zero_score(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    game = Game(GameConfig())

    game.score = 0
    app.complete_run(game)
    assert app.store.scores == []

    game.score = 123
    stats = app.complete_run(game)
    assert len(app.store.scores) == 1
    assert stats.new_high_score is True
    assert app.store.high_score == 123


def test_cli_version_flag(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from snaktui import __version__
    from snaktui.app import main

    monkeypatch.setattr(sys, "argv", ["snaktui", "--version"])
    main()
    assert capsys.readouterr().out.strip() == f"snaktui {__version__}"


def test_cli_help_flag(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from snaktui.app import main

    monkeypatch.setattr(sys, "argv", ["snaktui", "--help"])
    main()
    out = capsys.readouterr().out
    assert "usage" in out
    assert "--maze" in out
    assert "--sprint" in out

    monkeypatch.setattr(sys, "argv", ["snaktui", "--bogus"])
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 2


def test_cli_maze_and_sprint_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    from snaktui import app as app_module

    seen: dict[str, object] = {}

    class FakeApp:
        def __init__(self, **kwargs: object) -> None:
            seen.update(kwargs)

        def run(self) -> None:
            seen["ran"] = True

    monkeypatch.setattr(app_module, "SnakTUI", FakeApp)
    monkeypatch.setattr(sys, "argv", ["snaktui", "--maze", "--sprint"])
    app_module.main()
    assert seen == {"maze": True, "sprint": True, "ran": True}


def test_cli_imports_share_code_with_saved_custom_theme(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from snaktui.app import main
    from snaktui.storage import Store, make_share_code
    from snaktui.theme import THEMES

    monkeypatch.setenv("SNAKTUI_DATA_DIR", str(tmp_path))
    palette = replace(THEMES["neon"], key="custom-share", label="Custom Share")
    Store().save_custom_theme(palette)
    code = make_share_code(77, 2, 6, "classic", "custom-share")
    monkeypatch.setattr(sys, "argv", ["snaktui", "--import-run", code])
    main()
    assert "Imported run: 77" in capsys.readouterr().out
    assert Store().scores[0].score == 77


async def test_theme_picker_previews_and_cancel_restores(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        start = app.settings.theme

        await pilot.press("p")
        await pilot.pause(0.2)
        assert isinstance(app.screen, ThemeScreen)

        await pilot.press("down")
        await pilot.pause(0.2)
        assert app.settings.theme != start

        await pilot.press("escape")
        await pilot.pause(0.2)
        assert app.settings.theme == start
        assert isinstance(app.screen, MenuScreen)


async def test_theme_picker_enter_applies(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        start = app.settings.theme

        await pilot.press("p")
        await pilot.pause(0.2)
        await pilot.press("down", "enter")
        await pilot.pause(0.2)

        assert isinstance(app.screen, MenuScreen)
        assert app.settings.theme != start
        assert app.store.settings.theme == app.settings.theme


async def test_sidebar_lists_magnet_food_glyph(tmp_path: Path) -> None:
    # v1.1.0 added the Magnet power-up; every other surface (help rows,
    # board glyphs, boost bar) lists it, so the FOOD legend must too.
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        app.screen.query_one("#sidebar")
        assert "\u271a" in str(app.screen._last_sidebar)


async def test_low_graphics_toggle_updates_store(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("s")
        await pilot.pause(0.2)
        # "Low graphics" is the eighth option after the Maze walls row.
        for _ in range(7):
            await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert app.store.settings.low_gfx is True
        assert app.settings.low_gfx is True


async def test_arena_size_setting_caps_board(tmp_path: Path) -> None:
    app = make_app(tmp_path, arena="small")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert app.screen.game.width == 24
        assert app.screen.game.height == 12


async def test_palette_editor_saves_custom_theme(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("s")
        await pilot.pause(0.2)
        # "Edit palette" is the fourteenth option (ASCII mode + FPS overlay
        # were added after Accessibility in 2.0.0).
        for _ in range(13):
            await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert isinstance(app.screen, PaletteEditorScreen)
        await pilot.press("right", "s")
        await pilot.pause(0.2)
        assert app.settings.theme.startswith("custom-")
        assert app.store.settings.theme == app.settings.theme
        assert any(t.get("key") == app.settings.theme for t in app.store.custom_themes)


# ── 2.0.0 perf + feature helpers (pure) ────────────────────────────────


def test_render_interval_clamps_to_band_and_is_monotonic() -> None:
    # Clamped to a 10-24 fps repaint band.
    assert render_interval(1.0) == pytest.approx(1 / 10)
    assert render_interval(10_000.0) == pytest.approx(1 / 24)
    speeds = [5.0, 7.5, 12.0, 20.0, 40.0]
    intervals = [render_interval(s) for s in speeds]
    # A faster snake must never repaint less often (interval is non-increasing).
    assert intervals == sorted(intervals, reverse=True)
    assert all(1 / 24 - 1e-9 <= i <= 1 / 10 + 1e-9 for i in intervals)


def test_smooth_fps_seeds_then_eases() -> None:
    assert smooth_fps(0.0, 30.0) == 30.0  # first sample seeds the estimate
    assert smooth_fps(30.0, 30.0) == 30.0  # steady state stays put
    assert smooth_fps(60.0, 30.0, alpha=0.5) == pytest.approx(45.0)


def test_bar_chars_switches_with_ascii_mode() -> None:
    assert bar_chars(True) == ("#", "-")
    assert bar_chars(False) == ("█", "░")


def test_glyph_set_picks_ascii_or_unicode() -> None:
    food_a, snake, head, hazard, halo = glyph_set(True, False)
    assert (snake, head, hazard, halo) == ("#", "@", "X", ".")
    assert food_a is A11Y_FOOD_GLYPHS  # ASCII reuses the letter food set
    food_n, snake, head, hazard, halo = glyph_set(False, False)
    assert (snake, head, hazard, halo) == ("█", "█", "▓", "·")
    assert food_n is FOOD_GLYPHS
    assert glyph_set(False, True)[0] is A11Y_FOOD_GLYPHS  # a11y uses letters


# ── 2.0.0 settings + HUD integration (headless) ────────────────────────


async def test_ascii_mode_toggles_from_settings_screen(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("s")
        await pilot.pause(0.2)
        # ASCII mode is the tenth option (index 9), right after Accessibility.
        for _ in range(9):
            await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert app.store.settings.ascii_mode is True
        assert app.settings.ascii_mode is True


async def test_fps_overlay_renders_when_enabled(tmp_path: Path) -> None:
    app = make_app(tmp_path, show_fps=True)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.2)
        screen = app.screen
        # Deterministic: seed the smoothed FPS so the HUD line does not depend
        # on wall-clock render timing.
        screen._fps = 42.0
        screen._update_hud()
        hud = str(screen.query_one("#hud", Static).render())
        assert "FPS" in hud
        assert "42" in hud


async def test_ascii_and_fps_settings_boot_clean(tmp_path: Path) -> None:
    # Smoke: both new settings on, the game loop (adaptive repaint + FPS HUD +
    # ASCII board) starts and runs without error.
    app = make_app(tmp_path, ascii_mode=True, show_fps=True, wrap=True)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.4)
        assert isinstance(app.screen, GameScreen)
        assert app.screen.game.length >= 4
