"""File type, entropy, and compressibility detection module."""

from __future__ import annotations

import math
import mimetypes
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from config import (
    HIGH_ENTROPY_THRESHOLD,
    SAMPLE_READ_BYTES,
    TEXT_RATIO_THRESHOLD,
    FileValidationError,
)

# Magic byte signatures: (offset, signature_bytes, file_type, mime_type, already_compressed)
MAGIC_SIGNATURES: tuple[tuple[int, bytes, str, str, bool], ...] = (
    (0, b"\x1f\x8b\x08", "GZIP Archive", "application/gzip", True),
    (0, b"BZh", "BZIP2 Archive", "application/x-bzip2", True),
    (0, b"\xfd7zXZ\x00", "XZ/LZMA Archive", "application/x-xz", True),
    (0, b"\x28\xb5\x2f\xfd", "Zstandard Archive", "application/zstd", True),
    (0, b"PK\x03\x04", "ZIP Archive", "application/zip", True),
    (0, b"PK\x05\x06", "ZIP Archive (Empty)", "application/zip", True),
    (0, b"Rar!\x1a\x07", "RAR Archive", "application/vnd.rar", True),
    (0, b"7z\xbc\xaf\x27\x1c", "7-Zip Archive", "application/x-7z-compressed", True),
    (0, b"\x89PNG\r\n\x1a\n", "PNG Image", "image/png", True),
    (0, b"\xff\xd8\xff", "JPEG Image", "image/jpeg", True),
    (0, b"GIF87a", "GIF Image", "image/gif", True),
    (0, b"GIF89a", "GIF Image", "image/gif", True),
    (0, b"%PDF-", "PDF Document", "application/pdf", True),
    (0, b"ID3", "MP3 Audio", "audio/mpeg", True),
    (0, b"\xff\xfb", "MP3 Audio", "audio/mpeg", True),
    (0, b"OggS", "OGG Media", "audio/ogg", True),
    (0, b"fLaC", "FLAC Audio", "audio/flac", True),
    (0, b"\x1a\x45\xdf\xa3", "Matroska/WebM Video", "video/webm", True),
    (0, b"wOF2", "WOFF2 Font", "font/woff2", True),
    (4, b"ftyp", "MP4/ISO Media", "video/mp4", True),
    (0, b"SQLite format 3\x00", "SQLite Database", "application/vnd.sqlite3", False),
    (0, b"\x7fELF", "ELF Executable", "application/x-executable", False),
    (0, b"MZ", "Windows PE Executable", "application/vnd.microsoft.portable-executable", False),
    (0, b"BM", "BMP Image", "image/bmp", False),
    (257, b"ustar", "TAR Archive", "application/x-tar", False),
)

COMPRESSED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".gz",
        ".gzip",
        ".bz2",
        ".xz",
        ".lzma",
        ".zst",
        ".zstd",
        ".br",
        ".zip",
        ".rar",
        ".7z",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".mp3",
        ".mp4",
        ".mkv",
        ".webm",
        ".aac",
        ".ogg",
        ".flac",
        ".woff2",
        ".docx",
        ".xlsx",
        ".pptx",
    }
)

TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".txt",
        ".csv",
        ".tsv",
        ".json",
        ".jsonl",
        ".xml",
        ".html",
        ".htm",
        ".css",
        ".js",
        ".ts",
        ".py",
        ".java",
        ".c",
        ".cpp",
        ".h",
        ".md",
        ".rst",
        ".log",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".sql",
        ".sh",
        ".bat",
        ".ps1",
    }
)


@dataclass(frozen=True)
class DetectionResult:
    """Structured metadata returned by file detection."""

    file_path: Path
    file_size: int
    file_type: str
    mime_type: str
    extension: str
    entropy: float
    text_ratio: float
    is_already_compressed: bool
    is_empty: bool
    is_text: bool
    sample_size: int


def calculate_entropy(data: bytes) -> float:
    """Compute Shannon entropy (0.0 to 8.0 bits/byte) of a byte buffer."""
    if not data:
        return 0.0
    length = len(data)
    counts = Counter(data)
    entropy = 0.0
    for count in counts.values():
        probability = count / length
        entropy -= probability * math.log2(probability)
    return round(entropy, 4)


def calculate_text_ratio(data: bytes) -> float:
    """Return the proportion of printable/whitespace text bytes in a sample."""
    if not data:
        return 1.0

    # Fast check for printable ASCII + common whitespace (\t, \n, \r)
    text_bytes = sum(
        1 for b in data if (32 <= b <= 126) or b in (9, 10, 13)
    )
    ascii_ratio = text_bytes / len(data)

    # Also check valid UTF-8 decoding (trimming up to 3 trailing bytes in case of split multibyte char)
    utf8_valid = False
    for trim in range(4):
        end = len(data) - trim
        if end <= 0:
            break
        try:
            decoded = data[:end].decode("utf-8")
            # Reject if there are many NUL or control characters
            control_count = sum(
                1 for ch in decoded if ord(ch) < 32 and ch not in ("\t", "\n", "\r")
            )
            if control_count / max(1, len(decoded)) < 0.02:
                utf8_valid = True
            break
        except UnicodeDecodeError:
            continue

    if utf8_valid:
        return round(max(ascii_ratio, 0.95), 4)
    return round(ascii_ratio, 4)


def _match_magic_bytes(sample: bytes) -> tuple[str, str, bool] | None:
    """Match magic byte signatures against the file header sample."""
    # Special check for RIFF containers (WEBP vs WAVE)
    if len(sample) >= 12 and sample[:4] == b"RIFF":
        riff_type = sample[8:12]
        if riff_type == b"WEBP":
            return ("WebP Image", "image/webp", True)
        if riff_type == b"WAVE":
            return ("WAV Audio", "audio/wav", False)

    for offset, signature, file_type, mime_type, is_compressed in MAGIC_SIGNATURES:
        end = offset + len(signature)
        if len(sample) >= end and sample[offset:end] == signature:
            return (file_type, mime_type, is_compressed)
    return None


def detect_file(file_path: str | Path, sample_bytes: int = SAMPLE_READ_BYTES) -> DetectionResult:
    """Analyze a file's magic bytes, MIME type, entropy, and text ratio."""
    path = Path(file_path)
    if not path.exists():
        raise FileValidationError(f"File not found: {path}")
    if not path.is_file():
        raise FileValidationError(f"Path is not a regular file: {path}")

    file_size = path.stat().st_size
    extension = path.suffix.lower()

    if file_size == 0:
        guessed_mime, _ = mimetypes.guess_type(str(path))
        return DetectionResult(
            file_path=path,
            file_size=0,
            file_type="Empty File",
            mime_type=guessed_mime or "application/x-empty",
            extension=extension,
            entropy=0.0,
            text_ratio=1.0,
            is_already_compressed=False,
            is_empty=True,
            is_text=extension in TEXT_EXTENSIONS,
            sample_size=0,
        )

    with path.open("rb") as handle:
        sample = handle.read(sample_bytes)

    entropy = calculate_entropy(sample)
    text_ratio = calculate_text_ratio(sample)
    magic_match = _match_magic_bytes(sample)

    guessed_mime, _ = mimetypes.guess_type(str(path))
    is_text = text_ratio >= TEXT_RATIO_THRESHOLD and (magic_match is None)

    if magic_match is not None:
        file_type, mime_type, magic_compressed = magic_match
    elif extension == ".json" and is_text:
        file_type, mime_type, magic_compressed = ("JSON Document", "application/json", False)
    elif extension == ".csv" and is_text:
        file_type, mime_type, magic_compressed = ("CSV Spreadsheet", "text/csv", False)
    elif extension == ".log" and is_text:
        file_type, mime_type, magic_compressed = ("Log File", "text/plain", False)
    elif is_text or extension in TEXT_EXTENSIONS:
        file_type = f"Text File ({extension.lstrip('.').upper()})" if extension else "Plain Text"
        mime_type = guessed_mime or "text/plain"
        magic_compressed = False
    else:
        file_type = f"Binary Data ({extension.lstrip('.').upper()})" if extension else "Binary Data"
        mime_type = guessed_mime or "application/octet-stream"
        magic_compressed = False

    is_already_compressed = (
        magic_compressed
        or (extension in COMPRESSED_EXTENSIONS)
        or (entropy >= HIGH_ENTROPY_THRESHOLD and text_ratio < 0.5)
    )

    return DetectionResult(
        file_path=path,
        file_size=file_size,
        file_type=file_type,
        mime_type=mime_type,
        extension=extension,
        entropy=entropy,
        text_ratio=text_ratio,
        is_already_compressed=is_already_compressed,
        is_empty=False,
        is_text=is_text,
        sample_size=len(sample),
    )
