"""Sesión recordada en el llavero del sistema (libsecret), nunca en texto plano."""
import json
import os

_DISPONIBLE = False
_SCHEMA = None
try:
    import gi
    gi.require_version("Secret", "1")
    from gi.repository import Secret
    _SCHEMA = Secret.Schema.new(
        "tv.arestv.Sesion",
        Secret.SchemaFlags.NONE,
        {"app": Secret.SchemaAttributeType.STRING},
    )
    _DISPONIBLE = True
except (ImportError, ValueError, AttributeError):
    Secret = None


def disponible():
    return _DISPONIBLE and not os.getenv("ARESTV_NO_KEYRING")


def guardar(servidor, usuario, clave):
    if not disponible():
        return False
    try:
        datos = json.dumps({"servidor": servidor, "usuario": usuario, "clave": clave})
        return bool(Secret.password_store_sync(
            _SCHEMA, {"app": "arestv"}, Secret.COLLECTION_DEFAULT,
            "AresTV · sesión del proveedor", datos, None,
        ))
    except Exception:
        return False


def cargar():
    if not disponible():
        return None
    try:
        datos = Secret.password_lookup_sync(_SCHEMA, {"app": "arestv"}, None)
        if not datos:
            return None
        valor = json.loads(datos)
        if not isinstance(valor, dict):
            return None
        if not all(valor.get(campo) for campo in ("servidor", "usuario", "clave")):
            return None
        return valor
    except Exception:
        return None


def borrar():
    if not disponible():
        return False
    try:
        return bool(Secret.password_clear_sync(_SCHEMA, {"app": "arestv"}, None))
    except Exception:
        return False
