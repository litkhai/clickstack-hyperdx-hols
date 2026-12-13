#!/usr/bin/env python3
"""labs/vector-ingest-sizing — monthly ClickHouse Cloud bill for a log stream, from the measured ingest numbers.

Usage: bin/cost.py --gb-day 430 --ratio <compression ratio> [--region gcp-us-central1]

Estimate, not a quote. Prices: clickhouse.com/pricing, read 2026-12-13. A compute unit is 8 GiB + 2 vCPU per replica,
billed per hour while the service runs; an ingest-only service never idles. Storage is the compressed size kept for the
retention period. Managed Observability (beta) bills per uncompressed GB ingested and includes compute, storage and
30 days retention. Egress, ClickPipes and backups beyond the default are left out.
"""
import argparse

PRICES = {  # $ per compute unit-hour, $ per TB-month of storage
    "gcp-us-central1": {"Scale": 0.25027, "Enterprise": 0.32727, "storage_tb": 22.0},
    "aws-ap-northeast-2": {"Scale": 0.36714, "Enterprise": 0.48010, "storage_tb": 27.50},
}
MANAGED_OBS = {"Scale": 0.10, "Enterprise": 0.13}  # $ per uncompressed GB, beta; list price is twice this
HOURS = 730


def compute(tier, region, replicas, gib):
    return replicas * gib / 8 * PRICES[region][tier] * HOURS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gb-day", type=float, default=430)
    ap.add_argument("--ratio", type=float, required=True, help="raw bytes / compressed bytes on disk, measured")
    ap.add_argument("--retention-days", type=int, default=30)
    ap.add_argument("--region", default="gcp-us-central1", choices=sorted(PRICES))
    ap.add_argument("--read-idle", type=float, default=0.5, help="share of the month the read service is idle")
    a = ap.parse_args()

    stored_tb = a.gb_day * a.retention_days / a.ratio / 1000
    storage = stored_tb * PRICES[a.region]["storage_tb"]
    print(f"# {a.region}, {a.gb_day:g} GB/day raw, ratio {a.ratio:g}, {a.retention_days} days kept"
          f" = {stored_tb:.2f} TB stored, storage ${storage:,.0f}/month (estimate)\n")

    print("| Layout | Replicas x memory | Scale $/month | Enterprise $/month |")
    print("|---|---|---|---|")
    for reps in (2, 3):
        for gib in (8, 16, 32):
            row = [compute(t, a.region, reps, gib) + storage for t in ("Scale", "Enterprise")]
            print(f"| One service, always on | {reps} x {gib} GiB | {row[0]:,.0f} | {row[1]:,.0f} |")
    for wgib, rgib in ((8, 16), (16, 32)):
        row = []
        for t in ("Scale", "Enterprise"):
            write = compute(t, a.region, 2, wgib)
            read = compute(t, a.region, 2, rgib) * (1 - a.read_idle)
            row.append(write + read + storage)
        print(f"| Write 2 x {wgib} GiB always on + read 2 x {rgib} GiB idle {a.read_idle:.0%} | split |"
              f" {row[0]:,.0f} | {row[1]:,.0f} |")
    month_gb = a.gb_day * 30
    print(f"| Managed Observability (beta), per GB | none to size | {month_gb * MANAGED_OBS['Scale']:,.0f} |"
          f" {month_gb * MANAGED_OBS['Enterprise']:,.0f} |")
    print(f"\nManaged Observability list price after the beta: Scale {month_gb * MANAGED_OBS['Scale'] * 2:,.0f},"
          f" Enterprise {month_gb * MANAGED_OBS['Enterprise'] * 2:,.0f} $/month.")


if __name__ == "__main__":
    main()
