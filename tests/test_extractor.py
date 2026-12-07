import io
import zipfile

from app.services import extractor


def make_docx(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    return buf.getvalue()


def test_signatures():
    assert extractor.signature_ok(".pdf", b"%PDF-1.4 x")
    assert not extractor.signature_ok(".pdf", b"MZ\x90")
    assert extractor.signature_ok(".png", b"\x89PNG\r\n\x1a\nxxxx")
    assert extractor.signature_ok(".jpg", b"\xff\xd8\xffabc")
    assert not extractor.signature_ok(".exe", b"x")
    assert not extractor.signature_ok(".txt", b"MZ....")
    assert not extractor.signature_ok(".txt", b"abc\x00def")


def test_txt_utf8_and_cp1251():
    assert extractor.extract_text(".txt", "Қазақ тілі".encode("utf-8")) == "Қазақ тілі"
    assert extractor.extract_text(".txt", "Привет".encode("cp1251")) == "Привет"


def test_docx_text():
    assert "Диплом" in extractor.extract_text(".docx", make_docx("Диплом"))
    assert extractor.extract_text(".docx", b"PKbroken") == ""


def test_broken_pdf_and_image_do_not_crash():
    assert extractor.extract_text(".pdf", b"%PDF-broken") == ""
    assert extractor.extract_text(".png", b"\x89PNG\r\n\x1a\nbroken") == ""
