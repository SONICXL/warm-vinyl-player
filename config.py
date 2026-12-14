import os
import sys
from dataclasses import dataclass

# Безопасные пути и защита от падения логов в --windowed .exe
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac")
USE_ONLINE_LYRICS = True
FPS = 60

# Палитра: Тёплый винил
TH = {
    "bg": (15, 14, 17),
    "bg2": (25, 21, 24),
    "accent": (222, 152, 92),
    "accent_dim": (118, 78, 52),
    "text": (244, 238, 226),
    "text_dim": (136, 127, 116),
    "muted": (86, 80, 76),
    "card": (26, 23, 27),
}


@dataclass
class LyricLine:
    time: float
    text: str


@dataclass
class TrackInfo:
    path: str
    name: str
    artist: str
    title: str
    badge: str