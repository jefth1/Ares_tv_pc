"""Cliente Xtream Codes: cuenta, catálogo, EPG y direcciones de reproducción."""
from datetime import datetime
from urllib.parse import quote, urlsplit
import base64
import re
import time
import requests


def cuenta_hypnotix():
    from gi.repository import Gio
    schemas = Gio.SettingsSchemaSource.get_default()
    if not schemas or not schemas.lookup("org.x.hypnotix", True):
        raise ValueError("Hypnotix no está configurado en este equipo.")
    settings = Gio.Settings.new("org.x.hypnotix")
    active = settings.get_string("active-provider")
    providers = [v.split(":::") for v in settings.get_strv("providers")]
    providers = [v for v in providers if len(v) == 6 and v[1] == "xtream"]
    selected = next((v for v in providers if v[0] == active), None)
    if not selected and len(providers) == 1:
        selected = providers[0]
    if not selected:
        raise ValueError("Selecciona un proveedor Xtream en Hypnotix.")
    return selected[2:5]


class Servicio:
    def __init__(self, servidor, usuario, clave):
        self.base = str(servidor or "").strip().rstrip("/")
        url = urlsplit(self.base)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.query or url.fragment):
            raise ValueError("Introduce una dirección HTTPS válida, sin usuario ni contraseña.")
        if not usuario or not clave:
            raise ValueError("Introduce el usuario y la contraseña.")
        self.usuario = str(usuario).strip()
        self.clave = str(clave)

    @property
    def host(self):
        return urlsplit(self.base).netloc

    def pedir(self, accion=None, **opciones):
        params = dict(username=self.usuario, password=self.clave, **opciones)
        if accion:
            params["action"] = accion
        ultimo = None
        for intento in range(2):
            try:
                respuesta = requests.get(
                    self.base + "/player_api.php", params=params,
                    timeout=(8, 40), allow_redirects=False,
                    headers={"User-Agent": "AresTV/1.0"},
                )
                if respuesta.status_code in (401, 403):
                    raise ValueError("Acceso rechazado. Revisa tu cuenta.")
                if respuesta.status_code != 200:
                    raise ValueError(f"El servidor respondió con el código {respuesta.status_code}.")
                return respuesta.json()
            except requests.exceptions.JSONDecodeError:
                raise ValueError("El proveedor envió una respuesta ilegible.") from None
            except requests.RequestException as error:
                ultimo = error
                if intento == 0:
                    time.sleep(0.5)
        raise ValueError("No se pudo contactar con el servidor.") from ultimo

    def cuenta(self):
        cuerpo = self.pedir()
        info = cuerpo.get("user_info", {}) if isinstance(cuerpo, dict) else {}
        if not isinstance(info, dict) or str(info.get("auth")) != "1":
            raise ValueError("El proveedor no autorizó esta cuenta.")
        return info

    def direccion(self, tipo, ident, ext):
        if tipo not in ("live", "movie", "series"):
            raise ValueError("Tipo de contenido no válido.")
        if not str(ident).isdecimal():
            raise ValueError("El proveedor no indicó un identificador reproducible.")
        if not re.fullmatch(r"[a-zA-Z0-9]{1,8}", str(ext or "")):
            raise ValueError("El proveedor no indicó un formato reproducible.")
        return "/".join([
            self.base, tipo, quote(self.usuario, safe=""),
            quote(self.clave, safe=""), f"{ident}.{ext}",
        ])


def _texto_epg(valor):
    """Los proveedores suelen enviar el título en base64; a veces en texto plano."""
    raw = str(valor or "").strip()
    if not raw:
        return ""
    try:
        data = base64.b64decode(raw, validate=True)
        texto = data.decode("utf-8").strip()
        if texto and all(c.isprintable() or c in "\n\t" for c in texto):
            return texto
    except (ValueError, UnicodeError):
        pass
    return raw


def programa_actual(listings, ahora=None):
    """Devuelve (programa en emisión, siguiente programa) de una lista EPG."""
    ahora = time.time() if ahora is None else ahora
    items = []
    for item in listings or []:
        if not isinstance(item, dict):
            continue
        try:
            inicio = int(item.get("start_timestamp") or 0)
            fin = int(item.get("stop_timestamp") or 0)
        except (TypeError, ValueError):
            continue
        if inicio <= 0 or fin <= inicio:
            continue
        items.append({
            "title": _texto_epg(item.get("title")),
            "description": _texto_epg(item.get("description")),
            "start": inicio,
            "end": fin,
            "now": bool(item.get("now_playing")),
        })
    items.sort(key=lambda x: x["start"])
    actual = next((x for x in items if x["start"] <= ahora < x["end"]), None)
    if actual is None:
        actual = next((x for x in items if x["now"] and x["start"] <= ahora), None)
    siguiente = next((x for x in items if x["start"] > ahora), None)
    for programa in (actual, siguiente):
        if programa:
            programa["progress"] = max(0.0, min(1.0, (ahora - programa["start"]) /
                                                 max(1, programa["end"] - programa["start"])))
    return actual, siguiente


def resumen(info):
    estado = str(info.get("status") or "Desconocido")
    estado = {"Active": "Activa", "Expired": "Vencida", "Disabled": "Desactivada",
              "Banned": "Bloqueada", "Trial": "De prueba"}.get(estado, estado)
    try:
        marca = int(info["exp_date"])
        if marca <= 0:
            raise ValueError()
        vence = datetime.fromtimestamp(marca).astimezone()
        hoy = datetime.now().astimezone()
        dias = (vence.date() - hoy.date()).days
        plazo = ("Ya venció" if vence <= hoy else "Vence hoy" if dias == 0
                 else "Queda 1 día" if dias == 1 else f"Quedan {dias} días")
        return f"{estado}   ·   Vencimiento {vence:%d/%m/%Y %H:%M}   ·   {plazo}"
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return estado + "   ·   El proveedor no indicó fecha de vencimiento."
