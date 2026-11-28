"""Локальные документы из папок, синхронизированных Dropbox."""
from __future__ import annotations

import codecs
import os
import stat
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterable, List

from ..timeutil import to_iso
from .base import FileConnector, Record, home_relative

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".rst", ".org", ".csv"}
DOCUMENT_EXTENSIONS = TEXT_EXTENSIONS | {".docx"}
SKIP_DIRECTORIES = {"node_modules", "__pycache__"}
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# В Python 3.9 этого имени может не быть, флаг определён в Darwin sys/stat.h.
SF_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)


def available(info: os.stat_result) -> bool:
    return not (getattr(info, "st_flags", 0) & SF_DATALESS)


def docx_text(path: Path, max_bytes: int) -> str:
    with zipfile.ZipFile(path) as doc:
        part = doc.getinfo("word/document.xml")
        if part.file_size > max_bytes:
            return ""
        xml = doc.read(part)
    if b"<!doctype" in xml.replace(b"\0", b"").lower():
        return ""
    root = ET.fromstring(xml)
    return "\n".join("".join(t.text or "" for t in p.iter(WORD + "t")) for p in root.iter(WORD + "p"))


def plain_text(path: Path, max_bytes: int) -> str:
    with path.open("rb") as file:
        data = file.read(max_bytes + 1)
    if len(data) > max_bytes:
        return ""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if b"\0" in data:
        return ""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ""


class DropboxConnector(FileConnector):
    name = "dropbox"
    source = "dropbox"
    title = "Dropbox"
    about = "документы из локальных папок Dropbox"
    empty_hint = "Укажи папки Dropbox в sources.dropbox.roots. Файлы должны быть доступны на Mac."

    @property
    def max_bytes(self) -> int:
        return int(self.settings.get("max_file_bytes", 4 * 1024 * 1024))

    def files(self) -> Iterable[Path]:
        excluded = {Path(p).expanduser() for p in self.settings.get("exclude_paths", [])}
        visited = set()
        for root in map(Path, self.roots()):
            if not root.exists():
                raise FileNotFoundError(f"Папка Dropbox недоступна: {root}")
            pending = [root]
            while pending:
                folder = pending.pop()
                if folder in visited or folder in excluded:
                    continue
                visited.add(folder)
                info = folder.lstat()
                if not stat.S_ISDIR(info.st_mode) or not available(info):
                    continue
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.name.startswith("."):
                            continue
                        path = Path(entry.path)
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in SKIP_DIRECTORIES:
                                pending.append(path)
                            continue
                        if path.suffix.lower() not in DOCUMENT_EXTENSIONS or path in excluded:
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        if stat.S_ISREG(info.st_mode) and available(info) and 0 < info.st_size <= self.max_bytes:
                            yield path

    def parse(self, path: Path) -> List[Record]:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not available(info) or info.st_size > self.max_bytes:
            return []
        read = docx_text if path.suffix.lower() == ".docx" else plain_text
        body = read(path, self.max_bytes).strip()
        if not body:
            return []
        return [Record(self.source, home_relative(str(path)), path.stem, body, to_iso(info.st_mtime),
                       location=home_relative(str(path)), project=home_relative(str(path.parent)), kind="document")]
