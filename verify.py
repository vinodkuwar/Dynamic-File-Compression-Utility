"""Integrity verification module for compressed files and .dfc.json manifests."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from compress import compute_sha256
from config import MANIFEST_SUFFIX, CorruptedDataError, FileValidationError
from decompress import decompress_file


@dataclass(frozen=True)
class VerificationResult:
    """Detailed verification report."""

    status: str  # "PASS" or "FAIL"
    passed: bool
    manifest_path: Path
    compressed_path: Path
    codec: str
    expected_sha256: str
    actual_sha256: str
    expected_size: int
    actual_size: int
    compressed_hash_match: bool
    decompressed_hash_match: bool
    size_match: bool
    original_file_match: bool | None
    message: str


def _resolve_manifest_and_compressed(target_path: str | Path) -> tuple[Path, dict, Path]:
    """Resolve both manifest (.dfc.json) and compressed file paths from either input."""
    path = Path(target_path).resolve()
    if not path.exists():
        raise FileValidationError(f"Verification target not found: {path}")

    if path.name.endswith(MANIFEST_SUFFIX):
        manifest_path = path
        compressed_candidate = Path(str(path)[: -len(MANIFEST_SUFFIX)])
    else:
        compressed_candidate = path
        manifest_path = Path(f"{path}{MANIFEST_SUFFIX}")

    if not manifest_path.exists():
        raise FileValidationError(f"Manifest file not found: {manifest_path}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CorruptedDataError(f"Failed to parse manifest '{manifest_path}': {exc}") from exc

    required_keys = {
        "codec",
        "original_size",
        "compressed_size",
        "sha256_original",
        "sha256_compressed",
    }
    missing = required_keys - set(manifest.keys())
    if missing:
        raise CorruptedDataError(f"Manifest is missing required fields: {sorted(missing)}")

    if not compressed_candidate.exists():
        recorded = manifest.get("compressed_path")
        if recorded and Path(recorded).exists():
            compressed_candidate = Path(recorded)
        else:
            raise FileValidationError(f"Compressed file not found: {compressed_candidate}")

    return manifest_path, manifest, compressed_candidate


def verify_compression(
    target_path: str | Path,
    restored_output_path: str | Path | None = None,
) -> VerificationResult:
    """Verify compressed file integrity, round-trip decompression, SHA-256, and sizes.

    Never deletes the original file.
    """
    manifest_path, manifest, compressed_path = _resolve_manifest_and_compressed(target_path)

    expected_orig_sha = str(manifest["sha256_original"])
    expected_comp_sha = str(manifest["sha256_compressed"])
    expected_orig_size = int(manifest["original_size"])
    expected_comp_size = int(manifest["compressed_size"])
    codec = str(manifest["codec"])

    actual_comp_size = compressed_path.stat().st_size
    actual_comp_sha = compute_sha256(compressed_path)
    compressed_hash_match = (actual_comp_sha == expected_comp_sha) and (
        actual_comp_size == expected_comp_size
    )

    if restored_output_path is not None:
        restored_path = Path(restored_output_path).resolve()
        decomp = decompress_file(
            compressed_path,
            output_path=restored_path,
            codec=codec,
            overwrite=True,
        )
        actual_orig_sha = decomp.sha256_decompressed
        actual_orig_size = decomp.decompressed_size
    else:
        with tempfile.TemporaryDirectory(prefix="dfc_verify_") as tmp_dir:
            temp_restored = Path(tmp_dir) / "restored.bin"
            decomp = decompress_file(
                compressed_path,
                output_path=temp_restored,
                codec=codec,
                overwrite=True,
            )
            actual_orig_sha = decomp.sha256_decompressed
            actual_orig_size = decomp.decompressed_size

    decompressed_hash_match = actual_orig_sha == expected_orig_sha
    size_match = actual_orig_size == expected_orig_size

    original_file_match: bool | None = None
    orig_path_str = manifest.get("original_path")
    if orig_path_str:
        orig_path = Path(orig_path_str)
        if orig_path.exists() and orig_path.is_file():
            original_file_match = compute_sha256(orig_path) == actual_orig_sha

    passed = (
        compressed_hash_match
        and decompressed_hash_match
        and size_match
        and (original_file_match is not False)
    )
    status = "PASS" if passed else "FAIL"

    if passed:
        message = (
            f"Verification PASS: SHA-256 ({actual_orig_sha[:12]}...) and size "
            f"({actual_orig_size} bytes) match."
        )
    else:
        reasons = []
        if not compressed_hash_match:
            reasons.append("compressed file hash/size mismatch")
        if not decompressed_hash_match:
            reasons.append("decompressed SHA-256 mismatch")
        if not size_match:
            reasons.append(f"size mismatch ({actual_orig_size} != {expected_orig_size})")
        if original_file_match is False:
            reasons.append("original file on disk differs from decompressed output")
        message = f"Verification FAIL: {', '.join(reasons)}."

    return VerificationResult(
        status=status,
        passed=passed,
        manifest_path=manifest_path,
        compressed_path=compressed_path,
        codec=codec,
        expected_sha256=expected_orig_sha,
        actual_sha256=actual_orig_sha,
        expected_size=expected_orig_size,
        actual_size=actual_orig_size,
        compressed_hash_match=compressed_hash_match,
        decompressed_hash_match=decompressed_hash_match,
        size_match=size_match,
        original_file_match=original_file_match,
        message=message,
    )
