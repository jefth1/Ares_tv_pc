"""Reproductor integrado: mpv incrustado y controles GTK propios."""
import time

from gi.repository import Gtk, Gdk, GLib

from mpv import MpvPlayer, MpvError
from util import (clave, fila_segura, formatear_tiempo, porcentaje,
                  duracion_desde_texto, recortar)
from componentes import (caja, meter, etiqueta, boton, boton_icono, icono,
                         separador, Scrim)


class PlayerMixin:
    # ------------------------------------------------------------------ arranque
    def _reproducir(self, kind, row, resume=True, start=None, volver=None,
                    serie=None, temporada=None, episodios=None):
        if not self.api:
            self.account()
            return
        try:
            url = self._url_reproduccion(kind, row)
        except ValueError as error:
            self._notificar(str(error), "error")
            return

        if self._en_reproductor:
            self._detener_reproductor(guardar=True)

        posicion = 0
        if start is not None:
            posicion = max(0, int(start))
        elif resume and kind != "live":
            guardado = self.state["progreso"].get(clave(kind, row)) or {}
            try:
                posicion = int(guardado.get("seconds") or 0)
            except (TypeError, ValueError):
                posicion = 0
            if posicion < 15:
                posicion = 0

        self._player_ctx = {
            "kind": kind, "row": row, "volver": volver, "serie": serie,
            "temporada": temporada, "episodios": episodios or [],
        }
        self._siguiente = self._siguiente_episodio(kind, row, episodios, temporada) \
            if kind == "episode" else None
        self._en_reproductor = True
        self._pausado = False
        self._arrastrando = False
        self._fin_pendiente = False
        self._error_visible = False
        self._ultimo_guardado = 0
        self._player_titulo = self._titulo_reproductor(kind, row, serie)
        self._player_sub = self._subtitulo_reproductor(kind, row, serie, temporada)

        try:
            self.set_decorated(False)
            self.set_title(self._player_titulo)
        except Exception:  # noqa: BLE001
            pass
        self._ubicar_header()
        self._construir_reproductor(kind, row, serie, temporada)
        self.show_all()
        self._fin_panel.hide()
        self._siguiente_panel.hide()
        self._controles_visibles = True
        self._sobre_controles = False
        self._ultimo_puntero = None
        self._ultima_actividad = time.monotonic()
        self._actualizar_boton_pantalla()
        self.present()
        self._player_url = url
        self._player_inicio = posicion
        GLib.idle_add(self._arrancar_mpv, url, posicion)

    def _arrancar_mpv(self, url, posicion):
        if not self._en_reproductor:
            return False
        kind = self._player_ctx["kind"]
        live = kind == "live"
        xid = self._xid_actual()
        self._wid_mpv = xid
        self._video_incrustado = xid is not None
        try:
            self.player = MpvPlayer(wid=xid, volume=self.state.get("volumen", 100))
            self.player.start(url, start=posicion, live=live,
                              title=self._player_titulo)
        except MpvError as error:
            self.player = None
            self._mostrar_error_player(str(error))
            return False
        self._player_sub_widget.set_text("Cargando…")
        self._pausado = False
        self._actualizar_boton_pausa()
        if not live:
            self._seek.set_sensitive(True)
        self.present()
        self._tick_id = GLib.timeout_add(500, self._tick)
        return False

    def _xid_actual(self):
        """XID de la superficie donde se incrusta mpv, si existe."""
        try:
            self._video.realize()
            ventana = self._video.get_window()
            if ventana is not None and hasattr(ventana, "get_xid"):
                xid = ventana.get_xid()
                return xid or None
        except Exception:  # noqa: BLE001
            pass
        return None

    def _url_reproduccion(self, kind, row):
        if kind == "live":
            formatos = self.info.get("allowed_output_formats") or []
            ext = "m3u8" if "m3u8" in formatos else "ts"
            return self.api.direccion("live", row.get("stream_id"), ext)
        if kind == "movie":
            ext = row.get("container_extension") or "mp4"
            return self.api.direccion("movie", row.get("stream_id"), ext)
        ext = row.get("container_extension") or "mp4"
        ident = row.get("id") or row.get("stream_id")
        return self.api.direccion("series", ident, ext)

    # ------------------------------------------------------------------ interfaz
    def _construir_reproductor(self, kind, row, serie, temporada):
        for hijo in self.content.get_children():
            hijo.destroy()
        raiz = caja(True, 0, "player-root")
        self.content.pack_start(raiz, True, True, 0)

        # Barra superior ---------------------------------------------------
        self._barra_superior = caja(False, 12, "player-top")
        boton_icono(self._barra_superior, "go-previous-symbolic",
                    self._salir_reproductor, "Volver (Esc)", "icon player-btn", 18)
        titulos = caja(True, 1)
        titulos.set_valign(Gtk.Align.CENTER)
        etiqueta(titulos, self._player_titulo, "player-title")
        self._player_sub_widget = etiqueta(titulos, self._player_sub, "player-sub")
        meter(self._barra_superior, titulos, True)
        if kind == "live":
            pill = etiqueta(self._barra_superior, "●  EN VIVO", "pill live")
            pill.set_valign(Gtk.Align.CENTER)
        else:
            self._reloj = etiqueta(self._barra_superior, "", "player-time", xalign=1)
            self._reloj.set_valign(Gtk.Align.CENTER)
        meter(raiz, self._barra_superior)

        # Zona de vídeo ----------------------------------------------------
        self._zona_video = Gtk.Overlay()
        self._zona_video.set_hexpand(True)
        self._zona_video.set_vexpand(True)
        self._video = Gtk.DrawingArea()
        self._video.get_style_context().add_class("player-video")
        self._video.set_hexpand(True)
        self._video.set_vexpand(True)
        # mpv no captura el ratón: el movimiento y los clics sobre el vídeo
        # llegan aquí (y suben a la ventana) para mostrar los controles.
        self._video.add_events(Gdk.EventMask.POINTER_MOTION_MASK
                               | Gdk.EventMask.BUTTON_PRESS_MASK)
        self._video.connect("button-press-event", self._clic_video)
        self._zona_video.add(self._video)
        self._fin_panel = self._construir_fin()
        self._zona_video.add_overlay(self._fin_panel)
        meter(raiz, self._zona_video, True)

        # Siguiente episodio ----------------------------------------------
        if self._siguiente:
            self._siguiente_panel = self._construir_siguiente()
            meter(raiz, self._siguiente_panel)
        else:
            self._siguiente_panel = caja(True, 0)

        # Controles --------------------------------------------------------
        barra = caja(True, 7, "player-bottom")
        self._barra_inferior = barra
        meter(raiz, barra)

        fila_seek = caja(False, 10)
        self._seek = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1000, 1)
        self._seek.set_draw_value(False)
        self._seek.get_style_context().add_class("player")
        self._seek.set_hexpand(True)
        self._seek.set_tooltip_text("Posición de reproducción")
        self._seek.connect("change-value", self._seek_cambiado)
        self._seek.connect("button-press-event", self._seek_pulsado)
        self._seek.connect("button-release-event", self._seek_soltado)
        self._tiempo = etiqueta(fila_seek, "0:00", "player-time", xalign=1)
        self._duracion = etiqueta(fila_seek, "", "player-time", xalign=1)
        if kind == "live":
            self._seek.hide()
            self._tiempo.hide()
            self._duracion.hide()
        else:
            meter(fila_seek, self._seek, True)
        meter(barra, fila_seek)

        controles = caja(False, 6)
        self._btn_pausa = boton_icono(controles, "media-playback-pause-symbolic",
                                      self._alternar_pausa, "Reproducir / pausa (Espacio)",
                                      "icon player-btn", 20)
        self._btn_pausa.set_size_request(40, 40)
        if kind != "live":
            boton_icono(controles, "media-seek-backward-symbolic",
                        lambda: self._saltar(-10), "Retroceder 10 s (←)",
                        "icon player-btn", 18)
            boton_icono(controles, "media-seek-forward-symbolic",
                        lambda: self._saltar(10), "Avanzar 10 s (→)",
                        "icon player-btn", 18)
        if self._siguiente:
            boton_icono(controles, "media-skip-forward-symbolic",
                        self._siguiente_episodio_ahora, "Siguiente episodio (N)",
                        "icon player-btn", 18)
        meter(controles, caja(False, 0), True)

        self._volumen_btn = boton_icono(controles, "audio-volume-high-symbolic",
                                        self._alternar_silencio, "Silenciar (M)",
                                        "icon player-btn", 16)
        self._volumen = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 130, 1)
        self._volumen.set_draw_value(False)
        self._volumen.get_style_context().add_class("volume")
        self._volumen.set_size_request(110, -1)
        self._volumen.set_value(self.state.get("volumen", 100))
        self._volumen.connect("change-value", self._volumen_cambiado)
        self._volumen.connect("button-release-event", self._volumen_soltado)
        self._volumen.set_tooltip_text("Volumen")
        meter(controles, self._volumen)

        self._audio_btn = self._menu_pistas("audio-x-generic-symbolic", "audio",
                                            "Pista de audio")
        meter(controles, self._audio_btn)
        self._sub_btn = self._menu_pistas("media-view-subtitles-symbolic", "sub",
                                          "Subtítulos")
        meter(controles, self._sub_btn)
        self._btn_pantalla = boton_icono(controles, "view-fullscreen-symbolic",
                                         self._alternar_pantalla, "Pantalla completa (F)",
                                         "icon player-btn", 17)
        meter(barra, controles)

        self._actualizar_boton_pausa()
        self._actualizar_icono_volumen()

    def _construir_fin(self):
        panel = caja(True, 12)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_valign(Gtk.Align.CENTER)
        panel.get_style_context().add_class("player-end")
        self._fin_titulo = etiqueta(panel, "Reproducción terminada", "title-sm",
                                    xalign=0.5)
        self._fin_texto = etiqueta(panel, "", "muted", xalign=0.5, wrap=True,
                                   max_chars=52)
        self._fin_texto.set_justify(Gtk.Justification.CENTER)
        fila = caja(False, 8)
        fila.set_halign(Gtk.Align.CENTER)
        boton(fila, "Volver", self._salir_reproductor, "secondary")
        if self._siguiente:
            boton(fila, "Siguiente episodio", self._siguiente_episodio_ahora,
                  "primary", icono_nombre="media-skip-forward-symbolic")
        boton(fila, "Repetir", self._repetir, "ghost",
              icono_nombre="view-refresh-symbolic")
        meter(panel, fila)
        return panel

    def _construir_siguiente(self):
        panel = caja(False, 12, "next-up")
        panel.set_margin_start(18)
        panel.set_margin_end(18)
        panel.set_margin_bottom(8)
        texto = caja(True, 2)
        etiqueta(texto, "A CONTINUACIÓN", "next-label")
        etiqueta(texto, self._siguiente.get("name") or "Siguiente episodio",
                "section-sm", wrap=True, lineas=1)
        meter(panel, texto, True)
        boton(panel, "Reproducir ahora", self._siguiente_episodio_ahora, "primary",
              icono_nombre="media-playback-start-symbolic")
        return panel

    # ------------------------------------------------------------------ controles
    def _seek_cambiado(self, _scale, _scroll, valor):
        if not self.player or self._player_ctx["kind"] == "live":
            return False
        self.player.command("seek", max(0.0, min(100.0, valor / 10.0)),
                            "absolute-percent")
        return False

    def _seek_pulsado(self, *_):
        self._arrastrando = True
        return False

    def _seek_soltado(self, *_):
        self._arrastrando = False
        return False

    def _volumen_cambiado(self, _scale, _scroll, valor):
        volumen = int(max(0, min(130, valor)))
        self.state["volumen"] = volumen
        if self.player:
            self.player.command("set_property", "volume", volumen)
        self._actualizar_icono_volumen()
        return False

    def _volumen_soltado(self, *_):
        self._guardar_estado()
        return False

    def _alternar_silencio(self):
        if not self.player:
            return
        mudo = bool(self.player.get("mute"))
        self.player.command("set_property", "mute", not mudo)
        self._poner_icono(self._volumen_btn,
                          "audio-volume-muted-symbolic" if not mudo
                          else "audio-volume-high-symbolic", 16)

    def _alternar_pausa(self):
        if not self.player:
            return
        self._pausado = not self._pausado
        self.player.command("set_property", "pause", self._pausado)
        self._actualizar_boton_pausa()
        self._actividad_reproductor()

    def _actualizar_boton_pausa(self):
        if not getattr(self, "_btn_pausa", None):
            return
        nombre = ("media-playback-start-symbolic" if self._pausado
                  else "media-playback-pause-symbolic")
        self._poner_icono(self._btn_pausa, nombre, 20)

    @staticmethod
    def _poner_icono(boton, nombre, tam):
        for hijo in boton.get_children():
            if isinstance(hijo, Gtk.Image):
                hijo.set_from_icon_name(nombre, Gtk.IconSize.BUTTON)
                hijo.set_pixel_size(tam)
                return
        boton.add(icono(nombre, tam))
        boton.show_all()

    def _actualizar_icono_volumen(self):
        if not getattr(self, "_volumen_btn", None):
            return
        valor = int(self._volumen.get_value()) if getattr(self, "_volumen", None) else 100
        if valor <= 0:
            nombre = "audio-volume-muted-symbolic"
        elif valor < 45:
            nombre = "audio-volume-low-symbolic"
        elif valor < 85:
            nombre = "audio-volume-medium-symbolic"
        else:
            nombre = "audio-volume-high-symbolic"
        self._poner_icono(self._volumen_btn, nombre, 16)

    def _saltar(self, segundos):
        if not self.player or self._player_ctx["kind"] == "live":
            return
        self.player.seek(segundos, "relative")

    def _menu_pistas(self, icono_nombre, tipo, tooltip):
        boton_menu = Gtk.MenuButton()
        boton_menu.set_relief(Gtk.ReliefStyle.NONE)
        boton_menu.get_style_context().add_class("icon")
        boton_menu.get_style_context().add_class("player-btn")
        boton_menu.add(icono(icono_nombre, 16))
        boton_menu.set_tooltip_text(tooltip)
        popover = Gtk.Popover()
        lista = caja(True, 2, "dropdown-list")
        popover.add(lista)
        popover.show_all()
        boton_menu.set_popover(popover)
        boton_menu._lista = lista
        boton_menu._tipo = tipo
        boton_menu.connect("clicked", self._poblar_pistas)
        return boton_menu

    def _poblar_pistas(self, boton):
        lista = boton._lista
        for hijo in lista.get_children():
            hijo.destroy()
        tipo = boton._tipo
        actual = self.player.get("aid" if tipo == "audio" else "sid") if self.player else None
        opciones = []
        if self.player:
            for pista in self.player.tracks():
                if pista.get("type") != tipo:
                    continue
                etiqueta_pista = pista.get("title") or pista.get("lang") or \
                    f"Pista {pista.get('id')}"
                if pista.get("lang") and pista.get("title"):
                    etiqueta_pista = f"{pista['title']} · {pista['lang']}"
                opciones.append((etiqueta_pista, pista.get("id")))
        if tipo == "sub":
            opciones.insert(0, ("Desactivados", "no"))
        if not opciones:
            opciones = [("Sin pistas disponibles", None)]
        for texto, ident in opciones:
            item = Gtk.Button()
            item.set_relief(Gtk.ReliefStyle.NONE)
            item.get_style_context().add_class("dropdown-list")
            if ident is not None and ident == actual:
                item.get_style_context().add_class("active")
            marca = "✓  " if ident is not None and ident == actual else ""
            texto_item = Gtk.Label(label=marca + str(texto))
            texto_item.set_xalign(0)
            item.add(texto_item)
            if ident is not None:
                item.connect("clicked",
                             lambda _w, i=ident, t=tipo: self._elegir_pista(t, i))
            lista.pack_start(item, False, False, 0)
        lista.show_all()

    def _elegir_pista(self, tipo, ident):
        if not self.player:
            return
        self.player.command("set_property", "aid" if tipo == "audio" else "sid", ident)

    def _alternar_pantalla(self):
        if self._es_pantalla_completa():
            self.unfullscreen()
        else:
            self.fullscreen()
        self._actividad_reproductor()

    def _actualizar_boton_pantalla(self):
        boton_pantalla = getattr(self, "_btn_pantalla", None)
        if not self._en_reproductor or boton_pantalla is None:
            return
        nombre = ("view-restore-symbolic" if self._es_pantalla_completa()
                  else "view-fullscreen-symbolic")
        self._poner_icono(boton_pantalla, nombre, 17)

    # ------------------------------------------------------------------ controles
    # Los controles se ocultan tras unos segundos sin actividad mientras se
    # reproduce, y reaparecen al mover el ratón, pulsar una tecla o pausar.
    OCULTAR_CONTROLES_TRAS = 3.0

    def _actividad_reproductor(self):
        self._ultima_actividad = time.monotonic()
        self._mostrar_controles()

    def _movimiento_reproductor(self, _widget, evento):
        if not self._en_reproductor:
            return False
        punto = (round(evento.x_root), round(evento.y_root))
        # Mostrar u ocultar barras redistribuye la ventana y puede generar
        # eventos de movimiento sin que el ratón se haya movido: se ignoran.
        if punto == self._ultimo_puntero:
            return False
        self._ultimo_puntero = punto
        self._sobre_controles = self._puntero_en_controles(*punto)
        self._actividad_reproductor()
        return False

    def _puntero_en_controles(self, x, y):
        for barra in (self._barra_superior, self._barra_inferior):
            if not barra.get_visible() or barra.get_window() is None:
                continue
            area = barra.get_allocation()
            ox, oy = barra.get_window().get_root_coords(area.x, area.y)
            if ox <= x < ox + area.width and oy <= y < oy + area.height:
                return True
        return False

    def _clic_video(self, _widget, evento):
        if evento.type == Gdk.EventType._2BUTTON_PRESS and evento.button == 1:
            self._alternar_pantalla()
        else:
            self._actividad_reproductor()
        return False

    def _mostrar_controles(self):
        if not self._en_reproductor or self._controles_visibles:
            return
        self._controles_visibles = True
        self._barra_superior.show()
        self._barra_inferior.show()
        self._cursor_video(True)

    def _ocultar_controles(self):
        if not self._en_reproductor or not self._controles_visibles:
            return
        self._controles_visibles = False
        self._sobre_controles = False
        self._barra_superior.hide()
        self._barra_inferior.hide()
        self._cursor_video(False)

    def _cursor_video(self, visible):
        ventana = self._video.get_window() if getattr(self, "_video", None) else None
        if ventana is None:
            return
        cursor = None
        if not visible:
            cursor = Gdk.Cursor.new_for_display(ventana.get_display(),
                                                Gdk.CursorType.BLANK_CURSOR)
        ventana.set_cursor(cursor)

    def _puede_ocultar_controles(self):
        if not self._controles_visibles or not self.player or not self.player.running:
            return False
        if (self._pausado or self._arrastrando or self._error_visible
                or self._sobre_controles or self._fin_panel.get_visible()):
            return False
        if self._audio_btn.get_active() or self._sub_btn.get_active():
            return False
        return time.monotonic() - self._ultima_actividad >= self.OCULTAR_CONTROLES_TRAS

    # ------------------------------------------------------------------ estado
    def _tick(self):
        if not self._en_reproductor or not self.player:
            return False
        if not self.player.running:
            self._proceso_terminado()
            return False
        if self._video_incrustado and self._wid_mpv:
            actual = self._xid_actual()
            if actual and actual != self._wid_mpv:
                # GTK o el gestor de ventanas recreó la superficie X
                # (p. ej. al entrar en pantalla completa): reincrustar mpv
                # para que el vídeo no se escape a una ventana aparte.
                self._reincrustar(actual)
                if not self.player:
                    return False
        pos, dur, pct = self.player.position()
        kind = self._player_ctx["kind"]
        if isinstance(pos, (int, float)) and pos >= 0:
            self._player_sub_widget.set_text(self._estado_subtitulo())
            if kind != "live":
                self._tiempo.set_text(formatear_tiempo(pos, horas=False))
                if isinstance(dur, (int, float)) and dur > 0:
                    self._duracion.set_text(formatear_tiempo(dur, horas=False))
                    if not self._arrastrando:
                        self._seek.set_value(max(0, min(1000, float(pct or 0) * 10)))
                    if self._siguiente and (dur - pos) <= 45:
                        if not self._siguiente_panel.get_visible():
                            self._siguiente_panel.show_all()
                    self._reloj.set_text(formatear_tiempo(max(0, dur - pos), horas=False))
                self._guardar_progreso(pos, dur)
        if self._pausado != bool(self.player.get("pause")):
            self._pausado = bool(self.player.get("pause"))
            self._actualizar_boton_pausa()
            if self._pausado:
                self._mostrar_controles()
        if self._puede_ocultar_controles():
            self._ocultar_controles()
        return True

    def _reincrustar(self, xid):
        """Reincia mpv en una superficie X nueva conservando posición y pausa."""
        viejo = self.player
        live = self._player_ctx["kind"] == "live"
        pos = 0
        if not live:
            try:
                p, _d, _pct = viejo.position()
                if isinstance(p, (int, float)) and p > 0:
                    pos = p
            except Exception:  # noqa: BLE001
                pass
        pausado = self._pausado
        self._wid_mpv = xid
        try:
            viejo.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.player = MpvPlayer(wid=xid, volume=self.state.get("volumen", 100))
            self.player.start(self._player_url, start=pos, live=live,
                              title=self._player_titulo)
            if pausado:
                self.player.command("set_property", "pause", True)
        except MpvError as error:
            self.player = None
            self._mostrar_error_player(str(error))
        return False

    def _estado_subtitulo(self):
        if self._player_ctx["kind"] == "live":
            return "TV en vivo"
        if self._pausado:
            return "En pausa"
        return self._player_sub

    def _guardar_progreso(self, pos, dur):
        if self._player_ctx["kind"] == "live":
            return
        ahora = time.time()
        if ahora - self._ultimo_guardado < 5:
            return
        self._ultimo_guardado = ahora
        self._persistir_progreso(pos, dur)

    def _persistir_progreso(self, pos, dur, final=False):
        kind = self._player_ctx["kind"]
        if kind == "live":
            return
        row = self._player_ctx["row"]
        llave = clave(kind, row)
        try:
            pos = int(pos or 0)
            dur = int(dur or 0)
        except (TypeError, ValueError):
            return
        if pos < 10:
            return
        if dur and pos >= dur - 45:
            self.state["progreso"].pop(llave, None)
            self._guardar_estado()
            return
        datos = {
            "kind": kind,
            "row": fila_segura(row),
            "seconds": pos,
            "duration": dur,
            "updated": int(time.time()),
        }
        self.state["progreso"].pop(llave, None)
        self.state["progreso"][llave] = datos
        if final:
            self._guardar_estado()

    def _proceso_terminado(self):
        codigo = self.player.returncode if self.player else None
        pos = dur = 0
        if self.player:
            p, d, _ = self.player.position()
            if isinstance(p, (int, float)):
                pos = p
            if isinstance(d, (int, float)):
                dur = d
        self._persistir_progreso(pos, dur, final=True)
        self._detener_reproductor(guardar=False)
        if codigo not in (0, None):
            self._mostrar_error_player(
                "No se pudo reproducir este contenido. Comprueba tu conexión "
                "o prueba otro título.")
            return
        if self._siguiente:
            self._siguiente_episodio_ahora()
            return
        self._fin_titulo.set_text("Reproducción terminada")
        self._fin_texto.set_text(self._player_titulo)
        self._fin_panel.show_all()
        self._mostrar_controles()

    def _mostrar_error_player(self, mensaje):
        self._fin_titulo.set_text("No se pudo reproducir")
        self._fin_texto.set_text(mensaje)
        self._fin_panel.show_all()
        self._error_visible = True
        self._mostrar_controles()

    def _repetir(self):
        ctx = self._player_ctx
        if not ctx:
            return
        self._reproducir(ctx["kind"], ctx["row"], resume=False, start=0,
                         volver=ctx["volver"], serie=ctx.get("serie"),
                         temporada=ctx.get("temporada"),
                         episodios=ctx.get("episodios"))

    def _siguiente_episodio_ahora(self):
        siguiente = self._siguiente
        if not siguiente:
            return
        serie = self._player_ctx.get("serie") if self._player_ctx else None
        temporada = siguiente.get("season") or (
            self._player_ctx.get("temporada") if self._player_ctx else None)
        episodios = self._episodios_de_temporada(temporada)
        volver = self._player_ctx.get("volver") if self._player_ctx else None
        self._reproducir("episode", siguiente, resume=True, volver=volver,
                         serie=serie, temporada=temporada, episodios=episodios)

    def _episodios_de_temporada(self, temporada):
        grupos = getattr(self, "_serie_grupos", None)
        if grupos and str(temporada) in grupos:
            return grupos[str(temporada)]
        if self._player_ctx:
            return self._player_ctx.get("episodios") or []
        return []

    def _siguiente_episodio(self, kind, row, episodios, temporada):
        if kind != "episode":
            return None
        ident = str(row.get("id") or row.get("stream_id") or "")
        lista = list(episodios or [])
        for indice, episodio in enumerate(lista):
            if str(episodio.get("id") or episodio.get("stream_id") or "") == ident:
                if indice + 1 < len(lista):
                    return self._fila_episodio(lista[indice + 1], temporada)
                return self._siguiente_temporada(temporada, row)
        return None

    def _siguiente_temporada(self, temporada, row):
        grupos = getattr(self, "_serie_grupos", None)
        if not grupos:
            return None

        def orden(valor):
            return (0, int(valor)) if str(valor).isdigit() else (1, str(valor))

        temporadas = sorted(grupos, key=orden)
        try:
            indice = temporadas.index(str(temporada))
        except ValueError:
            return None
        if indice + 1 >= len(temporadas):
            return None
        siguiente = temporadas[indice + 1]
        lista = grupos[siguiente]
        if not lista:
            return None
        return self._fila_episodio(lista[0], siguiente)

    def _fila_episodio(self, episodio, temporada):
        serie = self._player_ctx.get("serie") if self._player_ctx else {}
        serie = serie or {}
        return dict(
            episodio,
            name=episodio.get("title") or serie.get("name") or "Episodio",
            series_name=serie.get("name"),
            series_id=serie.get("series_id"),
            cover=serie.get("cover"),
            season=episodio.get("season") or temporada,
            episode_num=episodio.get("episode_num"),
        )

    # ------------------------------------------------------------------ títulos
    def _titulo_reproductor(self, kind, row, serie):
        if kind == "episode":
            return serie.get("name") if serie else (row.get("series_name") or row.get("name") or "Episodio")
        return row.get("name") or "AresTV"

    def _subtitulo_reproductor(self, kind, row, serie, temporada):
        if kind == "live":
            return "TV en vivo  ·  AresTV"
        if kind == "movie":
            anio = str(row.get("year") or "")[:4]
            partes = ["Película"]
            if anio.isdigit():
                partes.append(anio)
            return "  ·  ".join(partes)
        numero = str(row.get("episode_num") or "?").zfill(2)
        nombre = row.get("name") or ""
        return f"T{temporada or row.get('season') or '?'} E{numero}  ·  {nombre}"

    # ------------------------------------------------------------------ salida
    def _salir_reproductor(self):
        ctx = self._player_ctx
        volver = ctx.get("volver") if ctx else None
        self._detener_reproductor(guardar=True)
        self._restaurar_ventana()
        self._en_reproductor = False
        self._player_ctx = None
        self._siguiente = None
        if volver:
            volver()
        elif self.api:
            self.go("Inicio")

    def _detener_reproductor(self, guardar=True):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = None
        if guardar and self.player and self._player_ctx:
            try:
                pos, dur, _ = self.player.position()
                self._persistir_progreso(pos, dur, final=True)
            except Exception:  # noqa: BLE001
                pass
        if self.player:
            try:
                self.player.stop()
            except Exception:  # noqa: BLE001
                pass
            self.player = None
        self._arrastrando = False
        self._pausado = False
        self._wid_mpv = None

    # ------------------------------------------------------------------ teclado
    def _tecla_reproductor(self, evento):
        self._actividad_reproductor()
        if evento.keyval == Gdk.KEY_Escape:
            ventana = self.get_window()
            if ventana and ventana.get_state() & Gdk.WindowState.FULLSCREEN:
                self._alternar_pantalla()
            else:
                self._salir_reproductor()
            return True
        if evento.keyval in (Gdk.KEY_space, Gdk.KEY_p):
            self._alternar_pausa()
            return True
        if evento.keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            self._saltar(-10 if evento.keyval == Gdk.KEY_Left else 10)
            return True
        if evento.keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            delta = 5 if evento.keyval == Gdk.KEY_Up else -5
            valor = max(0, min(130, self._volumen.get_value() + delta))
            self._volumen.set_value(valor)
            self._volumen_cambiado(self._volumen, None, valor)
            return True
        if evento.keyval in (Gdk.KEY_f, Gdk.KEY_F, Gdk.KEY_F11):
            self._alternar_pantalla()
            return True
        if evento.keyval in (Gdk.KEY_m, Gdk.KEY_M):
            self._alternar_silencio()
            return True
        if evento.keyval in (Gdk.KEY_n, Gdk.KEY_N):
            self._siguiente_episodio_ahora()
            return True
        if evento.keyval in (Gdk.KEY_q, Gdk.KEY_Q):
            self._salir_reproductor()
            return True
        return False
