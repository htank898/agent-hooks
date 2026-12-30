"""Copy the contents of Office files and PDFs into Markdown files beside them. No model is used."""
import datetime
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path

from . import files

VERSION = 1  # raise it to make every copy again
OFFICE = {".docx", ".pptx", ".xlsx", ".xlsm", ".pdf", ".msg", ".epub"}
LEGACY = {".doc": "docx", ".docm": "docx", ".rtf": "docx", ".odt": "docx", ".ppt": "pptx", ".pptm": "pptx",
          ".odp": "pptx", ".xls": "xlsx", ".ods": "xlsx"}
SUFFIXES = OFFICE | set(LEGACY)
# Already text. Copied only into a context folder, so that it holds every document.
TEXT = {".md", ".markdown", ".txt", ".text", ".rst", ".csv", ".tsv", ".html", ".htm"}
# In a context folder, frontmatter comes before this line.
MARK = re.compile(r"(?P<front>---\n(?:(?!---\n).*\n)*?---\n)?<!-- recursive-research copy v=(\d+) source=(\w+) body=(\w+) -->\n")
HEAD_BYTES = 8192
MAX_FORMULAS = 200
_soffice_lock = threading.Lock()


class ConvertError(Exception):
    """This file cannot be copied into Markdown. The message says why."""


def is_copy(path):
    if path.suffix != ".md":
        return False
    with open(path, "rb") as f:
        return bool(MARK.match(f.read(HEAD_BYTES).decode("utf-8", "replace")))


def is_current(copy, source_digest):
    if copy.is_symlink() or not copy.is_file():
        return False
    mark = MARK.match(files.read(copy))
    return bool(mark) and mark[2] == str(VERSION) and mark[3] == source_digest


def is_edited(copy):
    text = files.read(copy)
    mark = MARK.match(text)
    return not mark or files.digest(text[mark.end():]) != mark[4]


def split(text):
    """A copy's frontmatter, which may be empty, and the rest of it."""
    front = MARK.match(text)["front"] or ""
    return front, text[len(front):]


def body(copy):
    """The document's own contents, without the lines that say it is a copy."""
    text = files.read(copy)
    text = text[MARK.match(text).end():]
    return text.split("\n\n", 1)[-1] if text.startswith("> Readable copy of ") else text


def write_copy(source, copy, source_digest, overwrite=False):
    if copy.is_symlink() or (not overwrite and copy.exists() and is_edited(copy)):
        raise ConvertError(f"has a hand-edited copy, {copy.name}, which was left alone")
    try:
        content = to_markdown(source)
    except ConvertError:
        raise
    except Exception as e:  # each format's library raises its own errors on damaged or locked files
        raise ConvertError(f"could not be opened ({type(e).__name__})") from e
    text = (f"> Readable copy of `{source.name}`. Change the original, not this copy: "
            f"recursive-research writes it again.\n\n{content.strip()}\n")
    text = text.encode("utf-8", "replace").decode("utf-8")
    # The same contents again, so what the frontmatter says about them still holds.
    front = split(files.read(copy))[0] if is_current(copy, source_digest) else ""
    copy.parent.mkdir(parents=True, exist_ok=True)
    files.write(copy, f"{front}<!-- recursive-research copy v={VERSION} source={source_digest} body={files.digest(text)} -->\n{text}")


def to_markdown(path):
    suffix = path.suffix.lower()
    if suffix in LEGACY:
        with tempfile.TemporaryDirectory() as temp:
            return to_markdown(_modernize(path, LEGACY[suffix], Path(temp)))
    if suffix in TEXT and suffix not in (".html", ".htm"):
        text = files.read_text(path)
        if suffix in (".csv", ".tsv"):
            fence = "`" * (max(map(len, re.findall("`+", text)), default=2) + 1)
            fence = max(fence, "```", key=len)
            text = f"{fence}{suffix[1:]}\n{text.rstrip()}\n{fence}"
        elif own := re.match(r"---\r?\n(.*?)\r?\n---(\r?\n|$)", text, re.DOTALL):
            text = f"````yaml\n{own[1]}\n````\n\n{text[own.end():]}"  # a copy has frontmatter of its own
        return text
    if suffix in (".xlsx", ".xlsm"):
        return _workbook(path)

    from markitdown import MarkItDown
    text = MarkItDown(enable_plugins=False).convert_local(str(path)).markdown
    if suffix in (".docx", ".pptx"):
        text += _left_out(path, text)
    elif suffix == ".pdf":
        text = _unread_pages(path) + text
    if not _letters(text):
        raise ConvertError("has no text to copy")
    return text


def _modernize(path, target, temp):
    office = shutil.which("soffice") or shutil.which("libreoffice")
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if not office and mac.exists():
        office = str(mac)
    if not office:
        raise ConvertError(f"is in an older format ({path.suffix}) that needs LibreOffice installed")
    source = temp / f"in{path.suffix.lower()}"
    shutil.copyfile(path, source)
    with _soffice_lock:
        subprocess.run([office, f"-env:UserInstallation={(temp / 'profile').as_uri()}", "--headless", "--convert-to",
                        target, "--outdir", str(temp / "out"), str(source)], capture_output=True, timeout=180)
    result = temp / "out" / f"in.{target}"
    if not result.exists():
        raise ConvertError("could not be converted by LibreOffice")
    return result


def _letters(text):
    return "".join(c for c in text.lower() if c.isalnum())


# Word and PowerPoint: the converter skips some parts, so compare with the file itself and add what is missing.

PARTS = [("Header", r"word/header\d*\.xml"), ("Footer", r"word/footer\d*\.xml"), ("Comment", r"word/comments\.xml"),
         ("Footnote", r"word/footnotes\.xml"), ("Endnote", r"word/endnotes\.xml"), ("Body", r"word/document\.xml"),
         ("Slide", r"ppt/slides/slide\d+\.xml"), ("Diagram", r"(word|ppt)/diagrams/data\d*\.xml"),
         ("Notes", r"ppt/notesSlides/notesSlide\d+\.xml"), ("Comment", r"ppt/comments/.*\.xml")]


def _left_out(path, markdown):
    from defusedxml import ElementTree
    plain = re.sub(r"\]\([^)]*\)", "]", re.sub(r"\[\[\w+\]\]\([^)]*\)", "", markdown))
    have, missing = _letters(plain), {}
    with zipfile.ZipFile(path) as z:
        names = sorted(z.namelist())
        for label, pattern in PARTS:
            for name in names:
                if re.fullmatch(pattern, name):
                    for text in _paragraphs(ElementTree.fromstring(z.read(name))):
                        if _letters(text) and _letters(text) not in have:
                            missing.setdefault(text, label)
    if not missing:
        return ""
    lines = "\n".join(f"- {label}: {text}" for text, label in missing.items())
    return f"\n\n## Text outside the main flow\n\nHeaders, footers, comments, text boxes and similar.\n\n{lines}\n"


def _paragraphs(root):
    """The text of each paragraph. A text box inside a paragraph counts as paragraphs of its own."""
    found = []

    def visit(node, parts):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "comment":  # Word: say who wrote it
            before = len(found)
            for child in node:
                visit(child, parts)
            author = next((v for k, v in node.attrib.items() if k.endswith("}author") and v), "")
            if author:
                found[before:] = [f"{text} ({author})" for text in found[before:]]
            return
        if tag == "p":
            own = []
            for child in node:
                visit(child, own)
            text = " ".join("".join(own).split())
            if text:
                found.append(text)
            return
        if tag == "t" and node.text:
            parts.append(node.text)
        elif tag in ("tab", "br"):
            parts.append(" ")
        elif tag == "text" and node.text:  # PowerPoint comments
            found.append(" ".join(node.text.split()))
        for child in node:
            visit(child, parts)

    visit(root, [])
    return found


def _unread_pages(path):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        total = len(pdf.pages)
        empty = []
        for number, page in enumerate(pdf.pages, 1):
            if not page.chars:
                empty.append(number)
            page.close()
    if total and len(empty) == total:
        raise ConvertError("has no text in it. It may be a scan that needs OCR, or blank")
    if empty:
        return "".join(f"> Page {n} has no text to copy. It may be a scan, a picture or blank.\n" for n in empty) + "\n"
    return ""


# Excel: cell addresses are kept, so that formulas and references still make sense.

def _workbook(path):
    import openpyxl
    from openpyxl.utils import get_column_letter
    values = openpyxl.load_workbook(path, data_only=True)
    formulas = openpyxl.load_workbook(path)
    out = []
    for sheet in formulas.worksheets:
        shown = values[sheet.title]
        rows, notes, computed = [], [], []
        for row in sheet.iter_rows():
            cells = {}
            for cell in row:
                if cell.comment:
                    notes.append(f"- {cell.coordinate}: {' '.join(cell.comment.text.split())}")
                if cell.value is None:
                    continue
                value = shown[cell.coordinate].value
                if cell.data_type == "f":
                    formula = getattr(cell.value, "text", cell.value)
                    computed.append(f"- {cell.coordinate}: `{formula}`")
                    value = "(not calculated)" if value is None else value
                cells[cell.column] = _cell(value)
            if cells:
                rows.append((row[0].row, cells))
        hidden = "" if sheet.sheet_state == "visible" else " (hidden)"
        out.append(f"## Sheet: {sheet.title}{hidden}\n")
        if not rows:
            out.append("Empty.\n")
        else:
            columns = range(min(min(c) for _, c in rows), max(max(c) for _, c in rows) + 1)
            out.append("| Row | " + " | ".join(get_column_letter(c) for c in columns) + " |")
            out.append("| --- " * (len(columns) + 1) + "|")
            out += [f"| {n} | " + " | ".join(cells.get(c, "") for c in columns) + " |" for n, cells in rows]
            out.append("")
        if computed:
            out.append("### Formulas\n")
            out += computed[:MAX_FORMULAS]
            if len(computed) > MAX_FORMULAS:
                out.append(f"- {len(computed) - MAX_FORMULAS} more formulas are only in the original file.")
            out.append("")
        if notes:
            out += ["### Cell comments\n", *notes, ""]
    out += [f"## Chart sheet: {s.title}\n\nOnly in the original file.\n" for s in formulas.chartsheets]
    return "\n".join(out)


def _cell(value):
    if isinstance(value, datetime.datetime) and value.time() == datetime.time():
        value = value.date()
    return " ".join(str(value).split()).replace("|", "\\|")
