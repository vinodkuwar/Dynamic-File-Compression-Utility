"""Unit tests for decompress.py."""

from pathlib import Path
import pytest

from compress import compress_file
from config import SUPPORTED_CODECS, CorruptedDataError, UnsupportedFormatError
from decompress import decompress_file


@pytest.mark.parametrize("codec", SUPPORTED_CODECS)
def test_round_trip_all_codecs(tmp_path: Path, codec: str) -> None:
    src = tmp_path / "roundtrip.json"
    original_content = '{"name": "DFC", "items": [1, 2, 3, 4, 5]}\n' * 100
    src.write_text(original_content, encoding="utf-8")

    comp_out = tmp_path / f"roundtrip.{codec}.out"
    comp_res = compress_file(src, output_path=comp_out, codec=codec, mode="balanced")

    restored = tmp_path / f"restored_{codec}.json"
    decomp_res = decompress_file(comp_res.compressed_path, output_path=restored)

    assert restored.read_text(encoding="utf-8") == original_content
    assert decomp_res.sha256_decompressed == comp_res.sha256_original
    assert decomp_res.decompressed_size == comp_res.original_size


@pytest.mark.parametrize("codec", SUPPORTED_CODECS)
def test_corrupted_compressed_files(tmp_path: Path, codec: str) -> None:
    bad_file = tmp_path / f"corrupt.{codec}"
    # Write garbage bytes with matching extension
    ext_map = {"gzip": ".gz", "bz2": ".bz2", "lzma": ".xz", "zstd": ".zst", "brotli": ".br"}
    corrupt_path = tmp_path / f"corrupt{ext_map[codec]}"
    corrupt_path.write_bytes(b"NOT_A_VALID_COMPRESSED_STREAM_1234567890")

    with pytest.raises(CorruptedDataError):
        decompress_file(corrupt_path, output_path=tmp_path / "out.bin", codec=codec)


def test_unsupported_format(tmp_path: Path) -> None:
    unknown = tmp_path / "mystery.xyz"
    unknown.write_bytes(b"123456789")
    with pytest.raises(UnsupportedFormatError):
        decompress_file(unknown, output_path=tmp_path / "out.bin")
