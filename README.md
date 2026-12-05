# Radio Digital Automatizada

Backend en Python (FastAPI + SQLite) para una radio online: playlists, anuncios
cada N canciones, conteo de reproducciones, interrupción en vivo y
geolocalización de oyentes. Es un proyecto base, en desarrollo.

## Requisitos
- Python 3.10+
- ffmpeg instalado

## Instalación y arranque
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
export RADIO_ADMIN_TOKEN="elige-una-clave-larga"
uvicorn app.main:app --port 8000
```
- Reproductor: http://localhost:8000/
- Documentación de la API: http://localhost:8000/docs

## Uso
Las rutas de administración exigen la cabecera `X-Admin-Token`.
```bash
AUTH="X-Admin-Token: $RADIO_ADMIN_TOKEN"
curl -H "$AUTH" -F "name=Mañanas" http://localhost:8000/playlists
curl -H "$AUTH" -F "file=@cancion.mp3" http://localhost:8000/playlists/1/tracks
curl -H "$AUTH" -X POST http://localhost:8000/playlists/1/activate
curl -H "$AUTH" -F "name=Clientes" http://localhost:8000/ads/catalogs
curl -H "$AUTH" -F "file=@anuncio.mp3" http://localhost:8000/ads/catalogs/1/ads
curl -H "$AUTH" -F "n=3" http://localhost:8000/settings/ad-frequency
curl -H "$AUTH" http://localhost:8000/ads/stats
curl -H "$AUTH" -X POST http://localhost:8000/control/interrupt-now
curl -H "$AUTH" -X POST http://localhost:8000/control/resume-auto
curl -H "$AUTH" http://localhost:8000/listeners
```

## Base de datos
SQLite, creada al arrancar: `playlists`, `tracks`, `ad_catalogs`, `ads`,
`ad_plays`, `settings`, `listener_sessions`.

## Limitaciones conocidas
- Cada oyente genera su propia reproducción aleatoria: no es una emisión compartida.
- El micrófono en vivo usa PulseAudio y no se ha probado con hardware.
- La geolocalización envía la IP del oyente a ip-api.com.
- No hay límite de tamaño para los archivos subidos.
- Falta un panel de administración visual.
