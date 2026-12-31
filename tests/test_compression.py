"""Unit tests for compress.py and dict_train.py."""

import json
import os
from pathlib import Path

import pytest

from compress import compress_file
from config import (
    AUTO_COMPARE_MAX_BYTES,
    PARALLEL_THRESHOLD_BYTES,
    PASSTHROUGH_CODEC,
    SUPPORTED_CODECS,
    DictionaryTrainingError,
    FileValidationError,
    OverwriteError,
)
from decompress import decompress_file
from dict_train import train_dictionary
from verify import verify_compression


@pytest.mark.parametrize("codec", SUPPORTED_CODECS)
def test_compress_all_codecs_and_manifest(tmp_path: Path, codec: str) -> None:
    src = tmp_path / "sample.txt"
    src.write_text("Dynamic File Compression Utility test line.\n" * 200, encoding="utf-8")
    out = tmp_path / f"sample.txt.{codec}.out"

    res = compress_file(src, output_path=out, codec=codec, mode="balanced")
    assert res.compressed_path.exists()
    assert res.manifest_path.exists()
    assert res.compressed_size < res.original_size

    manifest = json.loads(res.manifest_path.read_text(encoding="utf-8"))
    assert manifest["codec"] == codec
    assert manifest["sha256_original"] == res.sha256_original
    assert manifest["original_size"] == res.original_size
    assert src.exists()  # original file preserved


def test_compress_empty_and_binary_files(tmp_path: Path) -> None:
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    res_empty = compress_file(empty, output_path=tmp_path / "empty.zst", mode="auto")
    assert res_empty.original_size == 0
    assert res_empty.compressed_path.exists()

    binary = tmp_path / "payload.bin"
    binary.write_bytes((b"\x00\x01\x02\x03\xff\xfe" * 2000) + os.urandom(1024))
    res_bin = compress_file(binary, output_path=tmp_path / "payload.zst", mode="balanced")
    assert res_bin.compressed_path.exists()


def test_compress_large_file_parallel(tmp_path: Path) -> None:
    large = tmp_path / "large.log"
    chunk = b"2026-12-30T09:00:00Z INFO service=dfc status=OK payload=0123456789abcdef\n"
    # Exceed PARALLEL_THRESHOLD_BYTES (8 MiB)
    repeats = (PARALLEL_THRESHOLD_BYTES // len(chunk)) + 5000
    large.write_bytes(chunk * repeats)

    out = tmp_path / "large.log.zst"
    res = compress_file(large, output_path=out, mode="fast")
    assert res.used_parallel is True
    assert res.compressed_path.exists()

    restored = tmp_path / "large_restored.log"
    decomp = decompress_file(out, output_path=restored)
    assert decomp.sha256_decompressed == res.sha256_original
    assert decomp.decompressed_size == res.original_size


def test_overwrite_protection_and_missing_input(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    out = tmp_path / "a.txt.zst"
    compress_file(src, output_path=out, codec="zstd")

    with pytest.raises(OverwriteError):
        compress_file(src, output_path=out, codec="zstd", overwrite=False)

    with pytest.raises(FileValidationError):
        compress_file(tmp_path / "missing.txt", output_path=tmp_path / "m.zst")


def test_dictionary_training_and_usage(tmp_path: Path) -> None:
    samples_dir = tmp_path / "dict_samples"
    samples_dir.mkdir()
    for i in range(12):
        (samples_dir / f"log_{i}.json").write_text(
            json.dumps({"id": i, "service": "dfc-worker", "status": "PASS", "region": "us-east-1"}) * 40,
            encoding="utf-8",
        )

    dict_out = tmp_path / "test.zdict"
    train_res = train_dictionary([samples_dir], output_path=dict_out)
    assert train_res.dictionary_path.exists()
    assert train_res.dictionary_size > 0

    target = tmp_path / "item.json"
    target.write_text(
        json.dumps({"id": 99, "service": "dfc-worker", "status": "PASS", "region": "us-east-1"}),
        encoding="utf-8",
    )
    comp_res = compress_file(target, output_path=tmp_path / "item.json.zst", codec="zstd", dict_path=dict_out)
    decomp_res = decompress_file(comp_res.compressed_path, output_path=tmp_path / "item_restored.json")
    assert decomp_res.sha256_decompressed == comp_res.sha256_original


def test_dictionary_training_insufficient_samples(tmp_path: Path) -> None:
    tiny = tmp_path / "tiny.txt"
    tiny.write_text("hi", encoding="utf-8")
    with pytest.raises(DictionaryTrainingError):
        train_dictionary([tiny], output_path=tmp_path / "fail.zdict")


def test_very_small_and_incompressible_890_byte_passthrough(tmp_path: Path) -> None:
    tiny = tmp_path / "tiny.txt"
    tiny.write_bytes(b"hello")
    res_tiny = compress_file(tiny, output_path=tmp_path / "tiny.dfc", mode="auto")
    assert res_tiny.codec == PASSTHROUGH_CODEC
    assert res_tiny.fallback_used is True
    assert res_tiny.compression_beneficial is False
    assert res_tiny.compressed_size == 5
    ver_tiny = verify_compression(res_tiny.manifest_path)
    assert ver_tiny.passed is True

    rand890 = tmp_path / "random_890.bin"
    rand890.write_bytes(os.urandom(890))
    res_rand = compress_file(rand890, output_path=tmp_path / "random_890.dfc", mode="auto")
    assert res_rand.codec == PASSTHROUGH_CODEC
    assert res_rand.fallback_used is True
    assert res_rand.compression_beneficial is False
    assert res_rand.compressed_size == 890
    ver_rand = verify_compression(res_rand.manifest_path)
    assert ver_rand.passed is True

    # Forced codec retains requested codec but reports compression_beneficial=False
    res_forced = compress_file(rand890, output_path=tmp_path / "random_890.zst", mode="auto", codec="zstd")
    assert res_forced.codec == "zstd"
    assert res_forced.fallback_used is False
    assert res_forced.compression_beneficial is False
    assert res_forced.compressed_size >= 890
    assert verify_compression(res_forced.manifest_path).passed is True


def test_already_compressed_file_uses_passthrough_fallback(tmp_path: Path) -> None:
    import brotli

    already = tmp_path / "already.br"
    already.write_bytes(brotli.compress(os.urandom(1200)))
    res = compress_file(already, output_path=tmp_path / "already.dfc", mode="auto")
    assert res.codec == PASSTHROUGH_CODEC
    assert res.fallback_used is True
    assert res.compression_beneficial is False
    assert res.compressed_size == already.stat().st_size

    restored = tmp_path / "already_restored.br"
    decomp = decompress_file(res.compressed_path, output_path=restored)
    assert decomp.sha256_decompressed == res.sha256_original
    assert verify_compression(res.manifest_path).passed is True


def test_large_incompressible_file_over_2mib_passthrough(tmp_path: Path) -> None:
    large_rand = tmp_path / "large_random.bin"
    payload_size = AUTO_COMPARE_MAX_BYTES + (256 * 1024)
    large_rand.write_bytes(os.urandom(payload_size))

    res = compress_file(large_rand, output_path=tmp_path / "large_random.dfc", mode="auto")
    assert res.codec == PASSTHROUGH_CODEC
    assert res.fallback_used is True
    assert res.compression_beneficial is False
    assert res.compressed_size == payload_size
    assert verify_compression(res.manifest_path).passed is True
