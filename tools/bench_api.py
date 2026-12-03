"""Run a bounded, authenticated API load probe against a local stack."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--path", default="/api/alerts", choices=("/api/alerts", "/api/orders", "/api/analytics"))
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    parsed = urlparse(args.base_url)
    if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        parser.error("only a local HTTP base URL is accepted; use a dedicated approved load tool for remote targets")
    if not 1 <= args.requests <= 100_000 or not 1 <= args.concurrency <= 500:
        parser.error("requests must be 1..100000 and concurrency 1..500")
    token = os.getenv("COMMERCE_BENCH_TOKEN")
    if not token:
        parser.error("set COMMERCE_BENCH_TOKEN to a demo bearer token; it is never printed")

    url = args.base_url.rstrip("/") + args.path

    def one_request() -> tuple[int, float]:
        request = Request(url, headers={"Authorization": "Bearer " + token})
        start = time.perf_counter()
        try:
            with urlopen(request, timeout=20) as response:
                response.read()
                return response.status, time.perf_counter() - start
        except HTTPError as exc:
            exc.close()
            return exc.code, time.perf_counter() - start
        except (URLError, TimeoutError):
            return 0, time.perf_counter() - start

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(one_request) for _ in range(args.requests)]
        results = [future.result() for future in as_completed(futures)]
    elapsed = time.perf_counter() - started
    statuses: dict[str, int] = {}
    for status, _ in results:
        statuses[str(status)] = statuses.get(str(status), 0) + 1
    latencies = [duration * 1000 for _, duration in results]
    print(json.dumps({
        "path": args.path,
        "requests": args.requests,
        "concurrency": args.concurrency,
        "elapsed_seconds": round(elapsed, 3),
        "requests_per_second": round(args.requests / elapsed, 2),
        "status_counts": statuses,
        "latency_ms": {"p50": round(percentile(latencies, .50), 2), "p95": round(percentile(latencies, .95), 2), "p99": round(percentile(latencies, .99), 2)},
    }, indent=2))


if __name__ == "__main__":
    main()
