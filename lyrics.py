import os
import re
import json
import html as html_mod
import urllib.parse
import urllib.request
from typing import List, Optional, Tuple

from config import USE_ONLINE_LYRICS, LyricLine, TrackInfo
from metadata import clean_track_name
from audio import AudioLandscapeData

try:
    import syncedlyrics
except ImportError:
    syncedlyrics = None

try:
    from curl_cffi import requests as cf_requests
    from bs4 import BeautifulSoup
except ImportError:
    cf_requests = None
    BeautifulSoup = None


def load_lrc(lrc_path: str) -> List[LyricLine]:
    lyrics: List[LyricLine] = []
    if not os.path.exists(lrc_path):
        return lyrics
    try:
        with open(lrc_path, "r", encoding="utf-8") as f:
            for raw in f:
                matches = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
                text = re.sub(r"\[(\d+):(\d+(?:\.\d+)?)\]", "", raw).strip()
                if matches and text:
                    for m_str, s_str in matches:
                        lyrics.append(LyricLine(int(m_str) * 60 + float(s_str), text))
        lyrics.sort(key=lambda x: x.time)
    except Exception:
        pass
    return lyrics


def save_lrc(lrc_path: str, lyrics: List[LyricLine]) -> None:
    try:
        with open(lrc_path, "w", encoding="utf-8") as f:
            for item in lyrics:
                mins = int(item.time // 60)
                secs = item.time % 60
                f.write(f"[{mins:02d}:{secs:05.2f}]{item.text}\n")
    except Exception:
        pass


def clean_plain_lyrics_lines(raw_text: str) -> List[str]:
    lines: List[str] = []
    for ln in raw_text.splitlines():
        s = re.sub(r"\[[^\]]+\]\s*:?\s*", "", ln).strip()
        s = re.sub(
            r"^(?:Куплет|Припев|Вступление|Проигрыш|Кода|Бридж|Аутро|Интро)\s*\d*\s*:?\s*",
            "",
            s,
            flags=re.I,
        ).strip()
        s = re.sub(r"\s+\d+\s*[рхxX]\.?$", "", s).strip()
        if not s:
            continue
        if "|" in s or "--" in s or "лад)" in s.lower() or "каподастр" in s.lower():
            continue
        if re.fullmatch(r"[A-GHm#b0-9/+\s]+", s):
            continue
        if s.lower().startswith("embed") or s.lower().endswith("lyrics"):
            continue
        lines.append(s)
    return lines


def build_query_variants(track: TrackInfo) -> List[str]:
    f_artist, f_title = clean_track_name(track.name)
    raw_pairs = [
        f"{track.artist} {track.title}".strip(),
        f"{f_artist} {f_title}".strip(),
        track.title,
        f_title,
    ]
    queries: List[str] = []
    for q in raw_pairs:
        nq = re.sub(r"[,.;!?()\[\]]+", " ", q)
        nq = re.sub(r"\s+", " ", nq).strip()
        if nq and nq not in queries:
            queries.append(nq)
    return queries


def fetch_from_lrclib_http(queries: List[str], duration: float) -> Tuple[Optional[str], Optional[str]]:
    plain_backup: Optional[str] = None
    for q in queries:
        try:
            url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": q})
            req = urllib.request.Request(url, headers={"User-Agent": "WarmVinylPlayer/0.1"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                items = json.loads(resp.read().decode("utf-8"))
            if not isinstance(items, list) or not items:
                continue

            for item in items:
                if item.get("syncedLyrics"):
                    dur = item.get("duration")
                    if dur is None or abs(float(dur) - duration) <= 8.0:
                        return item["syncedLyrics"], None
            for item in items:
                if item.get("syncedLyrics"):
                    return item["syncedLyrics"], None
            if plain_backup is None:
                for item in items:
                    if item.get("plainLyrics"):
                        plain_backup = item["plainLyrics"]
                        break
        except Exception:
            continue
    return None, plain_backup


def fetch_genius_direct(queries: List[str]) -> Optional[str]:
    if cf_requests is None or BeautifulSoup is None:
        return None
    for q in queries:
        try:
            search_url = "https://genius.com/api/search/multi?" + urllib.parse.urlencode({"q": q})
            resp = cf_requests.get(search_url, impersonate="chrome", timeout=7)
            if resp.status_code != 200:
                continue
            data = resp.json()
            song_url = None
            for sec in data.get("response", {}).get("sections", []):
                if sec.get("type") in ("top_hit", "song"):
                    for hit in sec.get("hits", []):
                        res = hit.get("result", {})
                        if res.get("url") and "lyrics" in res.get("url", ""):
                            song_url = res["url"]
                            break
                if song_url:
                    break
            if not song_url:
                continue

            page = cf_requests.get(song_url, impersonate="chrome", timeout=8)
            if page.status_code != 200:
                continue
            soup = BeautifulSoup(page.text, "html.parser")
            containers = soup.find_all("div", {"data-lyrics-container": "true"})
            if not containers:
                continue
            text = "\n".join(c.get_text(separator="\n") for c in containers).strip()
            if text:
                return text
        except Exception:
            continue
    return None


def fetch_amdm_lyrics(queries: List[str]) -> Optional[List[str]]:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    for q in queries:
        try:
            search_url = "https://amdm.ru/search/?" + urllib.parse.urlencode({"q": q})
            req = urllib.request.Request(search_url, headers=headers)
            with urllib.request.urlopen(req, timeout=7) as r:
                body = r.read().decode("utf-8", errors="ignore")

            m_tbl = re.search(r"<table[^>]*class=[\"']items[\"'][^>]*>(.*?)</table>", body, re.S)
            if not m_tbl:
                continue
            links = re.findall(r"href=[\"'](https?://amdm\.ru/akkordi/[^\"']+/\d+/[^\"']+/)[\"']", m_tbl.group(1))
            if not links:
                continue

            req2 = urllib.request.Request(links[0], headers=headers)
            with urllib.request.urlopen(req2, timeout=7) as r2:
                page = r2.read().decode("utf-8", errors="ignore")

            m = (
                re.search(r"<pre[^>]*itemprop=[\"']chords[\"'][^>]*>(.*?)</pre>", page, re.S)
                or re.search(r"<pre[^>]*>(.*?)</pre>", page, re.S)
            )
            if not m:
                continue

            raw = re.sub(r"<b[^>]*>.*?</b>|<span[^>]*>.*?</span>|<div[^>]*>.*?</div>", "", m.group(1), flags=re.S)
            raw = re.sub(r"<[^>]+>", "", raw)
            raw = html_mod.unescape(raw)
            lines = clean_plain_lyrics_lines(raw)
            if len(lines) >= 2:
                return lines
        except Exception:
            continue
    return None


def search_online_lyrics(track: TrackInfo, duration: float, status_cb) -> Tuple[Optional[str], Optional[List[str]]]:
    if not USE_ONLINE_LYRICS:
        return None, None

    queries = build_query_variants(track)

    status_cb("Ищу тайминги на LRCLIB...")
    synced_lrc, lrclib_plain = fetch_from_lrclib_http(queries, duration)
    if synced_lrc:
        return synced_lrc, None

    if syncedlyrics is not None:
        status_cb("Ищу тайминги (Musixmatch / NetEase)...")
        for q in queries[:2]:
            try:
                lrc = syncedlyrics.search(q, providers=["Lrclib", "Musixmatch", "NetEase"])
                if lrc and "[" in lrc:
                    return lrc, None
            except Exception:
                pass

    if lrclib_plain:
        cleaned = clean_plain_lyrics_lines(lrclib_plain)
        if cleaned:
            return None, cleaned

    if syncedlyrics is not None:
        status_cb("Ищу текст на Genius...")
        for q in queries[:2]:
            try:
                g_plain = syncedlyrics.search(q, plain_only=True, providers=["Genius"])
                if g_plain:
                    cleaned = clean_plain_lyrics_lines(g_plain)
                    if cleaned:
                        return None, cleaned
            except Exception:
                pass

    status_cb("Проверяю genius.com...")
    direct_plain = fetch_genius_direct(queries[:2])
    if direct_plain:
        cleaned = clean_plain_lyrics_lines(direct_plain)
        if cleaned:
            return None, cleaned

    status_cb("Ищу текст на AmDm...")
    amdm_lines = fetch_amdm_lyrics(queries[:2])
    if amdm_lines:
        return None, amdm_lines

    return None, None


def get_or_build_lyrics(track: TrackInfo, vis: AudioLandscapeData, status_cb, force_refresh: bool = False) -> Tuple[List[LyricLine], str]:
    base = track.path.rsplit(".", 1)[0]
    lrc_path = base + ".lrc"
    txt_path = base + ".txt"

    if force_refresh and os.path.exists(lrc_path):
        try:
            os.remove(lrc_path)
        except Exception:
            pass

    if not force_refresh and os.path.exists(lrc_path):
        status_cb("Загружаю локальный .lrc...")
        return load_lrc(lrc_path), "LRC"

    if os.path.exists(txt_path):
        try:
            with open(txt_path, "r", encoding="utf-8") as f:
                plain_lines = clean_plain_lyrics_lines(f.read())
            if plain_lines:
                status_cb("Синхронизирую локальный .txt...")
                synced = vis.sync_plain_lines(plain_lines)
                save_lrc(lrc_path, synced)
                return synced, "TXT"
        except Exception:
            pass

    synced_lrc, online_plain = search_online_lyrics(track, vis.duration, status_cb)
    if synced_lrc:
        try:
            with open(lrc_path, "w", encoding="utf-8") as f:
                f.write(synced_lrc)
            parsed = load_lrc(lrc_path)
            if parsed:
                return parsed, "LRC"
        except Exception:
            pass

    if online_plain:
        status_cb("Расставляю тайминги по звуку...")
        synced = vis.sync_plain_lines(online_plain)
        save_lrc(lrc_path, synced)
        return synced, "LRC"

    return [], "NO TXT"