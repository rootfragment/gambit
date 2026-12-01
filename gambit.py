#!/usr/bin/env python3
"""
Gambit: a local chess game review board (chess.com style), powered by
Stockfish.

- Load an exported PGN (file or paste), step through it with the arrow keys
- Live eval bar, best-move arrow, top engine lines
- Per-move accuracy + classification, eval graph
- Move pieces yourself at any position: creates a variation
- Choose whose point of view the eval is shown from (by player name)
- Check = red king square, checkmate/stalemate = status banner + popup
- Light/dark interface, several board themes, custom board colours

Requires: stockfish (apt), python3-tk (apt), chess (pip)
"""
import io
import itertools
import json
import math
import os
import queue
import shutil
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog

import chess
import chess.engine
import chess.pgn

# ---------------------------------------------------------------- settings
ENGINE_PATH = shutil.which("stockfish") or "/usr/games/stockfish"
THINK_TIME = 1.0      # seconds per position (raise for stronger analysis)
MULTIPV = 3           # candidate lines shown
SQ = 76               # square size in pixels
GRAPH_W, GRAPH_H = 8 * SQ + 40, 90
CONFIG = os.path.expanduser("~/.chess_review.json")

GLYPH = {"K": "\u265a", "Q": "\u265b", "R": "\u265c",
         "B": "\u265d", "N": "\u265e", "P": "\u265f\ufe0e"}

# ---- BOARD THEMES: just (light square, dark square). Add your own here! ----
BOARD_THEMES = {
    "Classic":    ("#f0d9b5", "#b58863"),
    "Soft green": ("#e4e8cf", "#6f8f5f"),
    "Slate blue": ("#d5dde3", "#7d93a3"),
    "Dim brown":  ("#a8896c", "#6b4f3a"),
    "Dim green":  ("#8aa07a", "#4f6b47"),
    "Midnight":   ("#6c7a89", "#3d4a59"),
}

# ---- INTERFACE THEMES ----
UI_THEMES = {
    "light": dict(
        bg="#f2f2f2", fg="#1a1a1a", panel="#ffffff", btn="#e2e2e2",
        sel="#cfe3ff", selfg="#000000", muted="#666666", alert="#c0392b",
        graph_bg="#e6e6e6", graph_line="#222222", graph_mid="#aaaaaa",
        tags={"best": "#1e8449", "excellent": "#1e8449", "good": "#2e86c1",
              "inaccuracy": "#b7950b", "mistake": "#d35400",
              "blunder": "#c0392b"}),
    "dark": dict(
        bg="#1f2124", fg="#d8dadd", panel="#2a2d31", btn="#383c42",
        sel="#3b5b87", selfg="#ffffff", muted="#8b9097", alert="#ff6b6b",
        graph_bg="#17181a", graph_line="#e6e6e6", graph_mid="#555a60",
        tags={"best": "#58d68d", "excellent": "#58d68d", "good": "#5dade2",
              "inaccuracy": "#f4d03f", "mistake": "#f39c12",
              "blunder": "#ff6b5e"}),
}

DEFAULT_SETTINGS = {"ui": "dark", "board": "Dim brown",
                    "custom": ["#f0d9b5", "#b58863"]}


# ------------------------------------------------------------- helpers
def hex_rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def blend(a, b, t):
    ar, ag, ab = hex_rgb(a)
    br, bg, bb = hex_rgb(b)
    return "#%02x%02x%02x" % (round(ar + (br - ar) * t),
                              round(ag + (bg - ag) * t),
                              round(ab + (bb - ab) * t))


def lum(c):
    r, g, b = hex_rgb(c)
    return 0.299 * r + 0.587 * g + 0.114 * b


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    if s["ui"] not in UI_THEMES:
        s["ui"] = DEFAULT_SETTINGS["ui"]
    if s["board"] not in BOARD_THEMES and s["board"] != "Custom":
        s["board"] = DEFAULT_SETTINGS["board"]
    return s


def save_settings(s):
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(s, f)
    except Exception:
        pass


# ------------------------------------------------------- accuracy formulas
def win_pct(cp):
    """Centipawns -> win probability (Lichess model)."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def move_accuracy(w_before, w_after):
    drop = max(0.0, w_before - w_after)
    acc = 103.1668 * math.exp(-0.04354 * drop) - 3.1669
    return max(0.0, min(100.0, acc))


def classify(drop):
    if drop < 2:
        return "excellent"
    if drop < 5:
        return "good"
    if drop < 10:
        return "inaccuracy"
    if drop < 20:
        return "mistake"
    return "blunder"


def fmt_eval(cp, mate):
    if mate is not None:
        return f"M{mate}" if mate > 0 else f"-M{abs(mate)}"
    return f"{cp / 100:+.2f}"


# ------------------------------------------------------------------- app
class ReviewApp:
    def __init__(self, root):
        self.root = root
        root.title("Gambit")

        self.settings = load_settings()
        self.ui = UI_THEMES[self.settings["ui"]]

        self.game = chess.pgn.Game()
        self.node = self.game
        self.board = self.node.board()
        self.cache = {}                 # epd -> analysis
        self.queued = set()
        self.q = queue.PriorityQueue()
        self.counter = itertools.count()
        self.selected = None
        self.flipped = False
        self.pov = chess.WHITE          # whose point of view evals use
        self.dirty = False
        self.entries = []               # displayed line
        self.ply = 0
        self.muted = []

        try:
            self.engine = chess.engine.SimpleEngine.popen_uci(ENGINE_PATH)
            try:
                self.engine.configure({
                    "Threads": max(1, min(8, (os.cpu_count() or 2) - 1)),
                    "Hash": 512,
                })
            except Exception:
                pass
        except Exception as e:
            messagebox.showerror(
                "Engine not found",
                f"Could not start Stockfish at:\n{ENGINE_PATH}\n\n{e}\n\n"
                "Install it with: sudo apt install stockfish")
            raise SystemExit(1)

        self.build_ui()
        self.style_widget(self.root)
        threading.Thread(target=self.worker, daemon=True).start()
        self.game_loaded()
        self.poll()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Left>", lambda e: self.back())
        root.bind("<Right>", lambda e: self.forward())
        root.bind("<Home>", lambda e: self.goto(self.game))
        root.bind("<End>", lambda e: self.to_end())

    # ------------------------------------------------------------ UI build
    def build_ui(self):
        left = tk.Frame(self.root)
        left.pack(side=tk.LEFT, padx=8, pady=8, anchor="n")

        self.header_lbl = tk.Label(left, text="", anchor="w",
                                   font=("DejaVu Sans", 11, "bold"))
        self.header_lbl.pack(fill=tk.X)

        row = tk.Frame(left)
        row.pack()
        self.bar = tk.Canvas(row, width=26, height=8 * SQ,
                             highlightthickness=0)
        self.bar.pack(side=tk.LEFT, padx=(0, 6))
        self.canvas = tk.Canvas(row, width=8 * SQ, height=8 * SQ,
                                highlightthickness=0)
        self.canvas.pack(side=tk.LEFT)
        self.canvas.bind("<Button-1>", self.on_click)

        self.graph = tk.Canvas(left, width=GRAPH_W, height=GRAPH_H,
                               highlightthickness=0)
        self.graph.pack(pady=(6, 0))
        self.graph.bind("<Button-1>", self.on_graph_click)

        nav = tk.Frame(left)
        nav.pack(pady=4)
        for text, cmd in (("|<", lambda: self.goto(self.game)),
                          ("<", self.back), (">", self.forward),
                          (">|", self.to_end)):
            tk.Button(nav, text=text, width=4, command=cmd
                      ).pack(side=tk.LEFT, padx=2)

        right = tk.Frame(self.root)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=8)

        # --- view / appearance controls
        r1 = tk.Frame(right)
        r1.pack(fill=tk.X)
        tk.Label(r1, text="Eval from:").pack(side=tk.LEFT)
        self.pov_var = tk.StringVar()
        self.pov_menu = tk.OptionMenu(r1, self.pov_var, "")
        self.pov_menu.config(width=24)
        self.pov_menu.pack(side=tk.LEFT, padx=4)

        r2 = tk.Frame(right)
        r2.pack(fill=tk.X, pady=(4, 0))
        tk.Label(r2, text="Board:").pack(side=tk.LEFT)
        self.board_var = tk.StringVar(value=self.settings["board"])
        names = list(BOARD_THEMES) + ["Custom"]
        self.board_menu = tk.OptionMenu(r2, self.board_var, *names,
                                        command=self.on_board_theme)
        self.board_menu.config(width=11)
        self.board_menu.pack(side=tk.LEFT, padx=4)
        tk.Button(r2, text="Custom colors…", command=self.custom_colors
                  ).pack(side=tk.LEFT, padx=2)
        self.ui_btn = tk.Button(r2, command=self.toggle_ui)
        self.ui_btn.pack(side=tk.LEFT, padx=2)
        self.update_ui_btn()

        self.eval_lbl = tk.Label(right, text="", anchor="w",
                                 font=("DejaVu Sans", 18, "bold"))
        self.eval_lbl.pack(fill=tk.X, pady=(8, 0))
        self.turn_lbl = tk.Label(right, text="", anchor="w")
        self.turn_lbl.pack(fill=tk.X)
        self.status_lbl = tk.Label(right, text=" ", anchor="w",
                                   font=("DejaVu Sans", 13, "bold"))
        self.status_lbl.pack(fill=tk.X)

        tk.Label(right, text="Top engine lines (click to play)", anchor="w",
                 font=("DejaVu Sans", 10, "bold")).pack(fill=tk.X, pady=(6, 0))
        self.lines_box = tk.Listbox(right, height=MULTIPV, width=60,
                                    font=("DejaVu Sans Mono", 10),
                                    exportselection=False)
        self.lines_box.pack(fill=tk.X)
        self.lines_box.bind("<ButtonRelease-1>", self.on_line_click)

        tk.Label(right, text="Your lines from this position (click to switch)",
                 anchor="w", font=("DejaVu Sans", 10, "bold")
                 ).pack(fill=tk.X, pady=(8, 0))
        self.var_box = tk.Listbox(right, height=3, width=60,
                                  font=("DejaVu Sans Mono", 10),
                                  exportselection=False)
        self.var_box.pack(fill=tk.X)
        self.var_box.bind("<ButtonRelease-1>", self.on_var_click)

        tk.Label(right, text="Moves (click a row to jump)", anchor="w",
                 font=("DejaVu Sans", 10, "bold")).pack(fill=tk.X, pady=(8, 0))
        frame = tk.Frame(right)
        frame.pack(fill=tk.BOTH, expand=True)
        sb = tk.Scrollbar(frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.moves_box = tk.Listbox(frame, width=60, height=12,
                                    font=("DejaVu Sans Mono", 10),
                                    yscrollcommand=sb.set,
                                    exportselection=False)
        self.moves_box.pack(fill=tk.BOTH, expand=True)
        sb.config(command=self.moves_box.yview)
        self.moves_box.bind("<ButtonRelease-1>", self.on_move_row_click)

        self.avg_lbl = tk.Label(right, text="", anchor="w",
                                font=("DejaVu Sans", 11, "bold"))
        self.avg_lbl.pack(fill=tk.X, pady=(4, 0))
        self.prog_lbl = tk.Label(right, text="", anchor="w")
        self.prog_lbl.pack(fill=tk.X)
        self.muted.append(self.prog_lbl)

        b1 = tk.Frame(right)
        b1.pack(fill=tk.X, pady=(6, 0))
        for text, cmd in (("Load PGN file", self.load_pgn_file),
                          ("Paste PGN", self.paste_pgn),
                          ("Save PGN", self.save_pgn),
                          ("Load FEN", self.load_fen),
                          ("New", self.new_game)):
            tk.Button(b1, text=text, command=cmd).pack(side=tk.LEFT, padx=2)

        b2 = tk.Frame(right)
        b2.pack(fill=tk.X, pady=(4, 0))
        for text, cmd in (("Back to main game", self.to_mainline),
                          ("Play best", self.play_best),
                          ("Flip", self.flip),
                          ("Copy FEN", self.copy_fen)):
            tk.Button(b2, text=text, command=cmd).pack(side=tk.LEFT, padx=2)

        self.show_arrow = tk.BooleanVar(value=True)
        tk.Checkbutton(right, text="Show best-move arrow",
                       variable=self.show_arrow, command=self.draw
                       ).pack(anchor="w", pady=(4, 0))
        keys = tk.Label(right, text="Keys: Left/Right step, Home/End jump",
                        anchor="w")
        keys.pack(fill=tk.X)
        self.muted.append(keys)

    # ------------------------------------------------------------- theming
    def style_widget(self, w):
        t = self.ui
        cls = w.winfo_class()
        try:
            if cls in ("Frame", "Toplevel", "Tk"):
                w.configure(bg=t["bg"])
            elif cls == "Label":
                w.configure(bg=t["bg"],
                            fg=t["muted"] if w in self.muted else t["fg"])
            elif cls == "Listbox":
                w.configure(bg=t["panel"], fg=t["fg"],
                            selectbackground=t["sel"],
                            selectforeground=t["selfg"],
                            highlightthickness=0, relief="flat", bd=0)
            elif cls == "Button":
                w.configure(bg=t["btn"], fg=t["fg"],
                            activebackground=t["sel"],
                            activeforeground=t["selfg"],
                            highlightbackground=t["bg"], relief="flat",
                            bd=0, padx=8, pady=3)
            elif cls == "Checkbutton":
                w.configure(bg=t["bg"], fg=t["fg"],
                            activebackground=t["bg"],
                            activeforeground=t["fg"],
                            selectcolor=t["panel"],
                            highlightbackground=t["bg"])
            elif cls == "Menubutton":
                w.configure(bg=t["btn"], fg=t["fg"],
                            activebackground=t["sel"],
                            activeforeground=t["selfg"],
                            highlightbackground=t["bg"], relief="flat")
            elif cls == "Menu":
                w.configure(bg=t["panel"], fg=t["fg"],
                            activebackground=t["sel"],
                            activeforeground=t["selfg"], bd=0)
            elif cls == "Scrollbar":
                w.configure(bg=t["btn"], troughcolor=t["bg"],
                            activebackground=t["sel"],
                            highlightbackground=t["bg"])
            elif cls == "Canvas":
                w.configure(bg=t["graph_bg"] if w is self.graph else t["bg"])
            elif cls == "Text":
                w.configure(bg=t["panel"], fg=t["fg"],
                            insertbackground=t["fg"])
        except tk.TclError:
            pass
        for ch in w.winfo_children():
            self.style_widget(ch)

    def update_ui_btn(self):
        self.ui_btn.config(
            text="Light mode" if self.settings["ui"] == "dark"
            else "Dark mode")

    def toggle_ui(self):
        self.settings["ui"] = "light" if self.settings["ui"] == "dark" \
            else "dark"
        self.ui = UI_THEMES[self.settings["ui"]]
        save_settings(self.settings)
        self.style_widget(self.root)
        self.update_ui_btn()
        self.draw()
        self.refresh_panels()

    def board_colors(self):
        name = self.settings["board"]
        if name == "Custom":
            return tuple(self.settings["custom"])
        return BOARD_THEMES.get(name, BOARD_THEMES["Classic"])

    def on_board_theme(self, name):
        self.settings["board"] = name
        save_settings(self.settings)
        self.draw()

    def custom_colors(self):
        cur_l, cur_d = self.settings["custom"]
        light = colorchooser.askcolor(color=cur_l,
                                      title="Light squares")[1]
        if not light:
            return
        dark = colorchooser.askcolor(color=cur_d, title="Dark squares")[1]
        if not dark:
            return
        self.settings["custom"] = [light, dark]
        self.settings["board"] = "Custom"
        self.board_var.set("Custom")
        save_settings(self.settings)
        self.draw()

    # ------------------------------------------------------------- players
    def names(self):
        h = self.game.headers

        def nm(key, default):
            v = h.get(key, "?")
            return default if v in ("?", "") else v
        return nm("White", "White"), nm("Black", "Black")

    def player_name(self, color):
        w, b = self.names()
        return w if color == chess.WHITE else b

    @staticmethod
    def short(n, k=16):
        return n if len(n) <= k else n[:k - 1] + "…"

    def update_pov_menu(self):
        wn, bn = self.names()
        labels = {chess.WHITE: f"{self.short(wn, 24)} (White)",
                  chess.BLACK: f"{self.short(bn, 24)} (Black)"}
        menu = self.pov_menu["menu"]
        menu.delete(0, "end")
        for color in (chess.WHITE, chess.BLACK):
            menu.add_command(label=labels[color],
                             command=lambda c=color: self.set_pov(c))
        self.pov_var.set(labels[self.pov])

    def set_pov(self, color):
        self.pov = color
        self.flipped = (color == chess.BLACK)   # player at the bottom
        self.update_pov_menu()
        self.draw()
        self.refresh_panels()

    def pov_cp(self, cp):
        return cp if self.pov == chess.WHITE else -cp

    def pov_mate(self, m):
        if m is None:
            return None
        return m if self.pov == chess.WHITE else -m

    def fmt_pov(self, cp, mate):
        return fmt_eval(self.pov_cp(cp), self.pov_mate(mate))

    def game_loaded(self):
        """Call after self.game was replaced."""
        self.pov = chess.WHITE
        self.flipped = False
        self.update_pov_menu()
        self.goto(self.game)

    # ----------------------------------------------------------- analysis
    def request(self, board_or_epd, prio=1):
        k = board_or_epd if isinstance(board_or_epd, str) \
            else board_or_epd.epd()
        if k in self.cache:
            return
        if prio == 0 or k not in self.queued:
            self.queued.add(k)
            self.q.put((prio, next(self.counter), k))

    def request_line(self):
        board = self.game.board()
        self.request(board, 1)
        for e in self.entries:
            board.push(e["node"].move)
            self.request(board, 1)

    def worker(self):
        while True:
            _, _, k = self.q.get()
            if k is None:
                return
            if k not in self.cache:
                try:
                    self.cache[k] = self.analyse(k)
                except Exception:
                    return  # engine closed
            self.queued.discard(k)
            self.dirty = True

    def analyse(self, k):
        board = chess.Board(k)
        if board.is_game_over():
            if board.is_checkmate():
                cpw = -10000 if board.turn == chess.WHITE else 10000
            else:
                cpw = 0
            return {"cp": cpw, "mate": None, "lines": [],
                    "over": board.result()}
        infos = self.engine.analyse(
            board, chess.engine.Limit(time=THINK_TIME), multipv=MULTIPV)
        lines = []
        for inf in infos:
            pv = inf.get("pv", [])
            if not pv:
                continue
            sc = inf["score"].white()
            lines.append({
                "cp": sc.score(mate_score=10000),
                "mate": sc.mate(),
                "san": board.san(pv[0]),
                "uci": pv[0].uci(),
                "pv": board.variation_san(pv[:6]),
            })
        return {"cp": lines[0]["cp"], "mate": lines[0]["mate"],
                "lines": lines, "over": None}

    def poll(self):
        if self.dirty:
            self.dirty = False
            self.refresh_panels()
            self.draw()
        self.root.after(150, self.poll)

    # ------------------------------------------------------- line / stats
    def build_line(self):
        """Path root -> current node, then continue along first variations."""
        nodes = []
        n = self.node
        while n.parent is not None:
            nodes.append(n)
            n = n.parent
        nodes.reverse()
        ply = len(nodes)
        n = self.node
        while n.variations:
            n = n.variations[0]
            nodes.append(n)

        board = self.game.board()
        entries = []
        for nd in nodes:
            before = board.epd()
            mover = board.turn
            num = board.fullmove_number
            san = board.san(nd.move)
            board.push(nd.move)
            entries.append({"node": nd, "san": san, "mover": mover,
                            "num": num, "before": before,
                            "after": board.epd(), "uci": nd.move.uci()})
        return entries, ply

    def move_stats(self, m):
        a = self.cache.get(m["before"])
        b = self.cache.get(m["after"])
        if not a or not b:
            return None
        sign = 1 if m["mover"] == chess.WHITE else -1
        wb = win_pct(sign * a["cp"])
        wa = win_pct(sign * b["cp"])
        acc = move_accuracy(wb, wa)
        best_line = a["lines"][0] if a["lines"] else None
        tag = "best" if (best_line and best_line["uci"] == m["uci"]) \
            else classify(wb - wa)
        best = best_line["san"] if best_line else "-"
        return acc, tag, best

    # ----------------------------------------------------------- navigation
    def goto(self, node):
        self.node = node
        self.board = node.board()
        self.selected = None
        self.entries, self.ply = self.build_line()
        self.request(self.board, 0)
        self.request_line()
        self.draw()
        self.refresh_panels()

    def back(self):
        if self.node.parent is not None:
            self.goto(self.node.parent)

    def forward(self):
        if self.node.variations:
            self.goto(self.node.variations[0])

    def to_end(self):
        n = self.node
        while n.variations:
            n = n.variations[0]
        self.goto(n)

    def to_mainline(self):
        n = self.node
        while not n.is_mainline():
            n = n.parent
        self.goto(n)

    # -------------------------------------------------------------- drawing
    @staticmethod
    def sq_is_light(sq):
        return (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1

    def sq_xy(self, sq):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        if self.flipped:
            f, r = 7 - f, 7 - r
        return f * SQ, (7 - r) * SQ

    def sq_center(self, sq):
        x, y = self.sq_xy(sq)
        return x + SQ / 2, y + SQ / 2

    def draw(self):
        c = self.canvas
        c.delete("all")
        light_c, dark_c = self.board_colors()
        dark_board = lum(dark_c) < 120

        last = self.node.move if self.node.parent is not None else None
        in_check = self.board.is_check()
        mated = self.board.is_checkmate()
        king_sq = self.board.king(self.board.turn) if in_check else None

        targets = set()
        if self.selected is not None:
            targets = {m.to_square for m in self.board.legal_moves
                       if m.from_square == self.selected}

        for sq in chess.SQUARES:
            x, y = self.sq_xy(sq)
            color = light_c if self.sq_is_light(sq) else dark_c
            if last and sq in (last.from_square, last.to_square):
                color = blend(color, "#f5e663", 0.45)
            if sq == self.selected:
                color = blend(color, "#3fbf5f", 0.55)
            if sq == king_sq:
                color = "#a31515" if mated else "#e04a4a"
            c.create_rectangle(x, y, x + SQ, y + SQ, fill=color, outline="")

        # coordinates, coloured to contrast with their square
        for i in range(8):
            f = 7 - i if self.flipped else i
            r = 7 if self.flipped else 0
            sq = chess.square(f, r)
            col = dark_c if self.sq_is_light(sq) else light_c
            c.create_text(i * SQ + SQ - 8, 8 * SQ - 8, text="abcdefgh"[f],
                          font=("DejaVu Sans", 8), fill=col)
            r2 = i if self.flipped else 7 - i
            f2 = 7 if self.flipped else 0
            sq2 = chess.square(f2, r2)
            col2 = dark_c if self.sq_is_light(sq2) else light_c
            c.create_text(8, i * SQ + 10, text=str(r2 + 1),
                          font=("DejaVu Sans", 8), fill=col2)

        # pieces
        white_fill, white_line = "#f4f1ea", "#1c1c1c"
        black_fill = "#0d0d0d" if dark_board else "#161616"
        black_line = "#d9d2c3" if dark_board else None
        font = ("DejaVu Sans", int(SQ * 0.6))
        for sq, p in self.board.piece_map().items():
            cx, cy = self.sq_center(sq)
            g = GLYPH[p.symbol().upper()]
            if p.color == chess.WHITE:
                fill, line = white_fill, white_line
            else:
                fill, line = black_fill, black_line
            if line:
                for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5)):
                    c.create_text(cx + dx, cy + dy, text=g, font=font,
                                  fill=line)
            c.create_text(cx, cy, text=g, font=font, fill=fill)

        # legal move hints
        for sq in targets:
            cx, cy = self.sq_center(sq)
            if self.board.piece_at(sq):
                c.create_oval(cx - 30, cy - 30, cx + 30, cy + 30,
                              outline="#3fa34d", width=4)
            else:
                c.create_oval(cx - 9, cy - 9, cx + 9, cy + 9,
                              fill="#3fa34d", outline="")

        # best-move arrow
        res = self.cache.get(self.board.epd())
        if self.show_arrow.get() and res and res["lines"]:
            mv = chess.Move.from_uci(res["lines"][0]["uci"])
            x1, y1 = self.sq_center(mv.from_square)
            x2, y2 = self.sq_center(mv.to_square)
            c.create_line(x1, y1, x2, y2, fill="#1e90ff", width=8,
                          arrow=tk.LAST, arrowshape=(18, 20, 8),
                          stipple="gray75")

    def draw_graph(self):
        g = self.graph
        t = self.ui
        g.delete("all")
        n = len(self.entries)
        if n == 0:
            return
        epds = [self.game.board().epd()] + [e["after"] for e in self.entries]
        pts = []
        for i, k in enumerate(epds):
            r = self.cache.get(k)
            if r is None:
                continue
            x = 6 + i / n * (GRAPH_W - 12)
            y = GRAPH_H - win_pct(self.pov_cp(r["cp"])) / 100 * GRAPH_H
            pts.append((x, y))
        g.create_line(0, GRAPH_H / 2, GRAPH_W, GRAPH_H / 2, fill=t["graph_mid"])
        if len(pts) >= 2:
            g.create_line(*[v for p in pts for v in p],
                          fill=t["graph_line"], width=2)
        cx = 6 + self.ply / n * (GRAPH_W - 12)
        g.create_line(cx, 0, cx, GRAPH_H, fill="#1e90ff", width=2)

    def refresh_panels(self):
        t = self.ui
        res = self.cache.get(self.board.epd())
        pov_name = self.player_name(self.pov)
        H = 8 * SQ

        # eval bar: POV player's share at the bottom
        self.bar.delete("all")
        pov_fill = "#f2f2f2" if self.pov == chess.WHITE else "#1a1a1a"
        opp_fill = "#1a1a1a" if self.pov == chess.WHITE else "#f2f2f2"
        self.bar.create_rectangle(0, 0, 26, H, fill=opp_fill, outline="")
        if res is None:
            self.eval_lbl.config(text="Analysing…")
        else:
            h = win_pct(self.pov_cp(res["cp"])) / 100 * H
            self.bar.create_rectangle(0, H - h, 26, H, fill=pov_fill,
                                      outline="")
            if res["over"]:
                self.eval_lbl.config(text=f"Game over: {res['over']}")
            else:
                self.eval_lbl.config(
                    text=f"{self.fmt_pov(res['cp'], res['mate'])}  "
                         f"for {self.short(pov_name, 22)}")
        self.bar.create_rectangle(0, 0, 25, H - 1, outline="#777")

        turn_color = self.board.turn
        self.turn_lbl.config(
            text=f"{self.player_name(turn_color)} "
                 f"({'White' if turn_color else 'Black'}) to move")

        # check / mate banner
        b = self.board
        msg = " "
        if b.is_checkmate():
            msg = f"CHECKMATE – {self.player_name(not b.turn)} wins"
        elif b.is_stalemate():
            msg = "STALEMATE – draw"
        elif b.is_insufficient_material():
            msg = "DRAW – insufficient material"
        elif b.is_check():
            msg = f"CHECK – {self.player_name(b.turn)} is in check"
        self.status_lbl.config(text=msg, fg=t["alert"])

        wn, bn = self.names()
        h = self.game.headers
        if h.get("White", "?") != "?" or h.get("Black", "?") != "?":
            self.header_lbl.config(
                text=f"{self.short(wn, 22)} vs {self.short(bn, 22)}   "
                     f"{h.get('Result', '')}")
        else:
            self.header_lbl.config(text="Analysis board")

        # engine lines (from POV)
        self.lines_box.delete(0, tk.END)
        if res:
            for ln in res["lines"]:
                self.lines_box.insert(
                    tk.END,
                    f"{self.fmt_pov(ln['cp'], ln['mate']):>7}  {ln['pv']}")

        # your variations at this node
        self.var_box.delete(0, tk.END)
        if len(self.node.variations) > 1:
            for i, ch in enumerate(self.node.variations):
                tag = "main " if i == 0 else f"var {i}"
                self.var_box.insert(
                    tk.END, f"{tag:<7} {self.board.san(ch.move)}")

        # move list
        self.moves_box.delete(0, tk.END)
        totals = {chess.WHITE: [], chess.BLACK: []}
        for i, m in enumerate(self.entries):
            label = (f"{m['num']:>3}.  " if m["mover"] == chess.WHITE
                     else f"{m['num']:>3}... ")
            st = self.move_stats(m)
            if st:
                acc, tag, best = st
                totals[m["mover"]].append(acc)
                extra = "" if tag == "best" else f"  (best: {best})"
                self.moves_box.insert(
                    tk.END, f"{label}{m['san']:<8} {acc:5.1f}%  {tag}{extra}")
                self.moves_box.itemconfig(i, fg=t["tags"].get(tag, t["fg"]))
            else:
                self.moves_box.insert(tk.END, f"{label}{m['san']:<8}  …")
        if self.ply > 0:
            self.moves_box.selection_clear(0, tk.END)
            self.moves_box.selection_set(self.ply - 1)
            self.moves_box.see(self.ply - 1)

        def avg(lst):
            return f"{sum(lst) / len(lst):.1f}%" if lst else "-"
        self.avg_lbl.config(
            text=f"Accuracy  {self.short(wn)}: {avg(totals[chess.WHITE])}   "
                 f"{self.short(bn)}: {avg(totals[chess.BLACK])}")

        keys = [self.game.board().epd()] + [e["after"] for e in self.entries]
        done = sum(1 for k in keys if k in self.cache)
        self.prog_lbl.config(
            text="" if done == len(keys)
            else f"Engine review: {done}/{len(keys)} positions")
        self.draw_graph()

    # --------------------------------------------------------------- input
    def on_click(self, e):
        f, r = e.x // SQ, 7 - e.y // SQ
        if self.flipped:
            f, r = 7 - f, 7 - r
        if not (0 <= f < 8 and 0 <= r < 8):
            return
        sq = chess.square(f, r)
        if self.selected is not None:
            mv = self.find_move(self.selected, sq)
            if mv:
                self.play(mv)
                return
        p = self.board.piece_at(sq)
        self.selected = sq if (p and p.color == self.board.turn) else None
        self.draw()

    def find_move(self, frm, to):
        cands = [m for m in self.board.legal_moves
                 if m.from_square == frm and m.to_square == to]
        if not cands:
            return None
        if len(cands) > 1:
            ch = simpledialog.askstring(
                "Promotion", "Promote to (q/r/b/n):", initialvalue="q",
                parent=self.root) or "q"
            promo = {"q": chess.QUEEN, "r": chess.ROOK, "b": chess.BISHOP,
                     "n": chess.KNIGHT}.get(ch.lower()[:1], chess.QUEEN)
            for m in cands:
                if m.promotion == promo:
                    return m
        return cands[0]

    def play(self, mv):
        """Follow an existing branch if the move is already there,
        otherwise create a new variation."""
        for ch in self.node.variations:
            if ch.move == mv:
                self.goto(ch)
                self.announce()
                return
        self.goto(self.node.add_variation(mv))
        self.announce()

    def announce(self):
        """Popup when a move you play ends the game."""
        b = self.board
        title = msg = None
        if b.is_checkmate():
            title = "Checkmate"
            msg = f"Checkmate! {self.player_name(not b.turn)} wins."
        elif b.is_stalemate():
            title = "Stalemate"
            msg = "Stalemate – the game is a draw."
        elif b.is_insufficient_material():
            title = "Draw"
            msg = "Draw – insufficient material."
        if msg:
            self.root.after(80, lambda: messagebox.showinfo(title, msg))

    def on_line_click(self, _e):
        sel = self.lines_box.curselection()
        res = self.cache.get(self.board.epd())
        if sel and res and sel[0] < len(res["lines"]):
            self.play(chess.Move.from_uci(res["lines"][sel[0]]["uci"]))

    def on_var_click(self, _e):
        sel = self.var_box.curselection()
        if sel and sel[0] < len(self.node.variations):
            self.goto(self.node.variations[sel[0]])

    def on_move_row_click(self, _e):
        sel = self.moves_box.curselection()
        if sel and sel[0] < len(self.entries):
            self.goto(self.entries[sel[0]]["node"])

    def on_graph_click(self, e):
        n = len(self.entries)
        if n == 0:
            return
        idx = round((e.x - 6) / (GRAPH_W - 12) * n)
        idx = max(0, min(n, idx))
        self.goto(self.game if idx == 0 else self.entries[idx - 1]["node"])

    # ------------------------------------------------------------- buttons
    def play_best(self):
        res = self.cache.get(self.board.epd())
        if res and res["lines"]:
            self.play(chess.Move.from_uci(res["lines"][0]["uci"]))

    def flip(self):
        self.flipped = not self.flipped
        self.draw()

    def copy_fen(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.board.fen())

    def new_game(self):
        self.game = chess.pgn.Game()
        self.game_loaded()

    def load_fen(self):
        fen = simpledialog.askstring("Load FEN", "Paste a FEN:",
                                     parent=self.root)
        if not fen:
            return
        try:
            board = chess.Board(fen.strip())
        except ValueError:
            messagebox.showerror("Invalid FEN", "That FEN could not be read.")
            return
        self.game = chess.pgn.Game()
        self.game.setup(board)
        self.game_loaded()

    def load_pgn_file(self):
        path = filedialog.askopenfilename(
            title="Open PGN",
            filetypes=[("PGN files", "*.pgn"), ("All files", "*.*")])
        if path:
            with open(path, encoding="utf-8", errors="replace") as f:
                self.load_pgn_text(f.read())

    def paste_pgn(self):
        win = tk.Toplevel(self.root)
        win.title("Paste PGN")
        txt = tk.Text(win, width=80, height=22)
        txt.pack(padx=8, pady=8)
        txt.focus_set()

        def go():
            text = txt.get("1.0", tk.END)
            win.destroy()
            self.load_pgn_text(text)
        tk.Button(win, text="Load", command=go).pack(pady=(0, 8))
        self.style_widget(win)

    def load_pgn_text(self, text):
        game = chess.pgn.read_game(io.StringIO(text))
        if game is None:
            messagebox.showerror("PGN", "No game found in that PGN.")
            return
        if game.errors:
            messagebox.showwarning(
                "PGN", "Some moves could not be read; the game was loaded "
                       "up to the first problem.")
        self.game = game
        self.game_loaded()

    def save_pgn(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".pgn",
            filetypes=[("PGN files", "*.pgn")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                print(self.game, file=f, end="\n\n")

    def on_close(self):
        try:
            self.q.put((-1, 0, None))
            self.engine.close()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    ReviewApp(root)
    root.mainloop()
