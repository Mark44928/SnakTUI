"""The arena widget: draws the grid, snake, food, particles and overlays."""

from __future__ import annotations

import math

from rich.text import Text
from textual.widget import Widget

from .game import Game
from .models import FoodKind, Point
from .storage import GhostRun
from .theme import Palette, blend, darken, lighten

EMPTY = (" ", "", None)
SNAKE_CHAR = "█"
HAZARD_CHAR = "▓"
HALO_CHAR = "·"

# Pure-ASCII fallbacks for legacy / monochrome terminals (ASCII mode).
ASCII_SNAKE_CHAR = "#"
ASCII_HEAD_CHAR = "@"
ASCII_HAZARD_CHAR = "X"
ASCII_HALO_CHAR = "."

FOOD_GLYPHS: dict[FoodKind, str] = {
    FoodKind.APPLE: "●",
    FoodKind.GOLDEN: "◆",
    FoodKind.SPEED: "▲",
    FoodKind.SLOW: "◈",
    FoodKind.GHOST: "○",
    FoodKind.FRENZY: "✦",
    FoodKind.MAGNET: "✚",
    FoodKind.PRUNE: "✂",
}

A11Y_FOOD_GLYPHS: dict[FoodKind, str] = {
    FoodKind.APPLE: "A",
    FoodKind.GOLDEN: "G",
    FoodKind.SPEED: "S",
    FoodKind.SLOW: "W",
    FoodKind.GHOST: "H",
    FoodKind.FRENZY: "F",
    FoodKind.MAGNET: "M",
    FoodKind.PRUNE: "P",
}


def glyph_set(
    ascii_mode: bool, a11y: bool
) -> tuple[dict[FoodKind, str], str, str, str, str]:
    """Resolve the arena glyph set for the active render mode.

    Returns ``(food_glyphs, snake_char, head_char, hazard_char, halo_char)``.
    Pure (no Textual) so it is unit-testable. ASCII mode swaps every arena
    glyph for a 7-bit character and uses letter food glyphs (shared with the
    accessibility set) so the board renders on monochrome / legacy terminals.
    """

    food = A11Y_FOOD_GLYPHS if (a11y or ascii_mode) else FOOD_GLYPHS
    if ascii_mode:
        return food, ASCII_SNAKE_CHAR, ASCII_HEAD_CHAR, ASCII_HAZARD_CHAR, ASCII_HALO_CHAR
    return food, SNAKE_CHAR, SNAKE_CHAR, HAZARD_CHAR, HALO_CHAR


class SnakeBoard(Widget):
    """Renders the whole arena as a single Rich renderable."""

    can_focus = False

    def __init__(self, game: Game, palette: Palette, ghost: GhostRun | None = None, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.game = game
        self.palette = palette
        self.ghost = ghost
        self.styles.width = game.width + 2
        self.styles.height = game.height + 2
        self.styles.border = ("round", palette.frame)
        self.border_title = "◆ SNAKTUI ARENA ◆"
        mode = "DAILY · " if game.config.daily else ""
        self.border_subtitle = f"{mode}{game.difficulty.label} · {palette.label}"

    def render(self) -> Text:
        game = self.game
        palette = self.palette
        width, height = game.width, game.height

        settings = getattr(self.app, "settings", None)
        low = bool(getattr(settings, "low_gfx", False))
        a11y = bool(getattr(settings, "a11y", False))
        ascii_mode = bool(getattr(settings, "ascii_mode", False))
        glyphs, snake_char, head_char, hazard_char, halo_char = glyph_set(ascii_mode, a11y)
        flash = 0.0 if a11y else min(1.0, game.flash / 0.75)
        row_bgs: list[str] = []
        for y in range(height):
            if low:
                row_bgs.append(palette.bg_a)
                continue
            background = palette.bg_b if game.config.grid and y % 2 else palette.bg_a
            if flash > 0:
                background = blend(background, palette.danger, flash * 0.28)
            row_bgs.append(background)

        grid: list[list[tuple[str, str, str | None]]] = [
            [EMPTY] * width for _ in range(height)
        ]

        for obstacle in game.obstacles:
            if 0 <= obstacle.x < width and 0 <= obstacle.y < height:
                # Bright fg on a recessed dark bg: hazards must pop against the
                # arena, not sink into it. Lightening keeps each theme's hue so
                # blocks still read as obstacles rather than snake or food.
                grid[obstacle.y][obstacle.x] = (
                    hazard_char,
                    lighten(palette.obstacle, 0.5),
                    darken(palette.obstacle, 0.6),
                )

        if self.ghost is not None:
            ghost_head: Point | None = None
            for index, (stamp, gx, gy) in enumerate(self.ghost.track):
                if stamp > game.elapsed:
                    break
                ghost_head = Point(gx, gy)
                if index % 3 == 0 and grid[gy][gx][0] == " ":
                    grid[gy][gx] = (halo_char, palette.dim, None)
            if ghost_head is not None and grid[ghost_head.y][ghost_head.x][0] == " ":
                ghost_glyph = "*" if ascii_mode else ("." if a11y else "◌")
                grid[ghost_head.y][ghost_head.x] = (
                    ghost_glyph,
                    f"bold {palette.frame_dim}",
                    None,
                )

        snake = game.snake
        length = len(snake)
        for index in range(length - 1, -1, -1):
            point = snake[index]
            if not (0 <= point.x < width and 0 <= point.y < height):
                continue
            color = palette.snake_body if low else palette.snake_gradient(index, length)
            if index == 0:
                grid[point.y][point.x] = (
                    head_char,
                    f"bold {palette.snake_head if low else color}",
                    None,
                )
            else:
                grid[point.y][point.x] = (snake_char, color, None)

        if snake and not low:
            head = snake[0]
            halo = darken(palette.snake_head, 0.45)
            for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                x, y = head.x + dx, head.y + dy
                if 0 <= x < width and 0 <= y < height and grid[y][x][0] == " ":
                    grid[y][x] = (halo_char, halo, None)

        if game.food is not None:
            if low:
                point, kind = game.food.pos, game.food.kind
                if 0 <= point.x < width and 0 <= point.y < height:
                    grid[point.y][point.x] = (
                        glyphs[kind],
                        f"bold {palette.role(kind.value)}",
                        None,
                    )
            else:
                self._draw_food(
                    grid, game.food.kind, game.food.pos, game.animation_time, 0.0, glyphs, a11y
                )
        if game.special is not None:
            if low:
                point, kind = game.special.pos, game.special.kind
                if 0 <= point.x < width and 0 <= point.y < height:
                    grid[point.y][point.x] = (
                        glyphs[kind],
                        f"bold {palette.role(kind.value)}",
                        None,
                    )
            else:
                self._draw_food(
                    grid,
                    game.special.kind,
                    game.special.pos,
                    game.animation_time,
                    game.special.remaining,
                    glyphs,
                    a11y,
                )

        if not low:
            for particle in game.particles:
                x, y = round(particle.x), round(particle.y)
                if not (0 <= x < width and 0 <= y < height):
                    continue
                ratio = max(0.0, particle.life / particle.max_life)
                color = blend(palette.bg_a, palette.role(particle.role), 0.35 + ratio * 0.65)
                grid[y][x] = (particle.char, f"bold {color}", None)

            for popup in game.popups:
                y = round(popup.y)
                if not (0 <= y < height):
                    continue
                color = blend(palette.role(popup.role), "#ffffff", 0.25)
                for offset, char in enumerate(popup.text):
                    x = round(popup.x) + offset
                    if 0 <= x < width:
                        grid[y][x] = (char, f"bold {color}", None)

        if game.paused:
            sep = "-" if ascii_mode else "·"
            self._draw_overlay(
                grid, width, height, "P A U S E D", f"SPACE resume {sep} Q quit", ascii_mode
            )
        elif game.is_ready:
            self._draw_overlay(
                grid, width, height, "G E T   R E A D Y", "steer with arrows / WASD", ascii_mode
            )

        result = Text()
        for y, row in enumerate(grid):
            row_bg = row_bgs[y]
            run_chars: list[str] = []
            run_fg: str | None = None
            run_bg: str | None = None
            for char, fg, bg in row:
                cell_bg = bg if bg is not None else row_bg
                if fg == run_fg and cell_bg == run_bg:
                    run_chars.append(char)
                    continue
                if run_chars:
                    result.append("".join(run_chars), style=_span_style(run_fg, run_bg))
                run_chars = [char]
                run_fg = fg
                run_bg = cell_bg
            if run_chars:
                result.append("".join(run_chars), style=_span_style(run_fg, run_bg))
            if y < height - 1:
                result.append("\n")
        return result

    # ------------------------------------------------------------------
    # Draw helpers
    # ------------------------------------------------------------------
    def _draw_food(
        self,
        grid: list[list[tuple[str, str, str | None]]],
        kind: FoodKind,
        point: Point,
        time: float,
        remaining: float,
        glyphs: dict[FoodKind, str],
        a11y: bool,
    ) -> None:
        palette = self.palette
        if not (0 <= point.x < self.game.width and 0 <= point.y < self.game.height):
            return
        color = palette.text if a11y else palette.role(kind.value)
        glyph = glyphs[kind]
        pulse = 0.0 if a11y else 0.5 + 0.5 * math.sin(time * 6.0)

        if kind is FoodKind.GOLDEN and not a11y:
            color = blend(palette.golden, "#ffffff", 0.15 + pulse * 0.45)
        if not a11y and remaining and remaining < 2.5 and int(time * 10) % 2 == 0:
            color = blend(color, palette.bg_a, 0.55)

        background = blend(palette.bg_a, palette.role(kind.value), 0.18 + pulse * 0.08) if not a11y else palette.bg_a
        grid[point.y][point.x] = (glyph, f"bold {color}", background)

    def _draw_overlay(
        self,
        grid: list[list[tuple[str, str, str | None]]],
        width: int,
        height: int,
        title_text: str,
        hint_text: str,
        ascii_mode: bool = False,
    ) -> None:
        palette = self.palette
        panel_width = max(18, min(width - 2, 36))
        panel_height = 5
        left = (width - panel_width) // 2
        top = (height - panel_height) // 2
        background = darken(palette.bg_a, 0.15)

        for y in range(top, top + panel_height):
            for x in range(left, left + panel_width):
                if 0 <= x < width and 0 <= y < height:
                    grid[y][x] = (" ", "", background)

        border_fg = f"bold {palette.golden}"
        if ascii_mode:
            top_edge = "+" + "-" * (panel_width - 2) + "+"
            bottom_edge = "+" + "-" * (panel_width - 2) + "+"
            v_char = "|"
        else:
            top_edge = "╭" + "─" * (panel_width - 2) + "╮"
            bottom_edge = "╰" + "─" * (panel_width - 2) + "╯"
            v_char = "│"
        self._put_text(grid, left, top, top_edge, border_fg, background)
        self._put_text(grid, left, top + panel_height - 1, bottom_edge, border_fg, background)
        for y in range(top + 1, top + panel_height - 1):
            if 0 <= left < width:
                grid[y][left] = (v_char, border_fg, background)
            if 0 <= left + panel_width - 1 < width:
                grid[y][left + panel_width - 1] = (v_char, border_fg, background)

        text_x = left + max(1, (panel_width - len(title_text)) // 2)
        hint_x = left + max(1, (panel_width - len(hint_text)) // 2)
        self._put_text(grid, text_x, top + 1, title_text, border_fg, background)
        self._put_text(grid, hint_x, top + 3, hint_text, palette.dim, background)

    @staticmethod
    def _put_text(
        grid: list[list[tuple[str, str, str | None]]],
        x: int,
        y: int,
        text: str,
        fg: str,
        bg: str,
    ) -> None:
        for offset, char in enumerate(text):
            column = x + offset
            if 0 <= column < len(grid[0]) and 0 <= y < len(grid):
                grid[y][column] = (char, fg, bg)


def _span_style(fg: str | None, bg: str | None) -> str:
    if fg and bg:
        return f"{fg} on {bg}"
    return fg or (f"on {bg}" if bg else "")
