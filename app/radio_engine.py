"""
radio_engine.py
Motor central de la radio automatizada.

Responsabilidades:
- Mantener la playlist activa y reproducirla en orden/aleatorio.
- Insertar automáticamente un anuncio cada N canciones (configurable).
- Rotar entre varios catálogos de anuncios.
- Registrar cada reproducción de anuncio (para conteo).
- Permitir que un operador "tome el aire":
    * modo INMEDIATO: corta la canción actual ya mismo.
    * modo PROGRAMADO: termina la canción actual, reproduce el jingle/intro
      configurado, y luego abre el micrófono en vivo.
- Exponer un generador de bytes de audio (MP3) listo para streaming HTTP,
  transcodificado en tiempo real con ffmpeg.

Este motor es agnóstico del framework web: FastAPI simplemente consume
`engine.audio_stream()` como generador de bytes.
"""

import itertools
import random
import subprocess
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, List

from . import database as db


class Mode(Enum):
    AUTO = "auto"                 # reproduciendo playlist normalmente
    LIVE_NOW = "live_now"         # micrófono al aire inmediatamente
    LIVE_QUEUED = "live_queued"   # se activará mic tras terminar la canción actual + intro
    LIVE_ON_AIR = "live_on_air"   # mic activo tras haber sonado el intro


@dataclass
class EngineState:
    mode: Mode = Mode.AUTO
    current_playlist_id: Optional[int] = None
    songs_since_last_ad: int = 0
    ads_every_n_songs: int = 3
    current_track_title: str = ""
    live_intro_path: Optional[str] = None
    ad_catalog_cycle: itertools.cycle = None


class RadioEngine:
    def __init__(self, media_root: str = "app/audio", ads_root: str = "app/ads"):
        self.media_root = Path(media_root)
        self.ads_root = Path(ads_root)
        self.state = EngineState(ads_every_n_songs=3)  # se recarga en load_settings()
        self._lock = threading.Lock()
        self._live_input_ready = threading.Event()  # se dispara cuando el operador conecta su mic

    def load_settings(self):
        """Debe llamarse DESPUÉS de db.init_db() para leer configuración persistida."""
        with self._lock:
            self.state.ads_every_n_songs = int(db.get_setting("ads_every_n_songs", 3))

    # ---------------- Control público (llamado desde la API) ----------------

    def set_playlist(self, playlist_id: int):
        with self._lock:
            self.state.current_playlist_id = playlist_id
            self.state.songs_since_last_ad = 0

    def set_ad_frequency(self, n: int):
        with self._lock:
            self.state.ads_every_n_songs = n
            db.set_setting("ads_every_n_songs", str(n))

    def interrupt_now(self):
        """El operador quiere hablar YA, cortando la canción en curso."""
        with self._lock:
            self.state.mode = Mode.LIVE_NOW

    def interrupt_after_current_song(self, intro_ad_path: Optional[str] = None):
        """
        El operador programa la interrupción: se deja terminar la canción actual,
        luego suena el intro/jingle configurado, y después se abre el micrófono.
        """
        with self._lock:
            self.state.mode = Mode.LIVE_QUEUED
            self.state.live_intro_path = intro_ad_path

    def return_to_auto(self):
        """El operador termina de hablar y la radio vuelve a la playlist automática."""
        with self._lock:
            self.state.mode = Mode.AUTO
            self._live_input_ready.clear()

    def get_status(self) -> dict:
        with self._lock:
            return {
                "mode": self.state.mode.value,
                "current_track": self.state.current_track_title,
                "songs_since_last_ad": self.state.songs_since_last_ad,
                "ads_every_n_songs": self.state.ads_every_n_songs,
                "playlist_id": self.state.current_playlist_id,
            }

    # ---------------- Selección de contenido ----------------

    def _next_track_path(self) -> Optional[str]:
        if not self.state.current_playlist_id:
            return None
        tracks = db.get_playlist_tracks(self.state.current_playlist_id)
        if not tracks:
            return None
        track = random.choice(tracks)  # rotación aleatoria; cambia a secuencial si prefieres
        self.state.current_track_title = track["title"] or Path(track["filepath"]).stem
        return track["filepath"]

    def _pick_ad(self) -> Optional[dict]:
        ads = db.get_active_ads()
        if not ads:
            return None
        ad = random.choice(ads)
        db.log_ad_play(ad["id"])
        return ad

    # ---------------- Generación de audio (streaming) ----------------

    def _ffmpeg_encode(self, filepath: str):
        """
        Lanza ffmpeg para transcodificar un archivo de audio a un stream MP3
        constante (bitrate fijo), y devuelve un iterador de bytes.
        """
        cmd = [
            "ffmpeg", "-re", "-i", filepath,
            "-vn", "-acodec", "libmp3lame", "-b:a", "128k",
            "-f", "mp3", "-",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                yield chunk
        finally:
            proc.terminate()

    def _live_mic_stream(self):
        """
        Captura audio del micrófono del operador vía ffmpeg (ALSA/PulseAudio en
        servidor Linux, o input configurado). En producción esto se reemplaza
        por el dispositivo real (ej. 'pulse' o una fuente WebRTC reenviada).
        """
        cmd = [
            "ffmpeg", "-f", "pulse", "-i", "default",
            "-acodec", "libmp3lame", "-b:a", "128k", "-f", "mp3", "-",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while self.state.mode in (Mode.LIVE_ON_AIR,):
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                yield chunk
        finally:
            proc.terminate()

    def audio_stream(self):
        """
        Generador principal consumido por el endpoint HTTP de streaming.
        Decide en cada iteración qué reproducir según el estado del motor.
        """
        while True:
            # --- Interrupción inmediata ---
            if self.state.mode == Mode.LIVE_NOW:
                self.state.mode = Mode.LIVE_ON_AIR
                yield from self._live_mic_stream()
                continue

            # --- ¿Toca anuncio antes de la siguiente canción? ---
            if self.state.songs_since_last_ad >= self.state.ads_every_n_songs:
                ad = self._pick_ad()
                if ad:
                    yield from self._ffmpeg_encode(ad["filepath"])
                self.state.songs_since_last_ad = 0

            # --- Siguiente canción ---
            track_path = self._next_track_path()
            if not track_path:
                time.sleep(2)
                continue

            for chunk in self._ffmpeg_encode(track_path):
                # Si llega una orden de interrupción INMEDIATA a mitad de canción,
                # cortamos aquí mismo.
                if self.state.mode == Mode.LIVE_NOW:
                    break
                yield chunk

            self.state.songs_since_last_ad += 1

            # --- ¿Se programó una interrupción para después de esta canción? ---
            if self.state.mode == Mode.LIVE_QUEUED:
                if self.state.live_intro_path:
                    yield from self._ffmpeg_encode(self.state.live_intro_path)
                self.state.mode = Mode.LIVE_ON_AIR
                yield from self._live_mic_stream()


# Instancia única compartida por toda la app
engine = RadioEngine()
