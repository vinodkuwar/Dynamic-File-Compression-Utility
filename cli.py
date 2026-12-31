"""Command-line interface for Dynamic File Compression Utility (DFC)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from archive import archive_folder, extract_archive
from benchmark import benchmark_file, format_benchmark_table
from compress import compress_file
from config import APP_NAME, APP_VERSION, SUPPORTED_CODECS, SUPPORTED_MODES, DFCError
from decompress import decompress_file
from detector import detect_file
from dict_train import DEFAULT_DICT_SIZE, train_dictionary
from verify import verify_compression


def _format_bytes(num_bytes: int) -> str:
    """Format byte count into a human-readable string."""
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024.0 or unit == "GiB":
            return f"{int(value)} B" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="dfc",
        description=f"{APP_NAME} v{APP_VERSION} - Smart Lossless Compression CLI",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {APP_VERSION}")

    subparsers = parser.add_subparsers(dest="command", required=True, help="Available commands")

    # compress
    p_comp = subparsers.add_parser("compress", help="Detect file type and compress a file")
    p_comp.add_argument("input", help="Path to the input file")
    p_comp.add_argument("--mode", choices=SUPPORTED_MODES, default="auto", help="Compression mode")
    p_comp.add_argument("--codec", choices=SUPPORTED_CODECS, default=None, help="Force a specific codec")
    p_comp.add_argument("-o", "--output", default=None, help="Output compressed file path")
    p_comp.add_argument("--dict", dest="dict_path", default=None, help="Optional Zstandard dictionary path")
    p_comp.add_argument("-f", "--force", action="store_true", help="Overwrite existing output files")

    # decompress
    p_decomp = subparsers.add_parser("decompress", help="Decompress a compressed file")
    p_decomp.add_argument("input", help="Path to the compressed file")
    p_decomp.add_argument("-o", "--output", default=None, help="Output restored file path")
    p_decomp.add_argument("--codec", choices=SUPPORTED_CODECS, default=None, help="Override codec detection")
    p_decomp.add_argument("--dict", dest="dict_path", default=None, help="Optional Zstandard dictionary path")
    p_decomp.add_argument("-f", "--force", action="store_true", help="Overwrite existing output file")

    # verify
    p_verify = subparsers.add_parser("verify", help="Verify compressed file integrity using .dfc.json manifest")
    p_verify.add_argument("target", help="Path to .dfc.json manifest or compressed file")
    p_verify.add_argument("-o", "--output", default=None, help="Optional path to save restored file")

    # train-dict
    p_dict = subparsers.add_parser("train-dict", help="Train a Zstandard dictionary from sample files")
    p_dict.add_argument("sources", nargs="*", help="Sample files or folders (defaults to samples/)")
    p_dict.add_argument("-o", "--output", default=None, help="Output dictionary file path")
    p_dict.add_argument("--size", type=int, default=DEFAULT_DICT_SIZE, help="Target dictionary size in bytes")
    p_dict.add_argument("-f", "--force", action="store_true", default=True, help="Overwrite existing dictionary")

    # archive
    p_arch = subparsers.add_parser("archive", help="Archive and compress a folder with TAR + Zstandard")
    p_arch.add_argument("folder", help="Path to the folder to archive")
    p_arch.add_argument("-o", "--output", default=None, help="Output .tar.zst archive path")
    p_arch.add_argument("--level", type=int, default=6, help="Zstandard compression level (1-19)")
    p_arch.add_argument("-f", "--force", action="store_true", help="Overwrite existing archive")

    # extract
    p_ext = subparsers.add_parser("extract", help="Safely extract a .tar.zst archive")
    p_ext.add_argument("archive", help="Path to the .tar.zst archive")
    p_ext.add_argument("-o", "--output", default=None, help="Destination directory")
    p_ext.add_argument("-f", "--force", action="store_true", help="Overwrite existing extracted files")

    # benchmark
    p_bench = subparsers.add_parser("benchmark", help="Benchmark all supported codecs on a file")
    p_bench.add_argument("input", help="Path to the file to benchmark")
    p_bench.add_argument("--mode", choices=SUPPORTED_MODES, default="balanced", help="Benchmark mode")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "compress":
            detection = detect_file(args.input)
            print(
                f"[Detect] {Path(args.input).name} | Type: {detection.file_type} | "
                f"MIME: {detection.mime_type} | Entropy: {detection.entropy} | "
                f"Text Ratio: {detection.text_ratio}"
            )
            res = compress_file(
                args.input,
                output_path=args.output,
                mode=args.mode,
                codec=args.codec,
                dict_path=args.dict_path,
                overwrite=args.force,
            )
            print(f"[Strategy] {res.plan.reason}")
            if res.fallback_used:
                print(
                    "[Notice] Compression was not beneficial (no size reduction); "
                    "stored original data losslessly via passthrough fallback."
                )
            elif not res.compression_beneficial:
                print(
                    f"[Warning] Forced codec '{res.codec}' increased file size "
                    f"({res.original_size} B -> {res.compressed_size} B)."
                )
            header_tag = "[Passthrough]" if res.fallback_used else "[Compressed]"
            print(
                f"{header_tag} {res.compressed_path}\n"
                f"  Codec: {res.codec} (level {res.level}, mode={res.mode}, parallel={res.used_parallel})\n"
                f"  Original Size:   {_format_bytes(res.original_size)} ({res.original_size} B)\n"
                f"  Compressed Size: {_format_bytes(res.compressed_size)} ({res.compressed_size} B)\n"
                f"  Ratio: {res.compression_ratio:.4f} | Savings: {res.space_savings_percent:.2f}%\n"
                f"  Beneficial:      {'Yes' if res.compression_beneficial else 'No'}\n"
                f"  SHA-256 (orig):  {res.sha256_original}\n"
                f"  Manifest:        {res.manifest_path}\n"
                f"  Time:            {res.elapsed_seconds:.4f} s"
            )
            return 0

        if args.command == "decompress":
            res = decompress_file(
                args.input,
                output_path=args.output,
                codec=args.codec,
                dict_path=args.dict_path,
                overwrite=args.force,
            )
            print(
                f"[Decompressed] {res.output_path}\n"
                f"  Codec:           {res.codec}\n"
                f"  Restored Size:   {_format_bytes(res.decompressed_size)} ({res.decompressed_size} B)\n"
                f"  SHA-256:         {res.sha256_decompressed}\n"
                f"  Time:            {res.elapsed_seconds:.4f} s"
            )
            return 0

        if args.command == "verify":
            res = verify_compression(args.target, restored_output_path=args.output)
            print(
                f"[{res.status}] {res.message}\n"
                f"  Codec:               {res.codec}\n"
                f"  Compressed File:     {res.compressed_path}\n"
                f"  Expected SHA-256:    {res.expected_sha256}\n"
                f"  Actual SHA-256:      {res.actual_sha256}\n"
                f"  Size Match:          {res.size_match} ({res.actual_size}/{res.expected_size} B)"
            )
            return 0 if res.passed else 1

        if args.command == "train-dict":
            res = train_dictionary(
                sources=args.sources or None,
                output_path=args.output,
                dict_size=args.size,
                overwrite=args.force,
            )
            print(
                f"[Dictionary Trained] {res.dictionary_path}\n"
                f"  Dictionary Size: {_format_bytes(res.dictionary_size)}\n"
                f"  Sample Files:    {res.sample_files_count} ({res.sample_chunks_count} chunks, "
                f"{_format_bytes(res.total_sample_bytes)})"
            )
            return 0

        if args.command == "archive":
            res = archive_folder(
                args.folder,
                output_path=args.output,
                level=args.level,
                overwrite=args.force,
            )
            print(
                f"[Archived] {res.archive_path}\n"
                f"  Files Archived:  {res.file_count}\n"
                f"  Original Size:   {_format_bytes(res.total_original_size)}\n"
                f"  Archive Size:    {_format_bytes(res.compressed_size)}\n"
                f"  Ratio:           {res.compression_ratio:.4f}\n"
                f"  SHA-256:         {res.sha256_archive}\n"
                f"  Manifest:        {res.manifest_path}\n"
                f"  Time:            {res.elapsed_seconds:.4f} s"
            )
            return 0

        if args.command == "extract":
            res = extract_archive(
                args.archive,
                destination_dir=args.output,
                overwrite=args.force,
            )
            print(
                f"[Extracted] {res.destination_dir}\n"
                f"  Files Extracted: {res.extracted_files_count}\n"
                f"  Time:            {res.elapsed_seconds:.4f} s"
            )
            return 0

        if args.command == "benchmark":
            entries = benchmark_file(args.input, mode=args.mode)
            print(format_benchmark_table(entries))
            return 0

    except DFCError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[UNEXPECTED ERROR] {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
