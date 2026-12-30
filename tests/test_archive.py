"""Unit tests for archive.py (TAR + Zstandard and path traversal protection)."""

import io
import tarfile
from pathlib import Path

import pytest
import zstandard as zstd

from archive import archive_folder, extract_archive
from config import ArchiveSecurityError


def test_archive_and_extract_preserves_structure(tmp_path: Path) -> None:
    src_dir = tmp_path / "project_docs"
    (src_dir / "nested").mkdir(parents=True)
    (src_dir / "readme.txt").write_text("Top level file", encoding="utf-8")
    (src_dir / "nested" / "config.json").write_text('{"ok": true}', encoding="utf-8")

    archive_out = tmp_path / "project_docs.tar.zst"
    arch_res = archive_folder(src_dir, output_path=archive_out)
    assert arch_res.archive_path.exists()
    assert arch_res.manifest_path.exists()
    assert arch_res.file_count == 2

    extract_dir = tmp_path / "extracted"
    ext_res = extract_archive(archive_out, destination_dir=extract_dir)
    assert ext_res.extracted_files_count == 2
    assert (extract_dir / "project_docs" / "readme.txt").read_text(encoding="utf-8") == "Top level file"
    assert (extract_dir / "project_docs" / "nested" / "config.json").read_text(encoding="utf-8") == '{"ok": true}'


def test_extract_blocks_path_traversal(tmp_path: Path) -> None:
    malicious_archive = tmp_path / "evil.tar.zst"
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tar:
        payload = b"malicious"
        info = tarfile.TarInfo(name="../../outside.txt")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))

    cctx = zstd.ZstdCompressor()
    malicious_archive.write_bytes(cctx.compress(tar_buf.getvalue()))

    with pytest.raises(ArchiveSecurityError):
        extract_archive(malicious_archive, destination_dir=tmp_path / "safe_dest")
