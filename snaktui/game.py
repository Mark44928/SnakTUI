"""Pure Snake game simulation.

The game is deliberately free of any Textual imports so that it can be
unit-tested and reused. The UI calls :meth:`Game.update` with a delta time and
reads the public state back out.
"""

from __future__ import annotations

import math
import random
from collections import deque

from .models import (
    DIFFICULTIES,
    Direction,
    EventKind,
    Food,
    FoodKind,
    GameConfig,
    GameStatus,
    Particle,
    Point,
    Popup,
    RunStats,
)

LEVEL_EVERY = 4
MAX_PARTICLES = 140
SPECIAL_MIN_GAP = 8.0
SPECIAL_MAX_GAP = 14.0
LEVEL_MIN_GAP = 4.0
LEVEL_MAX_GAP = 9.0
MAX_TRACK = 5000
PRUNE_CUT = 3  # tail segments the PRUNE power-up sheds per pickup
PRUNE_MIN_LENGTH = 3  # never shrink below this, so a run stays playable


class Game:
    """A single run of Snake."""

    def __init__(self, config: GameConfig, rng: random.Random | None = None) -> None:
        self.config = config
        self.width = max(14, config.width)
        self.height = max(9, config.height)
        self.rng = rng or random.Random(config.seed)
        self.difficulty = config.difficulty

        center_x, center_y = self.width // 2, self.height // 2
        self.snake: list[Point] = [
            Point(center_x - offset, center_y) for offset in range(4)
        ]
        self.direction = Direction.RIGHT
        self._pending: deque[Direction] = deque()
        self.obstacles: set[Point] = set()
        self.food: Food | None = None
        self.special: Food | None = None
        self._magnet_pull = False

        self.score = 0
        self.apples_eaten = 0
        self.food_eaten = 0
        self.level = 1
        self.combo = 0
        self.combo_timer = 0.0
        self.max_combo = 1
        self.effects: dict[FoodKind, float] = {}
        self.status = GameStatus.RUNNING
        self.elapsed = 0.0
        self.sprint_total = config.sprint_seconds
        self.sprint_remaining = config.sprint_seconds
        self.death_reason = ""
        self.events: list[EventKind] = []
        self.ready_timer = 1.2

        self.particles: list[Particle] = []
        self.popups: list[Popup] = []
        self.flash = 0.0
        self._move_acc = 0.0
        self._special_timer = self.rng.uniform(5.0, 8.0)
        self.ghost_track: list[tuple[float, int, int]] = []
        self._animation_time = 0.0

        if self.config.maze:
            self._build_maze()
        elif self.config.obstacles and self.difficulty.start_obstacles:
            self._spawn_obstacles(self.difficulty.start_obstacles)
        self.food = self._spawn_food(FoodKind.APPLE)

    # ------------------------------------------------------------------
    # Read-only properties used by the UI
    # ------------------------------------------------------------------
    @property
    def head(self) -> Point:
        return self.snake[0]

    @property
    def length(self) -> int:
        return len(self.snake)

    @property
    def running(self) -> bool:
        return self.status is GameStatus.RUNNING

    @property
    def paused(self) -> bool:
        return self.status is GameStatus.PAUSED

    @property
    def game_over(self) -> bool:
        return self.status is GameStatus.GAME_OVER

    @property
    def sprint(self) -> bool:
        """True when this run is a timed Sprint (vs an open-ended run)."""

        return self.sprint_total is not None

    @property
    def base_speed(self) -> float:
        speed = self.difficulty.base_speed + (self.level - 1) * self.difficulty.speed_step
        return min(self.difficulty.max_speed, speed)

    @property
    def current_speed(self) -> float:
        speed = self.base_speed
        if FoodKind.SPEED in self.effects:
            speed *= 1.45
        if FoodKind.SLOW in self.effects:
            speed *= 0.62
        return max(2.5, min(self.difficulty.max_speed * 1.6, speed))

    @property
    def move_interval(self) -> float:
        return 1.0 / self.current_speed

    @property
    def multiplier(self) -> int:
        return min(5, max(1, self.combo))

    @property
    def apples_to_next_level(self) -> int:
        return LEVEL_EVERY - (self.apples_eaten % LEVEL_EVERY)

    @property
    def animation_time(self) -> float:
        return self._animation_time

    @property
    def is_ready(self) -> bool:
        return self.ready_timer > 0 and self.status is GameStatus.RUNNING

    def effect_remaining(self, kind: FoodKind) -> float:
        return max(0.0, self.effects.get(kind, 0.0))

    # ------------------------------------------------------------------
    # Input
    # ------------------------------------------------------------------
    def turn(self, direction: Direction) -> bool:
        """Queue a turn. Reversing directly into yourself is ignored."""

        if not self.running:
            return False
        last = self._pending[-1] if self._pending else self.direction
        if direction is last or direction is last.opposite:
            return False
        if len(self._pending) >= 3:
            return False
        self._pending.append(direction)
        return True

    def toggle_pause(self) -> GameStatus:
        if self.status is GameStatus.RUNNING:
            self.status = GameStatus.PAUSED
        elif self.status is GameStatus.PAUSED:
            self.status = GameStatus.RUNNING
            self._move_acc = 0.0
        return self.status

    def pause(self) -> None:
        if self.status is GameStatus.RUNNING:
            self.status = GameStatus.PAUSED

    def resume(self) -> None:
        if self.status is GameStatus.PAUSED:
            self.status = GameStatus.RUNNING
            self._move_acc = 0.0

    # ------------------------------------------------------------------
    # Simulation
    # ------------------------------------------------------------------
    def update(self, dt: float) -> None:
        """Advance the simulation by ``dt`` seconds."""

        if not dt > 0:
            # Blocks NaN too: a NaN delta would poison _move_acc/elapsed forever.
            return
        dt = min(dt, 0.25)
        running = self.status is GameStatus.RUNNING
        self._animate(dt, gameplay=running)
        if not running:
            return

        if self.ready_timer > 0:
            self.ready_timer = max(0.0, self.ready_timer - dt)
            if self.ready_timer > 0:
                return

        self.elapsed += dt
        if self.sprint_total is not None:
            # Sprint clocks only burn while actually playing: this line sits
            # behind the paused / ready-countdown early-returns above.
            self.sprint_remaining = max(0.0, self.sprint_remaining - dt)
            if self.sprint_remaining <= 0.0:
                self._die("Sprint complete — time!", cleared=True)
        self._move_acc += dt
        steps = 0
        while self._move_acc >= self.move_interval and self.running and steps < 4:
            self._move_acc -= self.move_interval
            self._step()
            steps += 1
        if steps >= 4:
            # Drop the backlog rather than let a hitch accrue a permanent
            # catch-up debt the simulation can never repay.
            self._move_acc = min(self._move_acc, self.move_interval)
        if not self.running:
            self._move_acc = 0.0

    def _animate(self, dt: float, *, gameplay: bool = True) -> None:
        self._animation_time += dt
        self.flash = max(0.0, self.flash - dt)

        for particle in self.particles:
            particle.life -= dt
            particle.x += particle.vx * dt
            particle.y += particle.vy * dt
            particle.vy += 4.0 * dt
        self.particles = [p for p in self.particles if p.life > 0]

        for popup in self.popups:
            popup.life -= dt
            popup.y -= 1.1 * dt
        self.popups = [p for p in self.popups if p.life > 0]

        if not gameplay:
            # Paused or over: freeze power-ups, combos and food timers so a
            # break never burns an active effect, but keep particles drifting.
            return

        for kind in list(self.effects):
            self.effects[kind] -= dt
            if self.effects[kind] <= 0:
                del self.effects[kind]
                self.events.append(EventKind.EXPIRE)

        if self.combo_timer > 0:
            self.combo_timer = max(0.0, self.combo_timer - dt)
            if self.combo_timer == 0:
                self.combo = 0

        if self.food is not None and self.food.ttl > 0:
            self.food.age += dt
            if self.food.expired:
                self.food = None

        if self.special is not None:
            self.special.age += dt
            if self.special.expired:
                self.special = None
                self.events.append(EventKind.EXPIRE)
                self._special_timer = self.rng.uniform(SPECIAL_MIN_GAP, SPECIAL_MAX_GAP)

        self._special_timer -= dt
        if self.special is None and self._special_timer <= 0 and self.running:
            self._spawn_special()
            self._special_timer = self.rng.uniform(SPECIAL_MIN_GAP, SPECIAL_MAX_GAP)

    def _step(self) -> None:
        if self._pending:
            self.direction = self._pending.popleft()

        ghost = FoodKind.GHOST in self.effects
        magnet = FoodKind.MAGNET in self.effects
        # Magnet drags the apple one cell closer every other step — a gentle
        # pull, not a teleport, so the snake still has to aim.
        self._magnet_pull = not self._magnet_pull
        if magnet and self._magnet_pull and self.food is not None:
            self._pull_food()

        new_head = self.head.moved(self.direction)
        wrapped = not (0 <= new_head.x < self.width and 0 <= new_head.y < self.height)

        if self.config.wrap or ghost:
            new_head = new_head.wrapped(self.width, self.height)
        elif wrapped:
            self._die("You slammed into the wall")
            return

        apple = self.food if self.food is not None and self.food.pos == new_head else None
        special = (
            self.special
            if self.special is not None and self.special.pos == new_head
            else None
        )
        growing = apple is not None or special is not None

        if not ghost:
            body = self.snake if growing else self.snake[:-1]
            if new_head in body:
                self._die("You ate your own tail")
                return
            if new_head in self.obstacles:
                self._die("You crashed into a hazard")
                return

        self.snake.insert(0, new_head)
        if not growing:
            self.snake.pop()

        if apple is not None:
            self._consume(apple, new_head)
        if special is not None:
            self._consume(special, new_head)
        if len(self.ghost_track) < MAX_TRACK and (
            not self.ghost_track or self.ghost_track[-1][1:] != (new_head.x, new_head.y)
        ):
            self.ghost_track.append((round(self.elapsed, 3), new_head.x, new_head.y))

    def _consume(self, food: Food, head: Point) -> None:
        kind = food.kind
        if kind is FoodKind.APPLE:
            self.apples_eaten += 1
            self.food = None
        else:
            self.special = None
            self._special_timer = self.rng.uniform(SPECIAL_MIN_GAP, SPECIAL_MAX_GAP)

        if self.combo_timer > 0:
            self.combo = min(9, self.combo + 1)
        else:
            self.combo = 1
        self.combo_timer = self.difficulty.combo_window
        self.max_combo = max(self.max_combo, self.multiplier)

        gained = kind.score * self.multiplier
        if FoodKind.FRENZY in self.effects:
            gained *= 2
        self.score += gained
        self.food_eaten += 1

        if kind is FoodKind.PRUNE:
            self._prune_tail()
            self.events.append(EventKind.POWER)
        elif kind.is_powerup:
            self.effects[kind] = kind.effect_seconds
            self.events.append(EventKind.POWER)
        elif kind is FoodKind.GOLDEN:
            self.events.append(EventKind.GOLDEN)
        else:
            self.events.append(EventKind.EAT)

        self._burst(head, kind.value, count=12 if kind is FoodKind.GOLDEN else 8)
        label = f"+{gained}" if self.multiplier == 1 else f"+{gained} x{self.multiplier}"
        self._popup(head, label, kind.value, life=0.95)

        new_level = 1 + self.apples_eaten // LEVEL_EVERY
        if new_level > self.level:
            self.level = new_level
            self.events.append(EventKind.LEVEL)
            self._popup(Point(head.x, max(0, head.y - 1)), f"LEVEL {self.level}", "accent", 1.2)
            self._burst(head, "accent", count=16, spread=5.0)
            if (
                self.config.obstacles
                and not self.config.maze
                and self.level % self.difficulty.obstacle_every == 0
            ):
                self._spawn_obstacles(1)

        if self.food is None:
            self.food = self._spawn_food(FoodKind.APPLE)
            if self.food is None:
                self._die("You conquered the arena", cleared=True)

    def _die(self, reason: str, cleared: bool = False) -> None:
        if self.status is GameStatus.GAME_OVER:
            return
        self.status = GameStatus.GAME_OVER
        self.death_reason = reason
        self.flash = 0.75
        for segment in self.snake:
            self._burst(segment, "danger", count=2, spread=4.0, life=1.0)
        self._burst(self.head, "danger", count=24, spread=9.0, life=1.3)
        self.events.append(EventKind.CLEAR if cleared else EventKind.DEATH)

    # ------------------------------------------------------------------
    # Spawning helpers
    # ------------------------------------------------------------------
    def _occupied(self, include_special: bool = True) -> set[Point]:
        occupied = set(self.snake)
        occupied |= self.obstacles
        if self.food is not None:
            occupied.add(self.food.pos)
        if include_special and self.special is not None:
            occupied.add(self.special.pos)
        return occupied

    def _free_cells(self, min_head_distance: int = 0) -> list[Point]:
        occupied = self._occupied()
        head = self.head
        cells: list[Point] = []
        for y in range(self.height):
            for x in range(self.width):
                point = Point(x, y)
                if point in occupied:
                    continue
                if min_head_distance and point.manhattan(head) < min_head_distance:
                    continue
                cells.append(point)
        return cells

    def _spawn_food(self, kind: FoodKind) -> Food | None:
        cells = self._free_cells(min_head_distance=2)
        if not cells:
            cells = self._free_cells()
        if not cells:
            return None
        pos = self.rng.choice(cells)
        return Food(kind=kind, pos=pos, ttl=kind.duration)

    def _spawn_special(self) -> None:
        if self.special is not None:
            return
        kinds = [
            FoodKind.GOLDEN,
            FoodKind.GOLDEN,
            FoodKind.GOLDEN,
            FoodKind.SPEED,
            FoodKind.SPEED,
            FoodKind.SLOW,
            FoodKind.GHOST,
            FoodKind.GHOST,
            FoodKind.FRENZY,
            FoodKind.MAGNET,
            FoodKind.PRUNE,
        ]
        kind = self.rng.choice(kinds)
        cells = [
            cell
            for cell in self._free_cells(min_head_distance=4)
            if self.food is None or cell.manhattan(self.food.pos) >= 3
        ]
        if not cells:
            return
        self.special = Food(
            kind=kind,
            pos=self.rng.choice(cells),
            ttl=kind.duration,
        )

    def _pull_food(self) -> None:
        """Drag the apple one cell toward the head (magnet power-up)."""

        if self.food is None:
            return
        head, target = self.head, self.food.pos
        if target == head:
            return

        raw_dx = abs(target.x - head.x)
        raw_dy = abs(target.y - head.y)
        if self.config.wrap:
            # shortest wrapped path wins; choose the step that closes the most ground
            step_x = raw_dx if raw_dx <= self.width // 2 else self.width - raw_dx
            step_y = raw_dy if raw_dy <= self.height // 2 else self.height - raw_dy
            dx = (1 if ((target.x - head.x) % self.width) <= self.width // 2 else -1) if raw_dx else 0
            dy = (1 if ((target.y - head.y) % self.height) <= self.height // 2 else -1) if raw_dy else 0
            use_x = step_x >= step_y
        else:
            step_x, step_y = raw_dx, raw_dy
            dx = (target.x > head.x) - (target.x < head.x)
            dy = (target.y > head.y) - (target.y < head.y)
            use_x = raw_dx >= raw_dy

        def wrap(c: Point) -> Point:
            return Point(c.x % self.width, c.y % self.height) if self.config.wrap else c

        def inside(c: Point) -> bool:
            return 0 <= c.x < self.width and 0 <= c.y < self.height

        occupied = set(self.snake) | self.obstacles
        candidates = (
            [wrap(Point(target.x - dx, target.y)), wrap(Point(target.x, target.y - dy))]
            if use_x
            else [wrap(Point(target.x, target.y - dy)), wrap(Point(target.x - dx, target.y))]
        )
        for cell in candidates:
            if (
                inside(cell)
                and cell not in occupied
                and (self.special is None or cell != self.special.pos)
            ):
                self.food = Food(self.food.kind, cell, age=self.food.age, ttl=self.food.ttl)
                return

    def _spawn_obstacles(self, count: int) -> None:
        area = self.width * self.height
        cap = min(30, max(6, area // 32))
        count = min(count, cap - len(self.obstacles))
        if count <= 0:
            return
        cells = [
            point
            for point in self._free_cells(min_head_distance=6)
            if 1 <= point.x < self.width - 1 and 1 <= point.y < self.height - 1
        ]
        if not cells:
            return
        for point in self.rng.sample(cells, min(count, len(cells))):
            self.obstacles.add(point)

    def _build_maze(self) -> None:
        """Lay out structured wall clusters for maze mode.

        Walls are short isolated segments on the interior lattice — never on
        the border ring and never inside the spawn safety margin. Straight
        clusters can occasionally close a ring around empty space, so a
        :meth:`_repair_disconnections` pass afterwards removes any wall that
        sealed a pocket: no region is ever cut off and food always stays
        reachable. Walls live in ``self.obstacles``, so collision,
        ghost-phasing and food spawning all keep working unchanged.
        """

        keep_clear: set[Point] = set(self.snake)
        for segment in self.snake:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    keep_clear.add(Point(segment.x + dx, segment.y + dy))
        head = self.head
        for step in range(1, 7):
            point = Point(head.x + step, head.y)
            if 0 <= point.x < self.width and 0 <= point.y < self.height:
                keep_clear.add(point)

        area = self.width * self.height
        cap = min(22, max(6, area // 36))
        placed = 0
        attempts = 0
        while placed < cap and attempts < cap * 12:
            attempts += 1
            horizontal = self.rng.random() < 0.5
            length = self.rng.choice((2, 3))
            start_x = self.rng.randrange(1, self.width - 1)
            start_y = self.rng.randrange(1, self.height - 1)
            segment: list[Point] = []
            ok = True
            for index in range(length):
                x = start_x + index if horizontal else start_x
                y = start_y if horizontal else start_y + index
                if not (1 <= x <= self.width - 2 and 1 <= y <= self.height - 2):
                    ok = False
                    break
                point = Point(x, y)
                if point in keep_clear or point in self.obstacles:
                    ok = False
                    break
                segment.append(point)
            if ok and segment:
                self.obstacles.update(segment)
                placed += 1
        self._repair_disconnections()

    def _reachable_keys(self) -> set[int]:
        """Reachable-cell keys (``y * width + x``) from the head, walls blocked.

        Int keys instead of frozen dataclasses: Point hashing in the inner
        loop is several times slower on Termux builds, and this BFS runs
        once per maze build plus once per repair pass.
        """

        width, height = self.width, self.height
        walls = {point.y * width + point.x for point in self.obstacles}
        head = self.head
        start = head.y * width + head.x
        seen: set[int] = {start}
        queue: deque[int] = deque([start])
        while queue:
            key = queue.popleft()
            y, x = divmod(key, width)
            for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < width and 0 <= ny < height):
                    continue
                nkey = ny * width + nx
                if nkey in walls or nkey in seen:
                    continue
                seen.add(nkey)
                queue.append(nkey)
        return seen

    def _reachable_cells(self) -> set[Point]:
        """Every non-wall cell connected to the head (snake body counts as open)."""

        width = self.width
        return {Point(key % width, key // width) for key in self._reachable_keys()}

    def _repair_disconnections(self) -> None:
        """Remove walls that sealed off open pockets, keeping the arena whole.

        Straight clusters can accidentally ring off empty space; one BFS per
        pass finds any pocket and drops a boundary wall until every open cell
        is reachable from the head. Deterministic (row-major scan, no RNG) so
        seeded mazes stay reproducible, and it only ever removes walls, so
        the border ring and spawn margin stay clear.
        """

        width, height = self.width, self.height
        while True:
            seen = self._reachable_keys()
            walls = {point.y * width + point.x for point in self.obstacles}
            # Row-major scan keeps the choice of wall deterministic for seeds.
            repaired = False
            for key in range(width * height):
                if key in walls or key in seen:
                    continue
                y, x = divmod(key, width)
                for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                    nx, ny = x + dx, y + dy
                    if not (0 <= nx < width and 0 <= ny < height):
                        continue
                    nkey = ny * width + nx
                    if nkey in walls:
                        self.obstacles.discard(Point(nx, ny))
                        repaired = True
                        break
                if repaired:
                    break
            if not repaired:
                # No pockets left (a pocket always borders a wall, so this
                # also guards against any pathological infinite loop).
                return

    # ------------------------------------------------------------------
    # Effects
    # ------------------------------------------------------------------
    def _prune_tail(self) -> int:
        """Shed tail segments when the PRUNE power-up is eaten.

        Instant cleanup: pops up to :data:`PRUNE_CUT` segments but never below
        :data:`PRUNE_MIN_LENGTH`, so the run stays playable. Returns how many
        were actually cut (0 when the snake is already at the floor).
        """

        cut = 0
        for _ in range(PRUNE_CUT):
            if len(self.snake) <= PRUNE_MIN_LENGTH:
                break
            self.snake.pop()
            cut += 1
        if cut:
            tail = self.snake[-1]
            self._popup(Point(tail.x, tail.y), f"-{cut}", "prune", life=0.9)
            self._burst(tail, "prune", count=6, spread=3.0)
        return cut

    def _burst(
        self,
        at: Point,
        role: str,
        *,
        count: int,
        spread: float = 3.6,
        life: float = 0.7,
    ) -> None:
        palette_chars = ("*", "+", "·", "•", "∙")
        for _ in range(count):
            if len(self.particles) >= MAX_PARTICLES:
                break
            lifetime = self.rng.uniform(life * 0.55, life)
            angle = self.rng.uniform(0.0, 6.283185)
            speed = self.rng.uniform(0.4, spread)
            self.particles.append(
                Particle(
                    x=float(at.x),
                    y=float(at.y),
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed,
                    life=lifetime,
                    max_life=lifetime,
                    char=self.rng.choice(palette_chars),
                    role=role,
                )
            )

    def _popup(self, at: Point, text: str, role: str, life: float = 0.9) -> None:
        self.popups.append(
            Popup(
                x=float(at.x),
                y=float(at.y),
                text=text,
                life=life,
                max_life=life,
                role=role,
            )
        )

    # ------------------------------------------------------------------
    # Results
    # ------------------------------------------------------------------
    def drain_events(self) -> list[EventKind]:
        events = self.events
        self.events = []
        return events

    def _mode_label(self) -> str:
        """Short arena-mode tag for results; empty for a plain classic run."""

        parts = []
        if self.config.maze:
            parts.append("MAZE")
        if self.sprint:
            parts.append("SPRINT")
        return " · ".join(parts)

    def stats(self, best: int, new_high_score: bool = False) -> RunStats:
        return RunStats(
            score=self.score,
            best=best,
            level=self.level,
            length=self.length,
            food_eaten=self.food_eaten,
            max_combo=self.max_combo,
            elapsed=self.elapsed,
            reason=self.death_reason or "Run complete",
            difficulty=self.difficulty.label,
            theme=self.config.theme,
            new_high_score=new_high_score,
            daily=self.config.daily,
            seed=self.config.seed,
            mode=self._mode_label(),
        )


__all__ = ["Game", "LEVEL_EVERY", "DIFFICULTIES"]
