"""Folder archiving and safe extraction using TAR + Zstandard."""

from __future__ import annotations

import hashlib
import json
import os
import tarfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable

import zstandard as zstd

from compress import check_disk_space, compute_sha256
from config import (
    APP_VERSION,
    MANIFEST_SUFFIX,
    OUTPUT_DIR,
    TEMP_SUFFIX,
    ArchiveSecurityError,
    CorruptedDataError,
    DFCError,
    FileValidationError,
    OverwriteError,
)

ProgressCallback = Callable[[int, int], None]


@dataclass(frozen=True)
class ArchiveResult:
    """Result summary returned after archiving a folder."""

    source_folder: Path
    archive_path: Path
    manifest_path: Path
    file_count: int
    total_original_size: int
    compressed_size: int
    compression_ratio: float
    sha256_archive: str
    elapsed_seconds: float


@dataclass(frozen=True)
class ExtractionResult:
    """Result summary returned after extracting a TAR+Zstd archive."""

    archive_path: Path
    destination_dir: Path
    extracted_files_count: int
    elapsed_seconds: float


def _validate_tar_member(member: tarfile.TarInfo, dest_dir: Path) -> Path:
    """Ensure a tar member path cannot escape dest_dir (prevent path traversal)."""
    raw_name = member.name.replace("\\", "/")
    posix_path = PurePosixPath(raw_name)

    if posix_path.is_absolute() or raw_name.startswith("/") or (len(raw_name) >= 2 and raw_name[1] == ":"):
        raise ArchiveSecurityError(f"Blocked absolute path in archive: '{member.name}'")

    if ".." in posix_path.parts:
        raise ArchiveSecurityError(f"Blocked path traversal ('..') in archive: '{member.name}'")

    if member.issym() or member.islnk():
        link_target = Path(member.linkname)
        if link_target.is_absolute() or ".." in PurePosixPath(member.linkname.replace("\\", "/")).parts:
            raise ArchiveSecurityError(
                f"Blocked unsafe link '{member.name}' -> '{member.linkname}'"
            )

    resolved_dest = dest_dir.resolve()
    resolved_target = (resolved_dest / raw_name).resolve()
    try:
        resolved_target.relative_to(resolved_dest)
    except ValueError as exc:
        raise ArchiveSecurityError(
            f"Blocked archive member escaping destination directory: '{member.name}'"
        ) from exc

    return resolved_target


def archive_folder(
    folder_path: str | Path,
    output_path: str | Path | None = None,
    level: int = 6,
    overwrite: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> ArchiveResult:
    """Archive a folder into a .tar.zst file while preserving directory structure."""
    start_time = time.perf_counter()
    src_dir = Path(folder_path).resolve()
    if not src_dir.exists():
        raise FileValidationError(f"Source folder does not exist: {src_dir}")
    if not src_dir.is_dir():
        raise FileValidationError(f"Source path is not a directory: {src_dir}")

    if output_path is None:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = (OUTPUT_DIR / f"{src_dir.name}.tar.zst").resolve()
    else:
        out_path = Path(output_path).resolve()
        if out_path.is_dir():
            out_path = out_path / f"{src_dir.name}.tar.zst"

    if out_path.exists() and not overwrite:
        raise OverwriteError(f"Archive already exists: {out_path}. Pass overwrite=True or --force.")

    manifest_path = Path(f"{out_path}{MANIFEST_SUFFIX}")
    if manifest_path.exists() and not overwrite:
        raise OverwriteError(f"Archive manifest already exists: {manifest_path}")

    all_files = [p for p in sorted(src_dir.rglob("*")) if p.is_file()]
    total_original_size = sum(p.stat().st_size for p in all_files)
    check_disk_space(out_path.parent, total_original_size)

    temp_out = out_path.with_name(f"{out_path.name}{TEMP_SUFFIX}")
    temp_manifest = manifest_path.with_name(f"{manifest_path.name}{TEMP_SUFFIX}")

    try:
        cctx = zstd.ZstdCompressor(level=level)
        processed_files = 0
        total_files = max(1, len(all_files))

        with temp_out.open("wb") as raw_f:
            with cctx.stream_writer(raw_f, closefd=False) as zstd_stream:
                with tarfile.open(fileobj=zstd_stream, mode="w|") as tar:
                    # Add root directory entry and all subdirectories/files preserving hierarchy
                    tar.add(src_dir, arcname=src_dir.name, recursive=False)
                    for item in sorted(src_dir.rglob("*")):
                        rel_name = Path(src_dir.name) / item.relative_to(src_dir)
                        tar.add(item, arcname=rel_name.as_posix(), recursive=False)
                        if item.is_file():
                            processed_files += 1
                            if progress_callback:
                                progress_callback(processed_files, total_files)

        if progress_callback and not all_files:
            progress_callback(1, 1)

        compressed_size = temp_out.stat().st_size
        sha256_archive = compute_sha256(temp_out)
        elapsed = round(time.perf_counter() - start_time, 4)
        ratio = round(compressed_size / total_original_size, 4) if total_original_size > 0 else 1.0

        manifest_data = {
            "dfc_version": APP_VERSION,
            "type": "tar.zst_archive",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_folder": str(src_dir),
            "archive_filename": out_path.name,
            "file_count": len(all_files),
            "total_original_size": total_original_size,
            "compressed_size": compressed_size,
            "compression_ratio": ratio,
            "codec": "tar+zstd",
            "compression_level": level,
            "sha256_archive": sha256_archive,
            "elapsed_seconds": elapsed,
        }
        temp_manifest.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

        os.replace(temp_out, out_path)
        os.replace(temp_manifest, manifest_path)

        return ArchiveResult(
            source_folder=src_dir,
            archive_path=out_path,
            manifest_path=manifest_path,
            file_count=len(all_files),
            total_original_size=total_original_size,
            compressed_size=compressed_size,
            compression_ratio=ratio,
            sha256_archive=sha256_archive,
            elapsed_seconds=elapsed,
        )
    except DFCError:
        raise
    except (OSError, tarfile.TarError, zstd.ZstdError) as exc:
        raise DFCError(f"Failed to archive folder '{src_dir}': {exc}") from exc
    finally:
        for leftover in (temp_out, temp_manifest):
            if leftover.exists():
                try:
                    leftover.unlink()
                except OSError:
                    pass


def extract_archive(
    archive_path: str | Path,
    destination_dir: str | Path | None = None,
    overwrite: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> ExtractionResult:
    """Safely extract a .tar.zst archive with path-traversal protection."""
    start_time = time.perf_counter()
    in_path = Path(archive_path).resolve()
    if not in_path.exists() or not in_path.is_file():
        raise FileValidationError(f"Archive file not found: {in_path}")

    dest_dir = Path(destination_dir).resolve() if destination_dir else (OUTPUT_DIR / "extracted").resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    check_disk_space(dest_dir, in_path.stat().st_size * 2)

    extracted_count = 0
    try:
        dctx = zstd.ZstdDecompressor()
        with in_path.open("rb") as raw_f:
            with dctx.stream_reader(raw_f) as zstd_stream:
                with tarfile.open(fileobj=zstd_stream, mode="r|") as tar:
                    for member in tar:
                        target_path = _validate_tar_member(member, dest_dir)
                        if member.isdir():
                            target_path.mkdir(parents=True, exist_ok=True)
                        elif member.isreg():
                            if target_path.exists() and not overwrite:
                                raise OverwriteError(
                                    f"Target file already exists during extraction: {target_path}"
                                )
                            target_path.parent.mkdir(parents=True, exist_ok=True)
                            src_obj = tar.extractfile(member)
                            if src_obj is None:
                                raise CorruptedDataError(f"Could not read archive member: {member.name}")
                            with src_obj, target_path.open("wb") as out_f:
                                while True:
                                    chunk = src_obj.read(1024 * 1024)
                                    if not chunk:
                                        break
                                    out_f.write(chunk)
                            extracted_count += 1
                            if progress_callback:
                                progress_callback(extracted_count, extracted_count)
                        else:
                            # Skip special device/fifo entries safely
                            continue

        elapsed = round(time.perf_counter() - start_time, 4)
        return ExtractionResult(
            archive_path=in_path,
            destination_dir=dest_dir,
            extracted_files_count=extracted_count,
            elapsed_seconds=elapsed,
        )
    except (ArchiveSecurityError, OverwriteError, CorruptedDataError, FileValidationError):
        raise
    except (tarfile.TarError, zstd.ZstdError, EOFError, OSError) as exc:
        raise CorruptedDataError(f"Archive extraction failed for '{in_path.name}': {exc}") from exc
