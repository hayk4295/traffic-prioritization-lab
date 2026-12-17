# Traffic Prioritization Lab

Compare what happens when small voice packets and larger data packets share a busy output link. The lab runs three schedulers over one synthetic CSV and reports average, p95, and maximum queue wait for each class.

## Run

Use Python 3.10 or newer; no packages or privileged commands are needed.

```sh
python simulate.py traffic.example.csv
python simulate.py traffic.example.csv --max-burst 1 --timeline
python simulate.py traffic.example.csv --format json --timeline
python -B -m unittest -v
```

- **FIFO:** Dispatch the oldest waiting packet, regardless of class.
- **Priority:** Dispatch voice first while any is waiting; bulk can wait indefinitely in a sustained voice-only backlog.
- **Bounded:** Allow at most two consecutive voice dispatches while bulk is also waiting, then dispatch one bulk packet. Change the cap with `--max-burst`. The cap applies to packets, not bytes or guaranteed throughput.

The input header is `packet_id,arrival_ms,traffic_class,size_bytes`. IDs are unique; arrivals are nonnegative integer milliseconds; class is `voice` or `bulk`; sizes are 1–65,535 bytes. Equal arrival times preserve input order within each queue (and across classes in FIFO). Arrivals at a completion time are eligible for that next dispatch.

A transmission already in progress is never interrupted. Its duration is rounded up to the nearest millisecond using the packet size and `--rate-kbps` (1,000 by default). Wait is arrival to transmit start, not end-to-end latency. p95 is nearest rank; an absent class has no wait metrics. Utilization covers first arrival to last finish, including any idle gap between them.

## Try it

1. Run the fixture with `--timeline`. Find `voice-a`: it arrives at 3 ms but even strict priority cannot start it until the first bulk packet finishes at 12 ms.
2. Look at p95 voice wait: FIFO is **36 ms**, strict priority **12 ms**, and the bounded scheduler **24 ms**. The bounded scheduler lowers average bulk wait from **16.33 ms** (strict) to **15 ms**, but worst-case bulk wait remains **30 ms** on this trace.
3. Set `--max-burst 1` and predict whether `bulk-b` starts before `voice-b`. Compare start times and explain why favoring an earlier bulk packet can delay several short voice packets without changing the total amount of traffic.

This is an offline, single-link queue model for synthetic metadata. It sends and captures no network traffic and changes no system QoS settings. Buffers are unlimited; it does not model packet loss, protocol overhead, retransmission, or real audio quality.
