"""Play the trained bot heads-up in the browser.

    .venv/bin/python play.py                # then open http://127.0.0.1:8777
    .venv/bin/python play.py --stand-in     # a simple random bot instead of the trained one
    .venv/bin/python play.py --no-explain   # never show the bot's reasons or folded cards

The trained bot needs data/buckets.bin (build_buckets.py) and the strategies of
data/depths (train_depths.py), one for each stack size. `--stand-in` needs neither, and
is there to try the page without them.
Every finished hand is saved in data/hands.db.
"""

import argparse
import logging
import os

import uvicorn

from table.server import create_app
from table.store import Store

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1",
                        help="0.0.0.0 lets other computers on the network join")
    parser.add_argument("--port", type=int, default=8777)
    parser.add_argument("--strategies", default=os.path.join(DATA, "depths"),
                        help="the folder of trained strategies, one for each stack size")
    parser.add_argument("--no-explain", action="store_true",
                        help="hide the bot's reasons, and its cards when it did not show them")
    parser.add_argument("--stand-in", action="store_true",
                        help="play a simple bot that calls half the time and otherwise acts at random")
    parser.add_argument("--db", default=os.path.join(DATA, "hands.db"), help="where the hands are saved")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.stand_in:
        from table.stand_in import StandIn
        print("Playing the stand-in bot, not the trained one.")
        trained = StandIn()
    else:
        from table.bot import Trained
        print(f"Loading the bot: the hand groups (388 MB) and the strategies of {args.strategies}. "
              "This takes a moment.", flush=True)
        trained = Trained(buckets=os.path.join(DATA, "buckets.bin"), strategies=args.strategies)
        print("It has a strategy for stacks of " + ", ".join(str(stack) for stack in trained.depths) + " chips.")

    app = create_app(trained, Store(args.db), explain=not args.no_explain)
    host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    print(f"\nOpen http://{host}:{args.port} in a browser. Ctrl+C stops the server.\n", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
