# pdfunlock

A small command-line tool that **resets PDF restrictions** — printing, copying/extraction,
editing, annotating — by removing the document's encryption and writing an unrestricted copy.

It is a Python re-implementation of the core *unlock* feature of
[PDFKey Pro](https://pdfkey.com/en/), including:

- removing the encryption dictionary, which clears every permission flag;
- stripping invalidated digital signatures and the `/Perms` entry;
- reversing PDFKey's *optional-content-group (OCG) layer* locking trick — swapping the hidden "real" layer back on, hiding the decoy, and clearing the overlay annotations.

> **Use responsibly.** This tool is for legitimate password recovery on documents you are authorized to modify. It removes *owner* restrictions and, when you supply the password, *user* (open) protection — it does **not** break DRM or guess unknown passwords.

---

## Requirements

- **Python 3.9+**
- **[pikepdf](https://pikepdf.readthedocs.io/)** (which bundles the qpdf engine)

## Installation

1. Make sure Python 3 is installed:

   ```sh
   python3 --version
   ```

2. Install the one dependency:

   ```sh
   python3 -m pip install pikepdf
   ```

3. Get the script. Either run it directly with `python3 pdfunlock.py …`, or make it
   executable and put it on your `PATH`:

   ```sh
   chmod +x pdfunlock.py
   # optional: install it as a command
   cp pdfunlock.py /usr/local/bin/pdfunlock
   ```

   With it on your `PATH` you can call `pdfunlock …` instead of `python3 pdfunlock.py …`.

---

## Usage

```
pdfunlock.py [-h] [-p PASSWORD] [-o DIR] [-s SUFFIX] [-r] [--in-place]
             [--strip-javascript]
             PATH [PATH ...]
```

By default, for each input PDF an unlocked copy is written next to the original with an
`_unlocked` suffix (e.g. `report.pdf` → `report_unlocked.pdf`). The original is never modified
unless you pass `--in-place`.

### Options

| Option | Description |
| --- | --- |
| `PATH …` | One or more PDF files **and/or folders** to unlock. |
| `-p`, `--password PASSWORD` | The open (user) password, if the PDF requires one to be viewed. Not needed for files that only carry owner restrictions. |
| `-o`, `--output DIR` | Write the unlocked copies into `DIR` instead of alongside the originals. The folder is created if needed. |
| `-s`, `--suffix SUFFIX` | Filename suffix for unlocked copies (default: `_unlocked`). |
| `-r`, `--recursive` | When a folder is given, also descend into its sub-folders. |
| `--in-place` | Overwrite the original files instead of writing copies. **Use with care.** |
| `--strip-javascript` | Also remove document-level JavaScript. Kept by default. |
| `-h`, `--help` | Show the built-in help and exit. |

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | All inputs unlocked successfully. |
| `1` | No PDF files were found to process. |
| `2` | One or more files failed (e.g. wrong/missing password). |

---

## Examples

**Unlock a single file** (writes `invoice_unlocked.pdf` next to it):

```sh
python3 pdfunlock.py invoice.pdf
```

**Unlock several files at once:**

```sh
python3 pdfunlock.py a.pdf b.pdf c.pdf
```

**A file that needs an open password to view:**

```sh
python3 pdfunlock.py -p "s3cret" locked.pdf
```

**Unlock every PDF in a folder into a separate output directory:**

```sh
python3 pdfunlock.py -o unlocked/ ./statements
```

**Recurse through a whole folder tree:**

```sh
python3 pdfunlock.py -r -o unlocked/ ./archive
```

**Overwrite the originals in place** (no copies):

```sh
python3 pdfunlock.py --in-place ./scans
```

**Use a custom suffix:**

```sh
python3 pdfunlock.py -s ".clean" report.pdf      # -> report.clean.pdf
```

**Also strip document-level JavaScript** (off by default):

```sh
python3 pdfunlock.py --strip-javascript form.pdf
```

Typical run output:

```
unlocked: ./statements/jan.pdf  ->  unlocked/jan_unlocked.pdf
unlocked: ./statements/feb.pdf  ->  unlocked/feb_unlocked.pdf

Done. 2 unlocked, 0 failed.
```

---

## How it works

For each PDF, `pdfunlock`:

1. **Opens** the file with pikepdf, supplying `--password` if given.
2. **Strips signatures** — removes signature form fields, signature annotations, and the `/Perms` dictionary (which are invalidated once the file is re-saved anyway).
3. **Reverses OCG-layer protection** — if the document-level JavaScript carries PDFKey's lock markers, it switches the hidden "protected" layer on, the decoy layer off, and clears the overlay annotations. (Document JavaScript is preserved unless `--strip-javascript` is set.)
4. **Saves a decrypted copy** — saving without re-applying encryption clears all permission flags, producing a PDF with no printing/copying/editing restrictions.

## Limitations

- It cannot open a file protected by a *user* (open) password unless you provide that password.
- It does not break DRM-protected eBooks or recover unknown passwords.
- It does not crack or brute-force anything — it only removes restrictions from files you can already open.

## Troubleshooting

- **`error: pikepdf is required`** — run `python3 -m pip install pikepdf`.
- **`FAILED (wrong/needed password)`** — the PDF needs an open password; pass it with `-p`.
- **`No PDF files to process`** — check the paths; add `-r` if you pointed at a folder tree.
