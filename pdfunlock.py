#!/usr/bin/env python3
"""
pdfunlock — reset PDF restrictions (printing, copying, editing, ...).

A Python re-implementation of the core "unlock" feature of PDFKey Pro
(com.bitgamma.pdfkeypro.core.UnlockService). It opens a PDF and writes an
unrestricted copy by removing the encryption dictionary entirely — which is
what clears every permission flag (print / copy / modify / annotate / etc.).

How it maps to the original Java:
    Loader.loadPDF(file, password)        -> pikepdf.open(path, password=...)
    document.setAllSecurityToBeRemoved()  -> save() without an Encryption argument
    removeSignature(...) / remove /Perms  -> _strip_signatures()

Notes / limitations (same as PDFKey Pro itself):
  * If a PDF has only an *owner* password (restrictions but opens freely),
    no password is needed — restrictions are simply dropped.
  * If a PDF has a *user* (open/view) password, you must supply it with -p.
  * This is for legitimate password recovery on documents you are allowed to
    use. It does not, and cannot, break DRM on protected eBooks.

Requires: pip install pikepdf

Usage:
    pdfunlock.py file1.pdf file2.pdf            # writes *_unlocked.pdf next to each
    pdfunlock.py -p secret locked.pdf           # supply the open password
    pdfunlock.py -r -o out/ ./folder            # recurse a folder into out/
    pdfunlock.py --in-place ./folder            # overwrite originals (careful!)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import pikepdf
except ImportError:
    sys.exit("error: pikepdf is required.  Install it with:  pip install pikepdf")


def _strip_signatures(pdf: "pikepdf.Pdf") -> None:
    """Remove digital-signature and permission artifacts.

    Re-saving a decrypted PDF invalidates any existing signature, so we drop
    them along with the /Perms entry, mirroring UnlockService.removeSignature().
    Best-effort: never let a malformed structure abort the unlock.
    """
    try:
        root = pdf.Root

        # Drop the document permissions / usage-rights dictionary.
        if "/Perms" in root:
            del root.Perms

        acro = root.get("/AcroForm")
        if acro is not None:
            fields = acro.get("/Fields")
            if fields is not None:
                kept = [f for f in fields if str(f.get("/FT", "")) != "/Sig"]
                if kept:
                    acro.Fields = pikepdf.Array(kept)
                    if "/SigFlags" in acro:
                        del acro.SigFlags
                else:
                    # No non-signature fields left — drop the form entirely.
                    del root.AcroForm

        # Remove signature widget annotations from every page.
        for page in pdf.pages:
            annots = page.get("/Annots")
            if annots is None:
                continue
            kept = [a for a in annots if str(a.get("/FT", "")) != "/Sig"]
            if len(kept) != len(annots):
                page.Annots = pikepdf.Array(kept)
    except Exception as exc:  # pragma: no cover - defensive, matches Java's swallow
        print(f"  warning: could not clean signatures: {exc}", file=sys.stderr)


# --- PDFKey "OCG-layer protection" reversal -------------------------------
#
# PDFKey Pro can *lock* a PDF by hiding the real content behind an optional-
# content group (layer) and showing a decoy layer + overlay annotations, while
# injecting document-level JavaScript that flips the layers back when the right
# password is entered in Acrobat. UnlockService.removeBadJavaScript() /
# restorePDF() reverse that trick. The port below mirrors them.

# Markers PDFKey writes into the locking JavaScript.
_PROTECT_MARKERS = ("protectedpdf", "WHATAREYOULOOKINAT?")


def _iter_js_actions(node):
    """Yield every JavaScript action dict in a (possibly nested) name tree node."""
    names = node.get("/Names")
    if names is not None:
        # Flat array alternating [key, value, key, value, ...]; values are actions.
        for i in range(1, len(names), 2):
            yield names[i]
    kids = node.get("/Kids")
    if kids is not None:
        for kid in kids:
            yield from _iter_js_actions(kid)


def _action_js_text(action) -> str:
    """Return the /JS body of an action, whether it's a string or a stream."""
    try:
        js = action.get("/JS")
    except Exception:
        return ""
    if js is None:
        return ""
    try:
        return bytes(js.read_bytes()).decode("latin-1", "replace")  # stream
    except Exception:
        return str(js)  # literal string


def _parse_layer_names(js: str) -> tuple[str, str]:
    """Work out the (protected, unprotected) layer names from the locking JS.

    Mirrors UnlockService.restorePDF(): newer locks embed the names in
    `function ww()` (unprotected) and `function wb()` (protected); older ones
    use the fixed pair vitrHL / TOP.
    """
    if 'var x="201' in js:
        def grab(after: str) -> str:
            o = js.index(after)
            s = js.index('return "', o) + 8
            e = js.index('"', s)
            return js[s:e]
        unprotected = grab("function ww()")
        protected = grab("function wb()")
    else:
        protected, unprotected = "vitrHL", "TOP"
    return protected, unprotected


def _set_ocg_enabled(pdf: "pikepdf.Pdf", name: str, enabled: bool) -> None:
    """Enable/disable every optional-content group named `name`.

    Equivalent to PDOptionalContentProperties.setGroupEnabled(name, enabled):
    moves the OCG between the default configuration's /ON and /OFF lists.
    """
    ocp = pdf.Root.get("/OCProperties")
    if ocp is None:
        return
    ocgs = ocp.get("/OCGs")
    d = ocp.get("/D")
    if ocgs is None or d is None:
        return

    def without(arr, target):
        if arr is None:
            return pikepdf.Array([])
        tg = target.objgen
        return pikepdf.Array([x for x in arr if x.objgen != tg])

    for ocg in ocgs:
        try:
            if str(ocg.get("/Name", "")) != name:
                continue
        except Exception:
            continue
        on = without(d.get("/ON"), ocg)
        off = without(d.get("/OFF"), ocg)
        if enabled:
            on.append(ocg)
        else:
            off.append(ocg)
        d.ON = on
        d.OFF = off


def _restore_protected_layers(pdf: "pikepdf.Pdf", strip_javascript: bool = False) -> bool:
    """Reverse PDFKey's OCG-layer locking. Returns True if a lock was found.

    Mirrors UnlockService.removeBadJavaScript(): inspects document-level
    JavaScript, and for any script bearing PDFKey's markers swaps the hidden
    "protected" layer back on, hides the decoy, and clears the overlay
    annotations. Document-level JavaScript is preserved unless
    `strip_javascript` is set (PDFKey itself always removed it).
    """
    root = pdf.Root
    names = root.get("/Names")
    if names is None:
        return False
    jstree = names.get("/JavaScript")
    if jstree is None:
        return False

    found = False
    try:
        for action in _iter_js_actions(jstree):
            text = _action_js_text(action)
            if not any(m in text for m in _PROTECT_MARKERS):
                continue
            found = True
            protected, unprotected = _parse_layer_names(text)
            _set_ocg_enabled(pdf, unprotected, False)
            _set_ocg_enabled(pdf, protected, True)
            for page in pdf.pages:
                if "/Annots" in page:
                    del page.Annots
    except Exception as exc:  # pragma: no cover - defensive, matches Java's swallow
        print(f"  warning: could not restore protected layers: {exc}", file=sys.stderr)

    if strip_javascript:
        # PDFKey empties the document-level JavaScript name tree.
        def empty_js(node):
            if "/Names" in node:
                node.Names = pikepdf.Array([])
            kids = node.get("/Kids")
            if kids is not None:
                for kid in kids:
                    empty_js(kid)
        try:
            empty_js(jstree)
        except Exception as exc:  # pragma: no cover
            print(f"  warning: could not strip JavaScript: {exc}", file=sys.stderr)

    return found


def unlock_pdf(src: Path, dst: Path, password: str = "", strip_javascript: bool = False) -> None:
    """Open `src` (optionally with `password`) and write an unrestricted copy to `dst`."""
    with pikepdf.open(str(src), password=password, allow_overwriting_input=(src == dst)) as pdf:
        _strip_signatures(pdf)
        _restore_protected_layers(pdf, strip_javascript=strip_javascript)
        # Saving with no `encryption=` argument writes the file decrypted,
        # which resets all permission flags. This is the Python equivalent of
        # PDFDocument.setAllSecurityToBeRemoved(true).
        pdf.save(str(dst))


def _output_path(src: Path, args: argparse.Namespace) -> Path:
    if args.in_place:
        return src
    name = f"{src.stem}{args.suffix}{src.suffix}"
    out_dir = Path(args.output) if args.output else src.parent
    return out_dir / name


def _collect_pdfs(inputs: list[str], recursive: bool) -> list[Path]:
    pdfs: list[Path] = []
    for item in inputs:
        p = Path(item).expanduser()
        if p.is_dir():
            globber = p.rglob if recursive else p.glob
            pdfs.extend(sorted(q for q in globber("*.pdf") if q.is_file()))
        elif p.is_file():
            pdfs.append(p)
        else:
            print(f"warning: not found, skipping: {p}", file=sys.stderr)
    # De-duplicate while preserving order.
    seen: set[Path] = set()
    unique = []
    for p in pdfs:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)
    return unique


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reset PDF restrictions (printing, copying, editing) by removing encryption.",
        epilog="Use only on documents you are authorized to modify.",
    )
    parser.add_argument("inputs", nargs="+", metavar="PATH",
                        help="PDF files and/or folders to unlock")
    parser.add_argument("-p", "--password", default="",
                        help="open (user) password, if the PDF requires one to view")
    parser.add_argument("-o", "--output", metavar="DIR",
                        help="write unlocked copies into this directory (default: alongside originals)")
    parser.add_argument("-s", "--suffix", default="_unlocked",
                        help="filename suffix for unlocked copies (default: _unlocked)")
    parser.add_argument("-r", "--recursive", action="store_true",
                        help="recurse into sub-folders when a directory is given")
    parser.add_argument("--in-place", action="store_true",
                        help="overwrite the original files instead of writing copies")
    parser.add_argument("--strip-javascript", action="store_true",
                        help="also remove document-level JavaScript (kept by default)")
    args = parser.parse_args(argv)

    if args.output:
        Path(args.output).mkdir(parents=True, exist_ok=True)

    pdfs = _collect_pdfs(args.inputs, args.recursive)
    if not pdfs:
        print("No PDF files to process.", file=sys.stderr)
        return 1

    ok = 0
    failed = 0
    for src in pdfs:
        dst = _output_path(src, args)
        try:
            if dst != src:
                dst.parent.mkdir(parents=True, exist_ok=True)
            unlock_pdf(src, dst, password=args.password,
                       strip_javascript=args.strip_javascript)
            print(f"unlocked: {src}  ->  {dst}")
            ok += 1
        except pikepdf.PasswordError:
            print(f"FAILED  (wrong/needed password): {src}", file=sys.stderr)
            failed += 1
        except Exception as exc:
            print(f"FAILED  ({exc}): {src}", file=sys.stderr)
            failed += 1

    print(f"\nDone. {ok} unlocked, {failed} failed.")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
