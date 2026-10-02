import re
import zipfile
import pypdf
from pathlib import Path
from html.parser import HTMLParser

class UnsupportedFormatError(Exception):
    """Exception raised when a file format is not supported or binary."""
    pass

SUPPORTED_EXTENSIONS = {
    ".pdf", ".epub", ".md", ".markdown", ".txt", ".rst", ".org", ".html", ".htm"
}

class TextStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.chunks = []
        self.pages = []
        self.page_number = 1
        self.in_script_or_style = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.in_script_or_style = True
        elif tag in ('h1', 'h2'):
            self._flush_page()

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.in_script_or_style = False
        elif tag in ('h1', 'h2'):
            # Already flushed in starttag, but ensure spacing
            self.chunks.append("\n\n")

    def handle_data(self, data):
        if not self.in_script_or_style:
            self.chunks.append(data)

    def _flush_page(self):
        text = "".join(self.chunks).strip()
        if text:
            self.pages.append((self.page_number, text))
            self.page_number += 1
        self.chunks = []

    def get_pages(self):
        self._flush_page()
        return self.pages


def _decode_text(raw_bytes: bytes) -> str:
    if b'\x00' in raw_bytes[:1024]:
        raise UnsupportedFormatError("File appears to be binary (contains NUL bytes).")
    
    for encoding in ('utf-8', 'utf-8-sig', 'latin-1'):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode('latin-1', errors='replace')


def extract_pages(path: Path) -> list[tuple[int, str]]:
    """Extract (page_number, text) tuples from various file formats."""
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFormatError(f"Unsupported file extension: {ext}")
        
    pages = []
    
    if ext == ".pdf":
        try:
            reader = pypdf.PdfReader(str(path))
            for page_idx, page in enumerate(reader.pages, start=1):
                txt = page.extract_text() or ""
                pages.append((page_idx, txt))
        except Exception as e:
            raise UnsupportedFormatError(f"Failed to read PDF: {e}")
            
    elif ext == ".epub":
        try:
            with zipfile.ZipFile(str(path)) as z:
                html_names = sorted(
                    n for n in z.namelist() if n.lower().endswith((".html", ".xhtml", ".htm"))
                )
                for page_idx, name in enumerate(html_names, start=1):
                    raw_bytes = z.read(name)
                    text = _decode_text(raw_bytes)
                    
                    stripper = TextStripper()
                    stripper.feed(text)
                    page_texts = [t for _, t in stripper.get_pages()]
                    pages.append((page_idx, "\n\n".join(page_texts)))
        except Exception as e:
            raise UnsupportedFormatError(f"Failed to read EPUB: {e}")
            
    else:
        # Text-based formats
        try:
            raw_bytes = path.read_bytes()
            text = _decode_text(raw_bytes)
        except Exception as e:
            raise UnsupportedFormatError(f"Failed to read file: {e}")
            
        if ext in (".html", ".htm"):
            stripper = TextStripper()
            stripper.feed(text)
            pages.extend(stripper.get_pages())
            
        elif ext in (".md", ".markdown"):
            # Split on ## and ###
            parts = re.split(r'\n(#{2,3}\s+)', text)
            current_page = 1
            
            # The first part is before any headings
            if parts[0].strip():
                pages.append((current_page, parts[0].strip()))
                current_page += 1
                
            for i in range(1, len(parts), 2):
                heading = parts[i]
                content = parts[i+1]
                pages.append((current_page, heading + content))
                current_page += 1
                
        elif ext == ".rst":
            # Split on underline-style headings (e.g. ===, ---)
            parts = re.split(r'\n([^\n]+\n[=\-\^~]{3,}\n)', text)
            current_page = 1
            if parts[0].strip():
                pages.append((current_page, parts[0].strip()))
                current_page += 1
            for i in range(1, len(parts), 2):
                heading = parts[i]
                content = parts[i+1]
                pages.append((current_page, heading + content))
                current_page += 1
                
        elif ext == ".org":
            # Split on * headings
            parts = re.split(r'\n(\*\s+)', text)
            current_page = 1
            if parts[0].strip():
                pages.append((current_page, parts[0].strip()))
                current_page += 1
            for i in range(1, len(parts), 2):
                heading = parts[i]
                content = parts[i+1]
                pages.append((current_page, heading + content))
                current_page += 1
                
        elif ext == ".txt":
            # Split on blank lines into ~100 line chunks
            lines = text.splitlines()
            current_page = 1
            current_chunk = []
            for line in lines:
                current_chunk.append(line)
                if len(current_chunk) >= 100 and not line.strip():
                    pages.append((current_page, "\n".join(current_chunk).strip()))
                    current_page += 1
                    current_chunk = []
            if current_chunk:
                pages.append((current_page, "\n".join(current_chunk).strip()))
                
    # Filter out empty pages and fix page numbers just in case
    result = []
    for p_num, txt in pages:
        txt = txt.strip()
        if txt:
            result.append((p_num, txt))
            
    return result


def extract_metadata(file_path: Path) -> dict:
    """Extract metadata (title, author) based on format."""
    ext = file_path.suffix.lower()
    title = file_path.stem
    author = None

    if ext == ".pdf":
        try:
            reader = pypdf.PdfReader(str(file_path))
            meta = reader.metadata
            if meta:
                if meta.title and len(meta.title.strip()) > 3:
                    title = meta.title.strip()
                if meta.author and len(meta.author.strip()) > 2:
                    author = meta.author.strip()
        except Exception:
            pass
            
    elif ext == ".epub":
        # Best-effort OPF parsing not implemented; rely on filename
        m = re.match(r"^(.*?)\s*\((.*?)\)$", title)
        if m:
            title = m.group(1).strip()
            author = m.group(2).strip()
            
    elif ext in (".md", ".markdown"):
        try:
            text = file_path.read_text(encoding="utf-8")
            lines = text.splitlines()
            # Title from first heading
            for line in lines[:10]:
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            # Author from "by X"
            for line in lines[:20]:
                if line.lower().startswith("by "):
                    author = line[3:].strip()
                    break
        except Exception:
            pass
            
    elif ext == ".rst":
        try:
            text = file_path.read_text(encoding="utf-8")
            lines = text.splitlines()
            for i, line in enumerate(lines[:10]):
                if re.match(r'^[=\-\^~]{3,}$', line) and i > 0:
                    title = lines[i-1].strip()
                    break
        except Exception:
            pass
            
    if not author:
        m = re.match(r"^(.*?)\s*\((.*?)\)$", file_path.stem)
        if m:
            if title == file_path.stem:
                title = m.group(1).strip()
            author = m.group(2).strip()
            
    return {"title": title, "author": author}
