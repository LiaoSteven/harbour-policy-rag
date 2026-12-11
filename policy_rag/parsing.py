from dataclasses import dataclass
from io import BytesIO
import re
from zipfile import ZipFile


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TEXT_CHARS = 250_000
MAX_PAGES = 40


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Passage:
    section: str
    location: str
    text: str


def table_rows(rows, section, location):
    if not rows:
        return []
    if len(rows) == 1:
        text = " | ".join(str(cell).strip() for cell in rows[0] if cell)
        return [Passage(section, f"{location} · row 1", text)] if text else []
    header = [str(cell or "").strip() or f"Column {index + 1}" for index, cell in enumerate(rows[0])]
    return [
        Passage(section, f"{location} · row {index}", " | ".join(
            f"{name}: {str(value or '').strip()}" for name, value in zip(header, row)
        ))
        for index, row in enumerate(rows[1:], start=1)
        if any(row)
    ]


def paragraphs(text, section, location):
    parts = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        words = paragraph.split()
        current = []
        size = 0
        for word in words:
            for offset in range(0, len(word), 900):
                fragment = word[offset:offset + 900]
                if size + len(fragment) + 1 > 950 and current:
                    parts.append(Passage(section, location, " ".join(current)))
                    current, size = [], 0
                current.append(fragment)
                size += len(fragment) + 1
        if current:
            parts.append(Passage(section, location, " ".join(current)))
    return parts


def parse_text(text):
    section, line_at = "Document", 1
    result, buffer, table = [], [], []

    def flush():
        if buffer:
            result.extend(paragraphs("\n".join(buffer), section, f"line {line_at}"))
            buffer.clear()
        if table:
            result.extend(table_rows(table, section, f"line {line_at}"))
            table.clear()

    for number, line in enumerate(text.splitlines(), 1):
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            flush()
            section = heading[1].strip()
        elif line.strip().startswith("|") and line.count("|") >= 2:
            if buffer:
                flush()
            if not table:
                line_at = number
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                table.append(cells)
        elif not line.strip():
            flush()
        else:
            if table:
                flush()
            if not buffer:
                line_at = number
            buffer.append(line)
    flush()
    return result


def parse_docx(data):
    from docx import Document
    from docx.table import Table

    with ZipFile(BytesIO(data)) as archive:
        if len(archive.infolist()) > 1_000 or sum(item.file_size for item in archive.infolist()) > 32_000_000:
            raise ParseError("The DOCX archive exceeds the expanded size limit.")
    result, section = [], "Document"
    for number, item in enumerate(Document(BytesIO(data)).iter_inner_content(), 1):
        if isinstance(item, Table):
            rows = [[cell.text for cell in row.cells] for row in item.rows]
            result.extend(table_rows(rows, section, f"table block {number}"))
        elif item.style.name.startswith("Heading") and item.text.strip():
            section = item.text.strip()
        else:
            result.extend(paragraphs(item.text, section, f"paragraph block {number}"))
    return result


def parse_pdf(data, ocr, ocr_language):
    import pdfplumber

    result = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        if len(pdf.pages) > MAX_PAGES:
            raise ParseError(f"PDFs are limited to {MAX_PAGES} pages.")
        for page in pdf.pages:
            location = f"page {page.page_number}"
            if page.width * page.height > 4_000_000:
                raise ParseError(f"{location} exceeds the supported page dimensions.")
            tables = page.find_tables()
            text = page.filter(
                lambda obj: not any(
                    box[0] <= (obj["x0"] + obj["x1"]) / 2 <= box[2]
                    and box[1] <= (obj["top"] + obj["bottom"]) / 2 <= box[3]
                    for box in (table.bbox for table in tables)
                ) if obj.get("object_type") == "char" else True
            ).extract_text() or ""
            rows = [
                row
                for index, table in enumerate(tables, 1)
                for row in table_rows(table.extract(), "PDF table", f"{location} · table {index}")
            ]
            if not rows and page.images and not text.strip():
                if not ocr:
                    raise ParseError(f"{location} appears scanned. Enable Tesseract OCR or provide a text PDF.")
                import pytesseract

                try:
                    text = pytesseract.image_to_string(
                        page.to_image(resolution=150).original, lang=ocr_language, timeout=12
                    )
                except (pytesseract.TesseractNotFoundError, RuntimeError) as exc:
                    raise ParseError(f"OCR could not read {location}. Check Tesseract and its language packs.") from exc
                if not text.strip():
                    raise ParseError(f"OCR returned no text for {location}. Provide a clearer scan.")
                result.extend(paragraphs(text, "PDF OCR", location))
            else:
                result.extend(paragraphs(text, "PDF text", location))
            result.extend(rows)
    return result


def parse(data, extension, ocr=False, ocr_language="eng"):
    if extension in {".txt", ".md"}:
        try:
            content = data.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ParseError("Text files must use UTF-8 encoding.") from exc
        if len(content) > MAX_TEXT_CHARS:
            raise ParseError("The extracted text exceeds the document limit.")
        result = parse_text(content)
    elif extension == ".docx":
        result = parse_docx(data)
    elif extension == ".pdf":
        result = parse_pdf(data, ocr, ocr_language)
    else:
        raise ParseError("Choose a PDF, DOCX, Markdown or TXT file.")
    if not result:
        raise ParseError("No searchable text was found.")
    if sum(len(part.text) for part in result) > MAX_TEXT_CHARS or len(result) > 700:
        raise ParseError("The extracted text exceeds the document limit.")
    if any(len(part.text) > 4_000 for part in result):
        raise ParseError("A table row exceeds the 4,000 character limit.")
    return result
