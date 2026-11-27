"""Oflayn Vikipediya (Kiwix ZIM) yuklab olish.

Ishlatish: python -P scripts/wiki_download.py <papka> [--max-gb 2]

Kiwix OPDS katalogidan uz (nopic) va ru (top, nopic; sigʻmasa mini) ZIM fayllarini tanlaydi,
`curl -C -` bilan davom ettirib yuklaydi, `<url>.sha256` bilan tekshiradi va
~/.elnazariy/config.toml ga `wiki_dir` yozadi.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

CATALOG = "https://library.kiwix.org/catalog/v2/entries"
GB = 1024**3
MIN_FREE_AFTER = 5 * GB
# (til, katalogdagi name, afzal flavourlar); oxirgisi — sigʻmasa zaxira
WANTED = (
    ("uzb", "wikipedia_uz_all", ("nopic", "mini")),
    ("rus", "wikipedia_ru_top", ("nopic", "mini")),
)
NS = {"a": "http://www.w3.org/2005/Atom"}


class WikiDownloadError(RuntimeError):
    pass


def check_url(url: str) -> str:
    """Faqat https va kiwix.org (yoki subdomen) — boshqa manzildan yuklanmaydi."""
    u = urllib.parse.urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not (host == "kiwix.org" or host.endswith(".kiwix.org")):
        raise WikiDownloadError(f"Ruxsat etilmagan manzil (faqat https://*.kiwix.org): {url}")
    return url


def check_target(folder: Path) -> Path:
    """Katta yuklamalar faqat D: ga (C: ga yozilmaydi)."""
    drive = Path(os.path.abspath(folder)).drive.upper()
    if drive == "C:":
        raise WikiDownloadError(f"C: diskka yuklanmaydi (faqat D:, masalan D:/Projects/elnazariy-voice-data/wiki): {folder}")
    return folder


def fetch(url: str, timeout: int = 60) -> bytes:
    check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "elnazariy-wiki-download"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - https URL
            return r.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WikiDownloadError(f"Tarmoq xatosi ({url}): {e}") from e


def parse_catalog(xml_bytes: bytes) -> dict[str, tuple[str, int]]:
    """OPDS javobi -> {flavour: (zim_url, bayt)}."""
    out: dict[str, tuple[str, int]] = {}
    for entry in ET.fromstring(xml_bytes).findall("a:entry", NS):  # nosec B314 - Kiwix HTTPS katalogi
        flavour = (entry.findtext("a:flavour", default="", namespaces=NS) or "full").strip()
        for link in entry.findall("a:link", NS):
            href = link.get("href", "")
            if link.get("type") == "application/x-zim" and link.get("length"):
                out[flavour] = (re.sub(r"\.meta4$", "", href), int(link.get("length")))
    return out


def catalog_entry(lang: str, name: str) -> dict[str, tuple[str, int]]:
    xml = fetch(f"{CATALOG}?lang={lang}&name={name}&count=20")
    found = parse_catalog(xml)
    if not found:
        raise WikiDownloadError(f"Kiwix katalogida topilmadi: lang={lang} name={name}")
    return found


def plan(max_bytes: int, free_bytes: int, lookup=catalog_entry) -> list[tuple[str, int]]:
    """Yuklanadigan (url, bayt) roʻyxati; jami max_bytes va diskdagi zaxira (5 GB) chegarasida."""
    chosen: list[tuple[str, int]] = []
    total = 0
    for lang, name, flavours in WANTED:
        options = lookup(lang, name)
        for fl in flavours:
            if fl not in options:
                continue
            url, size = options[fl]
            if total + size <= max_bytes and free_bytes - (total + size) >= MIN_FREE_AFTER:
                chosen.append((url, size))
                total += size
                break
        else:
            raise WikiDownloadError(
                f"{name}: hajm chegarasiga ({max_bytes / GB:.1f} GB) yoki disk zaxirasiga (5 GB) sigʻmaydi")
    return chosen


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path, size: int) -> None:
    """Yuklaydi va sha256 tekshiruvidan OʻTGACHGINA `.part` ni yakuniy nomga oʻtkazadi."""
    check_url(url)
    part = dest.with_name(dest.name + ".part")
    if dest.exists() and dest.stat().st_size == size:
        verify(url, dest)
        return
    cmd = ["curl", "--proto", "=https", "--proto-redir", "=https", "-L", "-C", "-", "--fail", "--retry", "5",
           "--retry-delay", "5", "-o", str(part), "--", url]
    for _ in range(3):  # uzilishlarda davom ettirish
        if subprocess.run(cmd, check=False).returncode == 0:
            break
    else:
        raise WikiDownloadError(f"Yuklab boʻlmadi: {url} (qayta ishga tushiring — davom etadi)")
    verify(url, part)  # mos kelmasa .part qoladi, dest yaratilmaydi
    part.replace(dest)


def verify(url: str, path: Path) -> None:
    expected = fetch(url + ".sha256").decode().split()[0].lower()
    actual = sha256_of(path)
    if actual != expected:
        raise WikiDownloadError(f"sha256 mos kelmadi: {path.name} ({actual} != {expected})")
    print(f"sha256 OK: {path.name}")


def write_config(wiki_dir: Path, home: Path | None = None) -> Path:
    home = home or Path(os.environ.get("ELNAZARIY_HOME") or Path.home() / ".elnazariy")
    home.mkdir(parents=True, exist_ok=True)
    cfg = home / "config.toml"
    value = str(wiki_dir).replace("\\", "/")
    line = f'wiki_dir = "{value}"'
    text = cfg.read_text(encoding="utf-8") if cfg.is_file() else ""
    if re.search(r"^wiki_dir\s*=.*$", text, re.MULTILINE):
        text = re.sub(r"^wiki_dir\s*=.*$", lambda _: line, text, flags=re.MULTILINE)
    else:
        # jadval (`[x]`) ichiga tushmasligi uchun birinchi jadvaldan oldin qoʻyamiz
        m = re.search(r"^\[", text, re.MULTILINE)
        text = text[:m.start()] + line + "\n\n" + text[m.start():] if m else (text.rstrip("\n") + "\n" if text else "") + line + "\n"
    cfg.write_text(text, encoding="utf-8", newline="\n")
    return cfg


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Oflayn Vikipediya (Kiwix ZIM) yuklash")
    ap.add_argument("folder")
    ap.add_argument("--max-gb", type=float, default=2.0)
    args = ap.parse_args(argv)
    folder = Path(args.folder)
    try:
        check_target(folder)
        folder.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(folder).free
        items = plan(int(args.max_gb * GB), free)
        print(f"Reja: {', '.join(Path(u).name for u, _ in items)} (jami {sum(s for _, s in items) / GB:.2f} GB)")
        for url, size in items:
            dest = folder / Path(url).name
            download(url, dest, size)
        cfg = write_config(folder)
    except WikiDownloadError as e:
        print(f"XATO: {e}", file=sys.stderr)
        return 1
    print(f"Tayyor. wiki_dir yozildi: {cfg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
