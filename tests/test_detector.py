"""Unit tests for detector.py."""

from pathlib import Path
import os
import pytest

from config import FileValidationError
from detector import calculate_entropy, calculate_text_ratio, detect_file


def test_detect_text_csv_json(tmp_path: Path) -> None:
    txt = tmp_path / "notes.txt"
    txt.write_text("hello world\n" * 50, encoding="utf-8")
    res_txt = detect_file(txt)
    assert res_txt.is_text is True
    assert res_txt.is_already_compressed is False
    assert res_txt.text_ratio >= 0.95
    assert 0.0 < res_txt.entropy < 6.0

    csv_f = tmp_path / "data.csv"
    csv_f.write_text("a,b,c\n1,2,3\n" * 20, encoding="utf-8")
    res_csv = detect_file(csv_f)
    assert res_csv.file_type == "CSV Spreadsheet"
    assert res_csv.mime_type == "text/csv"

    json_f = tmp_path / "data.json"
    json_f.write_text('{"key": "value"}\n', encoding="utf-8")
    res_json = detect_file(json_f)
    assert res_json.file_type == "JSON Document"
    assert res_json.mime_type == "application/json"


def test_detect_empty_file(tmp_path: Path) -> None:
    empty = tmp_path / "empty.txt"
    empty.write_bytes(b"")
    res = detect_file(empty)
    assert res.is_empty is True
    assert res.file_size == 0
    assert res.entropy == 0.0


def test_detect_already_compressed_magic_bytes(tmp_path: Path) -> None:
    png = tmp_path / "image.bin"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + os.urandom(256))
    res = detect_file(png)
    assert res.file_type == "PNG Image"
    assert res.is_already_compressed is True

    zst_f = tmp_path / "blob.dat"
    zst_f.write_bytes(b"\x28\xb5\x2f\xfd" + os.urandom(256))
    res_zst = detect_file(zst_f)
    assert res_zst.is_already_compressed is True


def test_detect_high_entropy_binary(tmp_path: Path) -> None:
    rand_bin = tmp_path / "random.bin"
    rand_bin.write_bytes(os.urandom(32768))
    res = detect_file(rand_bin)
    assert res.entropy > 7.5
    assert res.is_already_compressed is True


def test_detect_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileValidationError):
        detect_file(tmp_path / "does_not_exist.txt")


def test_entropy_and_text_ratio_helpers() -> None:
    assert calculate_entropy(b"") == 0.0
    assert calculate_entropy(b"AAAAAA") == 0.0
    assert calculate_text_ratio(b"Hello, World!\n") == 1.0
    assert calculate_text_ratio(b"\x00\x01\x02\x03") < 0.1
