"""Vistas de detalle de película y serie."""
from gi.repository import Gtk, Gdk

from util import (clave, formatear_tiempo, rating, recortar,
                  duracion_desde_texto, limpiar_titulo_episodio)
from componentes import (caja, meter, etiqueta, boton, boton_icono, icono,
                         separador, seccion, estado_vacio, estado_error,
                         esqueleto_grid, Scrim, eyebrow, FilaEpisodio)
from carteles import Cartel
from comun import TABS, FEATURE


class DetalleMixin:
    def detail(self, kind, row):
        tab = "Series" if kind == "series" else "Películas"
        self.tab_actual = tab
        self._actualizar_nav(tab)
        pagina = self._pagina()
        boton(pagina, "‹  " + tab, lambda: self.go(tab), "ghost")
        self._detalle_actual = clave(kind, row)
        self._hero_detalle(pagina, kind, row)
        if kind == "movie":
            self._detalle_pelicula(pagina, row)
        else:
            self._detalle_serie(pagina, row)
        self.show_all()

    def _hero_detalle(self, pagina, kind, row):
        capa = Gtk.Overlay()
        capa.add(Cartel(self._fondo(row, True), height=360, radius=16,
                        fit="cover", max_px=1600, scrim="detalle"))

        contenido = caja(False, 24, margen=30, clase="hero-content")
        contenido.set_halign(Gtk.Align.FILL)
        contenido.set_valign(Gtk.Align.FILL)

        if row.get("cover") or row.get("stream_icon"):
            marco = caja(False, 0, "poster-shadow")
            marco.set_size_request(172, 252)
            marco.set_valign(Gtk.Align.CENTER)
            marco.add(Cartel(row.get("cover") or row.get("stream_icon"),
                             height=252, radius=14, max_px=560, width=172))
            meter(contenido, marco)

        texto = caja(True, 7)
        texto.set_valign(Gtk.Align.CENTER)
        texto.set_size_request(620, -1)
        etiqueta(texto, row.get("name") or "", "detail-title", wrap=True,
                 lineas=2, max_chars=44)
        partes = [str(row.get("year") or "")[:4]]
        genero = str(row.get("genre") or "").split(",")[0].strip()
        if genero:
            partes.append(genero)
        categoria = self.groups.get(TABS[self.tab_actual][0], {}).get(
            str(row.get("category_id")))
        if categoria and categoria not in partes:
            partes.append(categoria)
        nota = rating(row)
        if nota:
            partes.append(f"★ {nota:.1f}")
        self._meta_detalle = etiqueta(
            texto, "   ·   ".join(p for p in partes if p), "detail-meta")
        etiqueta(texto, self._subtitulo_detalle(kind, row), "dim")

        self._plot_detalle = etiqueta(
            texto, recortar(row.get("plot") or "", 360), "detail-plot",
            wrap=True, lineas=3, max_chars=66)
        self._acciones_detalle = caja(False, 9)
        meter(texto, self._acciones_detalle)
        meter(contenido, texto, False)
        capa.add_overlay(contenido)
        meter(pagina, capa)

    def _subtitulo_detalle(self, kind, row):
        if kind == "series":
            return "Serie  ·  Elige temporada y episodio"
        return "Película  ·  Reproducción integrada"

    def _boton_favorito(self, parent, kind, row):
        llave = clave(kind, row)
        favoritos = self.state["favoritos"]
        widget = Gtk.Button(label="✓ Mi lista" if llave in favoritos else "+ Mi lista")
        widget.set_relief(Gtk.ReliefStyle.NONE)
        widget.get_style_context().add_class("secondary")
        widget.set_tooltip_text("Guardar en Mi lista")

        def alternar():
            if llave in favoritos:
                favoritos.remove(llave)
                widget.set_label("+ Mi lista")
                self._notificar("Quitado de Mi lista", "info")
            else:
                favoritos.append(llave)
                widget.set_label("✓ Mi lista")
                self._notificar("Añadido a Mi lista", "check")
            self._guardar_estado()

        widget.connect("clicked", lambda _w: alternar())
        meter(parent, widget)
        return widget

    # ------------------------------------------------------------------ película
    def _detalle_pelicula(self, pagina, row):
        progreso = self.state["progreso"].get(clave("movie", row))
        acciones = self._acciones_detalle
        if progreso and progreso.get("seconds", 0) > 30:
            boton(acciones, "Reanudar · " + formatear_tiempo(progreso["seconds"], horas=False),
                  lambda: self._reproducir("movie", row, resume=True,
                                           volver=lambda: self.detail("movie", row)),
                  "primary", icono_nombre="media-playback-start-symbolic")
            boton(acciones, "Desde el inicio",
                  lambda: self._reproducir("movie", row, resume=False, start=0,
                                           volver=lambda: self.detail("movie", row)),
                  "secondary")
        else:
            boton(acciones, "Reproducir",
                  lambda: self._reproducir("movie", row, resume=True,
                                           volver=lambda: self.detail("movie", row)),
                  "primary", icono_nombre="media-playback-start-symbolic")
        self._boton_favorito(acciones, "movie", row)
        self._boton_trailer(acciones, row)

        panel = caja(False, 26, "panel")
        self._extra_genero = self._fila_dato(panel, "Género", row.get("genre") or "—")
        self._extra_duracion = self._fila_dato(panel, "Duración", "—")
        self._extra_reparto = self._fila_dato(panel, "Reparto", row.get("cast") or "")
        self._extra_director = self._fila_dato(panel, "Dirección", row.get("director") or "")
        meter(pagina, panel)

        cache = self.movie_cache.get(str(row.get("stream_id")))
        if cache:
            self._aplicar_info_pelicula(cache, row)
        else:
            api = self.api
            ident = row.get("stream_id")
            self._hilo(
                lambda: api.pedir("get_vod_info", vod_id=ident),
                lambda datos: self._aplicar_info_pelicula(datos, row),
                lambda _m: None,
            )

    def _aplicar_info_pelicula(self, datos, row):
        if not isinstance(datos, dict):
            return
        info = datos.get("info") or {}
        if not isinstance(info, dict):
            return
        self.movie_cache[str(row.get("stream_id"))] = datos
        plot = info.get("plot") or info.get("description") or ""
        if plot and self._plot_detalle.get_parent():
            self._plot_detalle.set_text(recortar(plot, 360))
        genero = info.get("genre") or row.get("genre")
        if genero and self._extra_genero.get_parent():
            self._extra_genero.set_text(str(genero))
        duracion = info.get("duration") or ""
        if duracion and self._extra_duracion.get_parent():
            self._extra_duracion.set_text(str(duracion))
        reparto = info.get("cast") or row.get("cast")
        if reparto and self._extra_reparto.get_parent():
            self._extra_reparto.set_text(recortar(reparto, 160))
        director = info.get("director") or row.get("director")
        if director and self._extra_director.get_parent():
            self._extra_director.set_text(str(director))

    # ------------------------------------------------------------------ serie
    def _detalle_serie(self, pagina, row):
        acciones = self._acciones_detalle
        self._serie_actual = row
        self._serie_objetivo = None
        self._serie_grupos = None
        self._serie_temporada = None
        self._serie_episodios = []

        self._btn_serie = Gtk.Button(label="Cargando episodios…")
        self._btn_serie.set_relief(Gtk.ReliefStyle.NONE)
        self._btn_serie.get_style_context().add_class("primary")
        self._btn_serie.set_sensitive(False)
        self._btn_serie.connect("clicked", lambda _w: self._principal_serie())
        meter(acciones, self._btn_serie)
        self._boton_favorito(acciones, "series", row)
        self._boton_trailer(acciones, row)

        self._serie_zona = caja(True, 14)
        meter(pagina, self._serie_zona)

        cache = self.series_cache.get(str(row.get("series_id")))
        if cache:
            self._render_serie(row, cache)
            return
        esqueleto_grid(self._serie_zona, 1, 4, 72)
        etiqueta(self._serie_zona, "Cargando episodios…", "muted")
        self._cargar_serie(row)

    def _cargar_serie(self, row):
        api = self.api
        ident = row.get("series_id")
        zona = self._serie_zona

        def listo(datos):
            if isinstance(datos, dict):
                self.series_cache[str(ident)] = datos
                if self._serie_zona is zona:
                    self._render_serie(row, datos)

        def fallo(mensaje):
            if self._serie_zona is zona:
                for hijo in zona.get_children():
                    hijo.destroy()
                estado_error(zona, "No pudimos cargar los episodios", mensaje,
                             reintentar=lambda: self._cargar_serie(row))
                self.show_all()

        self._hilo(lambda: api.pedir("get_series_info", series_id=ident), listo, fallo)

    def _render_serie(self, row, datos):
        zona = self._serie_zona
        if zona is None:
            return
        for hijo in zona.get_children():
            hijo.destroy()
        info = datos.get("info") or {}
        plot = info.get("plot") or row.get("plot")
        if plot and self._plot_detalle.get_parent():
            self._plot_detalle.set_text(recortar(plot, 360))

        grupos = datos.get("episodes") or {}
        if isinstance(grupos, list):
            grupos = {str(i + 1): g for i, g in enumerate(grupos)}
        limpios = {}
        for temporada, episodios in grupos.items():
            if not isinstance(episodios, list):
                continue
            validos = [e for e in episodios if isinstance(e, dict)
                       and (e.get("id") or e.get("stream_id"))]
            if validos:
                limpios[str(temporada)] = validos
        if not limpios:
            estado_vacio(zona, "video-x-generic-symbolic", "Sin episodios",
                         "El proveedor no publicó episodios para esta serie.")
            self.show_all()
            return

        def orden_temporada(valor):
            return (0, int(valor)) if str(valor).isdigit() else (1, str(valor))

        temporadas = sorted(limpios, key=orden_temporada)
        for episodios in limpios.values():
            episodios.sort(key=lambda e: (
                int(e.get("episode_num") or 0)
                if str(e.get("episode_num") or "").isdigit() else 9999))

        self._serie_grupos = limpios
        total_episodios = sum(len(v) for v in limpios.values())
        cabecera = caja(False, 10)
        etiqueta(cabecera, "Temporadas", "section")
        meter(cabecera, caja(False, 0), True)
        etiqueta(cabecera, f"{len(limpios)} temporada{'' if len(limpios) == 1 else 's'}  ·  "
                f"{total_episodios} episodio{'' if total_episodios == 1 else 's'}", "dim")
        meter(zona, cabecera)

        fila_chips = caja(False, 6)
        meter(zona, fila_chips)
        lista = caja(True, 8)
        meter(zona, lista)
        chips = {}

        predeterminada = temporadas[0]
        mejor = 0
        for valor in self.state.get("progreso", {}).values():
            if not isinstance(valor, dict) or valor.get("kind") != "episode":
                continue
            fila = valor.get("row") or {}
            if str(fila.get("series_id")) != str(row.get("series_id")) and \
                    str(fila.get("series_name")) != str(row.get("name")):
                continue
            temporada = str(fila.get("season") or "")
            if temporada in limpios and int(valor.get("updated") or 0) >= mejor:
                mejor = int(valor.get("updated") or 0)
                predeterminada = temporada

        def pintar(temporada):
            self._serie_temporada = temporada
            self._serie_episodios = limpios[temporada]
            for nombre, chip in chips.items():
                contexto = chip.get_style_context()
                if nombre == temporada:
                    contexto.add_class("active")
                else:
                    contexto.remove_class("active")
            for hijo in lista.get_children():
                hijo.destroy()
            for episodio in limpios[temporada]:
                fila_ep = self._ep_a_fila(episodio, row, temporada)
                progreso = self.state["progreso"].get(clave("episode", fila_ep))
                lista.add(FilaEpisodio(episodio, row, self._reproducir_episodio, progreso))
            self._actualizar_principal_serie(row, temporada)
            self.show_all()

        for temporada in temporadas:
            chip = Gtk.Button(label="T" + temporada)
            chip.set_relief(Gtk.ReliefStyle.NONE)
            chip.get_style_context().add_class("season-chip")
            chip.connect("clicked", lambda _w, t=temporada: pintar(t))
            chips[temporada] = chip
            meter(fila_chips, chip)
        pintar(predeterminada)

    def _actualizar_principal_serie(self, row, temporada):
        if not self._btn_serie:
            return
        episodios = self._serie_grupos.get(temporada) if self._serie_grupos else None
        if not episodios:
            self._btn_serie.set_sensitive(False)
            return
        objetivo = None
        mejor = 0
        for valor in self.state.get("progreso", {}).values():
            if not isinstance(valor, dict) or valor.get("kind") != "episode":
                continue
            fila = valor.get("row") or {}
            if str(fila.get("series_id")) != str(row.get("series_id")) and \
                    str(fila.get("series_name")) != str(row.get("name")):
                continue
            if str(fila.get("season")) != str(temporada):
                continue
            if int(valor.get("updated") or 0) >= mejor:
                mejor = int(valor.get("updated") or 0)
                ident = fila.get("id") or fila.get("stream_id")
                objetivo = next((e for e in episodios
                                 if str(e.get("id") or e.get("stream_id")) == str(ident)), None)
        if objetivo is None:
            objetivo = episodios[0]
        fila = self._ep_a_fila(objetivo, row, temporada)
        self._serie_objetivo = fila
        numero = str(fila.get("episode_num") or "1").zfill(2)
        if mejor:
            self._btn_serie.set_label(f"Continuar T{temporada} E{numero}")
        else:
            self._btn_serie.set_label(f"Reproducir T{temporada} E{numero}")
        self._btn_serie.set_sensitive(True)

    def _principal_serie(self):
        if not self._serie_objetivo:
            self._notificar("Los episodios todavía se están cargando", "info")
            return
        row = self._serie_actual
        self._reproducir("episode", self._serie_objetivo, resume=True,
                         volver=lambda: self.detail("series", row),
                         serie=row, temporada=self._serie_temporada,
                         episodios=self._serie_episodios)

    def _reproducir_episodio(self, episodio):
        row = self._serie_actual
        fila = self._ep_a_fila(episodio, row, self._serie_temporada)
        self._reproducir("episode", fila, resume=True,
                         volver=lambda: self.detail("series", row),
                         serie=row, temporada=self._serie_temporada,
                         episodios=self._serie_episodios)

    def _ep_a_fila(self, episodio, serie, temporada):
        return dict(
            episodio,
            name=episodio.get("title") or serie.get("name") or "Episodio",
            series_name=serie.get("name"),
            series_id=serie.get("series_id"),
            cover=serie.get("cover"),
            season=episodio.get("season") or temporada,
            episode_num=episodio.get("episode_num"),
        )

    # ------------------------------------------------------------------ comunes
    def _boton_trailer(self, parent, row):
        valor = row.get("youtube_trailer")
        if not valor:
            return
        uri = str(valor).strip()
        if not uri.startswith("http"):
            uri = "https://www.youtube.com/watch?v=" + uri
        boton(parent, "Tráiler",
              lambda: Gtk.show_uri_on_window(self, uri, Gdk.CURRENT_TIME),
              "ghost", icono_nombre="camera-video-symbolic")

    def _fila_dato(self, parent, nombre, valor):
        fila = caja(False, 14)
        etiqueta(fila, nombre, "account-row-label")
        valor_widget = etiqueta(fila, str(valor), "account-row-value",
                                wrap=True, lineas=2)
        valor_widget.set_size_request(150, -1)
        valor_widget.set_hexpand(True)
        if not str(valor).strip():
            fila.set_no_show_all(True)
            fila.hide()
        meter(parent, fila)
        return valor_widget
