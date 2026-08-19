"""Curses TUI toolkit for the Gentui installer.

Designed to work on the Gentoo minimal ISO console (TERM=linux, 8 colors,
80x25 minimum) while looking better on a 256-color terminal emulator.
"""
from __future__ import annotations

import curses
import textwrap
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

MIN_COLS, MIN_LINES = 78, 22

# ---------------------------------------------------------------- theme ----
C_NORMAL = 1
C_TITLE = 2
C_SEL = 3
C_DIM = 4
C_ACCENT = 5
C_OK = 6
C_WARN = 7
C_ERR = 8
C_BAR = 9
C_BADGE_BIN = 10
C_BADGE_SRC = 11


def init_colors() -> None:
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:  # pragma: no cover
        bg = curses.COLOR_BLACK
    hi = curses.COLOR_CYAN
    if curses.COLORS >= 256:
        hi = 39
    curses.init_pair(C_NORMAL, curses.COLOR_WHITE, bg)
    curses.init_pair(C_TITLE, hi, bg)
    curses.init_pair(C_SEL, curses.COLOR_BLACK, hi)
    # On an 8-colour console (which is what the ISO boots into) blue on black
    # is close to unreadable, so plain white carries the secondary text and the
    # hierarchy comes from the cyan headings and the highlighted row instead.
    curses.init_pair(C_DIM, curses.COLOR_WHITE if curses.COLORS < 256 else 245, bg)
    curses.init_pair(C_ACCENT, curses.COLOR_MAGENTA, bg)
    curses.init_pair(C_OK, curses.COLOR_GREEN, bg)
    curses.init_pair(C_WARN, curses.COLOR_YELLOW, bg)
    curses.init_pair(C_ERR, curses.COLOR_RED, bg)
    curses.init_pair(C_BAR, curses.COLOR_BLACK, curses.COLOR_WHITE)
    curses.init_pair(C_BADGE_BIN, curses.COLOR_GREEN, bg)
    curses.init_pair(C_BADGE_SRC, curses.COLOR_YELLOW, bg)


def cp(n: int) -> int:
    return curses.color_pair(n)


class Abort(Exception):
    """Raised when the user backs out of a screen."""


class QuitInstaller(Exception):
    """Raised when the user asks to leave the installer entirely."""


# --------------------------------------------------------------- items -----
@dataclass
class Item:
    """One selectable row."""

    key: str
    label: str
    desc: str = ""
    badge: str = ""          # e.g. "binary" / "source"
    enabled: bool = True
    selected: bool = False
    value: object = None
    is_header: bool = False


def header_item(text: str) -> Item:
    return Item(key="", label=text, is_header=True, enabled=False)


# ------------------------------------------------------------------ ui -----
class UI:
    """Owns the curses screen and draws all the standard chrome."""

    def __init__(self, stdscr):
        self.s = stdscr
        self.title = "Gentui — Gentoo Installer"
        self.subtitle = ""
        curses.curs_set(0)
        self.s.keypad(True)
        init_colors()
        try:
            curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON4_PRESSED)
        except curses.error:
            pass

    # -- geometry
    @property
    def size(self) -> tuple[int, int]:
        h, w = self.s.getmaxyx()
        return h, w

    def too_small(self) -> bool:
        h, w = self.size
        return h < MIN_LINES or w < MIN_COLS

    def _addstr(self, y: int, x: int, text: str, attr: int = 0) -> None:
        h, w = self.size
        if y < 0 or y >= h or x >= w:
            return
        text = text[: max(0, w - x - 1)]
        try:
            self.s.addstr(y, x, text, attr)
        except curses.error:
            pass

    # -- chrome
    def draw_frame(self, hint: str = "") -> tuple[int, int, int, int]:
        """Draw header/footer, return the content box (top,left,height,width)."""
        self.s.erase()
        h, w = self.size
        bar = " " * w
        self._addstr(0, 0, bar, cp(C_BAR) | curses.A_BOLD)
        self._addstr(0, 2, self.title, cp(C_BAR) | curses.A_BOLD)
        if self.subtitle:
            right = self.subtitle[: max(0, w - len(self.title) - 8)]
            self._addstr(0, max(2, w - len(right) - 2), right, cp(C_BAR))
        self._addstr(h - 1, 0, bar, cp(C_BAR))
        self._addstr(h - 1, 2, hint, cp(C_BAR))
        return 2, 3, h - 4, w - 6

    def message_line(self, y: int, text: str, color: int = C_NORMAL, bold=False) -> None:
        attr = cp(color) | (curses.A_BOLD if bold else 0)
        self._addstr(y, 3, text, attr)

    def wrap(self, text: str, width: int) -> list[str]:
        out: list[str] = []
        for para in text.split("\n"):
            out.extend(textwrap.wrap(para, width) or [""])
        return out

    def refresh(self) -> None:
        self.s.refresh()

    def getch(self) -> int:
        ch = self.s.getch()
        if ch == curses.KEY_RESIZE:
            # Keep curses' idea of the screen in step with the real terminal,
            # otherwise rows outside the old size are never repainted.
            try:
                curses.update_lines_cols()
            except (curses.error, AttributeError):
                pass
            self.s.clear()
        return ch

    # -- guard for tiny terminals
    def ensure_size(self) -> None:
        while self.too_small():
            self.s.erase()
            h, w = self.size
            self._addstr(0, 0, "Terminal too small", cp(C_ERR) | curses.A_BOLD)
            self._addstr(2, 0, f"Need {MIN_COLS}x{MIN_LINES}, have {w}x{h}.")
            self._addstr(3, 0, "Resize, or press q to quit.")
            self.s.refresh()
            ch = self.s.getch()
            if ch in (ord("q"), ord("Q")):
                raise QuitInstaller()


# ------------------------------------------------------------- widgets -----
class ListView:
    """Scrolling list with optional multi-select, badges and descriptions."""

    def __init__(
        self,
        ui: UI,
        items: Sequence[Item],
        *,
        multi: bool = False,
        title: str = "",
        help_text: str = "",
        allow_back: bool = True,
        initial: int = 0,
    ):
        self.ui = ui
        self.items = list(items)
        self.multi = multi
        self.title = title
        self.help_text = help_text
        self.allow_back = allow_back
        self.idx = self._first_selectable(initial)
        self.top = 0
        self.filter = ""

    def _first_selectable(self, start: int) -> int:
        n = len(self.items)
        if not n:
            return 0
        for i in list(range(start, n)) + list(range(0, start)):
            if self.items[i].enabled and not self.items[i].is_header:
                return i
        return 0

    def _visible(self) -> list[int]:
        if not self.filter:
            return list(range(len(self.items)))
        f = self.filter.lower()
        out = []
        for i, it in enumerate(self.items):
            if it.is_header:
                continue
            if f in it.label.lower() or f in it.desc.lower():
                out.append(i)
        return out

    def _move(self, delta: int) -> None:
        vis = self._visible()
        if not vis:
            return
        sel = [i for i in vis if self.items[i].enabled and not self.items[i].is_header]
        if not sel:
            return
        if self.idx not in sel:
            self.idx = sel[0]
            return
        pos = sel.index(self.idx)
        self.idx = sel[(pos + delta) % len(sel)]

    def run(self) -> Item | list[Item]:
        while True:
            self.ui.ensure_size()
            hint = "↑↓ move  •  "
            hint += "space toggle  •  enter confirm" if self.multi else "enter select"
            hint += "  •  / search"
            if self.allow_back:
                hint += "  •  esc back"
            top, left, height, width = self.ui.draw_frame(hint)

            y = top
            if self.title:
                self.ui._addstr(y, left, self.title, cp(C_TITLE) | curses.A_BOLD)
                y += 1
            if self.help_text:
                for ln in self.ui.wrap(self.help_text, width)[:6]:
                    self.ui._addstr(y, left, ln, cp(C_DIM))
                    y += 1
            y += 1

            list_top = y
            # always keep one row free for the "n of m" scroll indicator so it
            # cannot land on top of the last visible entry
            avail = top + height - list_top - 1 - (2 if self.filter else 0)
            vis = self._visible()

            if self.idx in vis:
                pos = vis.index(self.idx)
                if pos < self.top:
                    self.top = pos
                elif pos >= self.top + avail:
                    self.top = pos - avail + 1
            self.top = max(0, min(self.top, max(0, len(vis) - avail)))

            window = vis[self.top : self.top + avail]
            for row, i in enumerate(window):
                it = self.items[i]
                yy = list_top + row
                if it.is_header:
                    self.ui._addstr(yy, left, it.label.upper(), cp(C_ACCENT) | curses.A_BOLD)
                    continue
                is_cur = i == self.idx
                mark = ""
                if self.multi:
                    mark = "[x] " if it.selected else "[ ] "
                text = f" {mark}{it.label}"
                attr = cp(C_SEL) if is_cur else cp(C_NORMAL)
                if not it.enabled:
                    attr = cp(C_DIM)
                pad = width - len(text)
                self.ui._addstr(yy, left, text + " " * max(0, pad), attr)
                # badge + description on the right
                extra = ""
                if it.badge:
                    extra = f"[{it.badge}]"
                if it.desc:
                    room = width - len(text) - len(extra) - 3
                    if room > 8:
                        extra = (it.desc[: room - 1] + " " + extra).strip()
                if extra:
                    bcol = C_DIM
                    if it.badge == "binary":
                        bcol = C_BADGE_BIN
                    elif it.badge in ("source", "compiles"):
                        bcol = C_BADGE_SRC
                    bx = left + width - len(extra) - 1
                    self.ui._addstr(yy, bx, extra, cp(C_SEL) if is_cur else cp(bcol))

            if len(vis) > avail:
                self.ui._addstr(
                    top + height - 1, left,
                    f"— {self.top + 1}-{min(self.top + avail, len(vis))} of {len(vis)} —",
                    cp(C_DIM),
                )
            if self.filter:
                self.ui._addstr(top + height, left, f"search: {self.filter}_", cp(C_WARN))

            self.ui.refresh()
            ch = self.ui.getch()

            if ch in (curses.KEY_UP, ord("k")):
                self._move(-1)
            elif ch in (curses.KEY_DOWN, ord("j")):
                self._move(1)
            elif ch == curses.KEY_NPAGE:
                for _ in range(5):
                    self._move(1)
            elif ch == curses.KEY_PPAGE:
                for _ in range(5):
                    self._move(-1)
            elif ch == curses.KEY_HOME:
                self.idx = self._first_selectable(0)
            elif ch == ord("/"):
                self.filter = self._prompt_filter()
                self._move(0)
                if self.filter:
                    v = self._visible()
                    if v:
                        self.idx = self._first_selectable(v[0])
            elif ch == 27:  # esc
                if self.filter:
                    self.filter = ""
                elif self.allow_back:
                    raise Abort()
            elif ch == ord(" ") and self.multi:
                it = self.items[self.idx]
                if it.enabled and not it.is_header:
                    it.selected = not it.selected
            elif ch in (curses.KEY_ENTER, 10, 13):
                if self.multi:
                    return [i for i in self.items if i.selected and not i.is_header]
                it = self.items[self.idx]
                if it.enabled and not it.is_header:
                    return it
            elif ch == curses.KEY_RESIZE:
                continue

    def _prompt_filter(self) -> str:
        buf = self.filter
        while True:
            h, w = self.ui.size
            self.ui._addstr(h - 2, 3, " " * (w - 6))
            self.ui._addstr(h - 2, 3, f"search: {buf}_", cp(C_WARN))
            self.ui.refresh()
            ch = self.ui.getch()
            if ch in (curses.KEY_ENTER, 10, 13):
                return buf
            if ch == 27:
                return ""
            if ch in (curses.KEY_BACKSPACE, 127, 8):
                buf = buf[:-1]
            elif 32 <= ch < 127:
                buf += chr(ch)


def select(ui: UI, title: str, items: Sequence[Item], *, help_text: str = "",
           allow_back: bool = True, initial: int = 0) -> Item:
    return ListView(ui, items, title=title, help_text=help_text,
                    allow_back=allow_back, initial=initial).run()


def multiselect(ui: UI, title: str, items: Sequence[Item], *,
                help_text: str = "", allow_back: bool = True) -> list[Item]:
    return ListView(ui, items, multi=True, title=title, help_text=help_text,
                    allow_back=allow_back).run()


# ---------------------------------------------------------- text input -----
def text_input(ui: UI, title: str, *, help_text: str = "", default: str = "",
               password: bool = False, allow_empty: bool = False,
               validate: Callable[[str], str | None] | None = None,
               allow_back: bool = True) -> str:
    """Single-line input. `validate` returns an error string or None."""
    buf = default
    err = ""
    curses.curs_set(1)
    try:
        while True:
            ui.ensure_size()
            hint = "enter confirm" + ("  •  esc back" if allow_back else "")
            top, left, height, width = ui.draw_frame(hint)
            y = top
            ui._addstr(y, left, title, cp(C_TITLE) | curses.A_BOLD)
            y += 2
            if help_text:
                for ln in ui.wrap(help_text, width):
                    ui._addstr(y, left, ln, cp(C_DIM))
                    y += 1
                y += 1
            shown = ("*" * len(buf)) if password else buf
            field_w = width - 4
            view = shown[-field_w:] if len(shown) > field_w else shown
            ui._addstr(y, left, "> " + view + " " * (field_w - len(view)), cp(C_NORMAL) | curses.A_UNDERLINE)
            cur_x = left + 2 + len(view)
            if err:
                ui._addstr(y + 2, left, err, cp(C_ERR) | curses.A_BOLD)
            try:
                ui.s.move(y, min(cur_x, ui.size[1] - 1))
            except curses.error:
                pass
            ui.refresh()
            ch = ui.getch()
            if ch in (curses.KEY_ENTER, 10, 13):
                if not buf and not allow_empty:
                    err = "This cannot be empty."
                    continue
                if validate:
                    e = validate(buf)
                    if e:
                        err = e
                        continue
                return buf
            if ch == 27 and allow_back:
                raise Abort()
            if ch in (curses.KEY_BACKSPACE, 127, 8):
                buf = buf[:-1]
                err = ""
            elif ch == 21:  # ctrl-u
                buf = ""
            elif 32 <= ch < 127:
                buf += chr(ch)
                err = ""
    finally:
        curses.curs_set(0)


def password_input(ui: UI, title: str, *, help_text: str = "",
                   min_len: int = 1, allow_back: bool = True) -> str:
    """Prompt twice and require a match."""
    while True:
        p1 = text_input(ui, title, help_text=help_text, password=True,
                        allow_back=allow_back,
                        validate=lambda s: None if len(s) >= min_len
                        else f"Must be at least {min_len} characters.")
        p2 = text_input(ui, "Confirm " + title[0].lower() + title[1:],
                        help_text="Type the same thing again.", password=True,
                        allow_back=allow_back)
        if p1 == p2:
            return p1
        message(ui, "Passwords did not match", "Please try again.", color=C_ERR)


# ------------------------------------------------------------- dialogs -----
def message(ui: UI, title: str, body: str = "", *, color: int = C_NORMAL) -> None:
    while True:
        ui.ensure_size()
        top, left, height, width = ui.draw_frame("press any key to continue")
        ui._addstr(top, left, title, cp(color) | curses.A_BOLD)
        y = top + 2
        for ln in ui.wrap(body, width):
            ui._addstr(y, left, ln, cp(C_NORMAL))
            y += 1
        ui.refresh()
        ch = ui.getch()
        if ch != curses.KEY_RESIZE:
            return


def confirm(ui: UI, title: str, body: str = "", *, default_yes: bool = False,
            danger: bool = False, yes_label: str = "Yes", no_label: str = "No") -> bool:
    yes = default_yes
    while True:
        ui.ensure_size()
        top, left, height, width = ui.draw_frame("←→ choose  •  enter confirm  •  esc cancel")
        ui._addstr(top, left, title, cp(C_ERR if danger else C_TITLE) | curses.A_BOLD)
        y = top + 2
        for ln in ui.wrap(body, width):
            ui._addstr(y, left, ln, cp(C_WARN if danger else C_NORMAL))
            y += 1
        y += 1
        for i, (lbl, val) in enumerate(((no_label, False), (yes_label, True))):
            attr = cp(C_SEL) if val == yes else cp(C_NORMAL)
            ui._addstr(y, left + i * 16, f"  {lbl}  ", attr)
        ui.refresh()
        ch = ui.getch()
        if ch in (curses.KEY_LEFT, curses.KEY_RIGHT, ord("\t"), ord("h"), ord("l")):
            yes = not yes
        elif ch in (curses.KEY_ENTER, 10, 13):
            return yes
        elif ch in (ord("y"), ord("Y")):
            return True
        elif ch in (ord("n"), ord("N"), 27):
            return False


# ------------------------------------------------------- progress view -----
class Progress:
    """Full-screen progress: step list on top, scrolling log below."""

    def __init__(self, ui: UI, steps: Sequence[str], *, auto_draw: bool = True):
        import threading
        self.ui = ui
        # When the install runs on a worker thread the UI thread owns every
        # curses call; the worker only mutates state and flips `dirty`.
        self.auto_draw = auto_draw
        self.dirty = True
        self.lock = threading.Lock()
        self.steps = list(steps)
        self.state = ["pending"] * len(self.steps)
        self.current = -1
        self.log: list[str] = []
        self.detail = ""
        self.pct = 0.0
        self.max_log = 500
        self.started = __import__("time").time()

    def start(self, i: int) -> None:
        with self.lock:
            self.current = i
            if 0 <= i < len(self.state):
                self.state[i] = "running"
            self.dirty = True
        self._maybe_draw()

    def finish(self, i: int, ok: bool = True) -> None:
        with self.lock:
            if 0 <= i < len(self.state):
                self.state[i] = "done" if ok else "failed"
            self.dirty = True
        self._maybe_draw()

    def _maybe_draw(self) -> None:
        if self.auto_draw:
            self.draw()

    def render_if_dirty(self) -> None:
        """Called from the UI thread only."""
        with self.lock:
            if not self.dirty:
                return
            self.dirty = False
        self.draw()

    EMERGE_RE = __import__("re").compile(
        r">>>\s+(Emerging|Installing|Compiling)\s+(?:binary\s+)?"
        r"\(?(\d+)?\s*(?:of)?\s*(\d+)?\)?\s*(\S+)?")

    def write(self, line: str) -> None:
        with self.lock:
            for ln in line.rstrip("\n").split("\n"):
                self.log.append(ln)
                m = self.EMERGE_RE.search(ln)
                if m:
                    verb, cur, total, pkg = m.groups()
                    if pkg and cur and total:
                        self.detail = f"{verb} {cur}/{total}: {pkg}"
                    elif pkg:
                        self.detail = f"{verb} {pkg}"
            if len(self.log) > self.max_log:
                self.log = self.log[-self.max_log :]
            self.dirty = True
        self._maybe_draw()

    def set_detail(self, text: str, pct: float | None = None) -> None:
        with self.lock:
            self.detail = text
            if pct is not None:
                self.pct = max(0.0, min(1.0, pct))
            self.dirty = True
        self._maybe_draw()

    def draw(self) -> None:
        try:
            self._draw()
        except curses.error:
            pass

    def _draw(self) -> None:
        ui = self.ui
        top, left, height, width = ui.draw_frame(
            "installing  •  F2 or Ctrl-T for a shell  •  Alt-F2 for a real TTY")
        y = top
        done = sum(1 for s in self.state if s == "done")
        overall = done / max(1, len(self.steps))

        # progress bar
        barw = width - 8
        filled = int(barw * overall)
        ui._addstr(y, left, "[" + "#" * filled + "-" * (barw - filled) + "]", cp(C_TITLE))
        ui._addstr(y, left + barw + 3, f"{int(overall * 100):3d}%", cp(C_TITLE) | curses.A_BOLD)
        y += 1
        import time as _t
        el = int(_t.time() - self.started)
        ui._addstr(y, left, f"elapsed {el // 60}m {el % 60:02d}s", cp(C_DIM))
        y += 2

        # step list (compact: show a window around current)
        n_show = min(len(self.steps), max(4, (height - 6) // 2))
        start = max(0, min(self.current - n_show // 2, len(self.steps) - n_show))
        for i in range(start, min(len(self.steps), start + n_show)):
            st = self.state[i]
            glyph, col = {
                "pending": ("  ", C_DIM),
                "running": ("> ", C_WARN),
                "done": ("ok", C_OK),
                "failed": ("!!", C_ERR),
            }[st]
            attr = cp(col) | (curses.A_BOLD if st in ("running", "failed") else 0)
            ui._addstr(y, left, f"{glyph} {self.steps[i]}", attr)
            y += 1

        if self.detail:
            y += 1
            ui._addstr(y, left, self.detail[: width - 1], cp(C_ACCENT))
            y += 1

        # log pane
        y += 1
        if y < top + height - 1:
            ui._addstr(y, left, "─" * width, cp(C_DIM))
            y += 1
            room = top + height - y
            for ln in self.log[-room:]:
                ui._addstr(y, left, ln[: width - 1], cp(C_DIM))
                y += 1
        ui.refresh()
