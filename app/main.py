"""
main.py
Servidor principal de la radio digital automatizada.

Expone:
- GET  /stream                  -> el audio en vivo (para el reproductor del oyente)
- POST /playlists                -> crear playlist
- POST /playlists/{id}/tracks     -> agregar canción a una playlist
- POST /playlists/{id}/activate   -> poner una playlist como la que suena
- POST /ads/catalogs               -> crear catálogo de anuncios
- POST /ads/catalogs/{id}/ads      -> agregar anuncio a un catálogo
- GET  /ads/stats                  -> conteo de reproducciones por anuncio
- POST /control/interrupt-now      -> operador toma el aire YA
- POST /control/interrupt-after-song -> operador programa tomar el aire tras la canción actual
- POST /control/resume-auto        -> volver a modo automático
- GET  /status                     -> estado actual del motor
- GET  /listeners                  -> oyentes activos con geolocalización
- GET  /                           -> reproductor web simple

Las rutas de administración exigen la cabecera X-Admin-Token.
"""
import os
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import database as db
from .radio_engine import engine
from .geolocation import locate_ip

app = FastAPI(title="Radio Digital Automatizada")

BASE_DIR = Path(__file__).parent
db.init_db()
engine.load_settings()
(BASE_DIR / "audio").mkdir(exist_ok=True)
(BASE_DIR / "ads").mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


# ---------------- Seguridad ----------------

def require_admin(x_admin_token: str = Header("")):
    """Compara la cabecera con la variable de entorno RADIO_ADMIN_TOKEN."""
    expected = os.environ.get("RADIO_ADMIN_TOKEN", "")
    if not expected or not secrets.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="No autorizado")


ADMIN = [Depends(require_admin)]


def safe_destination(folder: str, owner_id: int, filename: str) -> Path:
    """Descarta cualquier ruta incluida en el nombre y limita las extensiones."""
    name = Path((filename or "").replace("\\", "/")).name
    if Path(name).suffix.lower() not in {".mp3", ".wav", ".ogg", ".flac", ".m4a"}:
        raise HTTPException(status_code=400, detail="Formato de audio no permitido")
    return BASE_DIR / folder / f"{owner_id}_{name}"


# ---------------- Reproductor web ----------------

@app.get("/", response_class=HTMLResponse)
def player_page():
    return (BASE_DIR / "static" / "player.html").read_text(encoding="utf-8")


# ---------------- Streaming de audio ----------------

@app.get("/stream")
async def stream(request: Request):
    client_ip = request.client.host
    geo = locate_ip(client_ip)
    session_id = db.register_listener(
        client_ip, geo["country"], geo["city"], geo.get("lat"), geo.get("lon")
    )

    def audio_and_cleanup():
        try:
            yield from engine.audio_stream()
        finally:
            db.disconnect_listener(session_id)

    return StreamingResponse(audio_and_cleanup(), media_type="audio/mpeg")


# ---------------- Playlists ----------------

@app.post("/playlists", dependencies=ADMIN)
def create_playlist(name: str = Form(...)):
    playlist_id = db.create_playlist(name)
    return {"id": playlist_id, "name": name}


@app.get("/playlists", dependencies=ADMIN)
def list_playlists():
    return db.list_playlists()


@app.post("/playlists/{playlist_id}/tracks", dependencies=ADMIN)
async def upload_track(playlist_id: int, file: UploadFile = File(...)):
    dest = safe_destination("audio", playlist_id, file.filename)
    dest.write_bytes(await file.read())
    db.add_track(playlist_id, str(dest), file.filename)
    return {"status": "ok", "filepath": str(dest)}


@app.post("/playlists/{playlist_id}/activate", dependencies=ADMIN)
def activate_playlist(playlist_id: int):
    engine.set_playlist(playlist_id)
    return {"status": "playlist activada", "playlist_id": playlist_id}


# ---------------- Anuncios ----------------

@app.post("/ads/catalogs", dependencies=ADMIN)
def create_ad_catalog(name: str = Form(...)):
    catalog_id = db.create_ad_catalog(name)
    return {"id": catalog_id, "name": name}


@app.post("/ads/catalogs/{catalog_id}/ads", dependencies=ADMIN)
async def upload_ad(catalog_id: int, file: UploadFile = File(...)):
    dest = safe_destination("ads", catalog_id, file.filename)
    dest.write_bytes(await file.read())
    db.add_ad(catalog_id, str(dest), file.filename)
    return {"status": "ok", "filepath": str(dest)}


@app.get("/ads/stats", dependencies=ADMIN)
def ad_stats():
    return db.get_ad_play_counts()


@app.post("/settings/ad-frequency", dependencies=ADMIN)
def set_ad_frequency(n: int = Form(...)):
    engine.set_ad_frequency(n)
    return {"status": "ok", "ads_every_n_songs": n}


# ---------------- Control en vivo ----------------

@app.post("/control/interrupt-now", dependencies=ADMIN)
def interrupt_now():
    engine.interrupt_now()
    return {"status": "al aire inmediatamente"}


@app.post("/control/interrupt-after-song", dependencies=ADMIN)
def interrupt_after_song(intro_ad_path: str = Form(None)):
    if intro_ad_path:
        path = Path(intro_ad_path).resolve()
        if not path.is_relative_to((BASE_DIR / "ads").resolve()) or not path.is_file():
            raise HTTPException(status_code=400, detail="El intro debe ser un anuncio subido")
        intro_ad_path = str(path)
    engine.interrupt_after_current_song(intro_ad_path)
    return {"status": "programado: al aire despues de la cancion actual"}


@app.post("/control/resume-auto", dependencies=ADMIN)
def resume_auto():
    engine.return_to_auto()
    return {"status": "modo automatico reanudado"}


@app.get("/status")
def status():
    return engine.get_status()


# ---------------- Oyentes ----------------

@app.get("/listeners", dependencies=ADMIN)
def listeners():
    return db.get_active_listeners()
