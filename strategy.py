"""Compression strategy selection module."""

from __future__ import annotations

import bz2
import gzip
import lzma
from dataclasses import dataclass
from pathlib import Path

import brotli
import zstandard as zstd

from config import (
    AUTO_COMPARE_MAX_BYTES,
    DEFAULT_CHUNK_SIZE,
    LARGE_CHUNK_SIZE,
    MAX_PARALLEL_WORKERS,
    PARALLEL_THRESHOLD_BYTES,
    PASSTHROUGH_CODEC,
    SUPPORTED_CODECS,
    SUPPORTED_MODES,
    UnsupportedFormatError,
)
from detector import DetectionResult

STRUCTURED_TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {".txt", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".htm", ".css", ".js", ".log", ".md"}
)


@dataclass(frozen=True)
class CompressionPlan:
    """Actionable compression plan produced by the strategy engine."""

    codec: str
    level: int
    chunk_size: int
    use_parallel: bool
    skip_recommended: bool
    mode: str
    workers: int
    reason: str


def _default_level(codec: str, mode: str) -> int:
    """Return a sensible compression level for a codec and mode."""
    levels: dict[str, dict[str, int]] = {
        "gzip": {"fast": 1, "balanced": 6, "auto": 6, "max": 9},
        "bz2": {"fast": 1, "balanced": 6, "auto": 6, "max": 9},
        "lzma": {"fast": 1, "balanced": 6, "auto": 6, "max": 9},
        "zstd": {"fast": 1, "balanced": 6, "auto": 5, "max": 19},
        "brotli": {"fast": 2, "balanced": 6, "auto": 6, "max": 11},
    }
    return levels[codec][mode]


def select_strategy(
    detection: DetectionResult,
    mode: str = "auto",
    forced_codec: str | None = None,
) -> CompressionPlan:
    """Select optimal codec, level, chunk size, and parallelism for a file."""
    normalized_mode = mode.lower().strip()
    if normalized_mode not in SUPPORTED_MODES:
        raise UnsupportedFormatError(
            f"Unsupported mode '{mode}'. Choose from: {', '.join(SUPPORTED_MODES)}"
        )

    chunk_size = LARGE_CHUNK_SIZE if detection.file_size >= PARALLEL_THRESHOLD_BYTES else DEFAULT_CHUNK_SIZE

    if forced_codec is not None:
        codec = forced_codec.lower().strip()
        if codec not in SUPPORTED_CODECS:
            raise UnsupportedFormatError(
                f"Unsupported codec '{forced_codec}'. Choose from: {', '.join(SUPPORTED_CODECS)}"
            )
        level = _default_level(codec, normalized_mode)
        use_parallel = codec != "brotli" and detection.file_size >= PARALLEL_THRESHOLD_BYTES
        return CompressionPlan(
            codec=codec,
            level=level,
            chunk_size=chunk_size,
            use_parallel=use_parallel,
            skip_recommended=detection.is_already_compressed,
            mode=normalized_mode,
            workers=MAX_PARALLEL_WORKERS if use_parallel else 1,
            reason=f"User-selected codec '{codec}' with '{normalized_mode}' mode (level {level}).",
        )

    if detection.is_empty:
        return CompressionPlan(
            codec="zstd",
            level=1,
            chunk_size=DEFAULT_CHUNK_SIZE,
            use_parallel=False,
            skip_recommended=False,
            mode=normalized_mode,
            workers=1,
            reason="Empty file detected; using fast Zstandard framing.",
        )

    if detection.is_already_compressed:
        return CompressionPlan(
            codec="zstd",
            level=1,
            chunk_size=chunk_size,
            use_parallel=False,
            skip_recommended=True,
            mode=normalized_mode,
            workers=1,
            reason=(
                f"File appears already compressed or high-entropy ({detection.file_type}, "
                f"entropy={detection.entropy}); using fast Zstandard level 1 to avoid wasted CPU."
            ),
        )

    is_structured_text = detection.is_text or (detection.extension in STRUCTURED_TEXT_EXTENSIONS)
    small_or_medium_text = is_structured_text and detection.file_size <= 5 * 1024 * 1024

    if normalized_mode == "fast":
        codec = "zstd"
        level = 1
        reason = "Fast mode prioritizes throughput using Zstandard level 1."
    elif normalized_mode == "balanced":
        if small_or_medium_text:
            codec = "brotli"
            level = 6
            reason = "Balanced mode selected Brotli quality 6 for compact structured text."
        else:
            codec = "zstd"
            level = 6
            reason = "Balanced mode selected Zstandard level 6 for strong speed/ratio balance."
    elif normalized_mode == "max":
        if small_or_medium_text:
            codec = "brotli"
            level = 11
            reason = "Max mode selected Brotli quality 11 for maximum text compression ratio."
        elif detection.is_text and detection.file_size <= 20 * 1024 * 1024:
            codec = "bz2"
            level = 9
            reason = "Max mode selected BZIP2 level 9 for large repetitive text."
        else:
            codec = "lzma"
            level = 9
            reason = "Max mode selected LZMA/XZ preset 9 for maximum compression ratio."
    else:  # auto
        if small_or_medium_text:
            codec = "brotli"
            level = 6
            reason = (
                f"Auto mode selected Brotli quality 6 for {detection.file_type} "
                f"(text_ratio={detection.text_ratio}, entropy={detection.entropy})."
            )
        elif detection.entropy < 5.5 and detection.file_size <= 25 * 1024 * 1024:
            codec = "lzma"
            level = 6
            reason = (
                f"Auto mode selected LZMA preset 6 for low-entropy data "
                f"(entropy={detection.entropy})."
            )
        else:
            codec = "zstd"
            level = 5
            reason = (
                f"Auto mode selected Zstandard level 5 for {detection.file_type} "
                f"(size={detection.file_size} bytes, entropy={detection.entropy})."
            )

    use_parallel = codec != "brotli" and detection.file_size >= PARALLEL_THRESHOLD_BYTES
    return CompressionPlan(
        codec=codec,
        level=level,
        chunk_size=chunk_size,
        use_parallel=use_parallel,
        skip_recommended=False,
        mode=normalized_mode,
        workers=MAX_PARALLEL_WORKERS if use_parallel else 1,
        reason=reason,
    )


def _compress_buffer_for_size(codec: str, level: int, data: bytes) -> int:
    """Return compressed byte length of data for the given codec and level."""
    if codec == "gzip":
        return len(gzip.compress(data, compresslevel=level))
    if codec == "bz2":
        return len(bz2.compress(data, compresslevel=level))
    if codec == "lzma":
        return len(lzma.compress(data, preset=level))
    if codec == "zstd":
        return len(zstd.ZstdCompressor(level=level).compress(data))
    if codec == "brotli":
        return len(brotli.compress(data, quality=level))
    raise UnsupportedFormatError(f"Unsupported codec '{codec}'.")


def select_best_auto_plan(file_path: Path, detection: DetectionResult) -> CompressionPlan:
    """Compare actual compressed sizes across all 5 codecs for files <= AUTO_COMPARE_MAX_BYTES."""
    if detection.is_empty:
        return select_strategy(detection, mode="auto")

    if detection.file_size > AUTO_COMPARE_MAX_BYTES:
        return select_strategy(detection, mode="auto")

    data = file_path.read_bytes()
    best_codec: str | None = None
    best_level = 0
    best_size = detection.file_size  # Must strictly beat original size to be beneficial

    for candidate in SUPPORTED_CODECS:
        level = _default_level(candidate, "auto")
        comp_size = _compress_buffer_for_size(candidate, level, data)
        if comp_size < best_size:
            best_size = comp_size
            best_codec = candidate
            best_level = level

    if best_codec is None:
        return CompressionPlan(
            codec=PASSTHROUGH_CODEC,
            level=0,
            chunk_size=DEFAULT_CHUNK_SIZE,
            use_parallel=False,
            skip_recommended=True,
            mode="auto",
            workers=1,
            reason=(
                f"Auto mode compared all 5 codecs on {detection.file_size} B; "
                "no codec reduced file size. Using lossless passthrough fallback."
            ),
        )

    return CompressionPlan(
        codec=best_codec,
        level=best_level,
        chunk_size=DEFAULT_CHUNK_SIZE,
        use_parallel=False,
        skip_recommended=False,
        mode="auto",
        workers=1,
        reason=(
            f"Auto mode compared all 5 codecs and selected {best_codec} (level {best_level}): "
            f"{detection.file_size} B -> {best_size} B."
        ),
    )
