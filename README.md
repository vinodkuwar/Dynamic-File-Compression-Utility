# Dynamic File Compression Utility (DFC)

A smart, cross-platform lossless file compression application in Python 3.10+ that inspects file headers, MIME type, Shannon entropy, and text ratio to automatically choose the best compression codec (`gzip`, `bz2`, `lzma`, `zstd`, or `brotli`), with SHA-256 verification, `.dfc.json` manifests, Zstandard dictionary training, TAR+Zstandard folder archiving, CLI, and Tkinter GUI.

## Installation

```bash
pip install -r requirements.txt
```

## CLI Usage

```bash
python cli.py compress samples/sample.txt --mode auto
python cli.py compress samples/sample.txt --mode fast --force
python cli.py compress samples/sample.txt --mode balanced --force
python cli.py compress samples/sample.txt --mode max --force
python cli.py decompress output/sample.txt.br --force
python cli.py verify output/sample.txt.br.dfc.json
python cli.py train-dict
python cli.py archive samples/ --force
python cli.py extract output/samples.tar.zst --force
python cli.py benchmark samples/sample.txt
```

## GUI Usage

```bash
python main.py
```

## Running Tests

```bash
pytest -v
```
