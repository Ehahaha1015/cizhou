"""Extract text locally before submitting document segments for translation."""
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

MAX_UPLOAD = 20 * 1024 * 1024
MAX_DOCUMENT_TEXT = 120_000
MAX_PDF_PAGES = 80
MAX_OCR_PAGES = 16
MAX_XML = 12 * 1024 * 1024
WORD_NAMESPACES = (
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
)
OCR_LANGUAGES = "eng+chi_sim+chi_tra+jpn+kor+fra+deu+spa+rus+ara"
DOC_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class DocumentError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def clean(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "",
                  text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def run_tool(command, limit, timeout, destination=None):
    try:
        with (TemporaryFile() if destination is None else destination.open("w+b")) as output:
            status = subprocess.run(
                ["prlimit", f"--fsize={limit}:{limit}", "--as=805306368:805306368",
                 "--", *command], stdout=output, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, timeout=timeout, check=False,
                env={**os.environ, "LC_ALL": "C.UTF-8", "OMP_THREAD_LIMIT": "2"},
            )
            if output.tell() >= limit:
                raise DocumentError("DOC_LIMIT", "文档提取内容过长，请拆分后上传", 413)
            if status.returncode:
                raise DocumentError("DOC_PARSE", "无法读取文档，请检查文件是否完整或有密码保护")
            if destination is not None:
                return None
            output.seek(0)
            return output.read().decode("utf-8", errors="replace")
    except FileNotFoundError:
        raise DocumentError("DOC_DEPENDENCY", "WSL 缺少文档读取工具，请查看项目 README", 503) from None
    except subprocess.TimeoutExpired:
        raise DocumentError("DOC_TIMEOUT", "文档提取超时，请缩小文件或减少页数", 504) from None


def read_pdf(payload, folder):
    if b"%PDF-" not in payload[:1024]:
        raise DocumentError("DOC_FORMAT", "该文件的内容不是 PDF")
    file = folder / "source.pdf"
    file.write_bytes(payload)
    info = run_tool(["pdfinfo", str(file)], 65_536, 12)
    match = re.search(r"^Pages:\s+(\d+)\s*$", info, re.MULTILINE)
    if not match or int(match[1]) < 1:
        raise DocumentError("DOC_PARSE", "无法读取 PDF 页数")
    page_count = int(match[1])
    if page_count > MAX_PDF_PAGES:
        raise DocumentError("DOC_LIMIT", f"PDF 最多支持 {MAX_PDF_PAGES} 页，请拆分后上传", 413)
    text = run_tool(["pdftotext", "-enc", "UTF-8", str(file), "-"], 2_000_000, 24)
    pages = [clean(page) for page in text.split("\f")[:page_count]]
    pages.extend([""] * (page_count - len(pages)))
    blank = [i for i, page in enumerate(pages, 1) if not page]
    if len(blank) > MAX_OCR_PAGES:
        raise DocumentError("DOC_LIMIT", f"一次最多可对 {MAX_OCR_PAGES} 个扫描页做 OCR，请拆分 PDF", 413)

    ocr = []
    deadline = monotonic() + 105
    bitmap = folder / "page.png"
    for page in blank:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise DocumentError("DOC_TIMEOUT", "扫描页识别超时，请拆分 PDF 后重试", 504)
        run_tool(["pdftoppm", "-f", str(page), "-l", str(page), "-scale-to", "2500",
                  "-png", str(file)], 48 * 1024 * 1024, min(12, remaining), bitmap)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise DocumentError("DOC_TIMEOUT", "扫描页识别超时，请拆分 PDF 后重试", 504)
        pages[page - 1] = clean(run_tool(
            ["tesseract", str(bitmap), "stdout", "-l", OCR_LANGUAGES, "--psm", "3"],
            250_000, min(22, remaining),
        ))
        if pages[page - 1]:
            ocr.append(page)
    return "\n\n".join(page for page in pages if page), {
        "pages": page_count, "ocrPages": ocr,
        "blankPages": [i for i in blank if not pages[i - 1]],
    }


def read_docx(payload):
    try:
        with ZipFile(BytesIO(payload)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_XML:
                raise DocumentError("DOC_LIMIT", "Word 正文过长，请拆分后上传", 413)
            with archive.open(info) as entry:
                xml = entry.read(MAX_XML + 1)
        if len(xml) > MAX_XML:
            raise DocumentError("DOC_LIMIT", "Word 正文过长，请拆分后上传", 413)
        # A normal DOCX part does not declare entities or use a DTD.
        if b"\x00" in xml:
            xml = xml.decode("utf-16").encode("utf-8")
            xml = re.sub(br"<\?xml[^?]*\?>", b"", xml, count=1)
        if re.search(br"<!\s*(DOCTYPE|ENTITY)\b", xml, re.IGNORECASE):
            raise DocumentError("DOC_FORMAT", "Word 正文包含不支持的 XML 声明")
        root = ET.fromstring(xml)
        ns = next((f"{{{ns}}}" for ns in WORD_NAMESPACES if root.tag == f"{{{ns}}}document"), None)
        if ns is None or (body := root.find(ns + "body")) is None:
            raise DocumentError("DOC_FORMAT", "无法定位 Word 正文")
    except (BadZipFile, KeyError, ET.ParseError, UnicodeError, RuntimeError, NotImplementedError, ValueError):
        raise DocumentError("DOC_FORMAT", "无法读取 DOCX，请检查文件是否完整或有密码保护") from None

    def paragraph(node):
        parts = []
        stack = [(node, True)]
        while stack:
            item, first = stack.pop()
            if item.tag in (ns + "del", ns + "moveFrom") or (item.tag == ns + "p" and not first):
                continue
            if item.tag == ns + "t":
                parts.append(item.text or "")
            elif item.tag == ns + "tab":
                parts.append("\t")
            elif item.tag in (ns + "br", ns + "cr"):
                parts.append("\n")
            elif item.tag == ns + "noBreakHyphen":
                parts.append("-")
            else:
                stack.extend((child, False) for child in reversed(item))
        return "".join(parts)

    blocks = []
    stack = [body]
    while stack:
        node = stack.pop()
        if node.tag == ns + "p":
            blocks.append(paragraph(node))
        elif node.tag == ns + "tr" and all(
            not any(child.tag == ns + "tbl" for child in cell) for cell in node.findall(ns + "tc")
        ):
            cells = ["\n".join(paragraph(p) for p in cell.iter(ns + "p")) for cell in node.findall(ns + "tc")]
            blocks.append("\t".join(cells))
        elif node.tag not in (ns + "del", ns + "moveFrom"):
            stack.extend(reversed(node))
    return "\n\n".join(blocks)


def read_doc(payload, folder):
    if not payload.startswith(DOC_MAGIC):
        raise DocumentError("DOC_FORMAT", "该文件不是旧版 Word DOC，请尝试另存为 DOCX")
    file = folder / "source.doc"
    file.write_bytes(payload)
    return run_tool(["antiword", "-m", "UTF-8.txt", "-w", "0", str(file)], 2_000_000, 24)


def detect_language(text):
    from langdetect import DetectorFactory, LangDetectException, detect_langs

    DetectorFactory.seed = 0
    samples = [text[:2700]]
    if len(text) > 5400:
        samples.extend([text[len(text) // 2:len(text) // 2 + 2300], text[-2300:]])
    detected = set()
    for sample in samples:
        if sum(char.isalpha() for char in sample) < 14:
            return "auto"
        try:
            candidate = detect_langs(sample)[0]
        except (LangDetectException, IndexError):
            return "auto"
        if candidate.prob < 0.88:
            return "auto"
        detected.add(candidate.lang)
    return detected.pop() if len(detected) == 1 else "auto"


def extract_document(kind, payload):
    info = {}
    if kind == "docx":
        text = read_docx(payload)
    elif kind in ("pdf", "doc"):
        with TemporaryDirectory(prefix="lingo-document-") as temp:
            if kind == "pdf":
                text, info = read_pdf(payload, Path(temp))
            else:
                text = read_doc(payload, Path(temp))
    else:
        raise DocumentError("DOC_FORMAT", "请选择 PDF、DOC 或 DOCX 文件", 415)
    text = clean(text)
    if not text:
        raise DocumentError("DOC_EMPTY", "没有提取到正文。请检查扫描清晰度或上传包含文字的文件")
    size = len(text.encode("utf-8"))
    if size > MAX_DOCUMENT_TEXT:
        raise DocumentError("DOC_LIMIT", "提取的正文超过 120 KB，请拆分后上传", 413)
    try:
        language = detect_language(text)
    except ImportError:
        language = "auto"
    return {"text": text, "bytes": size, "language": language, **info}


def export_word(text):
    try:
        from docx import Document
    except ImportError:
        raise DocumentError("DOC_DEPENDENCY", "WSL 缺少 Word 导出组件，请查看项目 README", 503) from None
    text = re.sub(r"[\ufffe\uffff]", "", clean(text))
    output = BytesIO()
    doc = Document()
    for paragraph in re.split(r"\n[ \t]*\n", text):
        doc.add_paragraph(paragraph)
    doc.save(output)
    return output.getvalue()
