"""
Data layer for the Bilingual Manga port.

Python equivalent of the original project's ``src/lib/db.js`` (loading the JSON
"databases") plus the ``imgscon`` image-path building from ``app.js``.

Assumptions for this build:
  * The CDN / IPFS files are already present locally; nothing is downloaded at
    runtime. The download feature has been removed.
  * Manga page images live in the ``ipfs`` directory as one ``.tar`` archive
    per CID folder, i.e. ``<BM_IPFS_DIR>/<cid>.tar`` which expands to a
    ``<cid>/`` folder of page images. When a page is requested, the matching
    ``.tar`` is extracted into a cache directory on first use and served from
    there.
"""

import json
import os
import shutil
import socket
import tarfile
import threading
import time

from django.conf import settings

_LOCK = threading.Lock()
_CACHE = {"meta": None, "data": None, "data_index": None}

# Tracks which CID tars have already been extracted into the cache this run.
_EXTRACTED = set()
_EXTRACT_LOCK = threading.Lock()

# Last-use timestamp per CID (monotonic-ish wall clock), used for LRU eviction.
# We track this ourselves rather than trusting filesystem atime, which is
# unreliable on relatime/noatime mounts.
_LAST_USED = {}


# --------------------------------------------------------------------------- #
# Low-level JSON loading
# --------------------------------------------------------------------------- #
def _read_json(filename):
    path = settings.BM_JSON_DIR / filename
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_into_cache():
    """Load the two big database files once and keep them in memory."""
    if _CACHE["meta"] is None or _CACHE["data"] is None:
        with _LOCK:
            if _CACHE["meta"] is None:
                _CACHE["meta"] = _read_json(settings.BM_META_FILE)
            if _CACHE["data"] is None:
                _CACHE["data"] = _read_json(settings.BM_DATA_FILE)
    return _CACHE


def reload_cache():
    """Drop the in-memory copies so the next access re-reads from disk."""
    with _LOCK:
        _CACHE["meta"] = None
        _CACHE["data"] = None
        _CACHE["data_index"] = None


def get_local_ip():
    """Best-effort LAN IP, mirroring the original use of the ``ip`` package."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


# --------------------------------------------------------------------------- #
# Metadata (equivalent of +layout.server.js)
# --------------------------------------------------------------------------- #
def get_meta():
    """
    Return the first element of the metadata file with the localhost ->
    LAN-IP substitution applied to ``cdn1`` / ``ipfsgate1`` and the ad/tracker
    HTML blanked out, exactly like the original layout loader did.
    """
    meta_list = _load_into_cache()["meta"]
    meta0 = json.loads(json.dumps(meta_list[0]))  # deep copy

    ip = get_local_ip()
    if "cdn1" in meta0 and isinstance(meta0["cdn1"], str):
        meta0["cdn1"] = meta0["cdn1"].replace("localhost", ip)
    if "ipfsgate1" in meta0 and isinstance(meta0["ipfsgate1"], str):
        meta0["ipfsgate1"] = meta0["ipfsgate1"].replace("localhost", ip)

    inhtml = meta0.get("inhtml", {})
    for key in ("ad-sp", "ad-up", "ad-down", "tracker"):
        if key in inhtml:
            inhtml[key] = ""
    meta0["inhtml"] = inhtml
    return meta0


def get_titles():
    """List of manga_titles entries used by all the listing pages."""
    return get_meta().get("manga_titles", [])


# --------------------------------------------------------------------------- #
# Slug / id resolution (port of the slug logic in manga/[slug]/+page.server.js)
# --------------------------------------------------------------------------- #
def resolve_slug(slug):
    """
    Given a URL slug (which may be an enid, an English slug or a Japanese
    slug), return a tuple ``(enid, lang)`` where lang is "en", "jp" or None.
    """
    from urllib.parse import unquote

    for element in get_titles():
        if "enslug" in element and "jpslug" in element:
            en = unquote(str(element["enslug"]))
            jp = unquote(str(element["jpslug"]))
            if en == slug:
                return str(element.get("enid")), "en"
            if jp == slug:
                return str(element.get("enid")), "jp"
    return slug, None


def find_manga_by_id(enid):
    """Find the full manga_data record whose _id.$oid matches ``enid``.

    Builds a one-time {enid: record} index so detail-page lookups don't rescan
    the (large) data file on every request.
    """
    cache = _load_into_cache()
    index = cache.get("data_index")
    if index is None:
        index = {}
        for record in cache["data"]:
            oid = record.get("_id", {}).get("$oid")
            if oid is not None:
                index[str(oid)] = record
        cache["data_index"] = index
    return index.get(str(enid))


# --------------------------------------------------------------------------- #
# Image path building (port of imgscon in app.js)
# --------------------------------------------------------------------------- #
def build_chapter_images(imgsl, rep):
    """
    Reconstruct per-volume image paths as URLs into this app's local /ipfs
    endpoint.

    ``imgsl`` is the dict of per-volume page filenames (keyed "1", "2", ...)
    and ``rep`` is the list of per-volume CID prefixes (the ``ch_enh`` /
    ``ch_jph`` arrays). Each prefix's leading path segment is the CID, which is
    also the name of the ``<cid>.tar`` archive on disk. The returned URLs look
    like ``/ipfs/<cid>/<page>`` and are resolved by the ipfs_file view, which
    extracts the tar on demand.
    """
    result = {}
    if imgsl is None or rep is None:
        return result

    def build_one(page, prefix):
        # Faithful to the original imgscon/replaceing: resi is everything in the
        # prefix before the %@rep@% marker (kept verbatim, including its trailing
        # slash), and the page string is appended directly. Real prefixes look
        # like "<cid>/<hash>/%@rep@%" and pages like "26_001.jpg", so the result
        # is "<cid>/<hash>/26_001.jpg". The leading segment "<cid>" is the name
        # of the "<cid>.tar" archive on disk.
        marker = "%@rep@%"
        cut = prefix.find(marker)
        resi = prefix[:cut] if cut != -1 else prefix
        rel = f"{resi}{page}".lstrip("/")
        return f"/ipfs/{rel}"

    for j1, prefix in enumerate(rep):
        vol_key = j1 + 1
        pages = imgsl.get(vol_key) or imgsl.get(str(vol_key)) or []
        result[vol_key] = [build_one(page, prefix) for page in pages]
    return result


# --------------------------------------------------------------------------- #
# IPFS tar extraction / caching
# --------------------------------------------------------------------------- #
def _safe_member(member, dest_root):
    """Reject tar members that would escape the destination (path traversal)."""
    target = os.path.realpath(os.path.join(dest_root, member.name))
    return target.startswith(os.path.realpath(dest_root) + os.sep) or \
        target == os.path.realpath(dest_root)


def _dir_size(path):
    """Total size in bytes of all files under ``path``."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _touch(cid):
    """Record that ``cid`` was just used (for LRU)."""
    _LAST_USED[cid] = time.time()


def _evict_cache_if_needed():
    """
    If the cache exceeds ``BM_IPFS_CACHE_MAX_BYTES``, remove least-recently-used
    CID folders until it fits. Must be called while holding ``_EXTRACT_LOCK``.

    The size is checked after extraction, so this is a soft cap: a single CID
    larger than the whole limit will still be present for the request that
    extracted it.
    """
    limit = getattr(settings, "BM_IPFS_CACHE_MAX_BYTES", 0)
    if not limit:
        return

    cache_root = settings.BM_IPFS_CACHE_DIR
    if not cache_root.is_dir():
        return

    entries = [cache_root / name for name in os.listdir(cache_root)]
    entries = [p for p in entries if p.is_dir()]
    sizes = {p: _dir_size(p) for p in entries}
    total = sum(sizes.values())
    if total <= limit:
        return

    def last_used(p):
        # Prefer our tracked timestamp; fall back to folder mtime for dirs
        # left over from a previous run.
        ts = _LAST_USED.get(p.name)
        if ts is not None:
            return ts
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    for p in sorted(entries, key=last_used):  # oldest first
        if total <= limit:
            break
        shutil.rmtree(p, ignore_errors=True)
        total -= sizes.get(p, 0)
        _EXTRACTED.discard(p.name)
        _LAST_USED.pop(p.name, None)


def ensure_cid_extracted(cid):
    """
    Make sure ``<BM_IPFS_DIR>/<cid>.tar`` has been extracted into the cache
    (``<BM_IPFS_CACHE_DIR>/<cid>/``). Returns the cache folder for the CID, or
    None if no archive (and no already-extracted folder) exists.

    The first segment of the requested path is treated as the CID / archive
    name, matching the original ``./ipfs/<cid>/...`` layout. After extracting a
    new CID, the cache is trimmed back under ``BM_IPFS_CACHE_MAX_BYTES`` by
    evicting least-recently-used CID folders.
    """
    cache_root = settings.BM_IPFS_CACHE_DIR
    cid_dir = cache_root / cid

    # Already extracted (this run, or persisted from a previous run).
    if cid_dir.is_dir():
        _EXTRACTED.add(cid)
        _touch(cid)
        return cid_dir

    tar_path = settings.BM_IPFS_DIR / f"{cid}.tar"

    with _EXTRACT_LOCK:
        if cid_dir.is_dir():
            _EXTRACTED.add(cid)
            _touch(cid)
            return cid_dir
        if not tar_path.is_file():
            return None
        cache_root.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tar_path, "r:*") as tar:
            members = [m for m in tar.getmembers() if _safe_member(m, str(cache_root))]
            tar.extractall(path=str(cache_root), members=members)
        _EXTRACTED.add(cid)
        _touch(cid)
        _evict_cache_if_needed()
    return cid_dir if cid_dir.is_dir() else cache_root


def resolve_ipfs_file(rel_path):
    """
    Given a relative path like ``<cid>/<...>/<page>.jpg``, ensure the CID's
    tar is extracted and return the absolute path to the requested file (or
    None if it does not exist).
    """
    rel_path = rel_path.strip("/")
    if not rel_path or ".." in rel_path.split("/"):
        return None

    cid = rel_path.split("/")[0]
    ensure_cid_extracted(cid)

    candidate = (settings.BM_IPFS_CACHE_DIR / rel_path).resolve()
    cache_root = settings.BM_IPFS_CACHE_DIR.resolve()
    # Guard against escaping the cache root.
    if not str(candidate).startswith(str(cache_root)):
        return None
    return candidate if candidate.is_file() else None


# --------------------------------------------------------------------------- #
# Covers and OCR (local folders, assumed already present)
# --------------------------------------------------------------------------- #
def _safe_under(root, rel_path):
    """Resolve ``rel_path`` under ``root`` and reject traversal escapes."""
    rel_path = rel_path.strip("/")
    if not rel_path or ".." in rel_path.split("/"):
        return None
    candidate = (root / rel_path).resolve()
    root_r = root.resolve()
    if not str(candidate).startswith(str(root_r)):
        return None
    return candidate if candidate.is_file() else None


def resolve_cover_file(cover_path):
    """
    Resolve a metadata cover path to a local file. Cover paths begin with a
    top-level folder name that selects which cover root to serve from, e.g.
    "manga_cover/en/Foo.jpg" or "wp-content/uploads/2022/05/x.jpg". The leading
    segment is matched against BM_COVER_DIRS; the remainder is resolved (safely)
    under that root.
    """
    rel = str(cover_path).strip("/")
    if not rel or ".." in rel.split("/"):
        return None

    parts = rel.split("/", 1)
    top = parts[0]
    remainder = parts[1] if len(parts) > 1 else ""

    roots = getattr(settings, "BM_COVER_DIRS", {})
    root = roots.get(top)
    if root is None:
        return None
    return _safe_under(root, remainder)


def ocr_cid_for_volume(rep_prefix):
    """
    Derive the OCR CID for a volume from its ``ch_*h`` prefix.

    Real prefixes look like ``<cid>/<hash>/%@rep@%`` where ``<cid>`` is an IPFS
    CID (e.g. ``bafybei...``). The original derived the OCR file name from the
    full page URL by taking the 3rd-from-last path segment, which resolves to
    this leading ``<cid>`` segment -- the same value used to name the on-disk
    ``<cid>.tar`` archive. So the OCR CID is simply the first path segment of
    the prefix before the ``%@rep@%`` marker.
    """
    marker = "%@rep@%"
    cut = rep_prefix.find(marker)
    pre = rep_prefix[:cut] if cut != -1 else rep_prefix
    parts = [p for p in pre.strip("/").split("/") if p]
    if not parts:
        return ""
    # Guard for the original's edge case where the segment is literally "ipfs".
    cid = parts[0]
    if cid == "ipfs" and len(parts) > 1:
        cid = parts[1]
    return cid


def ocr_cids(rep):
    """List of OCR CIDs (one per volume) for a ``ch_*h`` array."""
    if not rep:
        return []
    return [ocr_cid_for_volume(p) for p in rep]


def build_reader_payload(record):
    """
    Assemble everything the client-side reader needs, faithfully porting the
    data preparation done in MangaApp.svelte (imgscon over ch_en/ch_enh and
    ch_jp/ch_jph, the per-chapter OCR CID, chapter names, volume ranges and
    img_data for bilingual page-matching).

    Returns a JSON-serialisable dict:
      {
        "en": {"chapters": [[url, ...], ...],   # one list per chapter (0-indexed)
               "names":   ["Volume 1", ...],
               "ocr":     ["<cid>", ...],         # OCR cid per chapter
               "volumes": [{"name": .., "s": int, "e": int}, ...]},
        "jp": { ... same shape ... },
        "img_data": {"en": {...}, "jp": {...}}
      }
    """
    def side(d, ch_key, h_key, name_key, vol_key):
        ch = d.get(ch_key) or {}
        rep = d.get(h_key) or []
        images = build_chapter_images(ch, rep)  # {1: [...], 2: [...], ...}
        # Ordered 0-indexed list of chapters (chapter index == chen/chjp value).
        chapters = [images.get(i + 1, []) for i in range(len(rep))]
        names = d.get(name_key) or [f"Chapter {i + 1}" for i in range(len(rep))]
        cids = ocr_cids(rep)
        # Volume ranges: {"No Volume": {"s":0,"e":2}, ...} -> ordered list.
        vols_raw = d.get(vol_key) or {}
        volumes = [
            {"name": name, "s": v.get("s", 0), "e": v.get("e", 0)}
            for name, v in vols_raw.items()
        ]
        return {
            "chapters": chapters,
            "names": list(names),
            "ocr": cids,
            "volumes": volumes,
        }

    en = side(record.get("en_data", {}), "ch_en", "ch_enh", "ch_naen", "vol_en")
    jp = side(record.get("jp_data", {}), "ch_jp", "ch_jph", "ch_najp", "vol_jp")
    img = record.get("img_data", {}) or {}
    return {
        "en": en,
        "jp": jp,
        "img_data": {"en": img.get("en", {}), "jp": img.get("jp", {})},
    }


def resolve_ocr_file(cid):
    """Resolve ``BM_OCR_DIR/<cid>.json`` safely, or None if missing."""
    if not cid or "/" in cid or "\\" in cid or ".." in cid:
        return None
    return _safe_under(settings.BM_OCR_DIR, f"{cid}.json")
