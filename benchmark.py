"""Benchmarking utility to compare compression speed, ratio, and integrity across codecs."""

from __future__ import annotations

import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from compress import compress_file
from config import SUPPORTED_CODECS
from decompress import decompress_file


@dataclass(frozen=True)
class BenchmarkEntry:
    """Benchmark metrics for a single codec run."""

    codec: str
    original_size: int
    compressed_size: int
    compression_ratio: float
    space_savings_percent: float
    compress_seconds: float
    decompress_seconds: float
    compress_mb_per_sec: float
    verified: bool


def benchmark_file(
    file_path: str | Path,
    codecs: tuple[str, ...] = SUPPORTED_CODECS,
    mode: str = "balanced",
) -> list[BenchmarkEntry]:
    """Run compression and decompression benchmarks on file_path across codecs."""
    target = Path(file_path).resolve()
    results: list[BenchmarkEntry] = []

    with tempfile.TemporaryDirectory(prefix="dfc_bench_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        for codec in codecs:
            comp_out = tmp_path / f"{target.name}.{codec}.out"
            decomp_out = tmp_path / f"{target.name}.{codec}.restored"

            comp_res = compress_file(
                target,
                output_path=comp_out,
                mode=mode,
                codec=codec,
                overwrite=True,
            )
            decomp_res = decompress_file(
                comp_res.compressed_path,
                output_path=decomp_out,
                codec=codec,
                overwrite=True,
            )

            mb = comp_res.original_size / (1024 * 1024)
            speed = round(mb / comp_res.elapsed_seconds, 2) if comp_res.elapsed_seconds > 0 else 0.0
            verified = (
                comp_res.sha256_original == decomp_res.sha256_decompressed
                and comp_res.original_size == decomp_res.decompressed_size
            )

            results.append(
                BenchmarkEntry(
                    codec=codec,
                    original_size=comp_res.original_size,
                    compressed_size=comp_res.compressed_size,
                    compression_ratio=comp_res.compression_ratio,
                    space_savings_percent=comp_res.space_savings_percent,
                    compress_seconds=comp_res.elapsed_seconds,
                    decompress_seconds=decomp_res.elapsed_seconds,
                    compress_mb_per_sec=speed,
                    verified=verified,
                )
            )

    return results


def format_benchmark_table(entries: list[BenchmarkEntry]) -> str:
    """Format benchmark entries as a human-readable ASCII table."""
    header = (
        f"{'Codec':<8} | {'Orig (B)':>10} | {'Comp (B)':>10} | {'Ratio':>7} | "
        f"{'Savings':>8} | {'Comp (s)':>8} | {'Decomp (s)':>10} | {'MB/s':>7} | {'Verified'}"
    )
    sep = "-" * len(header)
    lines = [header, sep]
    for e in entries:
        lines.append(
            f"{e.codec:<8} | {e.original_size:>10} | {e.compressed_size:>10} | "
            f"{e.compression_ratio:>7.4f} | {e.space_savings_percent:>7.2f}% | "
            f"{e.compress_seconds:>8.4f} | {e.decompress_seconds:>10.4f} | "
            f"{e.compress_mb_per_sec:>7.2f} | {'PASS' if e.verified else 'FAIL'}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python benchmark.py <file_path> [mode]")
        sys.exit(1)
    target_file = sys.argv[1]
    run_mode = sys.argv[2] if len(sys.argv) > 2 else "balanced"
    bench_entries = benchmark_file(target_file, mode=run_mode)
    print(format_benchmark_table(bench_entries))
