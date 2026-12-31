"""Configuration constants, defaults, and custom exceptions for DFC."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Dynamic File Compression Utility (DFC)"
APP_SHORT_NAME = "DFC"
APP_VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
DICTIONARIES_DIR = BASE_DIR / "dictionaries"
SAMPLES_DIR = BASE_DIR / "samples"

MANIFEST_SUFFIX = ".dfc.json"
TEMP_SUFFIX = ".dfc.tmp"
PASSTHROUGH_CODEC = "none"
PASSTHROUGH_EXTENSION = ".dfc"
AUTO_COMPARE_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB

SUPPORTED_CODECS: tuple[str, ...] = ("gzip", "bz2", "lzma", "zstd", "brotli")
SUPPORTED_MODES: tuple[str, ...] = ("auto", "fast", "balanced", "max")

CODEC_EXTENSIONS: dict[str, str] = {
    "gzip": ".gz",
    "bz2": ".bz2",
    "lzma": ".xz",
    "zstd": ".zst",
    "brotli": ".br",
}

EXTENSION_TO_CODEC: dict[str, str] = {
    ".gz": "gzip",
    ".gzip": "gzip",
    ".bz2": "bz2",
    ".xz": "lzma",
    ".lzma": "lzma",
    ".zst": "zstd",
    ".zstd": "zstd",
    ".br": "brotli",
}

DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MiB
LARGE_CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB
PARALLEL_THRESHOLD_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_PARALLEL_WORKERS = min(4, max(1, os.cpu_count() or 2))

HIGH_ENTROPY_THRESHOLD = 7.5
TEXT_RATIO_THRESHOLD = 0.85
SAMPLE_READ_BYTES = 65536  # 64 KiB
MIN_DISK_MARGIN_BYTES = 1024 * 1024  # 1 MiB safety buffer


class DFCError(Exception):
    """Base exception for Dynamic File Compression Utility."""


class FileValidationError(DFCError):
    """Raised when an input or output file path is invalid or missing."""


class UnsupportedFormatError(DFCError):
    """Raised when a codec or file format is unsupported."""


class CorruptedDataError(DFCError):
    """Raised when compressed data or manifest is corrupted or invalid."""


class InsufficientSpaceError(DFCError):
    """Raised when there is not enough free disk space for the operation."""


class OverwriteError(DFCError):
    """Raised when an output file already exists and overwrite is disabled."""


class DictionaryTrainingError(DFCError):
    """Raised when Zstandard dictionary training fails or has insufficient data."""


class ArchiveSecurityError(DFCError):
    """Raised when an archive contains unsafe paths (e.g., path traversal)."""
