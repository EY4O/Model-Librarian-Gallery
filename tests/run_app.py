"""The whole Gallery as a program for a test, "in your browser" but opening none: run_app.py FOLDER [the Gallery's arguments].
Each start adds a line to FOLDER/starts.txt (its process id and address). One it starts itself (a restart) is run this way too;
what it would say or ask in a box is printed."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from mlgallery import __main__ as app, libraries  # noqa: E402


def opened(url):
    with open(os.path.join(sys.argv[1], "starts.txt"), "a", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {url}\n")


app.webbrowser.open = opened
app._message = lambda text: print("SAID", text, flush=True)
app._ask = lambda text: print("ASKED", text, flush=True) or False
libraries.launch_command = lambda target, browser=False: ([sys.executable, os.path.abspath(__file__), sys.argv[1], *target, "--browser"], os.path.dirname(HERE))
if __name__ == "__main__":
    sys.exit(app.main(sys.argv[2:]))
