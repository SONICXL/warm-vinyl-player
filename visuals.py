import math
from typing import List, Optional, Tuple

import pygame

from config import TH, TrackInfo


def lerp_color(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def wrap_words(text: str, font: pygame.font.Font, max_width: int) -> List[List[str]]:
    words = text.split()
    if not words:
        return []
    lines: List[List[str]] = []
    cur = [words[0]]
    for w in words[1:]:
        if font.size(" ".join(cur + [w]))[0] <= max_width:
            cur.append(w)
        else:
            lines.append(cur)
            cur = [w]
    lines.append(cur)
    return lines


def format_time(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def make_gradient_bg(w: int, h: int) -> pygame.Surface:
    surf = pygame.Surface((w, h)).convert()
    for y in range(h):
        pygame.draw.line(surf, lerp_color(TH["bg"], TH["bg2"], y / max(1, h - 1)), (0, y), (w, y))
    return surf


def make_rounded_cover(
    raw_surf: Optional[pygame.Surface],
    track: TrackInfo,
    size: int,
    radius: int,
    font: pygame.font.Font,
) -> pygame.Surface:
    card = pygame.Surface((size, size), pygame.SRCALPHA)
    if raw_surf is not None:
        rw, rh = raw_surf.get_size()
        side = min(rw, rh)
        crop = raw_surf.subsurface(((rw - side) // 2, (rh - side) // 2, side, side))
        scaled = pygame.transform.smoothscale(crop, (size, size))
        card.blit(scaled, (0, 0))
    else:
        pygame.draw.rect(card, (30, 26, 30), (0, 0, size, size))
        pygame.draw.circle(card, (48, 38, 34), (size // 2, size // 2), int(size * 0.36), 2)
        pygame.draw.circle(card, TH["accent_dim"], (size // 2, size // 2), int(size * 0.14))
        letter = (track.title or track.name)[0].upper()
        lsurf = font.render(letter, True, TH["text"])
        card.blit(lsurf, (size // 2 - lsurf.get_width() // 2, size // 2 - lsurf.get_height() // 2))

    mask = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, size, size), border_radius=radius)
    card.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    pygame.draw.rect(card, (*TH["accent_dim"], 130), (0, 0, size, size), width=1, border_radius=radius)
    return card


def make_vinyl_disc(
    raw_cover: Optional[pygame.Surface],
    track: TrackInfo,
    diameter: int,
    font: pygame.font.Font,
) -> Tuple[pygame.Surface, pygame.Surface]:
    disc = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
    cx = cy = diameter // 2
    r_outer = diameter // 2 - 2

    pygame.draw.circle(disc, (18, 17, 20, 255), (cx, cy), r_outer)
    pygame.draw.circle(disc, (44, 38, 36, 255), (cx, cy), r_outer, 2)

    r_label = int(r_outer * 0.36)
    for r in range(r_label + 8, r_outer - 5, 4):
        shade = 26 if (r // 4) % 3 == 0 else 21
        if r in (int(r_outer * 0.56), int(r_outer * 0.78)):
            shade = 34
        pygame.draw.circle(disc, (shade, shade - 1, shade + 2, 255), (cx, cy), r, 1)

    for ang in (0.35, 3.49):
        x1 = cx + math.cos(ang) * (r_label + 10)
        y1 = cy + math.sin(ang) * (r_label + 10)
        x2 = cx + math.cos(ang) * (r_outer - 8)
        y2 = cy + math.sin(ang) * (r_outer - 8)
        pygame.draw.line(disc, (40, 35, 34, 110), (x1, y1), (x2, y2), 2)

    lbl_size = r_label * 2
    lbl_surf = pygame.Surface((lbl_size, lbl_size), pygame.SRCALPHA)
    if raw_cover is not None:
        rw, rh = raw_cover.get_size()
        side = min(rw, rh)
        crop = raw_cover.subsurface(((rw - side) // 2, (rh - side) // 2, side, side))
        lbl_surf.blit(pygame.transform.smoothscale(crop, (lbl_size, lbl_size)), (0, 0))
    else:
        pygame.draw.circle(lbl_surf, TH["accent_dim"], (r_label, r_label), r_label)
        txt = (track.title or track.name)[:2].upper()
        ts = font.render(txt, True, TH["text"])
        lbl_surf.blit(ts, (r_label - ts.get_width() // 2, r_label - ts.get_height() // 2))

    circle_mask = pygame.Surface((lbl_size, lbl_size), pygame.SRCALPHA)
    pygame.draw.circle(circle_mask, (255, 255, 255, 255), (r_label, r_label), r_label)
    lbl_surf.blit(circle_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    disc.blit(lbl_surf, (cx - r_label, cy - r_label))

    pygame.draw.circle(disc, (*TH["accent"], 190), (cx, cy), r_label, 2)
    pygame.draw.circle(disc, (14, 13, 16, 255), (cx, cy), max(5, int(r_outer * 0.045)))
    pygame.draw.circle(disc, (95, 86, 80, 255), (cx, cy), max(5, int(r_outer * 0.045)), 1)

    sheen = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
    for k in range(-2, 3):
        a1 = -0.75 + k * 0.06
        a2 = -0.35 + k * 0.06
        pts = [(cx, cy)] + [
            (cx + math.cos(a1 + (a2 - a1) * (s / 17)) * r_outer, cy + math.sin(a1 + (a2 - a1) * (s / 17)) * r_outer)
            for s in range(18)
        ]
        pygame.draw.polygon(sheen, (255, 244, 228, 8), pts)
        pts_opp = [(cx, cy)] + [
            (cx + math.cos(a1 + (a2 - a1) * (s / 17) + math.pi) * r_outer, cy + math.sin(a1 + (a2 - a1) * (s / 17) + math.pi) * r_outer)
            for s in range(18)
        ]
        pygame.draw.polygon(sheen, (255, 244, 228, 7), pts_opp)
    pygame.draw.circle(sheen, (0, 0, 0, 0), (cx, cy), r_label)

    return disc, sheen