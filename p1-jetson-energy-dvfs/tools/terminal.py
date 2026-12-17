"""Small ANSI screen with single-key input on Windows and POSIX terminals."""
from contextlib import contextmanager
import os
import shutil
import sys
import time


def paint(lines):
    width, height = shutil.get_terminal_size((90, 28))
    if width < 74 or height < 19:
        lines = ["Enlarge terminal to 74 x 19 or more. Q quits."]
    out = []
    for i, line in enumerate(lines[:height]):
        color = "1;96" if i == 0 else "1;93" if line.startswith("!") else "96" if line.startswith(">") else "0"
        out.append(f"\033[{i+1};1H\033[2K\033[{color}m{line[:width-1]}\033[0m")
    sys.stdout.write("".join(out) + "\033[J")
    sys.stdout.flush()


@contextmanager
def screen():
    if os.name == "nt":
        import msvcrt
        os.system("")  # enable virtual terminal processing in the console

        def key(delay):
            until = time.monotonic() + delay
            while not msvcrt.kbhit():
                if time.monotonic() >= until:
                    return ""
                time.sleep(0.01)
            return msvcrt.getwch().lower()
    else:
        import select
        import termios
        import tty
        saved = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())

        def key(delay):
            return os.read(sys.stdin.fileno(), 1).decode("ascii", "ignore").lower() if select.select([sys.stdin], [], [], delay)[0] else ""
    try:
        print("\033[?1049h\033[?25l\033[2J", end="", flush=True)
        yield key
    finally:
        if os.name != "nt":
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, saved)
        print("\033[0m\033[?25h\033[?1049l", end="", flush=True)
