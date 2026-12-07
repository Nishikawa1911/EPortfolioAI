# extractor.py - жүктелген файлдардан мәтінді алу (PDF, DOCX, TXT, сурет OCR) және файл типін тексеру
import io
import zipfile
import xml.etree.ElementTree as ET

ALLOWED_EXT = {".pdf", ".docx", ".txt", ".jpg", ".jpeg", ".png"}
MAX_SIZE = 10 * 1024 * 1024  # 10 МБ
MAX_DOCX_XML = 20 * 1024 * 1024  # 8-этап: word/document.xml ашылғандағы шегі (zip-бомбадан қорғау)


def signature_ok(ext: str, content: bytes) -> bool:
    """Файл кеңейтілімі мен нақты мазмұнының сәйкестігін тексеру (.exe файлын .pdf деп атап жүктеуден қорғау)."""
    if ext == ".pdf":
        return content[:5] == b"%PDF-"
    if ext == ".docx":
        return content[:2] == b"PK"
    if ext in (".jpg", ".jpeg"):
        return content[:3] == b"\xff\xd8\xff"
    if ext == ".png":
        return content[:8] == b"\x89PNG\r\n\x1a\n"
    if ext == ".txt":
        return content[:2] != b"MZ" and b"\x00" not in content[:1024]
    return False


def _decode_text(content: bytes) -> str:
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def _pdf_text(content: bytes) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(content))
        parts = []
        for page in reader.pages[:20]:
            parts.append(page.extract_text() or "")
        return "\n".join(parts)
    except Exception:
        return ""


def _docx_text(content: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML:     # жарияланған көлем
                return ""
            with z.open(info) as f:               # нақты ашылған көлем де шектеледі (жалған тақырыптан қорғау)
                xml_bytes = f.read(MAX_DOCX_XML + 1)
            if len(xml_bytes) > MAX_DOCX_XML:
                return ""
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        root = ET.fromstring(xml_bytes)
        return " ".join(node.text for node in root.iter(ns + "t") if node.text)
    except Exception:
        return ""


def _image_text(content: bytes) -> str:
    # OCR міндетті емес: pytesseract + Tesseract орнатылған болса ғана жұмыс істейді
    try:
        from PIL import Image
        import pytesseract
        img = Image.open(io.BytesIO(content))
        try:
            return pytesseract.image_to_string(img, lang="kaz+rus+eng")
        except Exception:
            return pytesseract.image_to_string(img)
    except Exception:
        return ""


def extract_text(ext: str, content: bytes) -> str:
    if ext == ".txt":
        return _decode_text(content)
    if ext == ".pdf":
        return _pdf_text(content)
    if ext == ".docx":
        return _docx_text(content)
    if ext in (".jpg", ".jpeg", ".png"):
        return _image_text(content)
    return ""
