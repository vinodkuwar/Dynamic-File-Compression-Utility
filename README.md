# Dynamic File Compression Utility (DFC)

A smart, cross-platform lossless file compression application built in Python 3.10+. DFC inspects each input file's magic bytes, MIME type, Shannon entropy, and printable text ratio to automatically select an optimal compression codec (`gzip`, `bz2`, `lzma`, `zstd`, or `brotli`), while providing `.dfc.json` manifests, SHA-256 round-trip verification, Zstandard dictionary training, secure TAR+Zstandard folder archiving, an independent CLI, and a Tkinter GUI.

---

## 1. Project Overview

Different file formats respond differently to lossless compression algorithms. Structured text files (such as logs, CSVs, and JSON) compress best with context-modeling or dictionary-based codecs like Brotli and Zstandard, whereas already-compressed media or high-entropy binary files gain little from heavy compression and waste CPU time.

**Dynamic File Compression Utility (DFC)** automates codec and parameter selection based on file analysis and user-selected performance modes (`auto`, `fast`, `balanced`, `max`). Every operation preserves the original input file, writes output atomically via temporary files, and supports end-to-end SHA-256 integrity verification.

---

## 2. Objectives of the Project

- Automatically detect file types using magic bytes, MIME types, Shannon entropy, and text ratio.
- Select the most suitable lossless codec and compression level for each file and mode.
- Avoid wasting CPU resources on already-compressed or high-entropy files.
- Provide memory-efficient streaming compression/decompression and parallel chunk compression for large files.
- Generate `.dfc.json` metadata manifests and verify restored files using SHA-256 checksums.
- Support optional Zstandard dictionary training for small, repetitive structured files.
- Provide secure TAR+Zstandard folder archiving with path-traversal protection.
- Offer both an independent command-line interface (`cli.py`) and a graphical desktop interface (`main.py`).

---

## 3. Key Features

- **Content-Aware Detection:** Magic-byte signature matching, MIME guessing, Shannon entropy ($0.0\text{–}8.0$ bits/byte), and UTF-8/ASCII text ratio analysis.
- **Four Compression Modes:** `auto`, `fast`, `balanced`, and `max`, plus manual `--codec` override in the CLI.
- **Five Lossless Codecs:** `gzip`, `bz2`, `lzma`, `zstd`, and `brotli`.
- **Streaming & Parallel Processing:** Bounded-memory streaming I/O, plus `ThreadPoolExecutor` multi-chunk compression for files `>= 8 MiB` (for `gzip`, `bz2`, `lzma`, and `zstd`).
- **Atomic Writes & Overwrite Protection:** Writes to `.dfc.tmp` first and uses `os.replace()` on success; prevents accidental overwrites unless `--force` / `overwrite=True` is enabled.
- **SHA-256 Verification:** Generates `.dfc.json` manifests and validates compressed and restored files with `PASS`/`FAIL` reporting.
- **Zstandard Dictionary Training:** Trains `.zdict` dictionaries from `.txt`, `.json`, `.jsonl`, `.csv`, and `.log` samples.
- **Secure Folder Archiving:** Compresses folders into `.tar.zst` archives while blocking `..` traversal, absolute paths, Windows drive paths, and unsafe symlinks/hardlinks during extraction.
- **Cross-Codec Benchmarking:** Compares compression ratio, space savings, speed (MB/s), and verification across all five codecs.

---

## 4. Supported Compression Algorithms

| Codec | Extension | Typical Use Case in DFC |
| :--- | :--- | :--- |
| **Zstandard (`zstd`)** | `.zst` | Fast mode, large files, dictionary-assisted compression, and TAR+Zstd archiving |
| **Brotli (`brotli`)** | `.br` | Small/medium structured text, CSV, JSON, HTML, and logs in `auto`/`balanced`/`max` modes |
| **LZMA / XZ (`lzma`)** | `.xz` | Low-entropy data and `max` mode for high compression density |
| **BZIP2 (`bz2`)** | `.bz2` | Large repetitive text files in `max` mode |
| **GZIP (`gzip`)** | `.gz` | Widely compatible DEFLATE-based streaming and parallel compression |

---

## 5. How Dynamic Compression Strategy Works

1. **Inspection (`detector.py`):** Reads up to 64 KiB (`SAMPLE_READ_BYTES = 65536`) to check magic bytes, MIME type, Shannon entropy, and text ratio.
2. **Already-Compressed / High-Entropy Check:** Files matching compressed signatures (e.g., PNG, JPEG, ZIP, PDF, MP4, GZIP, ZSTD) or having entropy `>= 7.5` with text ratio `< 0.5` are flagged with `skip_recommended=True` and routed to fast `zstd` level 1 to avoid wasted CPU.
3. **Mode Routing & Multi-Codec Comparison (`strategy.py`):**
   - `auto` (`<= 2 MiB`, `AUTO_COMPARE_MAX_BYTES`): Compresses the file's data across all five supported codecs (`gzip`, `bz2`, `lzma`, `zstd`, `brotli`) and selects the codec producing the **smallest** valid compressed output.
   - `auto` (`> 2 MiB`): Chooses `brotli` quality 6 for structured text `<= 5 MiB`, `lzma` preset 6 for low-entropy data (`entropy < 5.5` and `<= 25 MiB`), or `zstd` level 5 by default.
   - `fast`: Uses `zstd` level 1 for high throughput.
   - `balanced`: Uses `brotli` quality 6 for structured text `<= 5 MiB`, otherwise `zstd` level 6.
   - `max`: Uses `brotli` quality 11 for structured text `<= 5 MiB`, `bz2` level 9 for larger text `<= 20 MiB`, or `lzma` preset 9.
4. **Lossless Passthrough Fallback & Forced-Codec Behavior (`compress.py`):**
   - When automatic or mode-selected compression produces output `>= original_size` (for either `<= 2 MiB` or `> 2 MiB` files), DFC automatically falls back to a **lossless passthrough** (`codec: "none"`, `.dfc` output + `.dfc.json` manifest) so the output never becomes larger than the original, and clearly reports that compression was not beneficial.
   - When a user explicitly forces a codec via `--codec` (e.g., `--codec zstd`) and the compressed output is larger than the original, DFC retains the requested codec, records `"compression_beneficial": false` in `.dfc.json`, and prints a clear warning.
5. **Parallelism:** Files `>= 8 MiB` (`PARALLEL_THRESHOLD_BYTES`) with `gzip`, `bz2`, `lzma`, or `zstd` use `ThreadPoolExecutor` (`MAX_PARALLEL_WORKERS = min(4, cpu_count)`).

---

## 6. System Architecture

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

## 7. Project Folder Structure

```text
Dynamic File Compression Utility/
├── archive.py                # TAR + Zstandard folder archiving and safe extraction
├── benchmark.py              # 5-codec speed, ratio, and verification benchmark
├── cli.py                    # Independent argparse CLI
├── compress.py               # Streaming/parallel compression and .dfc.json manifest writer
├── config.py                 # Constants, thresholds, and custom DFCError exceptions
├── decompress.py             # Format auto-detection and streaming decompression
├── detector.py               # Magic bytes, MIME, Shannon entropy, and text ratio analyzer
├── dict_train.py             # Zstandard dictionary trainer
├── main.py                   # Tkinter desktop GUI
├── strategy.py               # Codec, level, chunk-size, and parallelism selector
├── verify.py                 # Round-trip SHA-256 and file-size verifier
├── PROJECT_REPORT.md         # Full technical documentation and project report
├── PROJECT_REPORT.pdf        # PDF export of the project report
├── README.md                 # Repository documentation
├── requirements.txt          # Python dependencies
├── .gitignore                # Git ignore rules for caches, outputs, and local dicts
├── dictionaries/             # Saved Zstandard dictionaries (.gitkeep tracked)
├── documentation/
│   └── screenshots/          # GUI and CLI screenshots
├── output/                   # Default output directory (.gitkeep tracked)
├── samples/                  # Sample txt, csv, and json files for testing
└── tests/                    # Automated pytest suite (39 tests)
```

---

## 8. Technologies and Libraries Used

- **Language:** Python 3.10+ (Verified on Python 3.15.3)
- **External Packages (`requirements.txt`):**
  - `zstandard>=0.22.0`
  - `brotli>=1.1.0`
  - `pytest>=8.0.0`
- **Python Standard Libraries:** `gzip`, `bz2`, `lzma`, `hashlib`, `tarfile`, `concurrent.futures.ThreadPoolExecutor`, `argparse`, `pathlib`, `tkinter`, `json`, `mimetypes`, `math`, `shutil`, `queue`, `threading`

---

## 9. Installation and Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/vinodkuwar/Dynamic-File-Compression-Utility.git
   cd Dynamic-File-Compression-Utility
   ```
2. Install required dependencies:
   ```bash
   pip install -r requirements.txt
   ```

---

## 10. How to Run the Application

- **Launch the Graphical User Interface (Tkinter):**
  ```bash
  python main.py
  ```
- **Run the Command-Line Interface:**
  ```bash
  python cli.py --help
  ```

---

## 11. GUI Usage Instructions

1. Run `python main.py` to open the **Dynamic File Compression Utility (DFC)** window.
2. Click **Select File** to choose a single file, or **Select Folder** to archive a directory with TAR + Zstandard.
3. Choose a **Compression Mode** (`auto`, `fast`, `balanced`, or `max`) from the dropdown and toggle **Overwrite existing output** if needed.
4. Click **Compress** to run compression in a background thread with live progress updates.
5. Click **Verify** to perform round-trip SHA-256 verification and display `PASS` or `FAIL`.
6. Click **Decompress** to restore a compressed file (`.gz`, `.bz2`, `.xz`, `.zst`, `.br`, or `.tar.zst`) into `output/`.
7. Click **Clear Results** to reset the summary fields.

---

## 12. CLI Usage Examples

```bash
# Compress with automatic or explicit mode
python cli.py compress samples/sample.txt --mode auto --force
python cli.py compress samples/sample.txt --mode fast --force
python cli.py compress samples/sample.txt --mode balanced --force
python cli.py compress samples/sample.txt --mode max --force

# Force a specific codec
python cli.py compress samples/sample.csv --codec zstd --force

# Decompress a file (auto-detects format from manifest, magic bytes, or extension)
python cli.py decompress output/sample.txt.zst --force

# Verify integrity using the .dfc.json manifest
python cli.py verify output/sample.txt.zst.dfc.json

# Train a Zstandard dictionary from samples/
python cli.py train-dict

# Archive and safely extract a folder
python cli.py archive samples/ --force
python cli.py extract output/samples.tar.zst --force

# Benchmark all 5 codecs on a file
python cli.py benchmark samples/sample.csv
```

---

## 13. Compression and Decompression Workflow

1. **Validation & Space Check:** Verifies input existence, output overwrite rules, and available disk space via `shutil.disk_usage`.
2. **Detection & Planning:** `detect_file()` analyzes the input and `select_strategy()` builds a `CompressionPlan`.
3. **Atomic Compression:** Streams (or parallelizes chunks for files `>= 8 MiB`) into `<output>.dfc.tmp`, computes the original SHA-256 incrementally, writes `<output>.dfc.json`, and atomically promotes both via `os.replace()`.
4. **Atomic Decompression:** `decompress_file()` detects the codec, loads any linked dictionary from `.dfc.json`, streams decompressed bytes to a temporary file, catches corrupted/truncated streams (`CorruptedDataError`), and replaces the target atomically.

---

## 14. File Integrity Verification using SHA-256

`verify.py` (`verify_compression`) validates `.dfc.json` manifest integrity without modifying or deleting the original file:
1. Checks that the compressed file's size and `sha256_compressed` match the manifest.
2. Decompresses the archive to a temporary file (or a user-specified output path).
3. Compares the restored file's SHA-256 (`sha256_original`) and byte size (`original_size`) against the manifest, and cross-checks the original file on disk if still present.
4. Reports **`PASS`** only when all checks match, or **`FAIL`** with specific mismatch details.

---

## 15. Dictionary Training and Usage

`dict_train.py` trains a Zstandard dictionary (`zstd.train_dictionary`) from `.txt`, `.json`, `.jsonl`, `.csv`, and `.log` files (splitting files `> 1 KiB` into `512 B` chunks):
- Default output: `dictionaries/dfc_dict.zdict`.
- Raises `DictionaryTrainingError` if fewer than 5 sample chunks or fewer than 512 total bytes are available.
- When `--dict` is passed to `compress`, the dictionary path is saved in `.dfc.json` so `decompress` and `verify` load it automatically.

---

## 16. Archive Creation and Secure Extraction

`archive.py` archives directories into `.tar.zst` files while preserving folder structure:
- **Path-Traversal Protection (`_validate_tar_member`):** During `extract_archive()`, every `TarInfo` entry is validated before extraction to block:
  - Parent directory traversal (`..` in POSIX or Windows paths)
  - Absolute paths (`/etc/...`) and Windows drive letters (`C:/...`)
  - Symbolic or hard links pointing outside the destination directory
- Any unsafe entry raises `ArchiveSecurityError` and aborts extraction.

---

## 17. Benchmarking and Performance Evaluation

`benchmark.py` (`python cli.py benchmark <file>`) compresses and decompresses a target file using all five codecs (`gzip`, `bz2`, `lzma`, `zstd`, `brotli`), measuring:
- Original and compressed sizes (bytes)
- Compression ratio and space savings (%)
- Compression and decompression time (seconds)
- Compression throughput (MB/s)
- Round-trip SHA-256 verification status (`PASS`/`FAIL`)

---

## 18. Screenshots

### Tkinter Desktop GUI
Demonstrates file selection (`samples/sample.txt`), `auto` mode selecting `BROTLI`, compression (`2.68 KiB` to `890 B`, `67.54%` saved), and `Verification PASS`:

![DFC Tkinter GUI Screenshot](documentation/screenshots/dfc_gui_screenshot.png)

### Command-Line Interface (CLI)
Demonstrates `compress`, `verify`, `train-dict`, `archive`, and `benchmark` execution with SHA-256 verification and 5-codec comparison:

![DFC CLI Execution Screenshot](documentation/screenshots/dfc_cli_screenshot.png)

---

## 19. Running Automated Tests

Run the full `pytest` suite from the project root:

```bash
python -m pytest -v
```

The test suite (`tests/`) covers:
- `test_detector.py`: Text/CSV/JSON detection, empty files, magic bytes, high-entropy binaries, missing files.
- `test_strategy.py`: Mode routing, already-compressed skip recommendation, parallel threshold, invalid arguments, and `select_best_auto_plan` smallest-codec/passthrough selection.
- `test_compression.py`: All 5 codecs, `.dfc.json` manifests, empty/binary/large parallel files, overwrite protection, dictionary training & insufficient-sample handling, very small files, `890`-byte random files, already-compressed files, and `> 2 MiB` incompressible passthrough fallback.
- `test_decompression.py`: Round-trip restoration for all 5 codecs, corrupted stream handling, unsupported format errors.
- `test_verification.py`: `PASS` verification preserving originals, `FAIL` detection on tampered manifests.
- `test_archive.py`: Structure-preserving TAR+Zstd archiving/extraction and path-traversal blocking.

---

## 20. Sample Results

### Automated Test Suite
- **Result:** `39 passed` (`0 failed`) in `2.10s` via `python -m pytest -v`.

### 890-Byte Incompressible Random File (`--mode auto` Passthrough Example)
When compressing an 890-byte high-entropy random binary file in `auto` mode, none of the five codecs reduces the file size, so DFC automatically selects the lossless passthrough fallback and verifies integrity via SHA-256:

```text
[Detect] rand890.bin | Type: Binary Data (BIN) | MIME: application/octet-stream | Entropy: 7.8018 | Text Ratio: 0.3607
[Strategy] Auto mode compared all 5 codecs on 890 B; no codec reduced file size. Using lossless passthrough fallback.
[Notice] Compression was not beneficial (no size reduction); stored original data losslessly via passthrough fallback.
[Passthrough] rand890.dfc
  Codec: none (level 0, mode=auto, parallel=False)
  Original Size:   890 B (890 B)
  Compressed Size: 890 B (890 B)
  Ratio: 1.0000 | Savings: 0.00%
  Beneficial:      No
  SHA-256 (orig):  d61c8b04879bace225b922c966562d0df30257c61f1456406fe91c60a23a83a4
[PASS] Verification PASS: SHA-256 (d61c8b04879b...) and size (890 bytes) match.
```

### Five-Codec Benchmark on `samples/sample.csv` (`1707 B`, `balanced` mode)

| Codec | Orig (B) | Comp (B) | Ratio | Savings | Comp (s) | Decomp (s) | MB/s | Verified |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `gzip` | 1707 | 413 | 0.2419 | 75.81% | 0.0919 | 0.0355 | 0.02 | PASS |
| `bz2` | 1707 | 480 | 0.2812 | 71.88% | 0.0173 | 0.0453 | 0.09 | PASS |
| `lzma` | 1707 | 436 | 0.2554 | 74.46% | 0.0587 | 0.0544 | 0.03 | PASS |
| `zstd` | 1707 | 369 | 0.2162 | 78.38% | 0.0417 | 0.0424 | 0.04 | PASS |
| `brotli` | 1707 | 327 | 0.1916 | 80.84% | 0.0181 | 0.0585 | 0.09 | PASS |

---

## 21. Advantages and Limitations

### Advantages
- Automatic, content-aware codec selection across five lossless algorithms.
- Built-in SHA-256 verification and atomic file writes protect against data loss.
- Streaming I/O keeps memory usage bounded; `ThreadPoolExecutor` accelerates large files.
- Independent CLI and Tkinter GUI share the same core modules.

### Limitations
- Parallel chunk compression is disabled for `brotli` because standard single-stream Brotli decoders do not concatenate independent frames.
- Custom dictionary training applies only to `zstd`.
- Lossless compression cannot significantly shrink already-compressed media (PNG, JPEG, MP4, ZIP).

---

## 22. Future Enhancements

- Multi-file batch queue in the Tkinter GUI.
- Automated watch-folder background compression mode.
- Optional authenticated encryption (e.g., AES-GCM) for sensitive archives.
- Automatic dictionary selection by file extension or MIME type.

---

## 23. Project Documentation and Report

- Full Technical Report (Markdown): [PROJECT_REPORT.md](PROJECT_REPORT.md)
- Full Technical Report (PDF): [PROJECT_REPORT.pdf](PROJECT_REPORT.pdf)

---

## 24. Author and License

- **Repository:** [vinodkuwar/Dynamic-File-Compression-Utility](https://github.com/vinodkuwar/Dynamic-File-Compression-Utility)
- **License:** No `LICENSE` file is currently included in this repository.
