from __future__ import annotations

import random
from collections import deque

import pytest

from snaktui.game import LEVEL_EVERY, PRUNE_CUT, PRUNE_MIN_LENGTH, Game
from snaktui.models import (
    DIFFICULTIES,
    SPRINT_SECONDS,
    Direction,
    EventKind,
    Food,
    FoodKind,
    GameConfig,
    GameStatus,
    Point,
)


def make_game(**overrides: object) -> Game:
    values: dict[str, object] = {
        "width": 20,
        "height": 12,
        "wrap": False,
        "obstacles": False,
        "grid": False,
        "difficulty": DIFFICULTIES["classic"],
    }
    values.update(overrides)
    game = Game(GameConfig(**values), rng=random.Random(7))
    game.ready_timer = 0
    return game


def make_seeded_game(seed: int, **overrides: object) -> Game:
    """A deterministic game for reproducibility-sensitive checks (mazes)."""

    values: dict[str, object] = {
        "width": 20,
        "height": 12,
        "wrap": False,
        "obstacles": True,
        "grid": False,
        "difficulty": DIFFICULTIES["classic"],
    }
    values.update(overrides)
    game = Game(GameConfig(**values, seed=seed), rng=random.Random(seed))
    game.ready_timer = 0
    return game


def place_snake(game: Game, head: Point, direction: Direction = Direction.RIGHT) -> None:
    game.snake = [head, Point(head.x - 1, head.y), Point(head.x - 2, head.y)]
    game.direction = direction


def test_initial_state() -> None:
    game = make_game()
    assert game.length == 4
    assert game.score == 0
    assert game.level == 1
    assert game.status is GameStatus.RUNNING
    assert game.food is not None
    assert game.head == Point(10, 6)


def test_moves_after_ready_countdown() -> None:
    game = make_game()
    game.ready_timer = 0.5
    game.update(0.2)
    assert game.head == Point(10, 6)

    game.ready_timer = 0
    game.update(0.2)
    assert game.head == Point(11, 6)


def test_direct_reverse_is_rejected() -> None:
    game = make_game()
    assert game.turn(Direction.LEFT) is False
    assert game.turn(Direction.UP) is True
    assert game.turn(Direction.DOWN) is False


def test_turn_queue_is_limited_and_ordered() -> None:
    game = make_game()
    assert game.turn(Direction.UP) is True
    assert game.turn(Direction.LEFT) is True
    assert game.turn(Direction.DOWN) is True
    assert game.turn(Direction.RIGHT) is False


def test_wall_collision_ends_run() -> None:
    game = make_game()
    place_snake(game, Point(19, 6))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.update(0.2)
    assert game.game_over is True
    assert game.death_reason == "You slammed into the wall"


def test_wrap_moves_through_the_edge() -> None:
    game = make_game(wrap=True)
    place_snake(game, Point(19, 6))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.update(0.2)
    assert game.head == Point(0, 6)
    assert game.running is True


def test_ghost_effect_phases_through_the_wall() -> None:
    game = make_game()
    place_snake(game, Point(19, 6))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.effects[FoodKind.GHOST] = 3.0
    game.update(0.2)
    assert game.head == Point(0, 6)
    assert game.running is True


def test_obstacle_collision_ends_run() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.obstacles = {Point(6, 5)}
    game.update(0.2)
    assert game.game_over is True
    assert game.death_reason == "You crashed into a hazard"


def test_self_collision_ends_run() -> None:
    game = make_game()
    game.snake = [
        Point(5, 5),
        Point(4, 5),
        Point(4, 6),
        Point(5, 6),
        Point(6, 6),
        Point(6, 5),
    ]
    game.direction = Direction.DOWN
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.update(0.2)
    assert game.game_over is True
    assert game.death_reason == "You ate your own tail"


def test_eating_an_apple_grows_and_scores() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(6, 5))
    game.update(0.2)

    assert game.head == Point(6, 5)
    assert game.length == 4
    assert game.score == 10
    assert game.apples_eaten == 1
    assert game.food_eaten == 1
    assert game.combo == 1
    assert game.food is not None
    assert game.food.pos not in set(game.snake)


def test_combo_multiplier_stacks() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(6, 5))
    game.update(0.2)

    game.food = Food(FoodKind.APPLE, Point(7, 5))
    game.update(0.07)

    assert game.score == 30
    assert game.multiplier == 2
    assert game.max_combo == 2


def test_combo_resets_when_window_expires() -> None:
    game = make_game()
    game.combo = 4
    game.combo_timer = 0.05
    game.update(0.1)
    assert game.combo == 0


def test_golden_food_is_worth_fifty() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.special = Food(FoodKind.GOLDEN, Point(6, 5), ttl=9.0)
    game.update(0.2)

    assert game.score == 50
    assert game.special is None
    assert EventKind.GOLDEN in game.drain_events()


def test_speed_powerup_changes_speed() -> None:
    game = make_game()
    base = game.current_speed
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.special = Food(FoodKind.SPEED, Point(6, 5), ttl=9.0)
    game.update(0.2)

    assert game.effect_remaining(FoodKind.SPEED) == pytest.approx(6.0)
    assert game.current_speed > base
    assert EventKind.POWER in game.drain_events()


def test_ghost_powerup_is_applied() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.special = Food(FoodKind.GHOST, Point(6, 5), ttl=9.0)
    game.update(0.2)
    assert game.effect_remaining(FoodKind.GHOST) == pytest.approx(5.0)


def test_special_food_expires() -> None:
    game = make_game()
    game.special = Food(FoodKind.GOLDEN, Point(2, 2), ttl=1.0, age=0.9)
    game.update(0.2)
    assert game.special is None
    assert EventKind.EXPIRE in game.drain_events()


def test_level_up_every_four_apples() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.apples_eaten = LEVEL_EVERY - 1
    game.food = Food(FoodKind.APPLE, Point(6, 5))
    game.update(0.2)

    assert game.level == 2
    assert EventKind.LEVEL in game.drain_events()


def test_pause_freezes_the_snake() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    head = game.head

    game.toggle_pause()
    game.update(1.0)
    assert game.status is GameStatus.PAUSED
    assert game.head == head

    game.toggle_pause()
    game.update(0.2)
    assert game.status is GameStatus.RUNNING
    assert game.head != head


def test_spawns_avoid_occupied_cells() -> None:
    game = make_game()
    game.obstacles = {Point(1, 1), Point(2, 2)}
    occupied = set(game.snake) | game.obstacles
    if game.food is not None:
        occupied.add(game.food.pos)
    free = set(game._free_cells())
    assert free
    assert free.isdisjoint(occupied)


def test_stats_snapshot() -> None:
    game = make_game()
    game.score = 123
    game.level = 3
    game.food_eaten = 9
    game.max_combo = 4
    game.elapsed = 42.0
    game.death_reason = "done"

    stats = game.stats(best=500, new_high_score=True)
    assert stats.score == 123
    assert stats.best == 500
    assert stats.level == 3
    assert stats.food_eaten == 9
    assert stats.max_combo == 4
    assert stats.elapsed == 42.0
    assert stats.reason == "done"
    assert stats.new_high_score is True


def test_frenzy_doubles_score_while_active() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.special = Food(FoodKind.FRENZY, Point(6, 5), ttl=9.0)
    game.update(0.2)
    assert game.effect_remaining(FoodKind.FRENZY) == pytest.approx(6.0)
    assert EventKind.POWER in game.drain_events()
    assert game.score == 25  # frenzy itself is not doubled

    # a normal apple eaten during frenzy is worth double (combo 2 -> x2)
    game.snake = [Point(7, 5), Point(6, 5), Point(5, 5)]
    game.direction = Direction.RIGHT
    game.food = Food(FoodKind.APPLE, Point(8, 5))
    game.update(0.2)
    assert game.score == 25 + 40


def test_frenzy_expires_and_stops_doubling() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.special = Food(FoodKind.FRENZY, Point(6, 5), ttl=9.0)
    game.update(0.2)
    assert game.score == 25

    # let frenzy lapse, then a plain apple scores without doubling
    game.effects[FoodKind.FRENZY] = 0.01
    game.snake = [Point(7, 5), Point(6, 5), Point(5, 5)]
    game.direction = Direction.RIGHT
    game.food = Food(FoodKind.APPLE, Point(8, 5))
    game.update(0.2)
    assert game.effect_remaining(FoodKind.FRENZY) == 0.0
    assert game.score == 25 + 20


def test_obstacles_spawn_on_difficulty_cadence() -> None:
    # classic spawns one hazard every 3 levels (difficulty.obstacle_every),
    # not one per level-up like the previous hardcoded rule.
    game = make_game(obstacles=True, difficulty=DIFFICULTIES["classic"])
    place_snake(game, Point(5, 5))

    game.apples_eaten = 3  # next apple levels up to 2
    game.food = Food(FoodKind.APPLE, Point(6, 5))
    game.update(0.2)
    assert game.level == 2
    assert game.obstacles == set()

    game.apples_eaten = 7  # next apple levels up to 3
    game.snake = [Point(5, 5), Point(4, 5), Point(3, 5)]
    game.direction = Direction.RIGHT
    game.food = Food(FoodKind.APPLE, Point(6, 5))
    game.update(0.2)
    assert game.level == 3
    assert len(game.obstacles) == 1


def test_magnet_pulls_apple_toward_head() -> None:
    # v1.1.0: while MAGNET is active the apple is dragged one cell closer
    # every other step -- a pull, not a teleport.
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(14, 5))
    game.effects[FoodKind.MAGNET] = 8.0

    game.update(0.2)

    assert game.food is not None
    assert game.food.pos.x < 14, "apple was not pulled toward the head"
    assert game.food.pos.y == 5, "pull must stay on the row for a straight shot"


def test_magnet_never_crawls_into_the_snake() -> None:
    game = make_game()
    game.snake = [Point(5, 5), Point(6, 5), Point(7, 5)]
    game.direction = Direction.RIGHT
    game.ready_timer = 0
    game.food = Food(FoodKind.APPLE, Point(8, 5))
    game.effects[FoodKind.MAGNET] = 8.0
    for _ in range(4):
        game.update(0.2)
    assert game.food is not None
    assert game.food.pos not in set(game.snake)


def test_magnet_expires_and_stops_pulling() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(17, 5))  # far: never eaten during the test
    game.effects[FoodKind.MAGNET] = 0.05
    game.update(0.2)
    assert FoodKind.MAGNET not in game.effects
    resting = game.food.pos
    for _ in range(3):
        game.update(0.2)
    assert game.food.pos == resting


def test_magnet_uses_shortest_wrapped_path() -> None:
    # With wrap on, the magnet must drag the apple the short way around the
    # board edge instead of away from the head.
    game = make_game(wrap=True)
    place_snake(game, Point(18, 5), Direction.RIGHT)
    game.food = Food(FoodKind.APPLE, Point(1, 5))
    game.effects[FoodKind.MAGNET] = 8.0

    game.update(0.2)

    assert game.food is not None
    assert game.food.pos.x == 0, "magnet must pull across the wrap edge, not away from it"
    assert game.food.pos.y == 5


def test_pause_freezes_effect_and_combo_timers() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.effects[FoodKind.GHOST] = 3.0
    game.combo = 4
    game.combo_timer = 1.0

    game.toggle_pause()
    game.update(1.0)

    assert game.effect_remaining(FoodKind.GHOST) == pytest.approx(3.0)
    assert game.combo == 4
    assert game.combo_timer == pytest.approx(1.0)

    game.toggle_pause()
    game.update(0.5)
    assert game.effect_remaining(FoodKind.GHOST) < 3.0


def test_special_timer_freezes_while_paused() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(2, 2))
    game.special = None
    game._special_timer = 5.0

    game.toggle_pause()
    game.update(4.0)
    assert game.special is None
    assert game._special_timer == pytest.approx(5.0)


def test_special_food_does_not_age_while_paused() -> None:
    game = make_game()
    game.special = Food(FoodKind.GOLDEN, Point(2, 2), ttl=1.0, age=0.0)
    game.toggle_pause()
    game.update(2.0)
    assert game.special is not None
    assert game.special.age == pytest.approx(0.0)


def test_move_backlog_is_clamped_after_a_hitch() -> None:
    # A long hitch must not bank an unbounded catch-up debt in _move_acc.
    game = make_game(difficulty=DIFFICULTIES["insane"], obstacles=False)
    game.level = 10
    game.ready_timer = 0
    game._move_acc = 100.0
    game.update(0.25)
    assert game._move_acc <= game.move_interval


def test_magnet_pull_preserves_food_age() -> None:
    game = make_game()
    place_snake(game, Point(5, 5))
    game.food = Food(FoodKind.APPLE, Point(14, 5), age=123.0)
    game.effects[FoodKind.MAGNET] = 8.0
    game.update(0.2)
    assert game.food is not None
    assert game.food.age >= 123.0


def test_nan_delta_is_ignored() -> None:
    game = make_game()
    game.update(float("nan"))
    assert game.elapsed == 0.0
    assert game.status is GameStatus.RUNNING
    assert game._move_acc == 0.0
    game.update(0.2)
    assert game.head == Point(11, 6)


def test_ghost_track_records_successful_moves() -> None:
    game = make_game()
    game.ready_timer = 0
    game.update(0.2)
    assert game.ghost_track
    stamp, x, y = game.ghost_track[0]
    assert stamp >= 0
    assert (x, y) == (game.head.x, game.head.y)


def test_seeded_daily_run_is_reproducible() -> None:
    config = GameConfig(
        width=20,
        height=12,
        obstacles=True,
        difficulty=DIFFICULTIES["classic"],
        seed=20261116,
        daily=True,
    )
    first = Game(config)
    second = Game(config)
    assert first.food == second.food
    assert first.obstacles == second.obstacles
    first.ready_timer = second.ready_timer = 0
    first.update(0.2)
    second.update(0.2)
    assert first.head == second.head
    assert first.food == second.food
    assert first.stats(0).daily is True
    assert first.stats(0).seed == 20261116


# ------------------------------------------------------------------
# Maze mode
# ------------------------------------------------------------------
def cells_reachable_from_head(game: Game) -> set[Point]:
    """BFS across non-wall cells starting at the head.

    The snake body is deliberately not a blocker: it vacates as the run
    proceeds, and the spawn margin already keeps walls off the body.
    """

    blocked = set(game.obstacles)
    seen = {game.head}
    queue = deque([game.head])
    while queue:
        point = queue.popleft()
        for direction in Direction:
            step = point.moved(direction)
            if not (0 <= step.x < game.width and 0 <= step.y < game.height):
                continue
            if step in blocked or step in seen:
                continue
            seen.add(step)
            queue.append(step)
    return seen


def test_maze_walls_stay_on_interior_cells() -> None:
    # The border ring must stay open: walls on it could clip the wrap
    # corridor or help seal a region off.
    for seed in (1, 7, 42, 2026):
        game = make_seeded_game(seed, maze=True)
        assert game.obstacles, "maze mode placed no walls at all"
        for point in game.obstacles:
            assert 1 <= point.x <= game.width - 2
            assert 1 <= point.y <= game.height - 2


def test_maze_walls_keep_the_spawn_corridor_clear() -> None:
    # The snake's own neighborhood and the six cells straight ahead must
    # stay wall-free, so a fresh run is never born against a wall.
    for seed in (1, 7, 42, 2026):
        game = make_seeded_game(seed, maze=True)
        clear = set(game.snake)
        for segment in game.snake:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    clear.add(Point(segment.x + dx, segment.y + dy))
        for step in range(1, 7):
            clear.add(Point(game.head.x + step, game.head.y))
        assert game.obstacles.isdisjoint(clear)


@pytest.mark.parametrize("seed", range(1, 13))
def test_maze_food_stays_reachable(seed: int) -> None:
    # Walls are short isolated clusters; no seed may wall the apple in.
    game = make_seeded_game(seed, maze=True)
    assert game.food is not None
    assert game.food.pos not in game.obstacles
    assert game.food.pos in cells_reachable_from_head(game)


def test_maze_food_stays_reachable_on_larger_arenas() -> None:
    for seed in (3, 11):
        game = make_seeded_game(seed, maze=True, width=40, height=20)
        assert game.food is not None
        assert game.food.pos in cells_reachable_from_head(game)


@pytest.mark.parametrize(
    ("width", "height", "seeds"),
    [
        (20, 12, range(100, 112)),
        (32, 16, range(55, 67)),  # 60 sealed a pocket before the repair pass
        (14, 9, range(200, 206)),
    ],
)
def test_maze_never_seals_a_region(width: int, height: int, seeds: range) -> None:
    # Root-cause guard for the connectivity invariant: after _build_maze the
    # open space must be one component, so no spawn can ever land unreachable.
    for seed in seeds:
        game = make_seeded_game(seed, maze=True, width=width, height=height)
        assert game.obstacles, "maze mode placed no walls at all"
        open_cells = width * height - len(game.obstacles)
        assert len(game._reachable_cells()) == open_cells, f"seed {seed} sealed a pocket"
        assert game.food is not None
        assert game.food.pos in game._reachable_cells()


# ------------------------------------------------------------------
# Sprint mode
# ------------------------------------------------------------------
def test_sprint_clock_waits_for_the_ready_countdown() -> None:
    game = make_game(sprint_seconds=5.0)
    game.ready_timer = 1.2
    game.update(0.25)  # dt is capped at 0.25 per update
    assert game.ready_timer == pytest.approx(0.95)
    assert game.sprint_remaining == pytest.approx(5.0)


def test_sprint_clock_freezes_while_paused() -> None:
    game = make_game(sprint_seconds=5.0)
    game.toggle_pause()
    game.update(1.0)
    assert game.sprint_remaining == pytest.approx(5.0)


def test_sprint_clock_burns_while_playing() -> None:
    game = make_game(sprint_seconds=5.0)
    game.update(0.25)
    assert game.sprint_remaining == pytest.approx(4.75)


def test_sprint_run_ends_cleared_when_the_clock_hits_zero() -> None:
    game = make_game(sprint_seconds=0.4)
    game.update(0.25)
    assert game.running is True
    game.update(0.25)
    assert game.game_over is True
    assert "Sprint complete" in game.death_reason
    assert EventKind.CLEAR in game.drain_events()


def test_run_stats_tag_maze_and_sprint_modes() -> None:
    game = make_game(maze=True, sprint_seconds=SPRINT_SECONDS)
    stats = game.stats(best=0)
    assert stats.mode == "MAZE · SPRINT"
    assert stats.sprint is True
    assert stats.maze is True

    plain = make_game()
    plain_stats = plain.stats(best=0)
    assert plain_stats.mode == ""
    assert plain_stats.sprint is False
    assert plain_stats.maze is False


def _grow(game: Game, target: int) -> None:
    """Extend the tail leftward (within bounds) so length-based checks are real."""

    while len(game.snake) < target:
        prev = game.snake[-1]
        game.snake.append(Point(prev.x - 1, prev.y))


def test_prune_tail_sheds_up_to_cut_segments() -> None:
    game = make_game()
    _grow(game, 4 + PRUNE_CUT + 2)
    before = len(game.snake)
    cut = game._prune_tail()
    assert cut == PRUNE_CUT
    assert len(game.snake) == before - PRUNE_CUT


def test_prune_tail_respects_minimum_length() -> None:
    game = make_game()
    game.snake = [Point(5 + i, 5) for i in range(PRUNE_MIN_LENGTH)]
    assert game._prune_tail() == 0
    assert len(game.snake) == PRUNE_MIN_LENGTH


def test_prune_food_scores_and_is_not_a_timed_effect() -> None:
    game = make_game()
    _grow(game, 4 + PRUNE_CUT + 2)
    # Place the PRUNE special directly ahead so the next _step eats it.
    game.special = Food(FoodKind.PRUNE, game.head.moved(game.direction), ttl=9.0)
    game.food = None
    before = len(game.snake)
    game._step()
    # Eating grows the snake by one this step, then _prune_tail shears PRUNE_CUT.
    assert len(game.snake) == before + 1 - PRUNE_CUT
    assert game.score == FoodKind.PRUNE.score * game.multiplier
    assert FoodKind.PRUNE not in game.effects
    assert game.special is None
    assert EventKind.POWER in game.drain_events()


def test_prune_never_spawns_on_the_snake() -> None:
    game = make_game(obstacles=False)
    _grow(game, 12)
    body = set(game.snake)
    # Force many special spawns; none may ever land on a body cell.
    for _ in range(40):
        game.special = None
        game._spawn_special()
        if game.special is not None:
            assert game.special.pos not in body
