import time
import threading
from typing import List, Optional

import numpy as np
import pygame

from config import FPS, TH, LyricLine, TrackInfo
from metadata import load_cover_surface, scan_tracks
from audio import AudioLandscapeData
from lyrics import get_or_build_lyrics
from visuals import (
    format_time,
    lerp_color,
    make_gradient_bg,
    make_rounded_cover,
    make_vinyl_disc,
    wrap_words,
)


class WarmVinylPlayer:
    def __init__(self):
        pygame.init()
        pygame.mixer.init()
        self.w, self.h = 1180, 720
        self.screen = pygame.display.set_mode((self.w, self.h), pygame.RESIZABLE | pygame.DOUBLEBUF)
        pygame.display.set_caption("Warm Vinyl // Cymatics Player")
        self.clock = pygame.time.Clock()

        self.bg_surface = make_gradient_bg(self.w, self.h)
        self._init_fonts()
        self._init_cymatics_tables()

        self.tracks = scan_tracks()
        self.selected_idx = 0
        self.playing_idx = -1
        self.menu_scroll = 0
        self.state = "MENU"

        self.loading_track: Optional[TrackInfo] = None
        self.loading_idx: int = -1
        self.loading_target_state = "PLAYER"
        self.is_loading = False
        self.loading_done = False
        self.load_error = ""
        self.status_text = ""

        self._pending_lyrics: List[LyricLine] = []
        self._pending_badge: str = "WEB"
        self._pending_vis: Optional[AudioLandscapeData] = None
        self._pending_raw_cover: Optional[pygame.Surface] = None

        self.current_track: Optional[TrackInfo] = None
        self.has_active_track = False
        self.lyrics: List[LyricLine] = []
        self.vis_data: Optional[AudioLandscapeData] = None
        self.raw_cover: Optional[pygame.Surface] = None
        self.cover_card: Optional[pygame.Surface] = None
        self.vinyl_disc: Optional[pygame.Surface] = None
        self.vinyl_sheen: Optional[pygame.Surface] = None
        self.vinyl_diameter = 260
        self._cached_vinyl_rot: Optional[pygame.Surface] = None
        self._cached_vinyl_angle = -999.0

        self.is_paused = False
        self.volume = 0.85
        self.muted = False
        self.play_offset = 0.0
        self.playback_started_wall = 0.0

        self.smooth_bands = np.zeros(42, dtype=np.float32)
        self.smooth_bass = 0.0
        self.smooth_mids = 0.0
        self.phase = 0.0
        self.vinyl_angle = 0.0
        self.last_active_idx = -2
        self.line_enter_anim = 1.0

        self.seek_rect = pygame.Rect(0, 0, 0, 0)
        self.vol_rect = pygame.Rect(0, 0, 0, 0)
        self.mini_bar_rect = pygame.Rect(0, 0, 0, 0)
        self.dragging: Optional[str] = None

        self._menu_static_cache = None
        self._menu_rows_cache = {}
        self._player_head_cache = None
        self._timer_cache = None
        self._vol_cache = None
        self._lyric_cache = None
        self._mini_cache = None

    def _init_fonts(self):
        sans = "segoeui,arial,dejavusans"
        mono = "consolas,couriernew,dejavusansmono"
        self.f_title = pygame.font.SysFont(sans, 26, bold=True)
        self.f_track_head = pygame.font.SysFont(sans, 22, bold=True)
        self.f_sub = pygame.font.SysFont(sans, 15)
        self.f_item = pygame.font.SysFont(sans, 19)
        self.f_mono = pygame.font.SysFont(mono, 13)
        self.f_timer = pygame.font.SysFont(mono, 15, bold=True)
        self.f_hero = pygame.font.SysFont(sans, 35, bold=True)
        self.f_context = pygame.font.SysFont(sans, 19)
        self.f_cover_ph = pygame.font.SysFont(sans, 36, bold=True)

    def _init_cymatics_tables(self):
        self.cym_pts = 72
        self.cym_rings = 5
        theta = np.linspace(0.0, 2.0 * np.pi, self.cym_pts, endpoint=False, dtype=np.float32)
        self.cym_theta = theta
        self.cym_cos = np.cos(theta)
        self.cym_sin = np.sin(theta)
        self.cym_band_idx = (np.arange(self.cym_pts) * 42 // self.cym_pts) % 42
        self.cym_cols = [
            lerp_color(TH["accent_dim"], TH["accent"], 0.85 - (r / max(1, self.cym_rings - 1)) * 0.55)
            for r in range(self.cym_rings)
        ]

    def _invalidate_render_caches(self):
        self._menu_rows_cache.clear()
        self._player_head_cache = None
        self._timer_cache = None
        self._vol_cache = None
        self._lyric_cache = None
        self._mini_cache = None
        self._cached_vinyl_rot = None
        self._cached_vinyl_angle = -999.0

    def _rebuild_visual_assets(self):
        if not self.current_track:
            return
        self.cover_card = make_rounded_cover(self.raw_cover, self.current_track, 110, 12, self.f_cover_ph)
        self.vinyl_diameter = int(max(180, min(280, self.w * 0.23, self.h * 0.37)))
        self.vinyl_disc, self.vinyl_sheen = make_vinyl_disc(
            self.raw_cover, self.current_track, self.vinyl_diameter, self.f_item
        )
        self._invalidate_render_caches()

    def sync_window_size(self):
        cur_w, cur_h = self.screen.get_size()
        if cur_w != self.w or cur_h != self.h:
            self.w = max(640, cur_w)
            self.h = max(480, cur_h)
            self.bg_surface = make_gradient_bg(self.w, self.h)
            self._rebuild_visual_assets()

    def apply_volume(self):
        pygame.mixer.music.set_volume(0.0 if self.muted else self.volume)

    def change_volume(self, delta: float):
        self.muted = False
        self.volume = float(np.clip(self.volume + delta, 0.0, 1.0))
        self.apply_volume()

    def refresh_tracks(self):
        self.tracks = scan_tracks()
        self.selected_idx = min(self.selected_idx, max(0, len(self.tracks) - 1))
        self._menu_rows_cache.clear()

    def start_track(self, idx: int, force_refresh: bool = False, stay_in_menu: bool = False):
        if not self.tracks or idx < 0 or idx >= len(self.tracks) or self.is_loading:
            return

        track = self.tracks[idx]
        self.loading_track = track
        self.loading_idx = idx
        self.loading_target_state = "MENU" if stay_in_menu else "PLAYER"
        self.is_loading = True
        self.loading_done = False
        self.load_error = ""
        self.status_text = "Готовлю винил, обложку и киматику..."

        if not stay_in_menu:
            self.state = "LOADING"
            pygame.mixer.music.stop()
            self.has_active_track = False

        def worker():
            try:
                vis = AudioLandscapeData(track.path, num_bands=42)
                lyr, badge = get_or_build_lyrics(
                    track,
                    vis,
                    lambda msg: setattr(self, "status_text", msg),
                    force_refresh=force_refresh,
                )
                cov = load_cover_surface(track)
                self._pending_vis = vis
                self._pending_lyrics = lyr
                self._pending_badge = badge
                self._pending_raw_cover = cov
                self.loading_done = True
            except Exception as e:
                self.load_error = str(e)
                self.loading_done = True

        threading.Thread(target=worker, daemon=True).start()

    def finish_loading_and_play(self):
        self.is_loading = False
        if self.load_error or not self.loading_track:
            return

        self.current_track = self.loading_track
        self.current_track.badge = self._pending_badge
        self.playing_idx = self.loading_idx
        self.vis_data = self._pending_vis
        self.lyrics = self._pending_lyrics
        self.raw_cover = self._pending_raw_cover
        self._rebuild_visual_assets()

        pygame.mixer.music.load(self.current_track.path)
        self.apply_volume()
        pygame.mixer.music.play()

        self.has_active_track = True
        self.is_paused = False
        self.play_offset = 0.0
        self.playback_started_wall = time.time()
        self.smooth_bands = np.zeros(42, dtype=np.float32)
        self.smooth_bass = 0.0
        self.smooth_mids = 0.0
        self.last_active_idx = -2
        self.line_enter_anim = 1.0

        if self.loading_target_state == "PLAYER":
            self.state = "PLAYER"

    def play_next_track(self):
        if not self.tracks:
            return
        next_idx = (self.playing_idx + 1) % len(self.tracks)
        self.selected_idx = next_idx
        self.start_track(next_idx, stay_in_menu=(self.state == "MENU"))

    def get_current_time(self) -> float:
        if not self.has_active_track:
            return 0.0
        pos_ms = pygame.mixer.music.get_pos()
        if pos_ms < 0:
            return self.play_offset
        return self.play_offset + pos_ms / 1000.0

    def seek_to(self, target_sec: float):
        if not self.vis_data or not self.has_active_track:
            return
        target_sec = float(np.clip(target_sec, 0.0, max(0.0, self.vis_data.duration - 0.5)))
        pygame.mixer.music.play(start=target_sec)
        self.apply_volume()
        self.play_offset = target_sec
        self.playback_started_wall = time.time()
        if self.is_paused:
            pygame.mixer.music.pause()

    def toggle_pause(self):
        if not self.has_active_track:
            return
        self.is_paused = not self.is_paused
        if self.is_paused:
            pygame.mixer.music.pause()
        else:
            pygame.mixer.music.unpause()

    def update_audio_motion(self):
        if not self.has_active_track or not self.vis_data:
            return
        t_now = self.get_current_time()
        if not self.is_paused:
            raw_bands, raw_bass, raw_mids = self.vis_data.sample(t_now)
            mask = raw_bands > self.smooth_bands
            self.smooth_bands[mask] += (raw_bands[mask] - self.smooth_bands[mask]) * 0.30
            self.smooth_bands[~mask] *= 0.89
            self.smooth_bass += (raw_bass - self.smooth_bass) * (0.28 if raw_bass > self.smooth_bass else 0.10)
            self.smooth_mids += (raw_mids - self.smooth_mids) * (0.28 if raw_mids > self.smooth_mids else 0.12)
            self.phase += 0.018 + self.smooth_mids * 0.032
            self.vinyl_angle = (self.vinyl_angle + 0.55) % 360.0
        else:
            self.smooth_bands *= 0.92
            self.smooth_bass *= 0.92
            self.smooth_mids *= 0.92

    def draw_menu(self):
        self.screen.blit(self.bg_surface, (0, 0))
        pad_x = 72

        if self._menu_static_cache is None:
            self._menu_static_cache = (
                self.f_mono.render("WARM VINYL // CYMATICS ARCHIVE", True, TH["accent"]),
                self.f_title.render("Каталог треков", True, TH["text"]),
                self.f_sub.render("↑/↓ выбор  ·  Enter играть  ·  Tab вернуться в плеер  ·  F5 обновить папку", True, TH["muted"]),
                self.f_item.render("Положи .mp3 / .wav / .flac рядом со скриптом или в папку tracks/", True, TH["text_dim"]),
            )
        kicker, title, hint, empty_msg = self._menu_static_cache
        self.screen.blit(kicker, (pad_x, 34))
        self.screen.blit(title, (pad_x, 58))
        self.screen.blit(hint, (pad_x, 96))
        pygame.draw.line(self.screen, TH["muted"], (pad_x, 128), (self.w - pad_x, 128), 1)

        bottom_reserve = 92 if self.has_active_track else 36
        if not self.tracks:
            self.screen.blit(empty_msg, (pad_x, 160))
        else:
            list_top = 142
            row_h = 52
            visible_rows = max(1, (self.h - list_top - bottom_reserve) // row_h)

            if self.selected_idx < self.menu_scroll:
                self.menu_scroll = self.selected_idx
            elif self.selected_idx >= self.menu_scroll + visible_rows:
                self.menu_scroll = self.selected_idx - visible_rows + 1

            div_col = lerp_color(TH["bg"], TH["muted"], 0.35)
            for i in range(visible_rows):
                idx = self.menu_scroll + i
                if idx >= len(self.tracks):
                    break
                tr = self.tracks[idx]
                y = list_top + i * row_h
                is_sel = idx == self.selected_idx
                is_playing = self.has_active_track and idx == self.playing_idx

                if is_sel:
                    pygame.draw.rect(
                        self.screen,
                        TH["card"],
                        (pad_x - 14, y, self.w - pad_x * 2 + 28, row_h - 6),
                        border_radius=6,
                    )
                    pygame.draw.line(self.screen, TH["accent"], (pad_x - 14, y + 8), (pad_x - 14, y + row_h - 14), 3)

                key = (idx, is_sel, is_playing, tr.badge)
                cached_row = self._menu_rows_cache.get(key)
                if cached_row is None:
                    num_col = TH["accent"] if (is_sel or is_playing) else TH["muted"]
                    prefix = "▶" if is_playing else f"{idx + 1:02d}"
                    cached_row = (
                        self.f_mono.render(prefix, True, num_col),
                        self.f_item.render(tr.name, True, TH["text"] if (is_sel or is_playing) else TH["text_dim"]),
                        self.f_mono.render(f"[{tr.badge}]", True, TH["accent"] if is_sel else TH["muted"]),
                    )
                    self._menu_rows_cache[key] = cached_row

                num_surf, name_surf, badge_surf = cached_row
                self.screen.blit(num_surf, (pad_x + 4, y + 14))
                self.screen.blit(name_surf, (pad_x + 44, y + 10))
                self.screen.blit(badge_surf, (self.w - pad_x - badge_surf.get_width(), y + 14))
                pygame.draw.line(self.screen, div_col, (pad_x, y + row_h - 6), (self.w - pad_x, y + row_h - 6), 1)

        if self.has_active_track and self.current_track:
            bar_h = 68
            bar_y = self.h - bar_h - 14
            self.mini_bar_rect = pygame.Rect(pad_x - 14, bar_y, self.w - (pad_x - 14) * 2, bar_h)
            pygame.draw.rect(self.screen, TH["card"], self.mini_bar_rect, border_radius=10)
            pygame.draw.rect(self.screen, TH["accent_dim"], self.mini_bar_rect, width=1, border_radius=10)

            t_now = self.get_current_time()
            dur = self.vis_data.duration if self.vis_data else 1.0
            mkey = (self.current_track.path, int(t_now), int(dur), self.is_paused, self.is_loading)
            if self._mini_cache is None or self._mini_cache[0] != mkey:
                mini_cov = pygame.transform.smoothscale(self.cover_card, (46, 46)) if self.cover_card else None
                state_lbl = "ЗАГРУЖАЮ СЛЕДУЮЩИЙ..." if self.is_loading else ("ПАУЗА" if self.is_paused else "СЕЙЧАС ИГРАЕТ")
                self._mini_cache = (
                    mkey,
                    mini_cov,
                    self.f_mono.render(state_lbl, True, TH["accent"]),
                    self.f_sub.render(self.current_track.title, True, TH["text"]),
                    self.f_timer.render(f"{format_time(t_now)} / {format_time(dur)}", True, TH["text_dim"]),
                    self.f_mono.render("[Tab] К винилу и тексту →", True, TH["text_dim"]),
                )
            _, mini_cov, s_lbl, n_lbl, t_lbl, open_lbl = self._mini_cache
            if mini_cov:
                self.screen.blit(mini_cov, (self.mini_bar_rect.x + 12, bar_y + 11))
            self.screen.blit(s_lbl, (self.mini_bar_rect.x + 70, bar_y + 14))
            self.screen.blit(n_lbl, (self.mini_bar_rect.x + 70, bar_y + 34))
            self.screen.blit(open_lbl, (self.mini_bar_rect.right - open_lbl.get_width() - 16, bar_y + 14))
            self.screen.blit(t_lbl, (self.mini_bar_rect.right - t_lbl.get_width() - 16, bar_y + 35))
        else:
            self.mini_bar_rect = pygame.Rect(0, 0, 0, 0)

    def draw_loading(self):
        self.screen.blit(self.bg_surface, (0, 0))
        pad_x = 84
        cy = self.h // 2

        if self.load_error:
            err = self.f_item.render(f"Ошибка: {self.load_error}", True, (225, 110, 100))
            back = self.f_sub.render("Esc — вернуться в каталог", True, TH["muted"])
            self.screen.blit(err, (pad_x, cy - 20))
            self.screen.blit(back, (pad_x, cy + 16))
            return

        dots = "." * (int(time.time() * 2.5) % 4)
        kicker = self.f_mono.render("PREPARING WARM VINYL", True, TH["accent"])
        name = self.f_title.render(self.loading_track.name if self.loading_track else "", True, TH["text"])
        st = self.f_item.render(f"{self.status_text}{dots}", True, TH["text_dim"])
        self.screen.blit(kicker, (pad_x, cy - 64))
        self.screen.blit(name, (pad_x, cy - 36))
        self.screen.blit(st, (pad_x, cy + 16))

    def draw_vinyl_and_cymatics(self, cx: int, cy: int):
        vinyl_r = self.vinyl_diameter // 2
        energy = self.smooth_bands[self.cym_band_idx]
        ring_step = min(self.w, self.h) * 0.036

        for r_idx in range(self.cym_rings):
            r0 = vinyl_r + 18 + r_idx * ring_step
            freq_k = 3 + r_idx
            direction = 0.9 if r_idx % 2 == 0 else -0.7
            harmonic = np.sin(freq_k * self.cym_theta + self.phase * direction)
            rad = r0 + (energy * 18.0 + self.smooth_bass * 9.0) * (0.55 + 0.45 * harmonic)
            pts = np.column_stack((cx + self.cym_cos * rad, cy + self.cym_sin * rad)).tolist()
            pygame.draw.aalines(self.screen, self.cym_cols[r_idx], True, pts)

        if self.vinyl_disc:
            if self._cached_vinyl_rot is None or abs(self.vinyl_angle - self._cached_vinyl_angle) >= 0.4:
                self._cached_vinyl_rot = pygame.transform.rotozoom(self.vinyl_disc, -self.vinyl_angle, 1.0)
                self._cached_vinyl_angle = self.vinyl_angle
            rect = self._cached_vinyl_rot.get_rect(center=(cx, cy))
            self.screen.blit(self._cached_vinyl_rot, rect)

        if self.vinyl_sheen:
            sheen_rect = self.vinyl_sheen.get_rect(center=(cx, cy))
            self.screen.blit(self.vinyl_sheen, sheen_rect)

    def draw_player(self):
        self.screen.blit(self.bg_surface, (0, 0))
        t_now = self.get_current_time()
        duration = self.vis_data.duration if self.vis_data else 1.0
        pad_x = 78

        vinyl_cx = int(self.w * 0.75)
        vinyl_cy = int(self.h * 0.45)
        self.draw_vinyl_and_cymatics(vinyl_cx, vinyl_cy)

        if self._player_head_cache is None and self.current_track:
            max_info_w = max(180, int(self.w * 0.46) - 130)
            title_lines = wrap_words(self.current_track.title, self.f_track_head, max_info_w)
            t_surfs = [self.f_track_head.render(" ".join(words), True, TH["text"]) for words in title_lines[:2]]
            sub_str = self.current_track.artist if self.current_track.artist else "Локальный трек"
            self._player_head_cache = (
                self.f_mono.render("WARM VINYL // CYMATICS STAGE", True, TH["accent"]),
                t_surfs,
                self.f_sub.render(f"{sub_str}  ·  [{self.current_track.badge}]", True, TH["text_dim"]),
                self.f_mono.render(
                    "Space пауза  ·  ←/→ перемотка  ·  ↑/↓ громкость  ·  M mute  ·  N след. трек  ·  R обновить текст  ·  Esc меню",
                    True,
                    TH["muted"],
                ),
            )

        cov_y = 56
        if self._player_head_cache:
            kicker, t_surfs, sub_surf, hints_surf = self._player_head_cache
            self.screen.blit(kicker, (pad_x, 28))
            if self.cover_card:
                self.screen.blit(self.cover_card, (pad_x, cov_y))
            info_x = pad_x + 130
            for li, tsurf in enumerate(t_surfs):
                self.screen.blit(tsurf, (info_x, cov_y + 12 + li * 28))
            self.screen.blit(sub_surf, (info_x, cov_y + 76))
        else:
            hints_surf = None

        active_idx = -1
        for i, item in enumerate(self.lyrics):
            if t_now >= item.time:
                active_idx = i
            else:
                break

        if active_idx != self.last_active_idx:
            self.last_active_idx = active_idx
            self.line_enter_anim = 0.0
        self.line_enter_anim = min(1.0, self.line_enter_anim + 0.09)
        ease = 1.0 - (1.0 - self.line_enter_anim) ** 3

        max_text_w = int(self.w * 0.44)
        hero_top_y = max(255, int(self.h * 0.43))

        lkey = (active_idx, self.w, self.h, len(self.lyrics))
        if self._lyric_cache is None or self._lyric_cache[0] != lkey:
            if not self.lyrics:
                self._lyric_cache = (
                    lkey,
                    "EMPTY",
                    self.f_hero.render("Текст не найден в сети", True, TH["text_dim"]),
                    self.f_sub.render("Положи .txt с текстом рядом с треком и нажми R", True, TH["muted"]),
                )
            elif active_idx == -1:
                first_line = self.lyrics[0]
                preview_lines = wrap_words(first_line.text, self.f_context, max_text_w)
                p_surfs = [self.f_context.render(" ".join(words), True, TH["text_dim"]) for words in preview_lines[:2]]
                self._lyric_cache = (lkey, "WAIT", p_surfs)
            else:
                cur_item = self.lyrics[active_idx]
                prev_surf = None
                if active_idx > 0:
                    prev_wrapped = wrap_words(self.lyrics[active_idx - 1].text, self.f_context, max_text_w)
                    if prev_wrapped:
                        prev_surf = self.f_context.render(" ".join(prev_wrapped[-1]), True, TH["muted"])

                wrapped_lines = wrap_words(cur_item.text, self.f_hero, max_text_w)
                total_words = sum(len(ln) for ln in wrapped_lines)
                line_h = self.f_hero.get_linesize()
                block_h = max(line_h, len(wrapped_lines) * line_h)
                space_w = self.f_hero.size(" ")[0]

                word_items = []
                wc = 0
                for li, line_words in enumerate(wrapped_lines):
                    wx = pad_x
                    wy_base = hero_top_y + li * line_h
                    for w in line_words:
                        wsurf = self.f_hero.render(w, True, TH["text"])
                        shsurf = self.f_hero.render(w, True, TH["bg"])
                        word_items.append((wsurf, shsurf, wx, wy_base, wc / max(1, total_words)))
                        wx += wsurf.get_width() + space_w
                        wc += 1

                next_surf = None
                if active_idx + 1 < len(self.lyrics):
                    nxt_wrapped = wrap_words(self.lyrics[active_idx + 1].text, self.f_context, max_text_w)
                    if nxt_wrapped:
                        next_surf = self.f_context.render(" ".join(nxt_wrapped[0]), True, TH["text_dim"])

                self._lyric_cache = (lkey, "ACTIVE", prev_surf, word_items, block_h, next_surf)

        mode = self._lyric_cache[1]
        if mode == "EMPTY":
            self.screen.blit(self._lyric_cache[2], (pad_x, hero_top_y))
            self.screen.blit(self._lyric_cache[3], (pad_x, hero_top_y + 46))
        elif mode == "WAIT":
            sec_left = max(0, int(self.lyrics[0].time - t_now))
            wait_lbl = self.f_mono.render(f"ВОКАЛ ЧЕРЕЗ {sec_left}С", True, TH["accent"])
            self.screen.blit(wait_lbl, (pad_x, hero_top_y - 26))
            for li, p_surf in enumerate(self._lyric_cache[2]):
                self.screen.blit(p_surf, (pad_x, hero_top_y + 6 + li * 26))
        else:
            _, _, prev_surf, word_items, block_h, next_surf = self._lyric_cache
            cur_item = self.lyrics[active_idx]
            next_time = (
                self.lyrics[active_idx + 1].time
                if active_idx + 1 < len(self.lyrics)
                else min(duration, cur_item.time + 5.0)
            )
            phrase_dur = max(0.7, min(7.0, next_time - cur_item.time))
            phrase_prog = max(0.0, min(1.0, (t_now - cur_item.time) / phrase_dur))

            if prev_surf:
                self.screen.blit(prev_surf, (pad_x, hero_top_y - 44))

            rail_x = pad_x - 20
            pygame.draw.line(self.screen, TH["muted"], (rail_x, hero_top_y + 6), (rail_x, hero_top_y + block_h - 6), 2)
            fill_y = hero_top_y + 6 + int((block_h - 12) * phrase_prog)
            pygame.draw.line(self.screen, TH["accent"], (rail_x, hero_top_y + 6), (rail_x, fill_y), 2)

            slide_y = int((1.0 - ease) * 14)
            for wsurf, shsurf, wx, wy_base, word_pos in word_items:
                reveal = max(0.0, min(1.0, (phrase_prog - word_pos * 0.72) / 0.24))
                alpha = int(75 + 180 * reveal)
                lift = int(-2 * reveal)
                wy = wy_base + slide_y + lift
                shsurf.set_alpha(int(alpha * 0.65))
                wsurf.set_alpha(alpha)
                self.screen.blit(shsurf, (wx, wy + 2))
                self.screen.blit(wsurf, (wx, wy))

            if next_surf:
                next_y = hero_top_y + block_h + 24
                if next_y < self.h - 122:
                    self.screen.blit(next_surf, (pad_x, next_y))

        bar_y = self.h - 54
        vol_w = 150
        vol_x = self.w - pad_x - vol_w
        seek_w = max(220, vol_x - pad_x - 36)

        tkey = (int(t_now), int(duration), self.is_paused)
        if self._timer_cache is None or self._timer_cache[0] != tkey:
            st_lbl = "ПАУЗА" if self.is_paused else "PLAY"
            self._timer_cache = (
                tkey,
                self.f_timer.render(f"{format_time(t_now)} / {format_time(duration)}", True, TH["text"]),
                self.f_mono.render(st_lbl, True, TH["accent"]),
            )
        _, timer_surf, state_surf = self._timer_cache
        self.screen.blit(timer_surf, (pad_x, bar_y - 26))
        self.screen.blit(state_surf, (pad_x + timer_surf.get_width() + 14, bar_y - 24))

        prog = min(1.0, max(0.0, t_now / max(0.1, duration)))
        self.seek_rect = pygame.Rect(pad_x, bar_y - 8, seek_w, 20)
        mx, my = pygame.mouse.get_pos()
        seek_h = 5 if (self.seek_rect.collidepoint(mx, my) or self.dragging == "seek") else 3
        pygame.draw.rect(self.screen, TH["muted"], (pad_x, bar_y, seek_w, seek_h), border_radius=2)
        pygame.draw.rect(self.screen, TH["accent"], (pad_x, bar_y, int(seek_w * prog), seek_h), border_radius=2)
        pygame.draw.circle(self.screen, TH["text"], (pad_x + int(seek_w * prog), bar_y + seek_h // 2), 5)

        eff_vol = 0.0 if self.muted else self.volume
        vkey = (int(round(eff_vol * 100)), self.muted)
        if self._vol_cache is None or self._vol_cache[0] != vkey:
            vol_txt = "MUTE" if self.muted else f"ГРОМКОСТЬ {vkey[0]}%"
            self._vol_cache = (vkey, self.f_mono.render(vol_txt, True, TH["text_dim"]))
        self.screen.blit(self._vol_cache[1], (vol_x, bar_y - 24))

        self.vol_rect = pygame.Rect(vol_x, bar_y - 8, vol_w, 20)
        vol_h = 5 if (self.vol_rect.collidepoint(mx, my) or self.dragging == "vol") else 3
        pygame.draw.rect(self.screen, TH["muted"], (vol_x, bar_y, vol_w, vol_h), border_radius=2)
        pygame.draw.rect(self.screen, TH["accent"], (vol_x, bar_y, int(vol_w * eff_vol), vol_h), border_radius=2)
        pygame.draw.circle(self.screen, TH["text"], (vol_x + int(vol_w * eff_vol), bar_y + vol_h // 2), 5)

        if hints_surf:
            self.screen.blit(hints_surf, (pad_x, self.h - 26))

    def run(self):
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type in (pygame.VIDEORESIZE, pygame.WINDOWSIZECHANGED):
                    self.sync_window_size()

                elif self.state == "MENU":
                    if event.type == pygame.KEYDOWN:
                        if event.key == pygame.K_DOWN and self.tracks:
                            self.selected_idx = (self.selected_idx + 1) % len(self.tracks)
                        elif event.key == pygame.K_UP and self.tracks:
                            self.selected_idx = (self.selected_idx - 1) % len(self.tracks)
                        elif event.key == pygame.K_RETURN and self.tracks:
                            self.start_track(self.selected_idx)
                        elif event.key == pygame.K_SPACE:
                            if self.has_active_track:
                                self.toggle_pause()
                            elif self.tracks:
                                self.start_track(self.selected_idx)
                        elif event.key == pygame.K_TAB and self.has_active_track:
                            self.state = "PLAYER"
                        elif event.key == pygame.K_n and self.has_active_track:
                            self.play_next_track()
                        elif event.key == pygame.K_F5:
                            self.refresh_tracks()
                    elif event.type == pygame.MOUSEWHEEL and self.tracks:
                        self.selected_idx = max(0, min(len(self.tracks) - 1, self.selected_idx - event.y))
                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        if self.has_active_track and self.mini_bar_rect.collidepoint(event.pos):
                            self.state = "PLAYER"
                        elif self.tracks:
                            mx, my = event.pos
                            list_top, row_h = 142, 52
                            bottom_limit = self.mini_bar_rect.top if self.has_active_track else self.h
                            if list_top <= my < bottom_limit:
                                idx = self.menu_scroll + (my - list_top) // row_h
                                if 0 <= idx < len(self.tracks):
                                    self.selected_idx = idx
                                    self.start_track(idx)

                elif self.state == "LOADING":
                    if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                        self.is_loading = False
                        self.state = "MENU"

                elif self.state == "PLAYER":
                    if event.type == pygame.KEYDOWN:
                        if event.key == pygame.K_SPACE:
                            self.toggle_pause()
                        elif event.key == pygame.K_RIGHT:
                            self.seek_to(self.get_current_time() + 5.0)
                        elif event.key == pygame.K_LEFT:
                            self.seek_to(self.get_current_time() - 5.0)
                        elif event.key in (pygame.K_UP, pygame.K_EQUALS, pygame.K_KP_PLUS):
                            self.change_volume(+0.05)
                        elif event.key in (pygame.K_DOWN, pygame.K_MINUS, pygame.K_KP_MINUS):
                            self.change_volume(-0.05)
                        elif event.key == pygame.K_m:
                            self.muted = not self.muted
                            self.apply_volume()
                        elif event.key == pygame.K_n:
                            self.play_next_track()
                        elif event.key == pygame.K_r and self.playing_idx >= 0:
                            self.start_track(self.playing_idx, force_refresh=True)
                        elif event.key == pygame.K_ESCAPE:
                            self.refresh_tracks()
                            self.state = "MENU"
                    elif event.type == pygame.MOUSEWHEEL:
                        self.change_volume(0.05 * event.y)
                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        if self.seek_rect.collidepoint(event.pos) and self.vis_data:
                            self.dragging = "seek"
                            frac = (event.pos[0] - self.seek_rect.x) / max(1, self.seek_rect.width)
                            self.seek_to(frac * self.vis_data.duration)
                        elif self.vol_rect.collidepoint(event.pos):
                            self.dragging = "vol"
                            self.muted = False
                            self.volume = float(np.clip((event.pos[0] - self.vol_rect.x) / max(1, self.vol_rect.width), 0.0, 1.0))
                            self.apply_volume()
                    elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                        self.dragging = None
                    elif event.type == pygame.MOUSEMOTION and self.dragging:
                        if self.dragging == "seek" and self.vis_data:
                            frac = (event.pos[0] - self.seek_rect.x) / max(1, self.seek_rect.width)
                            self.seek_to(frac * self.vis_data.duration)
                        elif self.dragging == "vol":
                            self.muted = False
                            self.volume = float(np.clip((event.pos[0] - self.vol_rect.x) / max(1, self.vol_rect.width), 0.0, 1.0))
                            self.apply_volume()

            self.sync_window_size()

            if self.is_loading and self.loading_done:
                if not self.load_error:
                    self.finish_loading_and_play()
                else:
                    self.is_loading = False

            if (
                self.has_active_track
                and not self.is_paused
                and not self.is_loading
                and (time.time() - self.playback_started_wall > 1.0)
                and not pygame.mixer.music.get_busy()
                and pygame.mixer.music.get_pos() == -1
            ):
                self.play_next_track()

            self.update_audio_motion()

            if self.state == "MENU":
                self.draw_menu()
            elif self.state == "LOADING":
                self.draw_loading()
            elif self.state == "PLAYER":
                self.draw_player()

            pygame.display.flip()
            self.clock.tick(FPS)

        pygame.mixer.music.stop()
        pygame.quit()