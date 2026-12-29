# SnakTUI

[![CI](https://github.com/Mark44928/SnakTUI/actions/workflows/ci.yml/badge.svg)](https://github.com/Mark44928/SnakTUI/actions/workflows/ci.yml)
[![Pages](https://github.com/Mark44928/SnakTUI/actions/workflows/pages.yml/badge.svg)](https://github.com/Mark44928/SnakTUI/actions/workflows/pages.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A **Snake** game for your terminal,
built with **Python** and **[Textual](https://textual.textualize.io/)**.

Neon gradients, particle bursts, combos, power-ups, hazards, fourteen themes and a
persistent local leaderboard, all drawn with plain Unicode blocks. The terminal edition
needs no images, browser or GPU. If you want it in a browser anyway, an optional external
host can serve the real app.

<p align="center">
  <a href="https://github.com/Mark44928/SnakTUI/actions/workflows/ci.yml"><img src="https://github.com/Mark44928/SnakTUI/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Textual-1.0%2B-5e5ce6" alt="Textual">
  <img src="https://img.shields.io/github/license/Mark44928/SnakTUI" alt="License">
  <img src="https://img.shields.io/github/last-commit/Mark44928/SnakTUI" alt="Last commit">
</p>

![SnakTUI main menu](docs/menu.png)

## Contents

- [Browser mode](#browser-mode-real-textual-app)
- [Highlights](#highlights)
- [Installation](#installation)
- [Controls](#controls)
- [Food & scoring](#food--scoring)
- [Settings & data](#settings--data)
- [Project layout](#project-layout)
- [Development](#development)
- [Screens](#screens)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)
- [License](#license)

## Highlights

- **Fast arena.** Gradient snake, glowing food, particle bursts, floating score
  popups and screen shake when you die.
- **Combo scoring.** Eat quickly and the multiplier stacks, up to **x5**.
- **Power-ups.** Speed, Slow, Ghost (phases through walls, hazards and
  yourself), Frenzy (double points), Magnet (pulls apples toward you) and
  Prune (instantly shears up to 3 tail segments when you need breathing room).
- **Special food.** Rare golden apples, timed spawns that blink before they
  expire.
- **Progressive difficulty.** Level up every 4 apples; speed climbs and
  hazards start appearing as you survive.
- **Fourteen themes.** Five hand-tuned palettes (Neon, Amber, Matrix, Ice,
  Candy), six real terminal schemes with their official colors (Dracula, Nord,
  Gruvbox, Catppuccin Mocha, Tokyo Night and Solarized Dark), plus Greenit,
  Bluney and Yellen from the family palettes.
- **Three difficulties.** Chill, Classic and Insane.
- **Daily Challenge.** A date-seeded Classic run with walls and hazards fixed,
  so everyone gets the same arena sequence. Results carry a `DAILY` tag in the
  leaderboard and the results screen shows the shareable seed.
- **Maze mode.** Settings → **Maze walls** carves short wall clusters into the
  arena. Walls never touch the border ring and never seal a region off, so
  every apple stays reachable. The HUD and results tag the run `MAZE`.
- **Sprint mode.** Menu → **Sprint** (or `snaktui --sprint`) races a 60-second
  clock that burns only while you play; hitting zero clears the run. The HUD
  counts down live and results tag the run `SPRINT`.
- **Touch steering.** Drag or swipe anywhere in the arena on a touch screen. A
  sub-cell wobble counts as jitter, not a turn.
- **Run codes.** Every game over screen shows a `SNAK1-…` code, and `C` copies
  it to the terminal clipboard for sharing or later parsing.
- **Run-code import.** `snaktui --import-run SNAK1-…` stores a shared run in the
  local leaderboard, and `--export-latest` prints the top saved run's code.
- **Ghost racing.** Your best matching run leaves a dim trail and a ghost head
  in the next arena. Daily ghosts only appear on the same seed.
- **Achievements.** The Hall of Fame derives badges from your saved runs: score
  milestones, long snakes, run counts, Daily streaks and Insane wins.
- **Real browser mode.** The same Textual app can be served with `textual-serve`
  from an external Python host. There is no browser-specific game clone.
- **Persistent settings and top-10 leaderboard** stored as plain JSON.
- **Palette editor.** Settings → Edit palette. Use the arrows to recolor, `S`
  saves it as a custom theme, and it persists in `state.json`.
- **Theme picker.** Press `P` (or Settings → Browse themes) for the full list
  with five-block swatches, a live arena preview, and Esc to cancel.
- **Low graphics mode.** One Settings toggle removes gradients, flash, pulses,
  particles and score pop-ups for maximum terminal throughput.
- **ASCII mode.** A Settings toggle that swaps the whole arena to 7-bit glyphs
  (`#` snake, `@` head, `X` hazards, letter food, `+--` overlays) for legacy or
  monochrome terminals that cannot draw Unicode blocks.
- **FPS overlay.** Settings → FPS overlay shows the live repaint rate in the
  HUD, so you can watch the performance tuning at work.
- **Performance-tuned (2.0).** Arena repaints scale with snake speed (about 2.5
  per move, clamped to a 10–24 fps band), idle frames are skipped during the
  ready countdown and after death, and HUD widgets are cached. Chill runs burn
  far less CPU with no perceptible lag; fast runs stay smooth.
- **Accessibility mode.** Letter-coded food (A/G/S/W/H/F/M), high-contrast
  glyphs, and no flashing or food pulse.
- **Responsive layout.** The sidebar appears on wide terminals and hides on
  narrow ones, and the arena adapts to your terminal size. It also shows live
  **PACE** (food per minute) and your score as a percentage of the previous
  best, so you can see the run drifting without opening the leaderboard.
- **Keyboard-first.** Every screen works from the keyboard: menu, settings,
  help and high scores.

![SnakTUI gameplay](docs/game.png)

## Browser mode (real Textual app)

SnakTUI can run the exact Textual application in a browser through [`textual-serve`](https://github.com/Textualize/textual-serve). It is not a JavaScript clone, and it cannot be hosted on GitHub Pages: a persistent external Python process is required.

Run it on any Python host (not required on your tablet):

```bash
pip install ".[web]"
snaktui-web --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000
```

For an external deployment, the included `Dockerfile` and `render.yaml` run the same app on [Render](https://render.com) or any container host. That host stays available independently of your tablet:

```bash
docker build -t snaktui-web .
docker run --rm -p 8000:8000 snaktui-web
```

Browsing the hosted page starts an isolated SnakTUI process. Scores are container-local unless the host provides persistent storage; treat the hosted build as a demo, not a shared leaderboard. The SSH/Telnet route is deliberately not included.

## Installation

Requires **Python 3.10+** and a terminal with Unicode and truecolor support.
A minimum of **80×24** is recommended; **100×30** or larger looks best.

### Installer (isolated venv)

```bash
./install.sh                 # fzf menu when available
./install.sh --no-menu       # non-interactive
./install.sh --uninstall     # remove launcher + managed venv
```

It installs into `$XDG_DATA_HOME/snaktui/venv`, links a launcher into
`$PREFIX/bin` on Termux or `~/.local/bin` elsewhere, and never installs fzf.

### From GitHub (recommended)

```bash
pipx install git+https://github.com/Mark44928/SnakTUI
snaktui
```

### From a clone

```bash
git clone https://github.com/Mark44928/SnakTUI
cd SnakTUI
python -m venv .venv
. .venv/bin/activate
pip install -e .
python -m snaktui
```

If `textual` is already installed system-wide, the venv is optional:
`python -m snaktui` works directly, and `--version` prints the release.
`--maze` and `--sprint` start runs with those modes configured.
You can also import a shared run code without launching the TUI:

```bash
snaktui --import-run 'SNAK1-…'
snaktui --export-latest   # print the highest saved run as a share code
```

### Termux (Android)

```bash
pkg install python git
git clone https://github.com/Mark44928/SnakTUI
cd SnakTUI
python -m venv .venv
. .venv/bin/activate
pip install -e .
python -m snaktui
```

On Termux, if `pip install ruff` tries to build from source, install the
prebuilt package instead: `pkg install ruff`.

### Uninstall

```bash
pipx uninstall snaktui        # if installed with pipx
pip uninstall snaktui         # if installed with pip
```

Saved settings and scores live outside the package; remove them only if you
want a clean slate:

```bash
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/snaktui"
```

## Controls

### Menu

| Key | Action |
| --- | --- |
| `↑` `↓` / `K` `J` | Move selection |
| `Enter` / `Space` | Activate |
| `D` | Cycle difficulty |
| `T` | Cycle theme |
| `P` | Theme picker (live preview) |
| `Y` | Daily Challenge |
| `S` | Settings |
| `H` | How to play |
| `G` / `L` | High scores |
| `Q` | Quit |

### Game

| Key | Action |
| --- | --- |
| `↑` `↓` `←` `→` / `WASD` | Steer |
| Drag / swipe | Steer on touch screens |
| `Space` / `P` / `Esc` | Pause / resume |
| `R` | Restart run |
| `M` | Toggle sound |
| `Q` | Back to menu |

### Game over

| Key | Action |
| --- | --- |
| `R` | Play again (same Daily seed when applicable) |
| `C` | Copy the `SNAK1-…` run code |
| `M` / `Esc` | Main menu |

### Daily Challenge

Press `Y` on the menu (or choose **Daily Challenge**) for today's deterministic
run. The board is seeded from the local date and always uses Classic difficulty,
with walls and hazards on, so the spawn sequence stays stable for the day.
Daily scores carry a `DAILY` tag in the leaderboard, and the results screen
shows the seed (`YYYYMMDD`) for sharing. Restarting or pressing **Play Again**
keeps the same daily seed.

### Maze & Sprint modes

**Maze walls** (Settings toggle, or `snaktui --maze`) lays structured wall
clusters across the arena instead of scattered hazards. Walls stay on the
interior lattice, never on the border ring and never inside the spawn margin,
and they are short isolated segments, so no region is ever sealed off and the
apple always stays reachable. Level-ups stop adding random hazards while the
maze is on; the HUD flags the run `MAZE`.

**Sprint** (menu → **Sprint**, or `snaktui --sprint`) is a 60-second timed run
on your usual arena and difficulty. The clock only burns while you are actually
playing (the ready countdown and pauses freeze it), and the HUD counts it down
live. Running out of time ends the run as a *clear*, not a death, and the
results screen tags the mode (`MAZE`, `SPRINT`, or both). Restarting or pressing
**Play Again** keeps the Sprint format. Daily Challenge keeps its fixed format:
neither maze walls nor the sprint clock apply to it.

On touch screens you can steer by dragging or swiping anywhere in the arena.
The dominant axis of the drag commits to a turn, and small wobbles are ignored
as jitter.

### Settings

The header shows a live five-block swatch of the active palette (accent,
accent2, golden, speed, danger) so you can see a theme before switching.
**Maze walls** swaps scattered hazards for structured interior wall clusters
(see [Maze & Sprint modes](#maze--sprint-modes)).
**Browse themes** opens the full picker: `↑↓` previews live, `←→` jumps three,
`Enter` applies, `Esc` restores the theme you started with.
**Low graphics** strips the snake gradient, death flash, food pulse, halo and
every particle and pop-up, then uses one flat background. Big win on slow
terminals or remote SSH sessions.
**ASCII mode** swaps every arena glyph for a 7-bit character (`#` snake, `@`
head, `X` hazards, letter food, `+--` overlays) so the game plays on legacy or
monochrome terminals. **FPS overlay** adds a live repaint rate to the HUD so you
can watch the adaptive-repaint tuning at work.

| Key | Action |
| --- | --- |
| `↑` `↓` | Move |
| `←` `→` | Change value |
| `Enter` / `Space` | Toggle |
| `Esc` / `Q` | Back |

## Food & scoring

| Food | Glyph | Points | Effect |
| --- | --- | --- | --- |
| Apple | `●` | +10 | Always present |
| Golden | `◆` | +50 | Rare, timed |
| Speed | `▲` | +15 | Faster for 6s |
| Slow | `◈` | +15 | Slow-mo for 6s |
| Ghost | `○` | +20 | Phase through walls, hazards and yourself for 5s |
| Frenzy | `✦` | +25 | Double points for 6s |
| Magnet | `✚` | +20 | Drags apples toward the snake for 8s |
| Prune | `✂` | +20 | Instantly shears up to 3 tail segments |
| Hazard | `▓` | none | Deadly obstacle |

Every apple eaten within the combo window raises the multiplier, capped at
**x5**. Level up every **4** apples. The multiplier applies to all food.

The HUD tracks live effect timers, and on wider terminals a **NEXT** bar shows
progress toward the next level.

## Settings & data

Settings and scores live in a single JSON document:

1. `$SNAKTUI_DATA_DIR/state.json` when the variable is set.
2. `$XDG_DATA_HOME/snaktui/state.json` when `XDG_DATA_HOME` is set.
3. `~/.local/share/snaktui/state.json` otherwise.

Scores are sorted, capped at ten entries, and saved atomically. A corrupt or
unreadable file is ignored instead of crashing the game. Settings include the
arena size (Auto / Small / Medium / Large). Auto fits the arena to your
terminal; the others cap it at 24×12, 32×16 or 40×20 cells.

## Project layout

```
snaktui/
├── __main__.py      # `python -m snaktui`
├── app.py           # App shell, adaptive sizing, navigation
├── board.py         # Arena renderer (Rich Text widget)
├── game.py          # Pure simulation — no Textual imports
├── models.py        # Dataclasses, enums, difficulty presets
├── screens.py       # Menu, game, game over, settings, scores, help
├── storage.py       # Atomic JSON settings + leaderboard
├── styles.tcss      # Textual CSS
└── theme.py         # Palettes and color blending
```

The simulation (`game.py` + `models.py`) is deliberately UI-free so it can be
unit-tested and reused. Rendering lives in `board.py`; screen composition and
input handling live in `screens.py`.

## Development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

ruff check .
pytest -q
```

Headless smoke tests drive the real Textual app with `App.run_test`, so they
work over SSH and in CI without a TTY.

## Screens

![Settings and help](docs/help.png)

![Game over](docs/gameover.png)

## Troubleshooting

- **No colors or blocky glyphs.** Use a terminal with Unicode and truecolor
  support, and a font with good box-drawing coverage. Try `TERM=xterm-256color`.
- **Layout looks cramped.** The game wants at least **80×24**; **100×30** or
  larger is better. The sidebar hides automatically on narrow terminals.
- **`ruff` builds from source on Termux.** Install the prebuilt package with
  `pkg install ruff` instead of `pip install ruff`.
- **Over SSH.** Make sure the session uses a UTF-8 locale, e.g.
  `export LANG=en_US.UTF-8`.
- **Reset settings or scores.** Delete
  `${XDG_DATA_HOME:-$HOME/.local/share}/snaktui/state.json`.
- **Textual errors after an upgrade.** Update it with
  `python -m pip install -U textual`.

## Contributing

PRs welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## 🛠️ More from Mark44928

Tiny tools from the same family (a few TUIs lean on Textual or FTXUI):

- [Pythonator](https://github.com/Mark44928/Pythonator): Python rewrite of Plusalator, stdlib core, optional Textual TUI extra, `--eval`/`--json`
- [Solvamath](https://github.com/Mark44928/Solvamath): terminal math puzzle game, seven puzzle types, daily seed, achievements
- [Bluney](https://github.com/Mark44928/Bluney): blue-injected theme family, dark + light, single palette.json
- [Fluffless Prompt](https://github.com/Mark44928/FlufflessPrompt): quiet Oh My Zsh theme, Git state, exit codes, clock
- [Weatui](https://github.com/Mark44928/Weatui): friendly Open-Meteo weather TUI, saved cities, forecasts, no API key
- [Yellen](https://github.com/Mark44928/Yellen): golden-yellow theme family, dark + light, single palette.json
- [Mark44928](https://github.com/Mark44928): profile and project index
- [plusafetch](https://github.com/Mark44928/plusafetch): C++23 fetch for Termux, ~23 ms, zero subprocesses on the default path
- [Plusalator](https://github.com/Mark44928/Plusalator): C++17 calculator REPL, Qalculate-flavored, ghost autosuggest, 19 themes
- [GrubBlastersHTML](https://github.com/Mark44928/GrubBlastersHTML): Turn-based artillery in one HTML file, 73 weapons, fully destructible terrain
- [Easy-Termux-Package-Manager](https://github.com/Mark44928/Easy-Termux-Package-Manager): fzf-driven package manager for Termux, snapshots, audit, 194 tests
- [NoNameOS](https://github.com/Mark44928/NoNameOS): OS simulation in a single C++17 file, virtual FS, real shell
- [Greenit](https://github.com/Mark44928/Greenit): green-injected theme family, dark + light, single palette.json
- [CalculaHTML](https://github.com/Mark44928/CalculaHTML): static HTML calculator, 16 themes + System mode, zero deps
- [android12-fastfetch](https://github.com/Mark44928/android12-fastfetch): fastfetch config for Android 12 + native X11 Termux desktops
- [debloat-android-tv](https://github.com/Mark44928/debloat-android-tv): ADB debloat for rooted Android 9+ TV sticks & boxes
- [Android9-audios](https://github.com/Mark44928/Android9-audios): 217 stock Android 9 system sounds + per-file SHA-256

## License

MIT © 2026 SnakTUI Contributors. See [LICENSE](LICENSE).

---

<div align="center">
<img width="100%" src="https://api.star-history.com/svg?repos=Mark44928/SnakTUI&amp;type=Date" alt="Star history" />
</div>

---

**More projects:** [Mark44928's hub](https://mark44928.github.io/Mark44928/), a family of mostly small tools for Termux, Linux, and the terminal. A few TUIs lean on Textual or FTXUI.
