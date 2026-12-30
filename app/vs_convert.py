"""Extra conversion engines – both run fully on this Mac (no cloud, no AI calls).

* MarkItDown (Microsoft) – PowerPoint, Excel, CSV, JSON, XML and web pages.
* Docling (IBM)          – Word files, and (optional) PDFs with the best page layout.

Engine per format was chosen by testing all three engines (these two and the app's own readers)
on the same files – see CHANGELOG 1.3.0.
"""
import re
import shutil
import threading
from pathlib import Path

MID_TYPES = {".pptx", ".xlsx", ".xls", ".csv", ".json", ".xml", ".html", ".htm", ".ipynb"}
DOCLING_TYPES = {".docx"}

_mid = None
_dl_doc = None
_dl_pdf = None
_lock = threading.Lock()   # one Docling conversion at a time – its models are big

PAGE_HIDDEN = re.compile(r"^<!-- page (\d+) -->$", re.M)
PAGE_SHOWN = re.compile(r"^-{3} Page (\d+) -{3}$", re.M)


def tokens(text):
    """Rough token count (characters ÷ 4) – how much of an AI's reading budget the text uses."""
    return len(text or "") // 4


def tokens_note(text_or_chars):
    """'≈ 12,345 tokens' for some text, or for a number of characters."""
    n = text_or_chars // 4 if isinstance(text_or_chars, int) else tokens(text_or_chars)
    return f"≈ {n:,} tokens" if n < 10_000 else f"≈ {n / 1000:,.0f}k tokens"


def show_pages(md):
    """Hidden page markers -> visible '--- Page N ---' lines (used in the saved Markdown). An ebook's hidden chapter
    lines have done their work by then, so they go."""
    md = re.sub(r"^<!-- (?:ebook|(?:part|chapter): .*?) -->[ \t]*\n*", "", md or "", flags=re.M)
    return PAGE_HIDDEN.sub(lambda m: f"--- Page {m.group(1)} ---", md)


def hide_pages(md):
    """'--- Page N ---' lines -> the app's own hidden markers (when a saved .md is opened again)."""
    return PAGE_SHOWN.sub(lambda m: f"<!-- page {m.group(1)} -->", md or "")


def marker_available():
    """Marker (a separate OCR tool) – offered for scans only if it's already on this Mac."""
    return shutil.which("marker_single") or shutil.which("marker")


def markitdown(path):
    global _mid
    from markitdown import MarkItDown
    if _mid is None:
        _mid = MarkItDown(enable_plugins=False)
    md = _mid.convert_local(str(path)).text_content or ""
    md = re.sub(r"<!-- Slide number: (\d+) -->", r"--- Slide \1 ---", md)  # PowerPoint
    return md


def _docling_converter(pdf):
    global _dl_doc, _dl_pdf
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling.datamodel.base_models import InputFormat
    if not pdf:
        if _dl_doc is None:
            _dl_doc = DocumentConverter()
        return _dl_doc
    if _dl_pdf is None:
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        opts = PdfPipelineOptions()
        opts.do_ocr = False            # scanned pages go to the app's own scanner (Apple Vision / IndicOCR)
        opts.do_table_structure = True
        _dl_pdf = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    return _dl_pdf


def _md(doc, **kw):
    return doc.export_to_markdown(escape_underscores=False, escape_html=False, image_placeholder="", **kw)


def docling_md(path):
    with _lock:
        doc = _docling_converter(pdf=False).convert(str(path)).document
    return _md(doc)


def docling_pdf_pages(path, wanted):
    """{page index (0-based): markdown} for the wanted pages of a PDF, read with Docling's layout model."""
    with _lock:
        doc = _docling_converter(pdf=True).convert(str(path)).document
    out = {}
    for i in wanted:
        try:
            out[i] = _md(doc, page_no=i + 1)
        except Exception:
            out[i] = ""
    return out


def nice_error(path, err):
    """Plain-language reason a file couldn't be converted."""
    name = Path(path).name
    s = f"{type(err).__name__}: {err}".lower()
    if any(w in s for w in ("password", "encrypted")):
        return f"“{name}” is locked with a password – open it, save an unlocked copy and try again."
    if any(w in s for w in ("cannot open broken", "file data error", "no objects found", "badzipfile", "not a zip",
                            "eof marker", "failed to open", "invalid", "corrupt", "damaged", "filedataerror")):
        return f"“{name}” looks damaged, so it can't be opened. Try saving a fresh copy of it."
    return f"Couldn't convert “{name}”: {err}"
