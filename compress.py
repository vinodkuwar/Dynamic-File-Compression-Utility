"""Streaming and parallel file compression module with manifest generation."""

from __future__ import annotations

import bz2
import gzip
import hashlib
import json
import lzma
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import brotli
import zstandard as zstd

from config import (
    APP_VERSION,
    AUTO_COMPARE_MAX_BYTES,
    CODEC_EXTENSIONS,
    MANIFEST_SUFFIX,
    MIN_DISK_MARGIN_BYTES,
    OUTPUT_DIR,
    PASSTHROUGH_CODEC,
    PASSTHROUGH_EXTENSION,
    SUPPORTED_CODECS,
    TEMP_SUFFIX,
    DFCError,
    FileValidationError,
    InsufficientSpaceError,
    OverwriteError,
    UnsupportedFormatError,
)
from detector import DetectionResult, detect_file
from strategy import CompressionPlan, select_best_auto_plan, select_strategy

ProgressCallback = Callable[[int, int], None]


@dataclass(frozen=True)
class CompressionResult:
    """Result summary returned after compressing a file."""

    original_path: Path
    compressed_path: Path
    manifest_path: Path
    codec: str
    level: int
    mode: str
    original_size: int
    compressed_size: int
    compression_ratio: float
    space_savings_percent: float
    sha256_original: str
    sha256_compressed: str
    elapsed_seconds: float
    used_parallel: bool
    dictionary_used: str | None
    plan: CompressionPlan
    compression_beneficial: bool = True
    fallback_used: bool = False


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute hex SHA-256 digest of a file using streaming reads."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def check_disk_space(target_dir: Path, required_bytes: int) -> None:
    """Ensure sufficient free disk space exists in target_dir."""
    target_dir.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(target_dir)
    needed = required_bytes + (MIN_DISK_MARGIN_BYTES if required_bytes > 0 else 4096)
    if usage.free < needed:
        raise InsufficientSpaceError(
            f"Insufficient disk space in '{target_dir}': "
            f"free={usage.free} bytes, required~={needed} bytes."
        )


def _compress_chunk(codec: str, level: int, chunk: bytes, dict_bytes: bytes | None = None) -> bytes:
    """Compress a single independent chunk into a valid codec frame/stream."""
    if codec == "gzip":
        return gzip.compress(chunk, compresslevel=level)
    if codec == "bz2":
        return bz2.compress(chunk, compresslevel=level)
    if codec == "lzma":
        return lzma.compress(chunk, preset=level)
    if codec == "zstd":
        dict_data = zstd.ZstdCompressionDict(dict_bytes) if dict_bytes else None
        compressor = zstd.ZstdCompressor(level=level, dict_data=dict_data)
        return compressor.compress(chunk)
    raise UnsupportedFormatError(f"Parallel chunk compression does not support codec '{codec}'.")


def _stream_compress(
    in_path: Path,
    temp_out_path: Path,
    plan: CompressionPlan,
    dict_bytes: bytes | None,
    total_size: int,
    progress_callback: ProgressCallback | None,
) -> str:
    """Compress in_path to temp_out_path via streaming, returning original SHA-256."""
    sha256_orig = hashlib.sha256()
    processed = 0
    chunk_size = plan.chunk_size

    with in_path.open("rb") as in_f, temp_out_path.open("wb") as out_f:
        if plan.codec == "gzip":
            with gzip.GzipFile(fileobj=out_f, mode="wb", compresslevel=plan.level) as gz_f:
                while True:
                    chunk = in_f.read(chunk_size)
                    if not chunk:
                        break
                    sha256_orig.update(chunk)
                    gz_f.write(chunk)
                    processed += len(chunk)
                    if progress_callback:
                        progress_callback(processed, total_size)

        elif plan.codec == "bz2":
            compressor = bz2.BZ2Compressor(plan.level)
            while True:
                chunk = in_f.read(chunk_size)
                if not chunk:
                    break
                sha256_orig.update(chunk)
                compressed = compressor.compress(chunk)
                if compressed:
                    out_f.write(compressed)
                processed += len(chunk)
                if progress_callback:
                    progress_callback(processed, total_size)
            tail = compressor.flush()
            if tail:
                out_f.write(tail)

        elif plan.codec == "lzma":
            compressor = lzma.LZMACompressor(preset=plan.level)
            while True:
                chunk = in_f.read(chunk_size)
                if not chunk:
                    break
                sha256_orig.update(chunk)
                compressed = compressor.compress(chunk)
                if compressed:
                    out_f.write(compressed)
                processed += len(chunk)
                if progress_callback:
                    progress_callback(processed, total_size)
            tail = compressor.flush()
            if tail:
                out_f.write(tail)

        elif plan.codec == "zstd":
            dict_data = zstd.ZstdCompressionDict(dict_bytes) if dict_bytes else None
            cctx = zstd.ZstdCompressor(level=plan.level, dict_data=dict_data)
            with cctx.stream_writer(out_f, closefd=False) as writer:
                while True:
                    chunk = in_f.read(chunk_size)
                    if not chunk:
                        break
                    sha256_orig.update(chunk)
                    writer.write(chunk)
                    processed += len(chunk)
                    if progress_callback:
                        progress_callback(processed, total_size)

        elif plan.codec == "brotli":
            compressor = brotli.Compressor(quality=plan.level)
            while True:
                chunk = in_f.read(chunk_size)
                if not chunk:
                    break
                sha256_orig.update(chunk)
                compressed = compressor.process(chunk)
                if compressed:
                    out_f.write(compressed)
                processed += len(chunk)
                if progress_callback:
                    progress_callback(processed, total_size)
            tail = compressor.finish()
            if tail:
                out_f.write(tail)

        else:
            raise UnsupportedFormatError(f"Unsupported codec: {plan.codec}")

    if progress_callback and total_size == 0:
        progress_callback(1, 1)
    return sha256_orig.hexdigest()


def _stream_passthrough(
    in_path: Path,
    temp_out_path: Path,
    chunk_size: int,
    total_size: int,
    progress_callback: ProgressCallback | None,
) -> str:
    """Copy original file losslessly to temp_out_path without compression."""
    sha256_orig = hashlib.sha256()
    processed = 0
    with in_path.open("rb") as in_f, temp_out_path.open("wb") as out_f:
        while True:
            chunk = in_f.read(chunk_size)
            if not chunk:
                break
            sha256_orig.update(chunk)
            out_f.write(chunk)
            processed += len(chunk)
            if progress_callback:
                progress_callback(processed, total_size)
    if progress_callback and total_size == 0:
        progress_callback(1, 1)
    return sha256_orig.hexdigest()


def _parallel_compress(
    in_path: Path,
    temp_out_path: Path,
    plan: CompressionPlan,
    dict_bytes: bytes | None,
    total_size: int,
    progress_callback: ProgressCallback | None,
) -> str:
    """Compress large files in ordered chunks using ThreadPoolExecutor."""
    sha256_orig = hashlib.sha256()
    processed = 0
    chunk_size = plan.chunk_size
    batch_size = max(1, plan.workers * 2)

    with in_path.open("rb") as in_f, temp_out_path.open("wb") as out_f:
        with ThreadPoolExecutor(max_workers=plan.workers) as executor:
            while True:
                chunks: list[bytes] = []
                for _ in range(batch_size):
                    chunk = in_f.read(chunk_size)
                    if not chunk:
                        break
                    sha256_orig.update(chunk)
                    chunks.append(chunk)

                if not chunks:
                    break

                futures = [
                    executor.submit(_compress_chunk, plan.codec, plan.level, c, dict_bytes)
                    for c in chunks
                ]
                for chunk, future in zip(chunks, futures):
                    out_f.write(future.result())
                    processed += len(chunk)
                    if progress_callback:
                        progress_callback(processed, total_size)

    return sha256_orig.hexdigest()


def compress_file(
    input_path: str | Path,
    output_path: str | Path | None = None,
    mode: str = "auto",
    codec: str | None = None,
    dict_path: str | Path | None = None,
    overwrite: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> CompressionResult:
    """Compress a file using automatic or explicit strategy and write a .dfc.json manifest."""
    start_time = time.perf_counter()
    in_path = Path(input_path).resolve()
    if not in_path.exists():
        raise FileValidationError(f"Input file does not exist: {in_path}")
    if not in_path.is_file():
        raise FileValidationError(f"Input path is not a file: {in_path}")

    if codec is not None and codec.lower().strip() not in SUPPORTED_CODECS:
        raise UnsupportedFormatError(
            f"Unsupported codec '{codec}'. Supported codecs: {', '.join(SUPPORTED_CODECS)}"
        )

    detection: DetectionResult = detect_file(in_path)
    normalized_mode = mode.lower().strip()
    if codec is None and normalized_mode == "auto" and dict_path is None and 0 < detection.file_size <= AUTO_COMPARE_MAX_BYTES:
        plan: CompressionPlan = select_best_auto_plan(in_path, detection)
    else:
        plan = select_strategy(detection, mode=mode, forced_codec=codec)

    dict_bytes: bytes | None = None
    dict_used_str: str | None = None
    if dict_path is not None:
        d_path = Path(dict_path).resolve()
        if not d_path.exists() or not d_path.is_file():
            raise FileValidationError(f"Dictionary file not found: {d_path}")
        if plan.codec != "zstd":
            raise UnsupportedFormatError("Custom dictionaries are only supported with the 'zstd' codec.")
        dict_bytes = d_path.read_bytes()
        dict_used_str = str(d_path)

    ext = PASSTHROUGH_EXTENSION if plan.codec == PASSTHROUGH_CODEC else CODEC_EXTENSIONS[plan.codec]
    if output_path is None:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = (OUTPUT_DIR / f"{in_path.name}{ext}").resolve()
    else:
        out_path = Path(output_path).resolve()
        if out_path.is_dir():
            out_path = out_path / f"{in_path.name}{ext}"

    if out_path == in_path:
        raise FileValidationError("Output path cannot be the same as the input path.")

    if out_path.exists() and not overwrite:
        raise OverwriteError(
            f"Output file already exists: {out_path}. Pass overwrite=True or --force to replace it."
        )

    manifest_path = Path(f"{out_path}{MANIFEST_SUFFIX}")
    if manifest_path.exists() and not overwrite:
        raise OverwriteError(
            f"Manifest file already exists: {manifest_path}. Pass overwrite=True or --force to replace it."
        )

    check_disk_space(out_path.parent, detection.file_size)

    temp_out = out_path.with_name(f"{out_path.name}{TEMP_SUFFIX}")
    temp_manifest = manifest_path.with_name(f"{manifest_path.name}{TEMP_SUFFIX}")

    try:
        effective_codec = plan.codec
        effective_level = plan.level
        used_parallel = plan.use_parallel
        fallback_used = False
        strategy_reason = plan.reason

        if plan.codec == PASSTHROUGH_CODEC:
            sha256_original = _stream_passthrough(
                in_path, temp_out, plan.chunk_size, detection.file_size, progress_callback
            )
            fallback_used = True
        elif plan.use_parallel and detection.file_size > 0:
            sha256_original = _parallel_compress(
                in_path, temp_out, plan, dict_bytes, detection.file_size, progress_callback
            )
        else:
            sha256_original = _stream_compress(
                in_path, temp_out, plan, dict_bytes, detection.file_size, progress_callback
            )

        compressed_size = temp_out.stat().st_size

        # If automatic/mode-selected compression did not reduce size, fall back to lossless passthrough
        if (
            codec is None
            and dict_path is None
            and detection.file_size > 0
            and effective_codec != PASSTHROUGH_CODEC
            and compressed_size >= detection.file_size
        ):
            sha256_original = _stream_passthrough(
                in_path, temp_out, plan.chunk_size, detection.file_size, progress_callback
            )
            compressed_size = temp_out.stat().st_size
            fallback_used = True
            effective_codec = PASSTHROUGH_CODEC
            effective_level = 0
            used_parallel = False
            strategy_reason = (
                f"{plan.reason} Output was not smaller than original ({detection.file_size} B); "
                "switched to lossless passthrough fallback."
            )
            if output_path is None:
                fallback_out = (OUTPUT_DIR / f"{in_path.name}{PASSTHROUGH_EXTENSION}").resolve()
                fallback_manifest = Path(f"{fallback_out}{MANIFEST_SUFFIX}")
                if fallback_out.exists() and not overwrite:
                    raise OverwriteError(
                        f"Output file already exists: {fallback_out}. Pass overwrite=True or --force to replace it."
                    )
                if fallback_manifest.exists() and not overwrite:
                    raise OverwriteError(
                        f"Manifest file already exists: {fallback_manifest}. Pass overwrite=True or --force to replace it."
                    )
                out_path = fallback_out
                manifest_path = fallback_manifest
                new_temp_out = out_path.with_name(f"{out_path.name}{TEMP_SUFFIX}")
                new_temp_manifest = manifest_path.with_name(f"{manifest_path.name}{TEMP_SUFFIX}")
                os.replace(temp_out, new_temp_out)
                temp_out = new_temp_out
                temp_manifest = new_temp_manifest

        sha256_compressed = compute_sha256(temp_out)
        elapsed = round(time.perf_counter() - start_time, 4)

        if detection.file_size > 0:
            compression_beneficial = (not fallback_used) and (compressed_size < detection.file_size)
            ratio = round(compressed_size / detection.file_size, 4)
            savings = round((1.0 - (compressed_size / detection.file_size)) * 100.0, 2)
        else:
            compression_beneficial = not fallback_used
            ratio = 1.0 if compressed_size == 0 else round(float(compressed_size), 4)
            savings = 0.0

        if not compression_beneficial and not fallback_used:
            strategy_reason = (
                f"{strategy_reason} Warning: forced codec '{effective_codec}' produced larger output "
                f"({compressed_size} B vs {detection.file_size} B original)."
            )

        effective_plan = CompressionPlan(
            codec=effective_codec,
            level=effective_level,
            chunk_size=plan.chunk_size,
            use_parallel=used_parallel,
            skip_recommended=plan.skip_recommended or fallback_used,
            mode=plan.mode,
            workers=plan.workers if used_parallel else 1,
            reason=strategy_reason,
        )

        manifest_data = {
            "dfc_version": APP_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "original_filename": in_path.name,
            "original_path": str(in_path),
            "compressed_filename": out_path.name,
            "compressed_path": str(out_path),
            "original_size": detection.file_size,
            "compressed_size": compressed_size,
            "compression_ratio": ratio,
            "space_savings_percent": savings,
            "codec": effective_codec,
            "compression_level": effective_level,
            "mode": plan.mode,
            "used_parallel": used_parallel,
            "compression_beneficial": compression_beneficial,
            "fallback_used": fallback_used,
            "sha256_original": sha256_original,
            "sha256_compressed": sha256_compressed,
            "dictionary_used": dict_used_str,
            "elapsed_seconds": elapsed,
            "detection": {
                "file_type": detection.file_type,
                "mime_type": detection.mime_type,
                "entropy": detection.entropy,
                "text_ratio": detection.text_ratio,
                "is_already_compressed": detection.is_already_compressed,
            },
            "strategy_reason": strategy_reason,
        }

        temp_manifest.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

        os.replace(temp_out, out_path)
        os.replace(temp_manifest, manifest_path)

        return CompressionResult(
            original_path=in_path,
            compressed_path=out_path,
            manifest_path=manifest_path,
            codec=effective_codec,
            level=effective_level,
            mode=plan.mode,
            original_size=detection.file_size,
            compressed_size=compressed_size,
            compression_ratio=ratio,
            space_savings_percent=savings,
            sha256_original=sha256_original,
            sha256_compressed=sha256_compressed,
            elapsed_seconds=elapsed,
            used_parallel=used_parallel,
            dictionary_used=dict_used_str,
            plan=effective_plan,
            compression_beneficial=compression_beneficial,
            fallback_used=fallback_used,
        )
    except DFCError:
        raise
    except OSError as exc:
        raise DFCError(f"I/O error during compression: {exc}") from exc
    finally:
        for leftover in (temp_out, temp_manifest):
            if leftover.exists():
                try:
                    leftover.unlink()
                except OSError:
                    pass
