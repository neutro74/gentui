"""Drive the gentui TUI inside a pty and render the screen with pyte."""
import os, pty, select, sys, time
import pyte

COLS, ROWS = 100, 30

class Session:
    def __init__(self, argv, env=None, cols=COLS, rows=ROWS):
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        e = os.environ.copy()
        e.update({"TERM": "xterm-256color", "LINES": str(rows), "COLUMNS": str(cols)})
        if env: e.update(env)
        import fcntl, termios, struct
        # Size the pty BEFORE the child starts, otherwise ncurses initialises
        # against the default 24x80 and never repaints the extra rows.
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        pid = os.fork()
        if pid == 0:
            os.close(master)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0); os.dup2(slave, 1); os.dup2(slave, 2)
            if slave > 2: os.close(slave)
            os.execvpe(argv[0], argv, e)
        os.close(slave)
        self.pid, self.fd = pid, master

    def pump(self, timeout=0.6):
        end = time.time() + timeout
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    break
                if not data: break
                self.stream.feed(data)
                end = time.time() + 0.35
        return self

    def send(self, keys, delay=0.45):
        os.write(self.fd, keys.encode() if isinstance(keys, str) else keys)
        time.sleep(0.12)
        self.pump(delay)
        return self

    def text(self):
        return "\n".join(line.rstrip() for line in self.screen.display)

    def show(self, title=""):
        w = self.screen.columns
        print("+" + "-"*w + "+" + (f"  {title}" if title else ""))
        for line in self.screen.display:
            print("|" + line.rstrip().ljust(w) + "|")
        print("+" + "-"*w + "+")
        return self

    def close(self):
        try:
            os.close(self.fd); os.waitpid(self.pid, os.WNOHANG)
        except OSError: pass

# application-cursor mode (what ncurses enables via smkx)
UP, DOWN, ENTER, ESC = "\x1bOA", "\x1bOB", "\r", "\x1b"
UP_NORM, DOWN_NORM = "\x1b[A", "\x1b[B"


def selected_row(session):
    """Return (index, text) of the row drawn with a non-default background."""
    sc = session.screen
    for y in range(sc.lines):
        row = sc.buffer[y]
        bgs = [row[x].bg for x in range(sc.columns)]
        nondefault = [b for b in bgs if b != "default"]
        if len(nondefault) > 20:   # a highlighted full-width row
            text = "".join(row[x].data for x in range(sc.columns)).rstrip()
            if text.strip() and y > 0 and y < sc.lines - 1:
                return y, text
    return None, None
