"""`hc check` (F089): each routed model's image support and latency, with slow-model warnings.

It sends one short fixed request and one model-info request per routed model job (it says where first),
never a task, screen text or screenshot. Results go to the check cache that `hc run` reads at start.
Exit codes: 0 done, 2 bad args, 9 routing config, 130 interrupted (nothing is cached then).
"""

import asyncio
import sys

from hc.core.clock import SystemClock
from hc.session import observe_once
from hc.session.check_once import CheckConfig, check_models

USAGE = "usage: hc check   (probes each routed model once: image support and latency)"
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


def default_config() -> CheckConfig:
    return CheckConfig(clock=SystemClock(), out=lambda s: print(s, flush=True),
                       err=lambda s: print(s, file=sys.stderr, flush=True),
                       timing_dir=observe_once.default_timing_dir())  # fmt: skip


def run_check(cfg: CheckConfig) -> int:
    try:
        return asyncio.run(check_models(cfg))
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED


def check_main(args: list[str]) -> int:
    if args:
        print(USAGE, file=sys.stderr)
        return EXIT_USAGE
    return run_check(default_config())
