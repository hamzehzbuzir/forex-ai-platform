from __future__ import annotations

import argparse
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.shadow.trend_momentum_v15 import ShadowModeRunner


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run ForexAI Trend Momentum Shadow + Risk Mode V1.7."
    )
    parser.add_argument("--poll-seconds", type=int, default=20)
    args = parser.parse_args()
    ShadowModeRunner(poll_seconds=args.poll_seconds).run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
