# Dynamic File Compression Utility (DFC) — Technical Documentation & Project Report

---

## 1. Title & Repository Overview

| Project Metadata | Details |
| :--- | :--- |
| **Project Name** | Dynamic File Compression Utility (DFC) |
| **Version** | `1.0.0` |
| **Repository Type** | Open-Source Python Utility (CLI & Tkinter GUI) |
| **Python Requirement** | Python 3.10+ (Verified on Python 3.15.3) |
| **External Dependencies** | `zstandard`, `brotli`, `pytest` |
| **Standard Libraries** | `gzip`, `bz2`, `lzma`, `hashlib`, `tarfile`, `ThreadPoolExecutor`, `argparse`, `Tkinter` |
| **Supported Platforms** | Cross-Platform (Windows, Linux, macOS; verified on Windows 64-bit) |

---

## 2. Abstract

Data storage and network transfer efficiency depend heavily on selecting an appropriate lossless compression algorithm for the underlying data characteristics. Conventional compression tools apply a single fixed algorithm regardless of file structure, often wasting CPU cycles on already-compressed media or achieving suboptimal compression ratios on structured text. **Dynamic File Compression Utility (DFC)** is a cross-platform Python application that inspects each input file's magic bytes, MIME type, Shannon entropy, and printable text ratio before automatically selecting an optimal lossless codec from five supported algorithms (`gzip`, `bz2`, `lzma`, `zstd`, and `brotli`). DFC provides memory-efficient streaming I/O, chunk-based parallel compression via `ThreadPoolExecutor` for large files (`>= 8 MiB`), atomic temporary-file replacement, `.dfc.json` metadata manifests, SHA-256 round-trip integrity verification, optional Zstandard dictionary training, path-traversal-protected TAR+Zstandard folder archiving, an independent CLI, and a responsive Tkinter GUI. Automated testing via `pytest` confirms **39/39 tests passing**, alongside independent verification of all five codecs, SHA-256 hashes, passthrough fallback, and archive security.

---

## 3. Introduction

Modern computing workflows generate diverse file formats ranging from repetitive plain-text logs, CSV datasets, and JSON payloads to high-entropy binary executables and pre-compressed multimedia. No single lossless compression algorithm dominates across all workloads: Brotli excels on structured text, Zstandard offers superior speed-to-ratio balance and dictionary support, LZMA/XZ achieves high density on general binary data, BZIP2 handles repetitive text blocks, and GZIP provides universal compatibility.

**Dynamic File Compression Utility (DFC)** bridges this gap by combining automated content analysis with a configurable strategy engine (`auto`, `fast`, `balanced`, `max`). Every compression operation preserves the original input file, writes output atomically, records cryptographic SHA-256 checksums in a `.dfc.json` manifest, and supports one-step integrity verification.

---

## 4. Problem Statement

Traditional file compression utilities suffer from four key limitations:
1. **Static Codec Selection:** Users must manually guess which algorithm and compression level to use for each file type.
2. **Wasted Computation on Incompressible Data:** Compressing already-compressed files (e.g., PNG, JPEG, ZIP, MP4) or high-entropy random data consumes CPU time without meaningful size reduction.
3. **Lack of Built-in Cryptographic Verification:** Standard `.gz`, `.bz2`, or `.br` outputs do not store an independent end-to-end original-file SHA-256 manifest for automated round-trip verification.
4. **Archive Extraction Vulnerabilities:** Naive archive extraction can be exploited via path traversal (`../`), absolute paths, or malicious symlinks escaping the destination directory.

---

## 5. Project Objectives

- Inspect input files using magic bytes, MIME type heuristics, Shannon entropy, and text ratio.
- Automatically select the best lossless codec (`gzip`, `bz2`, `lzma`, `zstd`, or `brotli`) and compression level based on content and user-selected mode (`auto`, `fast`, `balanced`, `max`).
- Implement memory-efficient streaming compression/decompression and safe chunk-based parallel compression for large files.
- Generate `.dfc.json` manifests and verify round-trip integrity using SHA-256 checksums and file-size checks without deleting original files.
- Support Zstandard dictionary training on sample text, JSON, CSV, and log files.
- Provide secure TAR+Zstandard folder archiving with strict path-traversal prevention.
- Deliver both an independent CLI (`cli.py`) and a user-friendly Tkinter GUI (`main.py`).
- Validate all modules with an automated `pytest` suite and cross-codec benchmarking.

---

## 6. Existing System and Proposed System

| Aspect | Existing System | Proposed System (DFC) |
| :--- | :--- | :--- |
| **Codec Selection** | Manual user choice; single default algorithm | Automated selection via magic bytes, entropy, text ratio, and mode |
| **Already-Compressed Files** | Re-compressed blindly, wasting CPU | Detected via signatures/entropy; fast-path recommended (`skip_recommended`) |
| **Integrity Verification** | External `sha256sum` required manually | Built-in `.dfc.json` manifest + automated round-trip SHA-256 `verify` |
| **Large File Handling** | Often single-threaded | Streaming I/O + `ThreadPoolExecutor` chunk parallelism (`>= 8 MiB`) |
| **Small Structured Files** | Standard framing overhead | Optional Zstandard dictionary training (`dict_train.py`) |
| **Folder Archiving** | Basic tar extraction | TAR+Zstandard with path-traversal, drive-letter, and symlink validation |
| **Interfaces** | Either CLI-only or GUI-only | Independent CLI (`cli.py`) and responsive Tkinter GUI (`main.py`) |

---

## 7. Software and Hardware Requirements

### Software Requirements
- **Operating System:** Windows 10/11, Linux, or macOS
- **Python Version:** Python 3.10+ (Verified on Python 3.15.3)
- **External Packages (`requirements.txt`):**
  - `zstandard>=0.22.0` (Verified: `0.26.0`)
  - `brotli>=1.1.0` (Verified: `1.2.1`)
  - `pytest>=8.0.0` (Verified: `9.2.0`)
- **Standard Libraries:** `gzip`, `bz2`, `lzma`, `hashlib`, `tarfile`, `concurrent.futures.ThreadPoolExecutor`, `argparse`, `pathlib`, `tkinter`, `json`, `mimetypes`, `math`, `shutil`

### Hardware Requirements
- **Processor:** Dual-core x86_64/ARM64 CPU or higher (multi-core recommended for parallel chunk compression)
- **RAM:** Minimum 512 MB (streaming architecture bounds memory usage to chunk buffers)
- **Storage:** Sufficient free disk space for input, output, and temporary atomic write files (checked via `shutil.disk_usage`)

---

## 8. System Architecture Diagram

```mermaid
flowchart TD
    User["User (CLI cli.py / Tkinter GUI main.py)"] --> Input["Input File or Folder"]
    Input --> Detector["detector.py: Magic Bytes, MIME, Entropy, Text Ratio"]
    Detector --> Strategy["strategy.py: Mode (auto/fast/balanced/max) -> CompressionPlan"]
    Strategy --> Compressor["compress.py: Streaming & ThreadPoolExecutor Parallel Compression"]
    Dict["dict_train.py: Zstd Dictionary (.zdict)"] -.-> Compressor
    Input -- "Folder" --> Archive["archive.py: TAR + Zstd & Path-Traversal Guard"]
    Compressor --> Output["Compressed File + .dfc.json Manifest"]
    Archive --> Output
    Output --> Decompressor["decompress.py: Auto-Detect Format & Stream Restore"]
    Output --> Verifier["verify.py: Round-Trip Decompress + SHA-256 & Size Check"]
    Benchmark["benchmark.py: 5-Codec Speed & Ratio Comparison"] --> Compressor
```

---

## 9. Module Descriptions

1. **`config.py`**: Centralizes application metadata, directory paths (`output/`, `dictionaries/`, `samples/`), supported codecs/modes, chunk thresholds (`1 MiB` default, `4 MiB` large, `8 MiB` parallel threshold), and custom exception classes (`DFCError` hierarchy).
2. **`detector.py`**: Reads up to 64 KiB of the target file to match magic-byte signatures (GZIP, BZIP2, XZ, ZSTD, ZIP, RAR, 7z, PNG, JPEG, GIF, PDF, MP3, MP4, WebM, SQLite, ELF, PE, BMP, TAR, WebP, WAV), compute Shannon entropy ($0.0\text{–}8.0$ bits/byte), compute printable/UTF-8 text ratio, and flag already-compressed or empty files.
3. **`strategy.py`**: Produces a `CompressionPlan` specifying `codec`, `level`, `chunk_size`, `use_parallel`, `skip_recommended`, `workers`, and human-readable `reason`. For `auto` mode on files `<= 2 MiB` (`AUTO_COMPARE_MAX_BYTES`), `select_best_auto_plan()` compares actual compressed sizes across all five codecs and picks the smallest output (or `codec="none"` passthrough if none reduces size).
4. **`compress.py`**: Implements streaming compression for all five codecs and ordered parallel chunk compression via `ThreadPoolExecutor` for `gzip`, `bz2`, `lzma`, and `zstd` on files `>= 8 MiB`. Enforces disk-space checks, overwrite protection, atomic writes (`.dfc.tmp` + `os.replace`), `.dfc.json` manifest generation, and lossless passthrough fallback (`codec="none"`, `.dfc` output) when automatic/mode-selected compression produces output `>= original_size`. Forced `--codec` runs retain the requested codec while reporting `compression_beneficial=False` if size increases.
5. **`decompress.py`**: Identifies compression format from `.dfc.json` manifest, magic bytes, or file extension (including `.dfc` / `codec="none"` passthrough); streams output atomically; and raises `CorruptedDataError` on truncated or invalid streams.
6. **`verify.py`**: Validates `.dfc.json` schema, checks compressed file hash/size, decompresses to a temporary file, and verifies restored SHA-256 and byte size against the manifest, returning `PASS` or `FAIL` without modifying or deleting the original file.
7. **`dict_train.py`**: Collects chunks from `.txt`, `.json`, `.jsonl`, `.csv`, and `.log` samples and trains a Zstandard dictionary (`zstd.train_dictionary`), saving it to `dictionaries/dfc_dict.zdict` and raising `DictionaryTrainingError` when samples are insufficient.
8. **`archive.py`**: Streams folders into `.tar.zst` archives while preserving directory hierarchy and validates every `TarInfo` member during extraction to block `..` traversal, absolute paths, Windows drive letters, and escaping symlinks/hardlinks.
9. **`benchmark.py`**: Runs compression and decompression across all five codecs on a target file, reporting size, ratio, savings percentage, elapsed time, throughput (MB/s), and SHA-256 verification status.
10. **`cli.py`**: Independent `argparse` CLI supporting `compress`, `decompress`, `verify`, `train-dict`, `archive`, `extract`, and `benchmark`.
11. **`main.py`**: Tkinter desktop GUI (`DFCApp`) using a background worker thread and thread-safe `queue.Queue` polling for non-blocking progress updates and error dialogs.

---

## 10. Algorithms and Technologies Used

- **Shannon Entropy Estimation:** $H(X) = -\sum_{i} p(x_i) \log_2 p(x_i)$ over byte frequencies in a 64 KiB sample to distinguish structured text/low-entropy data from encrypted or pre-compressed data.
- **Lossless Codecs:**
  - **Zstandard (`zstd`):** Fast LZ77 + FSE/Huffman entropy coding with dictionary support.
  - **Brotli (`brotli`):** LZ77 + Huffman + 2nd-order context modeling, optimal for structured text/JSON/CSV.
  - **LZMA/XZ (`lzma`):** Lempel-Ziv-Markov chain algorithm for high compression density.
  - **BZIP2 (`bz2`):** Burrows-Wheeler Transform (BWT) + Move-To-Front + Huffman coding.
  - **GZIP (`gzip`):** DEFLATE (LZ77 + Huffman) for broad interoperability.
- **Cryptographic Integrity:** SHA-256 (`hashlib.sha256`) computed incrementally during streaming I/O.
- **Concurrency:** `concurrent.futures.ThreadPoolExecutor` for ordered multi-chunk compression; `threading.Thread` + `queue.Queue` for GUI responsiveness.

---

## 11. Implementation Details

- **Atomic File Replacement:** Both `compress.py` and `decompress.py` write to `<target>.dfc.tmp` and call `os.replace()` only after all bytes and checksums succeed, cleaning up `.dfc.tmp` in `finally` blocks on failure.
- **Overwrite Safety:** Operations raise `OverwriteError` if the destination or manifest exists unless `overwrite=True` (`--force` in CLI or checkbox in GUI) is explicitly set.
- **Multi-Stream Parallelism:** For files `>= 8 MiB`, `compress.py` reads batches of chunks, hashes the original stream sequentially, compresses independent valid frames in `ThreadPoolExecutor`, and writes them in exact chunk order—compatible with standard streaming decoders (`gzip.open`, `bz2.open`, `lzma.open`, `zstd.stream_reader`).
- **Dictionary Auto-Loading:** `compress.py` records `dictionary_used` in `.dfc.json`, allowing `decompress.py` to automatically locate and load the dictionary during decompression or verification.

---

## 12. GUI Screenshots

The Tkinter GUI (`python main.py`) was executed against `samples/sample.txt`, demonstrating automatic `BROTLI` selection, compression (`2.68 KiB` to `890 B`, `67.54%` saved), and `Verification PASS`:

![DFC Tkinter GUI Screenshot](documentation/screenshots/dfc_gui_screenshot.png)

---

## 13. CLI Execution Screenshots

The CLI (`cli.py`) was executed across `compress`, `verify`, `train-dict`, `archive`, and `benchmark` commands:

![DFC CLI Execution Screenshot](documentation/screenshots/dfc_cli_screenshot.png)

---

## 14. Testing Methodology

Testing was conducted in two layers:
1. **Automated Unit & Integration Testing (`pytest`):** Six dedicated test modules covering file detection, strategy selection, all five codecs, empty/binary/large (`> 8 MiB`) files, corrupted/truncated streams, unsupported formats, overwrite protection, dictionary training (valid & insufficient samples), `.dfc.json` tamper detection, and TAR+Zstd path-traversal security.
2. **Independent End-to-End & GUI Audit:** Direct verification of all CLI commands, independent `hashlib.sha256` checks across all codecs, five distinct archive path-traversal attack vectors, and automated `Tk.mainloop()` GUI workflow and error-handling tests.

---

## 15. Actual Test Results

```text
============================= test session starts =============================
platform win32 -- Python 3.15.3, pytest-9.2.0, pluggy-1.7.0 -- <python-executable>
cachedir: .pytest_cache
rootdir: <project-root>
collecting ... collected 39 items

tests/test_archive.py::test_archive_and_extract_preserves_structure PASSED [  2%]
tests/test_archive.py::test_extract_blocks_path_traversal PASSED         [  5%]
tests/test_compression.py::test_compress_all_codecs_and_manifest[gzip] PASSED [  7%]
tests/test_compression.py::test_compress_all_codecs_and_manifest[bz2] PASSED [ 10%]
tests/test_compression.py::test_compress_all_codecs_and_manifest[lzma] PASSED [ 12%]
tests/test_compression.py::test_compress_all_codecs_and_manifest[zstd] PASSED [ 15%]
tests/test_compression.py::test_compress_all_codecs_and_manifest[brotli] PASSED [ 17%]
tests/test_compression.py::test_compress_empty_and_binary_files PASSED   [ 20%]
tests/test_compression.py::test_compress_large_file_parallel PASSED      [ 23%]
tests/test_compression.py::test_overwrite_protection_and_missing_input PASSED [ 25%]
tests/test_compression.py::test_dictionary_training_and_usage PASSED     [ 28%]
tests/test_compression.py::test_dictionary_training_insufficient_samples PASSED [ 30%]
tests/test_compression.py::test_very_small_and_incompressible_890_byte_passthrough PASSED [ 33%]
tests/test_compression.py::test_already_compressed_file_uses_passthrough_fallback PASSED [ 35%]
tests/test_compression.py::test_large_incompressible_file_over_2mib_passthrough PASSED [ 38%]
tests/test_decompression.py::test_round_trip_all_codecs[gzip] PASSED     [ 41%]
tests/test_decompression.py::test_round_trip_all_codecs[bz2] PASSED      [ 43%]
tests/test_decompression.py::test_round_trip_all_codecs[lzma] PASSED     [ 46%]
tests/test_decompression.py::test_round_trip_all_codecs[zstd] PASSED     [ 48%]
tests/test_decompression.py::test_round_trip_all_codecs[brotli] PASSED   [ 51%]
tests/test_decompression.py::test_corrupted_compressed_files[gzip] PASSED [ 53%]
tests/test_decompression.py::test_corrupted_compressed_files[bz2] PASSED [ 56%]
tests/test_decompression.py::test_corrupted_compressed_files[lzma] PASSED [ 58%]
tests/test_decompression.py::test_corrupted_compressed_files[zstd] PASSED [ 61%]
tests/test_decompression.py::test_corrupted_compressed_files[brotli] PASSED [ 64%]
tests/test_decompression.py::test_unsupported_format PASSED              [ 66%]
tests/test_detector.py::test_detect_text_csv_json PASSED                 [ 69%]
tests/test_detector.py::test_detect_empty_file PASSED                    [ 71%]
tests/test_detector.py::test_detect_already_compressed_magic_bytes PASSED [ 74%]
tests/test_detector.py::test_detect_high_entropy_binary PASSED           [ 76%]
tests/test_detector.py::test_detect_missing_file PASSED                  [ 79%]
tests/test_detector.py::test_entropy_and_text_ratio_helpers PASSED       [ 82%]
tests/test_strategy.py::test_strategy_modes_for_text PASSED              [ 84%]
tests/test_strategy.py::test_strategy_skips_already_compressed PASSED    [ 87%]
tests/test_strategy.py::test_strategy_parallel_for_large_files PASSED    [ 89%]
tests/test_strategy.py::test_strategy_invalid_mode_and_codec PASSED      [ 92%]
tests/test_strategy.py::test_select_best_auto_plan_picks_smallest_or_passthrough PASSED [ 94%]
tests/test_verification.py::test_verify_pass_and_preserves_original PASSED [ 97%]
tests/test_verification.py::test_verify_detects_tampered_manifest_sha256 PASSED [100%]

============================= 39 passed in 2.10s ==============================
```

---

## 16. Five-Codec Comparison Table

Observed output from `python cli.py benchmark samples/sample.csv` (balanced mode, original size: `1707 B`):

| Codec | Orig (B) | Comp (B) | Ratio | Savings | Comp (s) | Decomp (s) | MB/s | Verified |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `gzip` | 1707 | 413 | 0.2419 | 75.81% | 0.0919 | 0.0355 | 0.02 | PASS |
| `bz2` | 1707 | 480 | 0.2812 | 71.88% | 0.0173 | 0.0453 | 0.09 | PASS |
| `lzma` | 1707 | 436 | 0.2554 | 74.46% | 0.0587 | 0.0544 | 0.03 | PASS |
| `zstd` | 1707 | 369 | 0.2162 | 78.38% | 0.0417 | 0.0424 | 0.04 | PASS |
| `brotli` | 1707 | 327 | 0.1916 | 80.84% | 0.0181 | 0.0585 | 0.09 | PASS |

---

## 17. SHA-256 Verification Results

- **`samples/sample.txt` (`auto` mode -> `brotli`):**
  - Original SHA-256: `d5c7e1042c06d66acfeedb0041562318ad0101e6282b4801102346a87c4debbf`
  - Decompressed SHA-256: `d5c7e1042c06d66acfeedb0041562318ad0101e6282b4801102346a87c4debbf`
  - Size Match: `True (2742/2742 B)` — **PASS**
- **All 5 Codecs on `samples/sample.csv` (`1707 B`):** `sha_match=True` and `verify=PASS` for `gzip`, `bz2`, `lzma`, `zstd`, and `brotli`.
- **Large File (`9,437,175 B`, parallel mode):** `sha_match=True` for both `zstd` and `gzip`.
- **Dictionary-Compressed `samples/sample.json`:** `roundtrip_sha_match=True`.

---

## 18. Security Testing Results

All five path-traversal and link-escape attack vectors tested against `archive.extract_archive()` were blocked with `ArchiveSecurityError`:

| Attack Vector | Malicious Member Entry | Result |
| :--- | :--- | :--- |
| POSIX Parent Traversal | `../../evil.txt` | **BLOCKED (`ArchiveSecurityError`)** |
| Windows Parent Traversal | `..\..\evil_win.txt` | **BLOCKED (`ArchiveSecurityError`)** |
| POSIX Absolute Path | `/etc/evil_passwd` | **BLOCKED (`ArchiveSecurityError`)** |
| Windows Drive Path | `C:/evil_drive.txt` | **BLOCKED (`ArchiveSecurityError`)** |
| Symlink Escape | `bad_link -> ../../outside_target` | **BLOCKED (`ArchiveSecurityError`)** |

---

## 19. Applications

- **Software & Log Archival:** Compressing application logs, telemetry CSVs, and JSON datasets with dictionary training and SHA-256 verification.
- **Automated Backup Pipelines:** Archiving project directories into `.tar.zst` with verifiable `.dfc.json` manifests.
- **Bandwidth-Constrained Transfers:** Selecting Brotli or LZMA automatically for maximum size reduction before file transfer.
- **Educational Demonstration:** Illustrating entropy analysis, multi-codec lossless compression, streaming I/O, and secure archive extraction.

---

## 20. Advantages and Limitations

### Advantages
- Intelligent, zero-guesswork codec selection tailored to file content and user priority.
- Strong data safety: original files are preserved, outputs are written atomically, and SHA-256 manifests verify integrity.
- Memory-bounded streaming I/O with multi-threaded chunk compression for large files.
- Dual-interface design (independent CLI + responsive Tkinter GUI).

### Limitations
- Brotli parallel chunk compression is not enabled because standard single-stream Brotli decoders do not concatenate independent frames as `gzip`/`bz2`/`lzma`/`zstd` do.
- Custom dictionary training is supported only for Zstandard (`.zst`), not for `gzip`, `bz2`, `lzma`, or `brotli`.
- Compression is lossless only; already-compressed media files cannot be reduced significantly further without lossy re-encoding.

---

## 21. Future Enhancements

- **Batch Multi-File GUI Queue:** Allow selecting multiple files at once in the Tkinter GUI with per-file progress tracking.
- **Watch-Folder Daemon:** Automatically compress and verify new files dropped into a configured directory.
- **Optional Encryption Layer:** Add authenticated encryption (e.g., AES-GCM or ChaCha20-Poly1305) on top of compressed streams.
- **Custom Dictionary Auto-Selection:** Automatically match trained domain dictionaries (`.zdict`) based on file extension or MIME type.

---

## 22. Conclusion

The **Dynamic File Compression Utility (DFC)** successfully fulfills all architectural, functional, security, and usability objectives. By uniting content-aware detection, five lossless compression codecs, parallel large-file processing, Zstandard dictionary training, secure TAR+Zstandard archiving, cryptographic SHA-256 verification, and both CLI and Tkinter GUI frontends, DFC delivers a reliable, production-structured, and thoroughly verified software system (**39/39 automated tests passing**).
