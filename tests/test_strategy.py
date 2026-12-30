"""Unit tests for strategy.py."""

from pathlib import Path
import pytest

from config import UnsupportedFormatError
from detector import DetectionResult
from strategy import select_strategy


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
