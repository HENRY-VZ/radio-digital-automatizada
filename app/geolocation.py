"""
geolocation.py
Resuelve país/ciudad/coordenadas a partir de la IP de cada oyente conectado,
usando la API gratuita ip-api.com (45 solicitudes/minuto en el plan free;
para producción con mucho tráfico, cachear resultados por IP o usar
MaxMind GeoLite2 local).
"""
import requests

_cache: dict[str, dict] = {}


def locate_ip(ip: str) -> dict:
    if ip in _cache:
        return _cache[ip]

    # IPs locales/de pruebas no son geolocalizables
    if ip in ("127.0.0.1", "localhost") or ip.startswith("192.168.") or ip.startswith("10."):
        result = {"country": "Local", "city": "Local", "lat": 0.0, "lon": 0.0}
        _cache[ip] = result
        return result

    try:
        resp = requests.get(f"http://ip-api.com/json/{ip}", timeout=3)
        data = resp.json()
        if data.get("status") == "success":
            result = {
                "country": data.get("country"),
                "city": data.get("city"),
                "lat": data.get("lat"),
                "lon": data.get("lon"),
            }
        else:
            result = {"country": "Desconocido", "city": "Desconocido", "lat": None, "lon": None}
    except Exception:
        result = {"country": "Error", "city": "Error", "lat": None, "lon": None}

    _cache[ip] = result
    return result
