# Gambit

A free, fully local chess game review board for Linux, powered by Stockfish.
Load a PGN exported from chess.com (or anywhere), step through it move by move
with live evaluations and per-move accuracy, and play your own moves at any
position to see how an alternative would have changed the game.

No accounts, no subscriptions, no internet needed once installed.

## Files

| File | Purpose |
|---|---|
| `chess_review.py` | The app |
| `start_chess.sh` | One-command setup and launcher |
| `README.md` | This file |

## Quick start (Ubuntu)

Put all three files in the same folder, then:

```bash
chmod +x start_chess.sh
./start_chess.sh
```

The first run installs anything missing (Stockfish, `python3-tk`,
`python3-venv`), creates a hidden `.venv` folder next to the script, and
installs the `chess` Python library. It may ask for your sudo password.
Every later run just opens the app.

### Manual setup (if you prefer)

```bash
sudo apt update
sudo apt install stockfish python3-tk python3-venv
python3 -m venv ~/chess-env
~/chess-env/bin/pip install chess
~/chess-env/bin/python chess_review.py
```

## Using Gambit

### Reviewing a game

1. Export your game as a PGN, then click **Load PGN file**, or copy the PGN
   text and click **Paste PGN**.
2. Step through with the **Left / Right** arrow keys. **Home** and **End**
   jump to the start and finish. You can also use the `|<  <  >  >|` buttons,
   click any move in the list, or click anywhere on the eval graph.
3. The engine reviews the whole game in the background and always analyses the
   position you are looking at first. Accuracy numbers and the graph fill in as
   it goes.

### Trying your own moves

Click a piece, then a destination square (legal moves are shown). If you play
a move that is not the next move of the game, Gambit creates a **variation**
and analyses it the same way.

- **Your lines from this position** lists every branch at the current
  position. Click one to switch to it.
- **Back to main game** returns to the original game line.
- **Top engine lines**: click one to play its first move.
- **Play best** plays the engine's top move.
- **Save PGN** exports the game with all your variations.

### What the panels show

- **Eval bar, number and graph:** how good the position is for the selected
  player. Higher on the graph means better for them.
- **Best-move arrow:** the engine's top move (can be turned off).
- **Move list:** accuracy, a colour-coded label, and the best move for any
  move that wasn't the engine's choice.
- **Accuracy line:** average accuracy per player.
- **Status banner:** shows CHECK, CHECKMATE, STALEMATE or DRAW. A checked king
  gets a red square (dark red for checkmate). A popup appears when a move *you*
  play ends the game.

### Choosing whose point of view you see

Use the **Eval from** dropdown. Players are listed by their PGN names, for
example `Magnus (White)`. The eval number, bar, engine lines and graph all
switch to that player's perspective, and the board flips so they are at the
bottom. The **Flip** button flips the board on its own.

### Themes

- **Light mode / Dark mode** button switches the interface.
- **Board** dropdown has presets: Classic, Soft green, Slate blue, Dim brown,
  Dim green, Midnight.
- **Custom colors...** opens a colour picker for light squares, then dark
  squares.

Your choices are saved in `~/.chess_review.json` and restored on the next
launch. Delete that file to reset everything.

To add a permanent preset, add one line to `BOARD_THEMES` near the top of
`chess_review.py`:

```python
"Mine": ("#e8e0d0", "#8a7a66"),   # (light square, dark square)
```

## Settings you can change

At the top of `chess_review.py`:

| Setting | Default | Meaning |
|---|---|---|
| `ENGINE_PATH` | auto-detected | Path to the Stockfish binary |
| `THINK_TIME` | `1.0` | Seconds of analysis per position. Higher is more reliable but slower |
| `MULTIPV` | `3` | Number of engine lines shown |
| `SQ` | `76` | Square size in pixels (changes the window size) |

A 40-move game takes roughly `80 x THINK_TIME` seconds to review fully.

## How accuracy is calculated

Gambit uses the same win-probability model as Lichess. Each evaluation is
converted to a win percentage, and each move's accuracy comes from how much
win percentage it lost compared with the engine's best option.

Labels are based on that win-percentage drop:

| Drop | Label |
|---|---|
| Matches the engine's top move | best |
| under 2% | excellent |
| 2% to 5% | good |
| 5% to 10% | inaccuracy |
| 10% to 20% | mistake |
| 20% or more | blunder |

Player accuracy is a simple average of move accuracies. Numbers will be close
to Lichess's but will not match chess.com's, which uses a different,
proprietary formula.

## Troubleshooting

- **"Engine not found" popup:** run `which stockfish`. If the path is not
  `/usr/games/stockfish`, set `ENGINE_PATH` in the script.
- **`No module named 'chess'`:** you are not using the venv. Launch with
  `./start_chess.sh`.
- **`No module named 'tkinter'`:** run `sudo apt install python3-tk`.
- **Eval stays on "Analysing...":** wait a few seconds. If it never appears,
  run the app from a terminal and check for error text.
- **Pieces look odd:** pieces are font characters, so appearance depends on
  your installed fonts. Change `"DejaVu Sans"` in the script to another font.

## Known limitations

- Pieces are drawn with Unicode font glyphs, not image sets.
- Popups (checkmate, file picker, errors) use the system's default light
  style, even in dark mode.
- Analyses are cached by position, so repetition and fifty-move-rule effects
  are not considered.
- The "before" and "after" evaluations of a move come from separate engine
  searches, so very small accuracy differences are noise.
- Draw-by-repetition and the fifty-move rule are not announced.

## Requirements

- Ubuntu (or another Linux with Python 3.8+)
- Stockfish
- `python3-tk`
- The `chess` Python library (installed automatically by `start_chess.sh`)

Stockfish is free software under the GPL. The `chess` library (python-chess)
is also free and open source.
