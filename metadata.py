import os
import io
import re
from typing import List, Optional, Tuple

import pygame

from config import APP_DIR, AUDIO_EXTENSIONS, TrackInfo


def clean_meta(text: str) -> str:
    """Вырезает мусор вроде (tunemir.com), [mp3xa.cc], домены и лишние скобки."""
    if not text:
        return ""
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text)
    s = re.sub(r"\b[\w.-]+\.(com|ru|net|org|cc|me|su|kz|ua)\b", " ", s, flags=re.I)
    s = re.sub(r"_+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -–—.,")
    return s


def clean_track_name(filename: str) -> Tuple[str, str]:
    stem = os.path.splitext(os.path.basename(filename))[0]
    for sep in (" - ", " — ", " – "):
        if sep in stem:
            parts = stem.split(sep, 1)
            return clean_meta(parts[0]), clean_meta(parts[1])
    return "", clean_meta(stem)


def decode_id3_text(payload: bytes) -> str:
    if not payload:
        return ""
    enc = payload[0]
    raw = payload[1:]
    try:
        if enc == 0:
            return raw.decode("latin1", errors="ignore").strip("\x00 \t\r\n")
        if enc == 1:
            return raw.decode("utf-16", errors="ignore").strip("\x00 \t\r\n")
        if enc == 2:
            return raw.decode("utf-16-be", errors="ignore").strip("\x00 \t\r\n")
        return raw.decode("utf-8", errors="ignore").strip("\x00 \t\r\n")
    except Exception:
        return ""


def read_id3_metadata(mp3_path: str) -> Tuple[Optional[bytes], str, str]:
    """Читает обложку (APIC), исполнителя (TPE1) и название (TIT2) из ID3v2."""
    cover_bytes: Optional[bytes] = None
    artist = ""
    title = ""
    if not mp3_path.lower().endswith(".mp3"):
        return cover_bytes, artist, title

    try:
        with open(mp3_path, "rb") as f:
            header = f.read(10)
            if len(header) < 10 or header[:3] != b"ID3":
                return None, "", ""
            major = header[3]
            flags = header[5]
            tag_size = (
                ((header[6] & 0x7F) << 21)
                | ((header[7] & 0x7F) << 14)
                | ((header[8] & 0x7F) << 7)
                | (header[9] & 0x7F)
            )
            tag_data = f.read(min(tag_size, 6 * 1024 * 1024))

        pos = 0
        if flags & 0x40 and len(tag_data) >= 4:
            ext_size = int.from_bytes(tag_data[:4], "big")
            pos += ext_size if major == 4 else ext_size + 4

        while pos + 10 <= len(tag_data):
            frame_id = tag_data[pos : pos + 4]
            if frame_id == b"\x00\x00\x00\x00":
                break
            if major == 4:
                frame_size = (
                    ((tag_data[pos + 4] & 0x7F) << 21)
                    | ((tag_data[pos + 5] & 0x7F) << 14)
                    | ((tag_data[pos + 6] & 0x7F) << 7)
                    | (tag_data[pos + 7] & 0x7F)
                )
            else:
                frame_size = int.from_bytes(tag_data[pos + 4 : pos + 8], "big")

            pos += 10
            if frame_size <= 0 or pos + frame_size > len(tag_data):
                break
            payload = tag_data[pos : pos + frame_size]
            pos += frame_size

            if frame_id == b"APIC" and cover_bytes is None:
                jpg_idx = payload.find(b"\xff\xd8\xff")
                png_idx = payload.find(b"\x89PNG\r\n\x1a\n")
                candidates = [i for i in (jpg_idx, png_idx) if i != -1]
                if candidates:
                    cover_bytes = payload[min(candidates) :]
            elif frame_id == b"TPE1" and not artist:
                artist = clean_meta(decode_id3_text(payload))
            elif frame_id == b"TIT2" and not title:
                title = clean_meta(decode_id3_text(payload))
    except Exception:
        pass
    return cover_bytes, artist, title


def load_cover_surface(track: TrackInfo) -> Optional[pygame.Surface]:
    base = track.path.rsplit(".", 1)[0]
    folder = os.path.dirname(track.path)
    for path in (
        base + ".jpg",
        base + ".jpeg",
        base + ".png",
        os.path.join(folder, "cover.jpg"),
        os.path.join(folder, "cover.png"),
        os.path.join(folder, "folder.jpg"),
    ):
        if os.path.exists(path):
            try:
                return pygame.image.load(path).convert_alpha()
            except Exception:
                pass

    img_bytes, _, _ = read_id3_metadata(track.path)
    if img_bytes:
        try:
            return pygame.image.load(io.BytesIO(img_bytes)).convert_alpha()
        except Exception:
            pass
    return None


def scan_tracks() -> List[TrackInfo]:
    folders = [APP_DIR]
    tracks_dir = os.path.join(APP_DIR, "tracks")
    if os.path.isdir(tracks_dir):
        folders.append(tracks_dir)

    found: List[TrackInfo] = []
    seen = set()
    for folder in folders:
        for fname in sorted(os.listdir(folder)):
            if fname.lower().endswith(AUDIO_EXTENSIONS):
                full = os.path.abspath(os.path.join(folder, fname))
                if full in seen:
                    continue
                seen.add(full)
                base = full.rsplit(".", 1)[0]
                if os.path.exists(base + ".lrc"):
                    badge = "LRC"
                elif os.path.exists(base + ".txt"):
                    badge = "TXT"
                else:
                    badge = "WEB"

                f_artist, f_title = clean_track_name(fname)
                _, id3_artist, id3_title = read_id3_metadata(full)
                artist = id3_artist or f_artist
                title = id3_title or f_title or fname
                found.append(TrackInfo(full, fname, artist, title, badge))
    return found