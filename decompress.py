"""Streaming file decompression module with automatic format detection."""

from __future__ import annotations

import bz2
import gzip
import hashlib
import json
import lzma
import os
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import brotli
import zstandard as zstd

from compress import check_disk_space
from config import (
    CODEC_EXTENSIONS,
    DEFAULT_CHUNK_SIZE,
    EXTENSION_TO_CODEC,
    MANIFEST_SUFFIX,
    OUTPUT_DIR,
    PASSTHROUGH_CODEC,
    PASSTHROUGH_EXTENSION,
    SUPPORTED_CODECS,
    TEMP_SUFFIX,
    CorruptedDataError,
    DFCError,
    FileValidationError,
    OverwriteError,
    UnsupportedFormatError,
)

ProgressCallback = Callable[[int, int], None]


@dataclass(frozen=True)
class DecompressionResult:
    """Result summary returned after decompressing a file."""

    compressed_path: Path
    output_path: Path
    codec: str
    compressed_size: int
    decompressed_size: int
    sha256_decompressed: str
    elapsed_seconds: float
    manifest_used: Path | None


def _load_manifest_if_present(compressed_path: Path) -> tuple[dict | None, Path | None]:
    """Load the .dfc.json manifest associated with compressed_path if it exists."""
    manifest_path = Path(f"{compressed_path}{MANIFEST_SUFFIX}")
    if not manifest_path.exists():
        return None, None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data, manifest_path
    except (OSError, json.JSONDecodeError) as exc:
        raise CorruptedDataError(f"Invalid manifest JSON at '{manifest_path}': {exc}") from exc
    return None, None


def detect_compression_codec(compressed_path: Path, manifest: dict | None = None) -> str:
    """Identify the compression codec using manifest, magic bytes, or file extension."""
    if manifest and isinstance(manifest.get("codec"), str):
        codec = manifest["codec"].lower().strip()
        if codec in SUPPORTED_CODECS or codec == PASSTHROUGH_CODEC:
            return codec

    with compressed_path.open("rb") as handle:
        header = handle.read(8)

    if header.startswith(b"\x1f\x8b"):
        return "gzip"
    if header.startswith(b"BZh"):
        return "bz2"
    if header.startswith(b"\xfd7zXZ\x00"):
        return "lzma"
    if header.startswith(b"\x28\xb5\x2f\xfd"):
        return "zstd"

    ext = compressed_path.suffix.lower()
    if ext == PASSTHROUGH_EXTENSION:
        return PASSTHROUGH_CODEC
    if ext in EXTENSION_TO_CODEC:
        return EXTENSION_TO_CODEC[ext]

    raise UnsupportedFormatError(
        f"Cannot determine compression format for '{compressed_path.name}'. "
        f"Supported extensions: {', '.join(sorted(EXTENSION_TO_CODEC))}"
    )


def _derive_output_path(
    compressed_path: Path,
    output_path: str | Path | None,
    codec: str,
    manifest: dict | None,
) -> Path:
    """Determine the target restored file path."""
    if output_path is not None:
        target = Path(output_path).resolve()
        if target.is_dir():
            name = _derive_default_filename(compressed_path, codec, manifest)
            return target / name
        return target

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    name = _derive_default_filename(compressed_path, codec, manifest)
    return (OUTPUT_DIR / name).resolve()


def _derive_default_filename(compressed_path: Path, codec: str, manifest: dict | None) -> str:
    """Derive original filename from manifest or by stripping codec extension."""
    if manifest and isinstance(manifest.get("original_filename"), str) and manifest["original_filename"]:
        return Path(manifest["original_filename"]).name

    expected_ext = PASSTHROUGH_EXTENSION if codec == PASSTHROUGH_CODEC else CODEC_EXTENSIONS.get(codec, "")
    name = compressed_path.name
    if expected_ext and name.lower().endswith(expected_ext):
        stripped = name[: -len(expected_ext)]
        if stripped:
            return stripped
    if compressed_path.suffix.lower() in EXTENSION_TO_CODEC and compressed_path.stem:
        return compressed_path.stem
    return f"{name}.restored"


def decompress_file(
    input_path: str | Path,
    output_path: str | Path | None = None,
    codec: str | None = None,
    dict_path: str | Path | None = None,
    overwrite: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> DecompressionResult:
    """Decompress a supported file safely using streaming I/O and atomic replacement."""
    start_time = time.perf_counter()
    in_path = Path(input_path).resolve()
    if not in_path.exists():
        raise FileValidationError(f"Compressed file does not exist: {in_path}")
    if not in_path.is_file():
        raise FileValidationError(f"Input path is not a file: {in_path}")

    compressed_size = in_path.stat().st_size
    manifest, manifest_path = _load_manifest_if_present(in_path)
    detected_codec = codec.lower().strip() if codec else detect_compression_codec(in_path, manifest)

    if compressed_size == 0 and not (
        detected_codec == PASSTHROUGH_CODEC and manifest and manifest.get("original_size") == 0
    ):
        raise CorruptedDataError(f"Compressed file is empty (0 bytes): {in_path}")

    if detected_codec not in SUPPORTED_CODECS and detected_codec != PASSTHROUGH_CODEC:
        raise UnsupportedFormatError(
            f"Unsupported codec '{detected_codec}'. Supported: {', '.join(SUPPORTED_CODECS)}"
        )

    out_path = _derive_output_path(in_path, output_path, detected_codec, manifest)
    if out_path == in_path:
        raise FileValidationError("Output path cannot be the same as the compressed input path.")
    if out_path.exists() and not overwrite:
        raise OverwriteError(
            f"Target file already exists: {out_path}. Pass overwrite=True or --force to replace it."
        )

    dict_bytes: bytes | None = None
    effective_dict = dict_path or (manifest.get("dictionary_used") if manifest else None)
    if effective_dict:
        d_path = Path(effective_dict)
        if d_path.exists() and d_path.is_file():
            dict_bytes = d_path.read_bytes()
        elif dict_path is not None:
            raise FileValidationError(f"Dictionary file not found: {d_path}")

    estimated_needed = int(manifest.get("original_size", compressed_size * 2)) if manifest else compressed_size * 2
    check_disk_space(out_path.parent, max(0, estimated_needed))

    temp_out = out_path.with_name(f"{out_path.name}{TEMP_SUFFIX}")
    digest = hashlib.sha256()
    chunk_size = DEFAULT_CHUNK_SIZE

    try:
        with temp_out.open("wb") as out_f:
            if detected_codec == PASSTHROUGH_CODEC:
                with in_path.open("rb") as in_f:
                    while True:
                        chunk = in_f.read(chunk_size)
                        if not chunk:
                            break
                        digest.update(chunk)
                        out_f.write(chunk)
                        if progress_callback:
                            progress_callback(in_f.tell(), max(1, compressed_size))

            elif detected_codec == "gzip":
                with gzip.open(in_path, "rb") as gz_f:
                    while True:
                        chunk = gz_f.read(chunk_size)
                        if not chunk:
                            break
                        digest.update(chunk)
                        out_f.write(chunk)
                        if progress_callback:
                            progress_callback(in_path.stat().st_size, compressed_size)

            elif detected_codec == "bz2":
                with bz2.open(in_path, "rb") as bz_f:
                    while True:
                        chunk = bz_f.read(chunk_size)
                        if not chunk:
                            break
                        digest.update(chunk)
                        out_f.write(chunk)
                        if progress_callback:
                            progress_callback(compressed_size, compressed_size)

            elif detected_codec == "lzma":
                with lzma.open(in_path, "rb") as xz_f:
                    while True:
                        chunk = xz_f.read(chunk_size)
                        if not chunk:
                            break
                        digest.update(chunk)
                        out_f.write(chunk)
                        if progress_callback:
                            progress_callback(compressed_size, compressed_size)

            elif detected_codec == "zstd":
                dict_data = zstd.ZstdCompressionDict(dict_bytes) if dict_bytes else None
                dctx = zstd.ZstdDecompressor(dict_data=dict_data)
                with in_path.open("rb") as in_f:
                    with dctx.stream_reader(in_f) as reader:
                        while True:
                            chunk = reader.read(chunk_size)
                            if not chunk:
                                break
                            digest.update(chunk)
                            out_f.write(chunk)
                            if progress_callback:
                                progress_callback(in_f.tell(), compressed_size)

            elif detected_codec == "brotli":
                decompressor = brotli.Decompressor()
                with in_path.open("rb") as in_f:
                    while True:
                        chunk = in_f.read(chunk_size)
                        if not chunk:
                            break
                        decompressed = decompressor.process(chunk)
                        if decompressed:
                            digest.update(decompressed)
                            out_f.write(decompressed)
                        if progress_callback:
                            progress_callback(in_f.tell(), compressed_size)
                if not decompressor.is_finished():
                    raise CorruptedDataError(
                        f"Truncated or incomplete Brotli stream in '{in_path}'."
                    )

        decompressed_size = temp_out.stat().st_size
        os.replace(temp_out, out_path)
        elapsed = round(time.perf_counter() - start_time, 4)

        if progress_callback:
            progress_callback(compressed_size, compressed_size)

        return DecompressionResult(
            compressed_path=in_path,
            output_path=out_path,
            codec=detected_codec,
            compressed_size=compressed_size,
            decompressed_size=decompressed_size,
            sha256_decompressed=digest.hexdigest(),
            elapsed_seconds=elapsed,
            manifest_used=manifest_path,
        )

    except (
        EOFError,
        OSError,
        zlib.error,
        lzma.LZMAError,
        zstd.ZstdError,
        brotli.error,
    ) as exc:
        raise CorruptedDataError(
            f"Decompression failed ({detected_codec}) for '{in_path.name}': {exc}"
        ) from exc
    except DFCError:
        raise
    finally:
        if temp_out.exists():
            try:
                temp_out.unlink()
            except OSError:
                pass
