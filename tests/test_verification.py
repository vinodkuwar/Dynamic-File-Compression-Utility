"""Unit tests for verify.py."""

import json
from pathlib import Path

from compress import compress_file
from verify import verify_compression


def test_verify_pass_and_preserves_original(tmp_path: Path) -> None:
    src = tmp_path / "report.csv"
    src.write_text("col1,col2\nalpha,100\nbeta,200\n" * 50, encoding="utf-8")

    comp_res = compress_file(src, output_path=tmp_path / "report.csv.br", mode="auto")
    ver_res = verify_compression(comp_res.manifest_path)

    assert ver_res.status == "PASS"
    assert ver_res.passed is True
    assert ver_res.compressed_hash_match is True
    assert ver_res.decompressed_hash_match is True
    assert ver_res.size_match is True
    assert ver_res.original_file_match is True
    assert src.exists()


def test_verify_detects_tampered_manifest_sha256(tmp_path: Path) -> None:
    src = tmp_path / "data.txt"
    src.write_text("integrity test data\n" * 30, encoding="utf-8")

    comp_res = compress_file(src, output_path=tmp_path / "data.txt.zst", codec="zstd")
    manifest = json.loads(comp_res.manifest_path.read_text(encoding="utf-8"))
    manifest["sha256_original"] = "0" * 64
    comp_res.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    ver_res = verify_compression(comp_res.manifest_path)
    assert ver_res.status == "FAIL"
    assert ver_res.passed is False
    assert ver_res.decompressed_hash_match is False
