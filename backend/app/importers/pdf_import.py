"""PDF statements (text layer) and scanned PDFs / photos via OCR — E03-04, E03-05.
Extraction runs in a sandboxed subprocess (extract_worker) with CPU/memory limits and a timeout."""
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from app.importers.base import ImportError_, ParseResult
from app.importers.text_statement import parse_statement_lines

WORKER_TIMEOUT_S = 150
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_slots = threading.BoundedSemaphore(2)  # at most 2 heavy extractions at once


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _run(kind: str, raw: bytes, on_note) -> tuple[int, bytes]:
    """Run the sandboxed worker; its stderr 'NOTE ...' lines are passed to on_note as they happen."""
    proc = subprocess.Popen([sys.executable, "-I", "-m", "app.importers.extract_worker", kind], cwd=_BACKEND_DIR,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out: list[bytes] = []

    def feed() -> None:
        try:
            proc.stdin.write(raw)
            proc.stdin.close()
        except OSError:
            pass

    def notes() -> None:
        for line in proc.stderr:
            if line.startswith(b"NOTE ") and on_note:
                try:
                    on_note(line[5:].decode("utf-8", "replace").strip())
                except Exception:
                    pass

    threads = [threading.Thread(target=feed, daemon=True), threading.Thread(target=notes, daemon=True),
               threading.Thread(target=lambda: out.append(proc.stdout.read()), daemon=True)]
    for t in threads:
        t.start()
    try:
        proc.wait(timeout=WORKER_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    for t in threads:
        t.join(timeout=5)
    return proc.returncode, (out[0] if out else b"")


def _extract(kind: str, raw: bytes, on_note=None) -> dict:
    if not _slots.acquire(timeout=30):
        raise ImportError_("The server is busy reading other statements. Try again in a minute.")
    try:
        code, stdout = _run(kind, raw, on_note)
    except subprocess.TimeoutExpired:
        raise ImportError_("Reading this file took too long. Try a smaller file or a clearer scan.")
    finally:
        _slots.release()
    try:
        out = json.loads(stdout or b"{}")
    except ValueError:
        out = {}
    if "error" in out:
        raise ImportError_(out["error"])
    if code != 0 or "lines" not in out:
        raise ImportError_("Couldn't read this file safely (it may be damaged or too complex)")
    return out


def parse_pdf(raw: bytes) -> ParseResult:
    out = _extract("pdf", raw)
    res = parse_statement_lines(out["lines"], "pdf-ocr" if out["ocr"] else "pdf")
    if out["ocr"]:
        res.warnings.insert(0, "Read from a scan with OCR. Check amounts before relying on them.")
    return res


def parse_image(raw: bytes) -> ParseResult:
    res = parse_statement_lines(_extract("image", raw)["lines"], "image-ocr")
    res.warnings.insert(0, "Read from a photo with OCR. Check amounts before relying on them.")
    return res
