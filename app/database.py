"""
database.py
Capa de acceso a datos (SQLite) para la radio automatizada.
Guarda: playlists, canciones, anuncios, historial de reproducción de anuncios,
y conexiones de oyentes (para geolocalización).
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "db" / "radio.sqlite3"
DB_PATH.parent.mkdir(exist_ok=True)


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS tracks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
                filepath TEXT NOT NULL,
                title TEXT,
                position INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ad_catalogs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                catalog_id INTEGER NOT NULL REFERENCES ad_catalogs(id) ON DELETE CASCADE,
                filepath TEXT NOT NULL,
                title TEXT,
                active INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS ad_plays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ad_id INTEGER NOT NULL REFERENCES ads(id) ON DELETE CASCADE,
                played_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS listener_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip_address TEXT NOT NULL,
                country TEXT,
                city TEXT,
                lat REAL,
                lon REAL,
                connected_at TEXT DEFAULT (datetime('now')),
                disconnected_at TEXT
            );
            """
        )
        # Config por defecto: cada cuántas canciones suena un anuncio
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('ads_every_n_songs', '3')"
        )


# ---------- Playlists ----------
def create_playlist(name: str) -> int:
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO playlists (name) VALUES (?)", (name,))
        return cur.lastrowid


def add_track(playlist_id: int, filepath: str, title: str):
    with get_conn() as conn:
        pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM tracks WHERE playlist_id=?",
            (playlist_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO tracks (playlist_id, filepath, title, position) VALUES (?,?,?,?)",
            (playlist_id, filepath, title, pos),
        )


def get_playlist_tracks(playlist_id: int):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tracks WHERE playlist_id=? ORDER BY position", (playlist_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def list_playlists():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM playlists ORDER BY name").fetchall()
        return [dict(r) for r in rows]


# ---------- Anuncios ----------
def create_ad_catalog(name: str) -> int:
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO ad_catalogs (name) VALUES (?)", (name,))
        return cur.lastrowid


def add_ad(catalog_id: int, filepath: str, title: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO ads (catalog_id, filepath, title) VALUES (?,?,?)",
            (catalog_id, filepath, title),
        )


def get_active_ads():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM ads WHERE active=1").fetchall()
        return [dict(r) for r in rows]


def log_ad_play(ad_id: int):
    with get_conn() as conn:
        conn.execute("INSERT INTO ad_plays (ad_id) VALUES (?)", (ad_id,))


def get_ad_play_counts():
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ads.id, ads.title, COUNT(ad_plays.id) as plays
            FROM ads
            LEFT JOIN ad_plays ON ad_plays.ad_id = ads.id
            GROUP BY ads.id
            ORDER BY plays DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


# ---------- Settings ----------
def get_setting(key: str, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


# ---------- Oyentes ----------
def register_listener(ip: str, country: str, city: str, lat: float, lon: float) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO listener_sessions (ip_address, country, city, lat, lon) VALUES (?,?,?,?,?)",
            (ip, country, city, lat, lon),
        )
        return cur.lastrowid


def disconnect_listener(session_id: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE listener_sessions SET disconnected_at=datetime('now') WHERE id=?",
            (session_id,),
        )


def get_active_listeners():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM listener_sessions WHERE disconnected_at IS NULL"
        ).fetchall()
        return [dict(r) for r in rows]
