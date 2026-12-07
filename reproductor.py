#!/usr/bin/env python3
"""AresTV · cliente Xtream con reproductor mpv integrado."""
import os
import sys

# mpv se incrusta en una superficie X11; en Wayland se usa XWayland.
if os.name == "posix" and os.getenv("DISPLAY"):
    os.environ.setdefault("GDK_BACKEND", "x11")

import gzip
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Thread

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, GdkPixbuf, Pango

from servicio import Servicio, cuenta_hypnotix
from util import clave, normalizar, VERSION_CACHE
from componentes import (caja, meter, etiqueta, boton, boton_icono, icono,
                         separador, avatar)
import sesion
from comun import ROOT, ART, TABS, FEATURE, CACHE_TTL, PAGINA
from vistas import VistasMixin
from detalle import DetalleMixin
from cuenta import CuentaMixin
from player import PlayerMixin


class Ventana(VistasMixin, DetalleMixin, CuentaMixin, PlayerMixin, Gtk.Window):
    def __init__(self, auto_hypnotix=False):
        super().__init__(title="AresTV")
        self.set_default_size(1280, 840)
        self.set_size_request(1024, 640)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_from_file(str(ROOT / "arte" / "marca.png"))

        self._cargar_css()
        self.api = None
        self.info = {}
        self._clave_actual = None
        self._conectando = False
        self.rows = {}
        self.groups = {}
        self.catalogo_cargado = False
        self.catalogo_cargando = False
        self.catalogo_error = None
        self.catalogo_ts = 0
        self._catalogo_callbacks = []
        self.statefile = None
        self.state = {"favoritos": [], "progreso": {}, "volumen": 100}
        self.ticket = 0
        self.tab_actual = None
        self._tab_anterior = "Inicio"
        self.series_cache = {}
        self.movie_cache = {}
        self.epg_cache = {}
        self.filtros = {}
        self._serie_zona = None
        self._detalle_actual = None
        self._grid_ctx = None
        self._scroll = None
        self._ignorar_busqueda = False
        self._search_timer = None
        self._toast_timer = None

        self.catalog_pool = ThreadPoolExecutor(max_workers=6)
        self.epg_pool = ThreadPoolExecutor(max_workers=6)
        self.info_pool = ThreadPoolExecutor(max_workers=4)

        self.player = None
        self._en_reproductor = False
        self._player_ctx = None
        self._volver_reproductor = None
        self._tick_id = None
        self._hide_id = None
        self._next_id = None
        self._ultimo_guardado = 0
        self._pausado = False
        self._arrastrando = False
        self._siguiente = None
        self._wid_mpv = None
        self._fin_pendiente = False
        self._error_visible = False
        self._cursor_oculto = False
        self._pantalla_menu = False
        self._controles_visibles = True
        self._sobre_controles = False
        self._ultimo_puntero = None
        self._ultima_actividad = 0

        self.headerbar = self._construir_header()
        self.set_titlebar(self.headerbar)
        self._construir_shell()
        self.connect("destroy", self._cerrar)
        self.connect("key-press-event", self._tecla)
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("motion-notify-event", self._movimiento_reproductor)
        self.connect("window-state-event", self._estado_ventana)
        self.show_all()
        try:
            import signal
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self._captura)
        except Exception:  # noqa: BLE001
            pass
        GLib.idle_add(self._arrancar, auto_hypnotix)

    def _ajustar_tamano(self):
        self.resize(1280, 840)
        return False

    def _captura(self):
        try:
            ventana = self.get_window()
            if ventana is not None:
                ancho, alto = ventana.get_width(), ventana.get_height()
                pix = Gdk.pixbuf_get_from_window(ventana, 0, 0, ancho, alto)
                if pix is not None:
                    pix.savev("/tmp/opencode/ventana.png", "png", [], [])
        except Exception:  # noqa: BLE001
            pass
        return True

    # ------------------------------------------------------------------ arranque
    def _cargar_css(self):
        proveedor = Gtk.CssProvider()
        try:
            css = (ROOT / "interfaz.css").read_text(encoding="utf-8")
            proveedor.load_from_data(css.encode("utf-8"))
        except GLib.Error as error:
            print("AresTV: error de CSS:", error, file=sys.stderr)
            return
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), proveedor,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _construir_header(self):
        barra = Gtk.HeaderBar()
        barra.set_show_close_button(True)
        barra.set_title("")
        # GtkWindow copia su título al HeaderBar (p. ej. el de la película al
        # reproducir): un título propio vacío evita que tape las pestañas.
        barra.set_custom_title(Gtk.Box())
        barra.get_style_context().add_class("app-header")

        marca = caja(False, 10)
        marca.set_margin_end(18)
        logo = GdkPixbuf.Pixbuf.new_from_file_at_scale(
            str(ROOT / "arte" / "marca.png"), 28, 28, True)
        marca.pack_start(Gtk.Image.new_from_pixbuf(logo), False, False, 0)
        etiqueta(marca, "AresTV", "brand")
        barra.pack_start(marca)

        self._nav_box = caja(False, 2)
        self._nav_buttons = {}
        for titulo in ["Inicio", *TABS, "Mi cuenta"]:
            boton_nav = boton(self._nav_box, titulo, lambda t=titulo: self.go(t), "nav")
            self._nav_buttons[titulo] = boton_nav
        barra.pack_start(self._nav_box)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Buscar en AresTV…")
        self.search.set_width_chars(22)
        self.search.set_size_request(260, -1)
        self.search.get_style_context().add_class("search")
        self.search.connect("changed", self._buscar_tecleado)
        self.search.connect("activate", lambda e: self._lanzar_busqueda(e.get_text().strip()))
        self.search.connect("stop-search", lambda e: self._limpiar_busqueda())
        barra.pack_end(self.search)

        self._btn_pantalla_menu = Gtk.Button()
        self._btn_pantalla_menu.set_relief(Gtk.ReliefStyle.NONE)
        self._btn_pantalla_menu.get_style_context().add_class("icon")
        self._btn_pantalla_menu.add(icono("view-fullscreen-symbolic", 16))
        self._btn_pantalla_menu.set_tooltip_text("Pantalla completa (F11)")
        self._btn_pantalla_menu.set_valign(Gtk.Align.CENTER)
        self._btn_pantalla_menu.connect("clicked", lambda _w: self._alternar_pantalla_menu())
        barra.pack_end(self._btn_pantalla_menu)

        self._avatar_btn = Gtk.Button()
        self._avatar_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._avatar_btn.get_style_context().add_class("avatar")
        self._avatar_label = Gtk.Label(label="?")
        self._avatar_label.set_xalign(0.5)
        self._avatar_label.set_yalign(0.5)
        self._avatar_btn.add(self._avatar_label)
        self._avatar_btn.set_tooltip_text("Mi cuenta")
        self._avatar_btn.connect("clicked", lambda _w: self.go("Mi cuenta"))
        barra.pack_end(self._avatar_btn)
        # Piezas que se mueven a la barra interna en pantalla completa,
        # en el orden en que se empaquetan (inicio y final).
        self._header_inicio = [marca, self._nav_box]
        self._header_fin = [self.search, self._btn_pantalla_menu, self._avatar_btn]
        return barra

    def _construir_shell(self):
        raiz = caja(True, 0, "app-root")
        # GTK oculta la barra de título en pantalla completa: esta barra
        # interna recibe sus piezas mientras el menú está a pantalla completa.
        self._header_fs = Gtk.HeaderBar()
        self._header_fs.get_style_context().add_class("app-header")
        self._header_fs.set_no_show_all(True)
        raiz.pack_start(self._header_fs, False, False, 0)
        self.overlay = Gtk.Overlay()
        self.content = caja(True, 0)
        self.overlay.add(self.content)
        raiz.pack_start(self.overlay, True, True, 0)
        self.add(raiz)

        alineacion = caja(False, 0)
        alineacion.set_halign(Gtk.Align.CENTER)
        alineacion.set_valign(Gtk.Align.END)
        alineacion.set_margin_bottom(26)
        self._toast_revealer = Gtk.Revealer()
        self._toast_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self._toast_revealer.set_transition_duration(180)
        self._toast_box = caja(False, 9, "toast")
        self._toast_revealer.add(self._toast_box)
        alineacion.add(self._toast_revealer)
        self.overlay.add_overlay(alineacion)
        self.overlay.set_overlay_pass_through(alineacion, True)

    def _arrancar(self, auto_hypnotix):
        if auto_hypnotix:
            self._auto_hypnotix()
        else:
            self._intentar_sesion()
        return False

    def _vista_conexion(self, mensaje):
        caja_pagina = self._pagina_sin_scroll()
        centro = caja(True, 12)
        centro.set_halign(Gtk.Align.CENTER)
        centro.set_valign(Gtk.Align.CENTER)
        try:
            logo = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(ROOT / "arte" / "marca.png"), 64, 64, True)
            centro.pack_start(Gtk.Image.new_from_pixbuf(logo), False, False, 0)
        except GLib.Error:
            pass
        etiqueta(centro, "AresTV", "title", xalign=0.5)
        spinner = Gtk.Spinner()
        spinner.set_size_request(26, 26)
        spinner.start()
        centro.pack_start(spinner, False, False, 0)
        etiqueta(centro, mensaje, "muted", xalign=0.5)
        meter(caja_pagina, centro, True)
        self.show_all()

    def _auto_hypnotix(self):
        self._vista_conexion("Conectando con tu proveedor de Hypnotix…")

        def trabajo():
            return cuenta_hypnotix()

        def listo(credenciales):
            self._conectar(*credenciales, recordar=True, silencioso=True)

        def fallo(mensaje):
            self.account(error=mensaje)

        self._hilo(trabajo, listo, fallo)

    def _intentar_sesion(self):
        if not sesion.disponible():
            self.account()
            return
        self._vista_conexion("Recuperando tu sesión…")

        def listo(datos):
            if not datos:
                self.account()
                return
            self._conectar(datos["servidor"], datos["usuario"], datos["clave"],
                           recordar=True, silencioso=True)

        self._hilo(sesion.cargar, listo, lambda _m: self.account())

    def _conectar(self, servidor, usuario, clave_acceso, recordar=True, silencioso=False):
        if self._conectando:
            return
        try:
            Servicio(servidor, usuario, clave_acceso)
        except ValueError as error:
            self._fallo_conexion(str(error), silencioso)
            return
        self._conectando = True
        if not silencioso:
            self._cargando_login(True)

        def trabajo():
            api = Servicio(servidor, usuario, clave_acceso)
            info = api.cuenta()
            return api, info

        def listo(resultado):
            self._login_ok(resultado[0], resultado[1], clave_acceso, recordar)

        def fallo(mensaje):
            self._fallo_conexion(mensaje, silencioso)

        hilo = Thread(target=self._ejecutar, args=(trabajo, listo, fallo), daemon=True)
        hilo.start()

    @staticmethod
    def _ejecutar(trabajo, listo, fallo):
        try:
            resultado = trabajo()
        except Exception as error:  # noqa: BLE001
            mensaje = str(error) if isinstance(error, ValueError) else "No se pudo conectar con el proveedor."
            GLib.idle_add(fallo, mensaje)
        else:
            GLib.idle_add(listo, resultado)

    def _login_ok(self, api, info, clave_acceso, recordar):
        self._conectando = False
        self.api = api
        self.info = info
        self._clave_actual = clave_acceso
        ident = self._identidad()
        self.statefile = Path(GLib.get_user_data_dir()) / "arestv" / (ident + ".json")
        self._cargar_estado()
        if recordar:
            if not sesion.guardar(api.base, api.usuario, clave_acceso):
                self._notificar("El llavero no está disponible; la sesión no se guardará.", "info")
        else:
            sesion.borrar()
        self.catalogo_cargado = False
        self.catalogo_error = None
        self.catalogo_ts = 0
        self.rows = {}
        self.groups = {}
        self.series_cache.clear()
        self.movie_cache.clear()
        self._actualizar_chrome()
        self.go("Inicio")
        self._notificar("Sesión iniciada", "check")
        vista = os.getenv("ARESTV_VIEW")
        if vista:
            self._asegurar_catalogo(
                callback=lambda: self._aplicar_vista_prueba(vista))

    def _fallo_conexion(self, mensaje, silencioso):
        self._conectando = False
        if not silencioso:
            self._cargando_login(False)
            if self.tab_actual == "Mi cuenta":
                self._mostrar_error_login(mensaje)
                return
        self.account(error=mensaje)

    def _aplicar_vista_prueba(self, vista):
        """Atajo interno para capturas y pruebas: ARESTV_VIEW=live|movie|..."""
        try:
            if vista in ("live", "movie", "series"):
                self.go({"live": "TV en vivo", "movie": "Películas",
                         "series": "Series"}[vista])
            elif vista == "account":
                self.go("Mi cuenta")
            elif vista.startswith("search:"):
                self.results(vista.split(":", 1)[1])
            elif vista.startswith("detail:"):
                _, kind, ident = vista.split(":", 2)
                campo = "series_id" if kind == "series" else "stream_id"
                row = next((r for r in self.rows.get(kind, [])
                            if str(r.get(campo)) == str(ident)), None)
                if row:
                    self.detail(kind, row)
            elif vista.startswith("play:"):
                _, kind, ident = vista.split(":", 2)
                campo = "series_id" if kind == "series" else "stream_id"
                row = next((r for r in self.rows.get(kind, [])
                            if str(r.get(campo)) == str(ident)), None)
                if row:
                    self._reproducir(kind, row, resume=False, start=0,
                                     volver=lambda: self.go("Inicio"))
        except Exception as error:  # noqa: BLE001
            print("ARESTV_VIEW:", error, file=sys.stderr, flush=True)

    # ------------------------------------------------------------------ identidad
    def _identidad(self):
        return hashlib.sha256((self.api.base + "\n" + self.api.usuario).encode()).hexdigest()

    def _cachefile(self):
        return Path(GLib.get_user_cache_dir()) / "arestv" / (self._identidad() + "-catalogo.json.gz")

    def _cargar_estado(self):
        self.state = {"favoritos": [], "progreso": {}, "volumen": 100}
        try:
            datos = json.loads(self.statefile.read_text(encoding="utf-8"))
            if isinstance(datos, dict):
                self.state["favoritos"] = [str(x) for x in datos.get("favoritos") or []]
                progreso = datos.get("progreso")
                self.state["progreso"] = progreso if isinstance(progreso, dict) else {}
                try:
                    self.state["volumen"] = max(0, min(130, int(datos.get("volumen", 100))))
                except (TypeError, ValueError):
                    self.state["volumen"] = 100
        except (OSError, ValueError):
            pass

    def _guardar_estado(self):
        if not self.statefile:
            return
        try:
            self.statefile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporal = self.statefile.with_suffix(".tmp")
            temporal.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            temporal.replace(self.statefile)
        except OSError:
            pass

    # ------------------------------------------------------------------ catálogo
    def _asegurar_catalogo(self, callback=None, force=False):
        if callback:
            self._catalogo_callbacks.append(callback)
        if self.catalogo_cargado and not force:
            self._flush_catalogo()
            return
        if self.catalogo_cargando:
            return
        if not force:
            cache = self._leer_cache()
            if cache:
                self.rows, self.groups, self.catalogo_ts = cache
                self.catalogo_cargado = True
                self.catalogo_error = None
                if self._catalogo_callbacks:
                    self._flush_catalogo()
                else:
                    self._refresco_pendiente = True
                    GLib.idle_add(self._refrescar_pendiente)
                return
        self.catalogo_cargando = True
        self.catalogo_error = None
        api = self.api

        def trabajo():
            acciones = {
                "live": "get_live_streams",
                "movie": "get_vod_streams",
                "series": "get_series",
            }
            categorias = {
                "live": "get_live_categories",
                "movie": "get_vod_categories",
                "series": "get_series_categories",
            }
            with ThreadPoolExecutor(max_workers=6) as pool:
                futuros = {k: pool.submit(api.pedir, accion) for k, accion in acciones.items()}
                futuros_cat = {k: pool.submit(api.pedir, accion) for k, accion in categorias.items()}
                filas = {}
                for kind, futuro in futuros.items():
                    datos = futuro.result()
                    if not isinstance(datos, list):
                        raise ValueError("El proveedor no entregó el catálogo completo.")
                    filas[kind] = [r for r in datos
                                   if isinstance(r, dict) and str(r.get("name") or "").strip()]
                grupos = {}
                for kind, futuro in futuros_cat.items():
                    try:
                        datos = futuro.result()
                        grupos[kind] = {
                            str(c["category_id"]): str(c["category_name"])
                            for c in datos
                            if isinstance(c, dict) and c.get("category_id") is not None
                        }
                    except Exception:  # noqa: BLE001
                        grupos[kind] = {}
            return filas, grupos

        def listo(resultado):
            self._catalogo_ok(resultado[0], resultado[1])

        def fallo(mensaje):
            self._catalogo_fallo(mensaje)

        hilo = Thread(target=self._ejecutar, args=(trabajo, listo, fallo), daemon=True)
        hilo.start()

    def _flush_catalogo(self):
        callbacks = self._catalogo_callbacks
        self._catalogo_callbacks = []
        self._refresco_pendiente = False
        for callback in callbacks:
            try:
                callback()
            except Exception:  # noqa: BLE001
                pass

    def _refrescar_pendiente(self):
        if not getattr(self, "_refresco_pendiente", False):
            return False
        self._refresco_pendiente = False
        self._refrescar_vista()
        return False

    def _catalogo_ok(self, filas, grupos):
        self.rows = filas
        self.groups = grupos
        self.catalogo_cargado = True
        self.catalogo_cargando = False
        self.catalogo_error = None
        self.catalogo_ts = time.time()
        self._guardar_cache()
        tenia_callback = bool(self._catalogo_callbacks)
        self._flush_catalogo()
        if not tenia_callback:
            self._refrescar_vista()

    def _catalogo_fallo(self, mensaje):
        self.catalogo_cargando = False
        self.catalogo_error = mensaje
        tenia_callback = bool(self._catalogo_callbacks)
        self._flush_catalogo()
        if not tenia_callback:
            self._refrescar_vista()
        self._notificar("No se pudo cargar el catálogo", "error")
        self._refrescar_vista()

    def _leer_cache(self):
        try:
            with gzip.open(self._cachefile(), "rt", encoding="utf-8") as archivo:
                datos = json.load(archivo)
        except (OSError, ValueError, EOFError):
            return None
        if not isinstance(datos, dict) or datos.get("version") != VERSION_CACHE:
            return None
        try:
            edad = time.time() - float(datos.get("ts") or 0)
        except (TypeError, ValueError):
            return None
        if edad < 0 or edad > CACHE_TTL:
            return None
        filas = datos.get("rows")
        grupos = datos.get("groups")
        if not isinstance(filas, dict) or not isinstance(grupos, dict):
            return None
        if not all(isinstance(filas.get(k), list) for k in ("live", "movie", "series")):
            return None
        return filas, grupos, float(datos.get("ts") or 0)

    def _guardar_cache(self):
        try:
            ruta = self._cachefile()
            ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporal = ruta.with_suffix(".tmp")
            with gzip.open(temporal, "wt", encoding="utf-8") as archivo:
                json.dump({"version": VERSION_CACHE, "ts": self.catalogo_ts,
                           "rows": self.rows, "groups": self.groups}, archivo,
                          ensure_ascii=False)
            temporal.replace(ruta)
        except (OSError, ValueError, TypeError):
            pass

    def _recargar_catalogo(self):
        self.catalogo_cargado = False
        self.catalogo_error = None
        self.catalogo_ts = 0
        self.series_cache.clear()
        self.movie_cache.clear()
        try:
            self._cachefile().unlink()
        except OSError:
            pass
        self._notificar("Actualizando catálogo…", "info")
        self._asegurar_catalogo(force=True,
                                callback=lambda: self._notificar("Catálogo actualizado", "check"))
        self._refrescar_vista()

    def _refrescar_vista(self):
        if self._en_reproductor or not self.api or self._detalle_actual:
            return
        tab = self.tab_actual
        if tab == "Buscar":
            self.results(self.search.get_text().strip())
        elif tab == "Mi cuenta":
            self.account()
        elif tab == "Inicio":
            self.home()
        elif tab in TABS:
            self.library(tab)

    # ------------------------------------------------------------------ navegación
    def go(self, tab):
        if not self.api:
            self.account()
            return
        if self.tab_actual and self.tab_actual != "Buscar":
            self._tab_anterior = self.tab_actual
        if tab != "Buscar":
            self._cancelar_busqueda()
            if self.search.get_text():
                self._ignorar_busqueda = True
                self.search.set_text("")
                self._ignorar_busqueda = False
        self.tab_actual = tab
        self._actualizar_nav(tab)
        if tab == "Inicio":
            self.home()
        elif tab in TABS:
            self.library(tab)
        elif tab == "Mi cuenta":
            self.account()
        else:
            self.home()

    def _actualizar_nav(self, tab):
        for nombre, widget in self._nav_buttons.items():
            contexto = widget.get_style_context()
            if nombre == tab:
                contexto.add_class("active")
            else:
                contexto.remove_class("active")

    def _actualizar_chrome(self):
        conectado = self.api is not None
        self._nav_box.set_visible(conectado)
        self.search.set_visible(conectado)
        self._avatar_btn.set_visible(conectado)
        if conectado:
            inicial = (str(self.api.usuario).strip()[:1] or "?").upper()
            self._avatar_label.set_text(inicial)
            self._avatar_btn.set_tooltip_text(f"Mi cuenta · {self.api.usuario}")
        self.show_all()

    # ------------------------------------------------------------------ vistas base
    def _limpiar(self):
        if self._en_reproductor:
            self._detener_reproductor(guardar=True)
            self._restaurar_ventana()
        self.ticket += 1
        for hijo in self.content.get_children():
            hijo.destroy()
        self._scroll = None
        self._serie_zona = None
        self._detalle_actual = None
        self._grid_ctx = None

    def _pagina(self):
        self._limpiar()
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.get_style_context().add_class("page-scroll")
        self.content.pack_start(scroll, True, True, 0)
        pagina = caja(True, 16, "page")
        pagina.set_margin_start(32)
        pagina.set_margin_end(32)
        pagina.set_margin_top(24)
        pagina.set_margin_bottom(46)
        scroll.add(pagina)
        self._scroll = scroll
        return pagina

    def _pagina_sin_scroll(self):
        self._limpiar()
        pagina = caja(True, 0)
        self.content.pack_start(pagina, True, True, 0)
        return pagina

    def _restaurar_ventana(self):
        self._en_reproductor = False
        try:
            # El reproductor quita la decoración (y con ella la barra de
            # pestañas); hay que devolverla al volver al menú.
            self.set_decorated(True)
            self.headerbar.show()
            # El menú vuelve al modo de pantalla que tenía antes de reproducir.
            if self._pantalla_menu and not self._es_pantalla_completa():
                self.fullscreen()
            elif not self._pantalla_menu and self._es_pantalla_completa():
                self.unfullscreen()
            self.set_title("AresTV")
        except Exception:  # noqa: BLE001
            pass
        self.show_all()
        self._ubicar_header()

    # ------------------------------------------------------------------ pantalla completa
    def _es_pantalla_completa(self):
        ventana = self.get_window()
        return bool(ventana and ventana.get_state() & Gdk.WindowState.FULLSCREEN)

    def _alternar_pantalla_menu(self):
        self._pantalla_menu = not self._es_pantalla_completa()
        if self._pantalla_menu:
            self.fullscreen()
        else:
            self.unfullscreen()

    def _estado_ventana(self, _widget, evento):
        if not evento.changed_mask & Gdk.WindowState.FULLSCREEN:
            return False
        if self._en_reproductor:
            self._actualizar_boton_pantalla()
        else:
            # Incluye entrar/salir con atajos del gestor de ventanas.
            self._pantalla_menu = bool(evento.new_window_state
                                       & Gdk.WindowState.FULLSCREEN)
            self._ubicar_header()
        return False

    def _ubicar_header(self):
        """Pone las piezas de la barra en la de título o en la interna."""
        en_menu = not self._en_reproductor
        interna = en_menu and self._pantalla_menu
        destino = self._header_fs if interna else self.headerbar
        piezas = self._header_inicio + self._header_fin
        if any(p.get_parent() is not destino for p in piezas):
            for pieza in piezas:
                padre = pieza.get_parent()
                if padre is not None and padre is not destino:
                    padre.remove(pieza)
            for pieza in self._header_inicio:
                if pieza.get_parent() is None:
                    destino.pack_start(pieza)
            for pieza in self._header_fin:
                if pieza.get_parent() is None:
                    destino.pack_end(pieza)
        self._header_fs.set_visible(interna)
        nombre = "view-restore-symbolic" if interna else "view-fullscreen-symbolic"
        for hijo in self._btn_pantalla_menu.get_children():
            if isinstance(hijo, Gtk.Image):
                hijo.set_from_icon_name(nombre, Gtk.IconSize.BUTTON)
                hijo.set_pixel_size(16)
        self._btn_pantalla_menu.set_tooltip_text(
            "Salir de pantalla completa (F11)" if interna else "Pantalla completa (F11)")

    def _notificar(self, texto, tipo="info"):
        if self._toast_timer:
            GLib.source_remove(self._toast_timer)
            self._toast_timer = None
        for hijo in self._toast_box.get_children():
            hijo.destroy()
        nombre = {"check": "emblem-ok-symbolic", "error": "dialog-error-symbolic"}.get(
            tipo, "dialog-information-symbolic")
        color = {"check": "success-text", "error": "error-text"}.get(tipo, "dim")
        imagen = icono(nombre, 16)
        if tipo == "check":
            imagen.get_style_context().add_class("success-text")
        elif tipo == "error":
            imagen.get_style_context().add_class("error-text")
        self._toast_box.pack_start(imagen, False, False, 0)
        etiqueta(self._toast_box, texto, color)
        self._toast_box.show_all()
        self._toast_revealer.set_reveal_child(True)
        self._toast_timer = GLib.timeout_add(3600, self._ocultar_toast)

    def _ocultar_toast(self):
        self._toast_timer = None
        self._toast_revealer.set_reveal_child(False)
        return False

    def _hilo(self, trabajo, listo, fallo=None):
        ticket = self.ticket

        def ejecutar():
            try:
                resultado = trabajo()
            except Exception as error:  # noqa: BLE001
                mensaje = str(error) if isinstance(error, ValueError) else "No se pudo completar la operación."
                GLib.idle_add(self._hilo_fallo, ticket, mensaje, fallo)
            else:
                GLib.idle_add(self._hilo_listo, ticket, resultado, listo)

        Thread(target=ejecutar, daemon=True).start()

    def _hilo_listo(self, ticket, resultado, listo):
        if ticket == self.ticket and listo:
            listo(resultado)
        return False

    def _hilo_fallo(self, ticket, mensaje, fallo):
        if ticket == self.ticket and fallo:
            fallo(mensaje)
        return False

    # ------------------------------------------------------------------ búsqueda
    def _buscar_tecleado(self, entry):
        if self._ignorar_busqueda:
            return
        texto = entry.get_text().strip()
        self._cancelar_busqueda()
        if len(texto) < 2:
            if not texto and self.tab_actual == "Buscar":
                self.go(self._tab_anterior or "Inicio")
            return
        self._search_timer = GLib.timeout_add(340, self._lanzar_busqueda, texto)

    def _lanzar_busqueda(self, texto):
        self._search_timer = None
        if texto:
            self.results(texto)
        return False

    def _cancelar_busqueda(self):
        if self._search_timer:
            GLib.source_remove(self._search_timer)
            self._search_timer = None

    def _limpiar_busqueda(self):
        self._cancelar_busqueda()
        self._ignorar_busqueda = True
        self.search.set_text("")
        self._ignorar_busqueda = False
        if self.tab_actual == "Buscar":
            self.go(self._tab_anterior or "Inicio")

    # ------------------------------------------------------------------ teclado
    def _tecla(self, _widget, evento):
        control = bool(evento.state & Gdk.ModifierType.CONTROL_MASK)
        if control and evento.keyval in (Gdk.KEY_k, Gdk.KEY_K):
            if self.api:
                self.search.grab_focus()
                self.search.select_region(0, -1)
                return True
        if self._en_reproductor:
            return self._tecla_reproductor(evento)
        if evento.keyval == Gdk.KEY_F11:
            self._alternar_pantalla_menu()
            return True
        if evento.keyval == Gdk.KEY_Escape:
            if self.tab_actual == "Buscar":
                self._limpiar_busqueda()
                return True
            if self._es_pantalla_completa():
                self._alternar_pantalla_menu()
                return True
        return False

    # ------------------------------------------------------------------ cierre
    def _cerrar(self, *_):
        try:
            self._detener_reproductor(guardar=True)
        except Exception:  # noqa: BLE001
            pass
        for pool in (self.epg_pool, self.info_pool, self.catalog_pool):
            pool.shutdown(wait=False, cancel_futures=True)
        Gtk.main_quit()


def main():
    if "--version" in sys.argv:
        print("AresTV 2.0")
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        print("AresTV · cliente Xtream con reproductor integrado\n"
              "Uso: reproductor.py [--hypnotix] [--no-keyring]\n"
              "  --hypnotix   conecta con el proveedor activo de Hypnotix\n"
              "  --no-keyring no lee ni guarda la sesión en el llavero")
        return
    if "--no-keyring" in sys.argv:
        os.environ["ARESTV_NO_KEYRING"] = "1"
    Ventana(auto_hypnotix="--hypnotix" in sys.argv)
    Gtk.main()


if __name__ == "__main__":
    main()
