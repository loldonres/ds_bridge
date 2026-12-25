"""Load test for DeepSeek Web-to-API Bridge.

Measures queue wait, success rate and total latency for 5 / 10 / 20 concurrent
clients. Run against a bridge whose DeepSeek session points to the local mock
(see tests/mock_server.py) or against a real session.

Example:
    python tests/load_test.py --base-url http://127.0.0.1:8000/v1 ^
        --token ds_live_xxx --clients 5 10 20 --requests-per-client 2
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import statistics
import time
from pathlib import Path

from openai import AsyncOpenAI


async def one_request(client: AsyncOpenAI, model: str, text: str, index: int) -> dict:
    started = time.perf_counter()
    try:
        raw = await client.chat.completions.with_raw_response.create(
            model=model,
            messages=[{"role": "user", "content": text}],
            stream=False,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        headers = raw.headers
        completion = raw.parse()
        content = completion.choices[0].message.content or ""
        return {
            "index": index,
            "ok": True,
            "latency_ms": latency_ms,
            "queue_wait_ms": int(headers.get("x-bridge-queue-wait-ms") or 0),
            "ttft_ms": None,
            "completion_chars": len(content),
            "error": "",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "index": index,
            "ok": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "queue_wait_ms": 0,
            "ttft_ms": None,
            "completion_chars": 0,
            "error": str(exc)[:300],
        }


async def measure_level(base_url: str, token: str, clients: int, per_client: int, model: str) -> dict:
    client = AsyncOpenAI(api_key=token, base_url=base_url, max_retries=0, timeout=300.0)
    try:
        tasks = [
            one_request(client, model, f"Нагрузочный тест: клиент {c}, запрос {r}", c * per_client + r)
            for c in range(clients)
            for r in range(per_client)
        ]
        wall_started = time.perf_counter()
        results = await asyncio.gather(*tasks)
        wall_ms = int((time.perf_counter() - wall_started) * 1000)
    finally:
        await client.close()

    ok = [r for r in results if r["ok"]]
    latencies = [r["latency_ms"] for r in ok]
    queue_waits = [r["queue_wait_ms"] for r in ok]
    summary = {
        "clients": clients,
        "requests": len(results),
        "success": len(ok),
        "success_rate": round(len(ok) / len(results) * 100, 2) if results else 0.0,
        "wall_ms": wall_ms,
        "avg_latency_ms": round(statistics.mean(latencies), 1) if latencies else None,
        "p95_latency_ms": sorted(latencies)[int(len(latencies) * 0.95) - 1] if latencies else None,
        "avg_queue_wait_ms": round(statistics.mean(queue_waits), 1) if queue_waits else None,
        "max_queue_wait_ms": max(queue_waits) if queue_waits else None,
    }
    return {"summary": summary, "results": results}


async def run(args: argparse.Namespace) -> dict:
    report: dict = {"base_url": args.base_url, "model": args.model, "levels": []}
    rows: list[dict] = []
    for clients in args.clients:
        level = await measure_level(args.base_url, args.token, clients, args.requests_per_client, args.model)
        report["levels"].append(level["summary"])
        for row in level["results"]:
            rows.append({"clients": clients, **row})
        s = level["summary"]
        print(
            f"clients={s['clients']:>2} requests={s['requests']:>3} success={s['success_rate']:>6}% "
            f"avg_latency={s['avg_latency_ms']} ms p95={s['p95_latency_ms']} ms "
            f"avg_queue_wait={s['avg_queue_wait_ms']} ms max_queue_wait={s['max_queue_wait_ms']} ms"
        )

    out_base = Path(args.out)
    if out_base.suffix.lower() == ".json":
        json_path = out_base
        csv_path = out_base.with_suffix(".csv")
    elif out_base.suffix.lower() == ".csv":
        csv_path = out_base
        json_path = out_base.with_suffix(".json")
    else:
        json_path = out_base.with_suffix(".json")
        csv_path = out_base.with_suffix(".csv")

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["clients", "index", "ok", "latency_ms", "queue_wait_ms", "ttft_ms", "completion_chars", "error"],
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"Report written: {json_path} and {csv_path}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Load test for DeepSeek Web-to-API Bridge")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--token", required=True, help="API token ds_live_...")
    parser.add_argument("--model", default="deepseek-chat")
    parser.add_argument("--clients", type=int, nargs="+", default=[5, 10, 20])
    parser.add_argument("--requests-per-client", type=int, default=2)
    parser.add_argument("--out", default="load_test_report")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
