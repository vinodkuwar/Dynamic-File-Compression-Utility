"""Unit tests for strategy.py."""

from pathlib import Path
import pytest

from config import PASSTHROUGH_CODEC, UnsupportedFormatError
from detector import DetectionResult, detect_file
from strategy import select_best_auto_plan, select_strategy


def _make_detection(
    file_size: int = 10240,
    extension: str = ".txt",
    entropy: float = 4.5,
    text_ratio: float = 1.0,
    is_already_compressed: bool = False,
    is_empty: bool = False,
    is_text: bool = True,
) -> DetectionResult:
    return DetectionResult(
        file_path=Path(f"dummy{extension}"),
        file_size=file_size,
        file_type="Plain Text",
        mime_type="text/plain",
        extension=extension,
        entropy=entropy,
        text_ratio=text_ratio,
        is_already_compressed=is_already_compressed,
        is_empty=is_empty,
        is_text=is_text,
        sample_size=min(file_size, 65536),
    )


def test_strategy_modes_for_text() -> None:
    det = _make_detection()
    assert select_strategy(det, mode="fast").codec == "zstd"
    assert select_strategy(det, mode="balanced").codec == "brotli"
    assert select_strategy(det, mode="max").codec == "brotli"
    assert select_strategy(det, mode="auto").codec == "brotli"


def test_strategy_skips_already_compressed() -> None:
    det = _make_detection(extension=".png", is_already_compressed=True, is_text=False, entropy=7.9)
    plan = select_strategy(det, mode="max")
    assert plan.skip_recommended is True
    assert plan.codec == "zstd"
    assert plan.level == 1


def test_strategy_parallel_for_large_files() -> None:
    det = _make_detection(file_size=12 * 1024 * 1024, extension=".bin", is_text=False, entropy=6.0)
    plan = select_strategy(det, mode="fast")
    assert plan.use_parallel is True
    assert plan.workers >= 1


def test_strategy_invalid_mode_and_codec() -> None:
    det = _make_detection()
    with pytest.raises(UnsupportedFormatError):
        select_strategy(det, mode="ultra")
    with pytest.raises(UnsupportedFormatError):
        select_strategy(det, mode="auto", forced_codec="rar")


def test_select_best_auto_plan_picks_smallest_or_passthrough(tmp_path: Path) -> None:
    import os

    text_file = tmp_path / "compressible.txt"
    text_file.write_text("Dynamic File Compression Utility " * 100, encoding="utf-8")
    det_text = detect_file(text_file)
    plan_text = select_best_auto_plan(text_file, det_text)
    assert plan_text.codec in {"gzip", "bz2", "lzma", "zstd", "brotli"}
    assert plan_text.skip_recommended is False

    tiny_rand = tmp_path / "tiny_random.bin"
    tiny_rand.write_bytes(os.urandom(890))
    det_rand = detect_file(tiny_rand)
    plan_rand = select_best_auto_plan(tiny_rand, det_rand)
    assert plan_rand.codec == PASSTHROUGH_CODEC
    assert plan_rand.skip_recommended is True
