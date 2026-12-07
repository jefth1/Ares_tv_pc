# AresTV PC

Cliente de escritorio GTK 3 para proveedores IPTV (Xtream Codes), con reproductor integrado basado en mpv.

**Estado: primera versión Beta (v0.1.0-beta)**. Probado en Linux (GTK 3.24, Python 3, X11/XWayland). Windows aún sin probar.

## Características

- Conexión a tu cuenta Xtream por HTTPS o importando el proveedor activo de Hypnotix en Linux.
- Vistas de Inicio (destacados, continuar viendo), TV en vivo, Películas, Series y Mi cuenta.
- Búsqueda en todo el catálogo (Ctrl K), filtros por categoría o Mi lista, orden y paginación.
- Fichas de película y serie, con selector de temporada y episodios.
- Reproductor integrado con mpv (X11), controles propios: pausa, seek, volumen, pistas de audio/subtítulos y pantalla completa.
- Favoritos y progreso de reproducción guardados por cuenta en tu equipo.
- Estado y vencimiento de la cuenta consultados al proveedor.
- Caché de catálogo en disco y carátulas con descarga acotada.

## Requisitos

- Python 3
- PyGObject (GTK 3)
- pycairo
- requests
- mpv

En Linux suele bastar:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 python3-cairo python3-requests mpv
```

En Windows: Python 3, PyGObject, GTK 3, pycairo y requests en el mismo entorno, y mpv disponible. `Abrir AresTV.cmd` reconoce MSYS2 UCRT64.

## Uso

```bash
python3 reproductor.py
# o, para importar el proveedor activo de Hypnotix:
python3 reproductor.py --hypnotix
```

Conecta tu cuenta desde **Mi cuenta** o importa la de Hypnotix. También acepta `--no-keyring` (o `ARESTV_NO_KEYRING=1`) para no guardar la sesión en el llavero.

## Estructura

| Archivo | Contenido |
| --- | --- |
| `reproductor.py` | Ventana principal, navegación, caché, hilos y arranque |
| `vistas.py` | Inicio, catálogos, filtros y búsqueda |
| `detalle.py` | Fichas de película/serie y lista de episodios |
| `cuenta.py` | Acceso, sesión y estado de la cuenta |
| `player.py` | Reproductor integrado y controles |
| `componentes.py` | Componentes de interfaz reutilizables |
| `interfaz.css` | Sistema de diseño y estilos |
| `servicio.py` | Cliente Xtream, EPG y cuenta de Hypnotix |
| `mpv.py` | Control de mpv por IPC JSON |
| `sesion.py` | Llavero (libsecret) |
| `carteles.py` | Carátulas y fondos con caché |
| `util.py` / `comun.py` | Utilidades y constantes compartidas |

## Privacidad

AresTV no incluye ningún proveedor ni credenciales: se conecta únicamente a la cuenta que configures. Las claves se guardan en el llavero del sistema (o no se guardan con `--no-keyring`), y el progreso/favoritos en el directorio de datos del usuario, sin URLs de streaming ni credenciales.
