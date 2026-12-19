"""Run one analysis in a child process.

The dashboard starts this module once per run with an environment that holds
only that client's API key, and passes the job as JSON on stdin. The last line
written to stdout is a JSON result the dashboard reads back. Running each job in
its own process keeps clients' keys apart and lets a stuck run be killed.
"""

from __future__ import annotations

import json
import sys
import traceback

RESULT_PREFIX = "TA_WEB_RESULT "


def _emit(payload: dict) -> None:
    sys.stdout.write(RESULT_PREFIX + json.dumps(payload) + "\n")
    sys.stdout.flush()


def run(job: dict) -> dict:
    from tradingagents.default_config import build_default_config
    from tradingagents.graph.trading_graph import TradingAgentsGraph

    config = build_default_config()
    config.update(
        llm_provider=job["provider"],
        # Each provider's own official endpoint, for both model tiers.
        backend_url=None,
        deep_think_provider=None,
        quick_think_provider=None,
        deep_think_backend_url=None,
        quick_think_backend_url=None,
        deep_think_llm=job["deep_model"],
        quick_think_llm=job["quick_model"],
        results_dir=job["results_dir"],
        data_cache_dir=job["cache_dir"],
        memory_log_path=job["memory_log_path"],
        checkpoint_enabled=False,
    )
    graph = TradingAgentsGraph(debug=False, config=config)
    final_state, decision = graph.propagate(
        job["ticker"], job["trade_date"], asset_type=job["asset_type"]
    )
    # Plain reports only: the dashboard renders them in the install's own branding.
    graph.save_reports(final_state, job["ticker"], save_path=job["report_dir"], html=False)
    return {"ok": True, "decision": str(decision)}


def main() -> int:
    try:
        job = json.loads(sys.stdin.read())
        _emit(run(job))
        return 0
    except Exception as exc:  # noqa: BLE001 - every failure must reach the dashboard
        traceback.print_exc(file=sys.stderr)
        _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:2000]})
        return 1


if __name__ == "__main__":
    sys.exit(main())
