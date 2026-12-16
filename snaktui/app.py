"""SnakTUI application shell and screen wiring."""

from __future__ import annotations

import sys

from textual.app import App
from textual.binding import Binding
from textual.theme import Theme

from .game import Game
from .models import DIFFICULTIES, SPRINT_SECONDS, GameConfig, RunStats, daily_seed
from .screens import GameScreen, MenuScreen
from .storage import GhostRun, Store, entry_from_share_code, make_entry, make_share_code
from .theme import THEMES, Palette, blend, get_palette


def build_theme(palette: Palette) -> Theme:
    """Expose a game palette as a Textual theme.

    Registering each palette lets ``styles.tcss`` chrome (screen background,
    borders, panels) follow the selected theme through CSS variables instead of
    staying frozen on the Neon colors.
    """

    panel = blend(palette.bg_a, palette.frame, 0.12)
    return Theme(
        name=palette.key,
        primary=palette.frame,
        secondary=palette.accent2,
        accent=palette.accent,
        foreground=palette.text,
        background=palette.bg_a,
        surface=palette.bg_b,
        panel=panel,
        dark=True,
        variables={
            "snake-bg-a": palette.bg_a,
            "snake-bg-b": palette.bg_b,
            "snake-frame": palette.frame,
            "snake-frame-dim": palette.frame_dim,
            "snake-accent": palette.accent,
            "snake-accent2": palette.accent2,
            "snake-text": palette.text,
            "snake-dim": palette.dim,
            "snake-danger": palette.danger,
            "snake-golden": palette.golden,
            "snake-panel": panel,
        },
    )


class SnakTUI(App):
    """A neon snake arcade in your terminal."""

    CSS_PATH = "styles.tcss"
    TITLE = "SnakTUI"
    SUB_TITLE = "Neon Serpent"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+c", "quit_app", "Quit", priority=True, show=False),
    ]

    def __init__(self, store: Store | None = None, maze: bool = False, sprint: bool = False) -> None:
        super().__init__()
        self.store = store or Store()
        self.settings = self.store.settings
        # CLI overrides (--maze / --sprint); off unless asked for on the command line.
        self.maze_flag = maze
        self.sprint_flag = sprint

    @property
    def palette(self) -> Palette:
        return get_palette(self.settings.theme)

    def on_mount(self) -> None:
        for palette in THEMES.values():
            self.register_theme(build_theme(palette))
        self.theme = self.palette.key
        self.push_screen(MenuScreen())

    # ------------------------------------------------------------------
    # Screen navigation
    # ------------------------------------------------------------------
    def new_game(self, daily: bool = False, sprint: bool = False) -> None:
        # The --sprint flag times every menu-started run; Daily keeps its fixed
        # format (like its forced Classic difficulty and walls).
        timed = sprint or (self.sprint_flag and not daily)
        self.switch_screen(GameScreen(self.build_config(daily=daily, sprint=timed), self.store))

    def show_menu(self) -> None:
        self.switch_screen(MenuScreen())

    def build_config(self, daily: bool = False, sprint: bool = False) -> GameConfig:
        width, height = self.size.width, self.size.height
        if width <= 0 or height <= 0:
            width, height = 80, 24
        show_sidebar = width >= 76
        available_width = width - 4 - (25 if show_sidebar else 0)
        available_height = height - 5
        presets = {"small": (24, 12), "medium": (32, 16), "large": (40, 20)}
        preferred = presets.get(self.settings.arena)
        if preferred is None:
            grid_width = max(18, min(44, available_width))
            grid_height = max(9, min(22, available_height))
        else:
            grid_width = max(18, min(44, available_width, preferred[0]))
            grid_height = max(9, min(22, available_height, preferred[1]))
        return GameConfig(
            width=grid_width,
            height=grid_height,
            wrap=False if daily else self.settings.wrap,
            obstacles=True if daily else self.settings.obstacles,
            grid=self.settings.grid,
            difficulty=DIFFICULTIES["classic"] if daily else DIFFICULTIES[self.settings.difficulty],
            theme=self.settings.theme,
            sound=self.settings.sound,
            seed=daily_seed() if daily else None,
            daily=daily,
            maze=False if daily else (self.maze_flag or self.settings.maze),
            sprint_seconds=SPRINT_SECONDS if sprint else None,
        )

    # ------------------------------------------------------------------
    # Settings & results
    # ------------------------------------------------------------------
    def apply_settings(self, **changes: object) -> None:
        self.store.update_settings(**changes)
        self.settings = self.store.settings
        theme_key = changes.get("theme")
        if isinstance(theme_key, str) and theme_key in THEMES:
            if theme_key not in self.available_themes:
                self.register_theme(build_theme(THEMES[theme_key]))
            self.theme = theme_key  # re-skins CSS chrome, not just Rich text

    def complete_run(self, game: Game) -> RunStats:
        entry = make_entry(
            score=game.score,
            level=game.level,
            length=game.length,
            difficulty=game.difficulty.label,
            theme=game.config.theme,
            daily=game.config.daily,
        )
        new_best = False
        if game.score > 0:
            new_best = self.store.add_score(entry)
            if new_best and game.ghost_track:
                self.store.save_ghost(
                    GhostRun(
                        score=game.score,
                        seed=game.config.seed,
                        width=game.width,
                        height=game.height,
                        difficulty=game.difficulty.key,
                        daily=game.config.daily,
                        track=game.ghost_track,
                    )
                )
        return game.stats(best=self.store.high_score, new_high_score=new_best)

    def action_quit_app(self) -> None:
        self.exit()


USAGE = "usage: snaktui [--version] [--maze] [--sprint] [--help] [--import-run SNAK1-CODE] [--export-latest]"


def main() -> None:
    argv = sys.argv[1:]
    if "--import-run" in argv:
        index = argv.index("--import-run")
        code = argv[index + 1] if index + 1 < len(argv) else ""
        store = Store()
        try:
            entry = entry_from_share_code(code)
        except ValueError as exc:
            print(f"snaktui: {exc}", file=sys.stderr)
            sys.exit(1)
        store.add_score(entry)
        print(f"Imported run: {entry.score} on {entry.difficulty.title()} ({entry.theme}) · {entry.date}")
        return
    if "--export-latest" in argv:
        store = Store()
        if not store.scores:
            print("snaktui: no runs saved yet", file=sys.stderr)
            sys.exit(1)
        entry = store.scores[0]
        print(make_share_code(entry.score, entry.level, entry.length, entry.difficulty.lower(), entry.theme, entry.daily))
        return
    if "--version" in argv or "-V" in argv or "-v" in argv:
        from . import __version__

        print(f"snaktui {__version__}")
        return
    if "--list-themes" in argv:
        from .theme import THEMES

        print("available themes: " + ", ".join(THEMES.keys()))
        return
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        print("Snake for the terminal — run without flags to play.")
        print("  --maze    lay maze walls in the arena (also a Settings toggle)")
        print("  --sprint  make runs from the menu 60-second timed Sprints")
        return
    if "--snack" in argv:
        print("  ~>  ~>  ~>  ~>  @")
        print("  no apples were harmed in the making of this shell")
        return
    unknown = [
        arg
        for arg in argv
        if arg.startswith("-") and arg not in ("--maze", "--sprint")
    ]
    if unknown:
        print(f"snaktui: unknown option: {unknown[0]}", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    SnakTUI(maze="--maze" in argv, sprint="--sprint" in argv).run()
