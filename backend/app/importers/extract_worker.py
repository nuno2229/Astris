"""Sandboxed text extraction for untrusted PDFs and images. Runs in a SEPARATE PROCESS with CPU and
memory limits, so a decompression bomb or pathological file can only kill this worker.

Usage: python -m app.importers.extract_worker {pdf|image} < file
   ->  JSON {"lines": [...], "ocr": bool, "notes": [...]} | {"error": "..."}
"""
import io
import json
import re
import sys
import time
import warnings

MAX_PAGES = 250          # text-layer pages: a 5,000-line statement must fit (G-2: under 30 s)
MAX_OCR_PAGES = 10       # scanned pages (OCR is expensive)
MAX_CHARS_PER_PAGE = 20_000
MAX_PIXELS = 40_000_000  # per rendered page / image
OCR_TIMEOUT_S = 25       # per page
TARGET_LONG_SIDE = 2600  # photos are enlarged to about this before OCR


def note(msg: str) -> None:
    """Progress for the parent process (shown live in the app): one line on stderr per step."""
    try:
        sys.stderr.write("NOTE " + msg.replace("\n", " ")[:300] + "\n")
        sys.stderr.flush()
    except Exception:
        pass


def _limit_resources() -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (120, 125))
        if sys.platform.startswith("linux"):  # RLIMIT_AS isn't enforced on macOS
            resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024 ** 2, 1536 * 1024 ** 2))
    except Exception:
        pass


class Fail(Exception):
    pass


def _ocr(img, psm: int = 6) -> str:
    import shutil
    import pytesseract
    if not shutil.which("tesseract"):
        raise Fail("This looks like a scan or photo, but OCR isn't installed on this server (Tesseract). "
                   "The Docker image includes it.")
    try:
        return pytesseract.image_to_string(img if img.mode == "L" else img.convert("L"), config=f"--psm {psm}",
                                           timeout=OCR_TIMEOUT_S)
    except RuntimeError:  # pytesseract raises RuntimeError on timeout
        raise Fail("Reading this scan took too long. Try a clearer or smaller image.")


_PRICE_LINE = re.compile(r"\d{1,5}[.,]\d{2}\s*-?\s*[A-Z*]?\s*$")


def _score(text: str) -> int:
    """How receipt-like an OCR result is: lines ending in a price, plus a bonus for lines with real words."""
    lines = [l for l in text.splitlines() if l.strip()]
    return sum(3 for l in lines if _PRICE_LINE.search(l)) + sum(1 for l in lines if re.search(r"[A-Za-z]{4}", l))


class _Notes(list):
    def append(self, msg: str) -> None:   # every step is also reported live
        note(msg)
        super().append(msg)


def prepare_photo(img) -> tuple[object, list[str]]:
    """Phone photos: turn upright (EXIF), greyscale, enlarge small/compressed photos so letters are ~30 px tall,
    stretch contrast and sharpen. Tesseract needs this for 'compact' iCloud exports (e.g. 768x1024)."""
    from PIL import ImageFilter, ImageOps
    notes = _Notes()
    up = ImageOps.exif_transpose(img)
    if up is not img and up.size != img.size:
        notes.append("Turned the photo upright")
    g = up.convert("L")
    long_side = max(g.size)
    if long_side < TARGET_LONG_SIDE:
        k = min(TARGET_LONG_SIDE / long_side, (MAX_PIXELS / max(g.width * g.height, 1)) ** 0.5, 4)
        if k > 1.2:
            g = g.resize((int(g.width * k), int(g.height * k)), 1)  # LANCZOS
            notes.append(f"Enlarged a small photo {k:.1f}x ({img.width}x{img.height} pixels) so the text is readable")
    g = ImageOps.autocontrast(g, cutoff=1).filter(ImageFilter.SHARPEN)
    notes.append("Boosted contrast and sharpened")
    return g, notes


def _ocr_words(img, psm: int) -> str:
    """OCR with word boxes, keeping only words inside the receipt's column. A receipt photographed on a cushion,
    carpet or patterned table makes Tesseract read the background as junk words glued onto every line (so no line
    ends with a price any more). Confident words show where the paper is; anything far outside that span is dropped."""
    import pytesseract
    try:
        d = pytesseract.image_to_data(img, config=f"--psm {psm}", timeout=OCR_TIMEOUT_S, output_type=pytesseract.Output.DICT)
    except RuntimeError:
        raise Fail("Reading this scan took too long. Try a clearer or smaller image.")
    words = []
    for i, t in enumerate(d["text"]):
        if t.strip():
            try:
                conf = float(d["conf"][i])
            except (TypeError, ValueError):
                conf = -1
            words.append((d["left"][i] + d["width"][i] / 2, d["top"][i], d["left"][i], conf, t,
                          (d["block_num"][i], d["par_num"][i], d["line_num"][i])))
    good = sorted(w[0] for w in words if w[3] >= 60 and len(w[4]) >= 2)
    if len(good) < 5:
        return "\n".join(" ".join(w[4] for w in words if w[5] == k) for k in dict.fromkeys(w[5] for w in words))
    lo, hi = good[len(good) // 20], good[len(good) * 19 // 20]
    pad = (hi - lo) * 0.15
    lines: dict = {}
    for w in words:
        if w[3] >= 30 and lo - pad <= w[0] <= hi + pad:
            lines.setdefault(w[5], []).append(w)
    order = sorted(lines, key=lambda k: min(w[1] for w in lines[k]))
    return "\n".join(" ".join(w[4] for w in sorted(lines[k], key=lambda w: w[2])) for k in order)


def read_photo(img) -> tuple[list[list[str]], list[str]]:
    """Two readings: layout mode 4 (one column of variable-size text) as plain text, and mode 6 (one block) with
    background words filtered out. Both are returned, most receipt-like first; the parser picks the one it reads best."""
    g, notes = prepare_photo(img)
    readings = []
    for label, fn in (("column layout", lambda: _ocr(g, 4)), ("block layout, background removed", lambda: _ocr_words(g, 6))):
        note(f"Recognising text ({label})")
        t0 = time.monotonic()
        txt = fn()
        sc = _score(txt)
        notes.append(f"Text recognition ({label}) found {sum(1 for l in txt.splitlines() if _PRICE_LINE.search(l))} "
                     f"lines ending in a price in {time.monotonic() - t0:.1f}s")
        readings.append((sc, txt, label))
    readings.sort(key=lambda r: -r[0])
    return [r[1].splitlines() for r in readings], notes


def extract_pdf(raw: bytes) -> dict:
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise Fail(f"PDF has more than {MAX_PAGES} pages; split it and import in parts")
            parts = []
            for p in pdf.pages:
                if len(p.chars) > MAX_CHARS_PER_PAGE:
                    raise Fail("This PDF has an unusually large amount of text on a page")
                parts.append(p.extract_text() or "")
            text = "\n".join(parts)
    except Fail:
        raise
    except Exception as e:
        raise Fail(f"Couldn't read this PDF ({type(e).__name__})")
    if len(text.strip()) >= 40:
        note(f"Read the text layer of {len(parts)} page{'s' if len(parts) != 1 else ''}")
        return {"lines": text.splitlines(), "ocr": False}
    note("No text layer (a scan): recognising the text on each page")
    import pypdfium2 as pdfium
    try:
        doc = pdfium.PdfDocument(raw)
    except Exception as e:
        raise Fail(f"Couldn't read this PDF ({type(e).__name__})")
    if len(doc) > MAX_OCR_PAGES:
        raise Fail(f"Scanned PDFs can have at most {MAX_OCR_PAGES} pages")
    lines: list[str] = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            w, h = page.get_size()
            scale = min(300 / 72, (MAX_PIXELS / max(w * h, 1)) ** 0.5)
            note(f"Recognising page {i + 1} of {len(doc)}")
            lines += _ocr(page.render(scale=scale).to_pil()).splitlines()
    finally:
        doc.close()
    return {"lines": lines, "ocr": True}


def extract_image(raw: bytes) -> dict:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(raw))
            img.load()
    except Exception:
        raise Fail("Couldn't open this image")
    readings, notes = read_photo(img)
    return {"lines": readings[0], "alternatives": readings[1:], "ocr": True, "notes": notes}


def main() -> None:
    _limit_resources()
    kind = sys.argv[1] if len(sys.argv) > 1 else ""
    raw = sys.stdin.buffer.read()
    try:
        out = extract_pdf(raw) if kind == "pdf" else extract_image(raw) if kind == "image" else {"error": "bad kind"}
    except Fail as e:
        out = {"error": str(e)}
    except MemoryError:
        out = {"error": "This file needs too much memory to read"}
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
