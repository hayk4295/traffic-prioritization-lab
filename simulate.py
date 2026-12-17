"""Compare three output-queue schedulers against the same synthetic packet trace."""

import argparse
import csv
import json
import re
from collections import deque
from dataclasses import dataclass

CLASSES = ("voice", "bulk")
MAX_PACKETS = 100_000
HEADER = ["packet_id", "arrival_ms", "traffic_class", "size_bytes"]


@dataclass(frozen=True)
class Packet:
    name: str
    arrival_ms: int
    traffic_class: str
    size_bytes: int
    order: int


def read_packets(path):
    """Validate the complete trace before running the simulations."""
    packets = []
    seen = set()
    with open(path, encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        if next(reader, None) != HEADER:
            raise ValueError(f"expected CSV header {','.join(HEADER)}")
        for order, fields in enumerate(reader):
            line = reader.line_num
            if order >= MAX_PACKETS:
                raise ValueError(f"trace exceeds {MAX_PACKETS} packets")
            if len(fields) != 4:
                raise ValueError(f"line {line}: expected four fields")
            name, arrival, traffic_class, size = fields
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name) or name in seen:
                raise ValueError(f"line {line}: invalid or duplicate packet_id")
            if not re.fullmatch(r"[0-9]{1,12}", arrival):
                raise ValueError(f"line {line}: arrival_ms must be a non-negative integer")
            if not re.fullmatch(r"[0-9]{1,5}", size) or not 1 <= int(size) <= 65_535:
                raise ValueError(f"line {line}: size_bytes must be in 1..65535")
            if traffic_class not in CLASSES:
                raise ValueError(f"line {line}: traffic_class must be voice or bulk")
            seen.add(name)
            packets.append(Packet(name, int(arrival), traffic_class, int(size), order))
    if not packets:
        raise ValueError("trace has no packets")
    return sorted(packets, key=lambda packet: (packet.arrival_ms, packet.order))


def simulate(packets, rate_kbps, policy, max_burst):
    queues = {name: deque() for name in CLASSES}
    voice, bulk = (queues[name] for name in CLASSES)
    now, cursor, voice_burst = packets[0].arrival_ms, 0, 0
    timeline = []
    while cursor < len(packets) or voice or bulk:
        if not voice and not bulk:
            now = max(now, packets[cursor].arrival_ms)
        while cursor < len(packets) and packets[cursor].arrival_ms <= now:
            packet = packets[cursor]
            queues[packet.traffic_class].append(packet)
            cursor += 1

        if voice and bulk:
            if policy == "fifo":
                selected = min((voice, bulk), key=lambda q: (q[0].arrival_ms, q[0].order))
            elif policy == "bounded" and voice_burst >= max_burst:
                selected = bulk
            else:
                selected = voice
        else:
            selected = voice if voice else bulk

        # Only count voice dispatches that pass a bulk packet already waiting.
        voice_burst = voice_burst + 1 if selected is voice and bulk else 0
        packet = selected.popleft()
        service_ms = (packet.size_bytes * 8 + rate_kbps - 1) // rate_kbps
        finished = now + service_ms
        timeline.append({
            "packet_id": packet.name, "traffic_class": packet.traffic_class,
            "arrival_ms": packet.arrival_ms, "start_ms": now, "finish_ms": finished,
            "wait_ms": now - packet.arrival_ms, "service_ms": service_ms,
        })
        now = finished

    rows = {}
    for traffic_class in CLASSES:
        waits = sorted(x["wait_ms"] for x in timeline if x["traffic_class"] == traffic_class)
        count = len(waits)
        rows[traffic_class] = {
            "count": count,
            "average_wait_ms": round(sum(waits) / count, 2) if count else None,
            "p95_wait_ms": waits[(95 * count + 99) // 100 - 1] if count else None,
            "max_wait_ms": waits[-1] if count else None,
        }
    elapsed_ms = now - packets[0].arrival_ms
    busy_ms = sum(row["service_ms"] for row in timeline)
    return {
        "elapsed_ms": elapsed_ms, "busy_ms": busy_ms,
        "utilization_pct": round(busy_ms * 100 / elapsed_ms, 2),
        "traffic_classes": rows,
        "timeline": timeline,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", help="synthetic packet CSV (no capture files)")
    parser.add_argument("--rate-kbps", default=1000, type=int, help="link rate (default: 1000)")
    parser.add_argument("--max-burst", default=2, type=int, help="bounded scheduler's voice burst (default: 2)")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--timeline", action="store_true", help="include per-packet scheduling decisions")
    args = parser.parse_args(argv)
    if not 1 <= args.rate_kbps <= 100_000_000:
        parser.error("--rate-kbps must be in 1..100000000")
    if not 1 <= args.max_burst <= 100_000:
        parser.error("--max-burst must be in 1..100000")
    try:
        packets = read_packets(args.trace)
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        parser.exit(2, f"error: {exc}\n")

    reports = {}
    for policy in ("fifo", "priority", "bounded"):
        result = simulate(packets, args.rate_kbps, policy, args.max_burst)
        if not args.timeline:
            del result["timeline"]
        reports[policy] = result
    if args.format == "json":
        print(json.dumps({"rate_kbps": args.rate_kbps, "max_burst": args.max_burst, "policies": reports}, indent=2))
        return

    print(f"Synthetic trace: {len(packets)} packets, {args.rate_kbps} kb/s, voice burst {args.max_burst}")
    print("policy     class   count    avg ms    p95 ms    max ms")
    for policy, report in reports.items():
        for name, row in report["traffic_classes"].items():
            avg, p95, max_wait = (
                str(row[key]) if row[key] is not None else "-"
                for key in ("average_wait_ms", "p95_wait_ms", "max_wait_ms")
            )
            print(f"{policy:<10} {name:<6} {row['count']:>6} {avg:>9} {p95:>9} {max_wait:>9}")
        print(f"  link: {report['utilization_pct']:.2f}% busy over {report['elapsed_ms']} ms")
        for item in report.get("timeline", []):
            print(f"  {item['packet_id']}: start {item['start_ms']}, finish {item['finish_ms']}, wait {item['wait_ms']} ms")


if __name__ == "__main__":
    main()
