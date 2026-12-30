"""Zstandard dictionary training module for small structured files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import zstandard as zstd

from config import (
    DICTIONARIES_DIR,
    SAMPLES_DIR,
    TEMP_SUFFIX,
    DictionaryTrainingError,
    FileValidationError,
    OverwriteError,
)

SUPPORTED_DICT_EXTENSIONS: frozenset[str] = frozenset({".txt", ".json", ".jsonl", ".csv", ".log"})
DEFAULT_DICT_SIZE = 32 * 1024  # 32 KiB
MIN_SAMPLE_BYTES = 512
MIN_SAMPLE_COUNT = 5


@dataclass(frozen=True)
class DictionaryTrainingResult:
    """Summary of a Zstandard dictionary training run."""

    dictionary_path: Path
    dictionary_size: int
    sample_files_count: int
    sample_chunks_count: int
    total_sample_bytes: int


def _collect_samples(source_paths: list[Path]) -> tuple[list[bytes], int]:
    """Collect sample byte chunks from files or directories."""
    samples: list[bytes] = []
    file_count = 0

    for src in source_paths:
        if not src.exists():
            raise FileValidationError(f"Training source not found: {src}")
        candidates = (
            [p for p in sorted(src.rglob("*")) if p.is_file() and p.suffix.lower() in SUPPORTED_DICT_EXTENSIONS]
            if src.is_dir()
            else [src]
        )
        for file_path in candidates:
            data = file_path.read_bytes()
            if not data:
                continue
            file_count += 1
            # Split larger files into ~512 B chunks so Zstd trainer gets diverse samples
            if len(data) > 1024:
                chunk_size = 512
                for offset in range(0, len(data), chunk_size):
                    chunk = data[offset : offset + chunk_size]
                    if len(chunk) >= 64:
                        samples.append(chunk)
            else:
                samples.append(data)

    return samples, file_count


def train_dictionary(
    sources: list[str | Path] | None = None,
    output_path: str | Path | None = None,
    dict_size: int = DEFAULT_DICT_SIZE,
    overwrite: bool = True,
) -> DictionaryTrainingResult:
    """Train a Zstandard compression dictionary from sample text/JSON/CSV/log files."""
    if sources:
        source_paths = [Path(s).resolve() for s in sources]
    else:
        source_paths = [SAMPLES_DIR.resolve()]

    samples, file_count = _collect_samples(source_paths)
    total_bytes = sum(len(s) for s in samples)

    if file_count == 0 or len(samples) < MIN_SAMPLE_COUNT or total_bytes < MIN_SAMPLE_BYTES:
        raise DictionaryTrainingError(
            f"Insufficient training samples: found {file_count} files, "
            f"{len(samples)} chunks, {total_bytes} bytes. "
            f"Need at least {MIN_SAMPLE_COUNT} sample chunks and {MIN_SAMPLE_BYTES} bytes."
        )

    DICTIONARIES_DIR.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        out_path = (DICTIONARIES_DIR / "dfc_dict.zdict").resolve()
    else:
        out_path = Path(output_path).resolve()
        if out_path.is_dir():
            out_path = out_path / "dfc_dict.zdict"

    if out_path.exists() and not overwrite:
        raise OverwriteError(f"Dictionary already exists: {out_path}")

    effective_dict_size = min(dict_size, max(256, total_bytes // 10))
    temp_out = out_path.with_name(f"{out_path.name}{TEMP_SUFFIX}")

    try:
        trained = zstd.train_dictionary(effective_dict_size, samples)
        dict_bytes = trained.as_bytes()
        temp_out.write_bytes(dict_bytes)
        os.replace(temp_out, out_path)
        return DictionaryTrainingResult(
            dictionary_path=out_path,
            dictionary_size=len(dict_bytes),
            sample_files_count=file_count,
            sample_chunks_count=len(samples),
            total_sample_bytes=total_bytes,
        )
    except zstd.ZstdError as exc:
        raise DictionaryTrainingError(f"Zstandard dictionary training failed: {exc}") from exc
    finally:
        if temp_out.exists():
            try:
                temp_out.unlink()
            except OSError:
                pass
