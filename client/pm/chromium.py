"""Silnik Chrome: fingerprint-chromium (otwartoźródłowy Chromium z maskowaniem fingerprintu w binarce, BSD-3).
Binarka jest pobierana z GitHub Releases przy pierwszym użyciu. Brak kluczy i brak limitu jednoczesnych sesji."""
import json
import os
import re
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

import requests

from . import core

REPO = "adryfish/fingerprint-chromium"
# Zalecana wersja silnika. 150.0.7871.186 ma błąd: przy włączonym fingerprincie każdy getImageData() na canvasie wywala
# renderer („Target crashed”), przez co np. popup Browsec (rysuje globus na canvasie) w ogóle się nie otwiera.
# 148.0.7778.215 tego błędu nie ma. Nadpisanie: PM_CHROMIUM_TAG=<tag> albo PM_CHROMIUM_TAG=latest (najnowsze wydanie).
PINNED_TAG = "148.0.7778.215"
ENGINE_DIR = core.ROOT / "engines" / "fp-chromium"
READY = ENGINE_DIR / ".ready.json"
EXE_NAME = "chrome.exe" if sys.platform.startswith("win") else "chrome"


def exe_path() -> Path | None:
    env = os.environ.get("PM_CHROMIUM_EXE")          # ręczne wskazanie własnej binarki
    if env and Path(env).exists():
        return Path(env)
    try:
        j = json.loads(READY.read_text("utf-8"))
        p = ENGINE_DIR / j["exe"]
        return p if p.exists() else None
    except Exception:
        return None


def version() -> str | None:
    try:
        return json.loads(READY.read_text("utf-8"))["tag"]
    except Exception:
        return None


def target_tag() -> str:
    """Wersja, którą aplikacja chce mieć zainstalowaną (zalecana, chyba że nadpisano PM_CHROMIUM_TAG)."""
    return os.environ.get("PM_CHROMIUM_TAG", "").strip() or PINNED_TAG


def _release(tag: str) -> tuple[str, list[tuple[str, str]]]:
    """Pliki wydania o danym tagu (tag == "latest" to najnowsze wydanie)."""
    api = f"https://api.github.com/repos/{REPO}/releases/" + ("latest" if tag == "latest" else f"tags/{tag}")
    try:   # API bywa limitowane (60 zapytań/h na IP), więc jest wariant zapasowy
        r = requests.get(api, timeout=20, headers={"Accept": "application/vnd.github+json"})
        if r.ok:
            j = r.json()
            return j["tag_name"], [(a["name"], a["browser_download_url"]) for a in j["assets"]]
    except requests.RequestException:
        pass
    if tag == "latest":
        r = requests.get(f"https://github.com/{REPO}/releases/latest", timeout=20)
        r.raise_for_status()
        tag = r.url.rstrip("/").split("/")[-1]
    h = requests.get(f"https://github.com/{REPO}/releases/expanded_assets/{tag}", timeout=20)
    h.raise_for_status()
    links = re.findall(r'href="(/%s/releases/download/[^"]+)"' % re.escape(REPO), h.text)
    return tag, [(l.split("/")[-1], "https://github.com" + l) for l in links]


def pick_asset(assets: list[tuple[str, str]]) -> tuple[str, str]:
    if sys.platform.startswith("win"):
        suffix = "windows_x64.zip"
    elif sys.platform.startswith("linux"):
        suffix = "linux.tar.xz"
    else:
        raise RuntimeError("Silnik Chrome jest wspierany w aplikacji na Windows i Linuksie")
    for name, url in assets:
        if name.endswith(suffix):
            return name, url
    raise RuntimeError(f"W najnowszym wydaniu nie ma pliku *{suffix}")


def download(progress=lambda t, p=-1: None) -> str:
    progress("Sprawdzam wydanie fingerprint-chromium…", -1)
    tag, assets = _release(target_tag())
    name, url = pick_asset(assets)
    arc = core.TMP / name
    with requests.get(url, stream=True, timeout=(10, 120)) as dl:
        dl.raise_for_status()
        total, done = int(dl.headers.get("Content-Length", 0)), 0
        with open(arc, "wb") as f:
            for chunk in dl.iter_content(1 << 20):
                f.write(chunk); done += len(chunk)
                progress(f"Pobieram silnik Chrome {tag}: {done >> 20} MB", int(done * 100 / total) if total else -1)
    progress("Rozpakowuję silnik Chrome…", -1)
    dest = ENGINE_DIR / tag
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(arc) as z:
            z.extractall(dest)
    else:
        with tarfile.open(arc, "r:xz") as t:
            t.extractall(dest, filter="tar")
    arc.unlink(missing_ok=True)
    exes = sorted(dest.rglob(EXE_NAME), key=lambda p: len(p.parts))
    if not exes:
        raise RuntimeError(f"W paczce nie znaleziono {EXE_NAME}")
    READY.write_text(json.dumps({"tag": tag, "exe": str(exes[0].relative_to(ENGINE_DIR))}), "utf-8")
    for old in ENGINE_DIR.iterdir():          # zostaw tylko aktualną wersję
        if old.is_dir() and old.name != tag:
            shutil.rmtree(old, ignore_errors=True)
    return tag


def ensure(progress=lambda t, p=-1: None) -> Path:
    """Zwraca binarkę silnika; pobiera zalecaną wersję, gdy jej brak albo zainstalowana jest inna (np. wadliwa 150)."""
    if os.environ.get("PM_CHROMIUM_EXE") and exe_path():     # własna binarka: nie ruszamy
        return exe_path()
    want = target_tag()
    if exe_path() and (want == "latest" or version() == want):
        return exe_path()
    download(progress)
    return exe_path()
