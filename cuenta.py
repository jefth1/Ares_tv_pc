"""Vista de cuenta: acceso, sesión y estado del proveedor."""
from datetime import datetime

from gi.repository import Gtk

from servicio import resumen
from util import fecha_hora
from componentes import (caja, meter, etiqueta, boton, boton_icono, icono,
                         separador, campo, check, avatar, eyebrow)
from comun import ROOT


class CuentaMixin:
    def account(self, error=None):
        self.tab_actual = "Mi cuenta"
        self._actualizar_nav("Mi cuenta")
        if not self.api:
            self._vista_login(error)
            return
        self._vista_cuenta()

    # ------------------------------------------------------------------ acceso
    def _vista_login(self, error=None):
        pagina = self._pagina_sin_scroll()
        centro = caja(True, 0)
        centro.set_halign(Gtk.Align.CENTER)
        centro.set_valign(Gtk.Align.CENTER)
        meter(pagina, centro, True)

        panel = caja(True, 12, "panel")
        panel.set_size_request(460, -1)
        panel.set_margin_top(24)
        panel.set_margin_bottom(24)

        cabecera = caja(False, 12)
        marca = caja(False, 0, "avatar")
        marca.set_size_request(44, 44)
        marca.pack_start(icono("video-television-symbolic", 20), True, True, 0)
        meter(cabecera, marca)
        textos = caja(True, 2)
        etiqueta(textos, "AresTV", "section")
        etiqueta(textos, "Tu televisión, ordenada.", "dim")
        meter(cabecera, textos, True)
        meter(panel, cabecera)

        etiqueta(panel, "CONECTA TU PROVEEDOR", "eyebrow")
        etiqueta(panel, "Accede con tu cuenta Xtream", "title-sm")
        etiqueta(panel,
                "Usa la dirección HTTPS, el usuario y la contraseña que te dio "
                "tu proveedor. La sesión se guarda cifrada en el llavero del sistema.",
                "muted", wrap=True, max_chars=58)

        self._login_error = etiqueta(panel, "", "error-text", wrap=True,
                                     max_chars=58)
        self._login_error.set_no_show_all(True)
        self._login_error.hide()
        if error:
            self._login_error.set_text(str(error))
            self._login_error.show()

        etiqueta(panel, "Servidor", "field-label")
        self._campo_servidor = campo(panel, "https://servidor:puerto",
                                     icono_nombre="network-server-symbolic",
                                     proposito=Gtk.InputPurpose.URL)
        etiqueta(panel, "Usuario", "field-label")
        self._campo_usuario = campo(panel, "Tu usuario",
                                    icono_nombre="avatar-default-symbolic")
        etiqueta(panel, "Contraseña", "field-label")
        self._campo_clave = campo(panel, "Tu contraseña", password=True,
                                  icono_nombre="dialog-password-symbolic",
                                  proposito=Gtk.InputPurpose.PASSWORD)
        self._campo_clave.connect("activate", lambda _e: self._login_enviar())

        self._recordar = check(panel, "Recordar la sesión en este equipo", True)

        acciones = caja(False, 8)
        self._login_spinner = Gtk.Spinner()
        self._login_spinner.set_size_request(18, 18)
        self._login_spinner.hide()
        meter(acciones, self._login_spinner)
        self._login_boton = boton(acciones, "Conectar", self._login_enviar,
                                  "primary", icono_nombre="go-next-symbolic",
                                  ancho=140)
        meter(panel, acciones)

        pie = caja(False, 8)
        if self._hypnotix_disponible():
            boton(pie, "Importar desde Hypnotix", self._login_hypnotix,
                  "ghost", icono_nombre="document-open-symbolic")
        meter(panel, pie)
        etiqueta(panel, "Tus credenciales nunca se envían a AresTV: solo se "
                        "usan para hablar con tu proveedor.", "tiny", wrap=True,
                max_chars=58)
        meter(centro, panel)
        self.show_all()

    def _hypnotix_disponible(self):
        try:
            from gi.repository import Gio
            origen = Gio.SettingsSchemaSource.get_default()
            return bool(origen and origen.lookup("org.x.hypnotix", True))
        except Exception:  # noqa: BLE001
            return False

    def _login_enviar(self):
        if self._conectando:
            return
        servidor = self._campo_servidor.get_text().strip()
        usuario = self._campo_usuario.get_text().strip()
        clave_acceso = self._campo_clave.get_text()
        if not servidor or not usuario or not clave_acceso:
            self._mostrar_error_login(
                "Completa la dirección del servidor, el usuario y la contraseña.")
            return
        self._conectar(servidor, usuario, clave_acceso,
                       recordar=self._recordar.get_active())

    def _login_hypnotix(self):
        if self._conectando:
            return
        from servicio import cuenta_hypnotix
        self._cargando_login(True)
        self._login_error.hide()

        def trabajo():
            return cuenta_hypnotix()

        def listo(credenciales):
            self._conectar(*credenciales, recordar=self._recordar.get_active())

        def fallo(mensaje):
            self._cargando_login(False)
            self._mostrar_error_login(mensaje)

        self._hilo(trabajo, listo, fallo)

    def _cargando_login(self, activo):
        if not getattr(self, "_login_boton", None):
            return
        self._login_boton.set_sensitive(not activo)
        if activo:
            self._login_spinner.show()
            self._login_spinner.start()
            self._login_boton.set_label("Conectando…")
        else:
            self._login_spinner.stop()
            self._login_spinner.hide()
            self._login_boton.set_label("Conectar")

    def _mostrar_error_login(self, mensaje):
        self._cargando_login(False)
        if getattr(self, "_login_error", None):
            self._login_error.set_text(str(mensaje))
            self._login_error.show()
            self.show_all()

    # ------------------------------------------------------------------ sesión
    def _vista_cuenta(self):
        pagina = self._pagina()
        info = self.info or {}
        usuario = self.api.usuario
        vence = fecha_hora(info.get("exp_date"))
        estado = str(info.get("status") or "").lower()
        activa = estado in ("active", "trial", "1")

        cabecera = caja(False, 16)
        avatar_widget = avatar(usuario, 58)
        meter(cabecera, avatar_widget)
        textos = caja(True, 3)
        etiqueta(textos, usuario, "title")
        etiqueta(textos, resumen(info), "muted")
        meter(cabecera, textos, True)
        pastilla = etiqueta(cabecera, "●  ACTIVA" if activa else "●  REVISAR",
                            "pill live" if activa else "pill warn")
        pastilla.set_valign(Gtk.Align.CENTER)
        meter(pagina, cabecera)

        # Cifras del catálogo
        cifras = caja(False, 12)
        cifras.set_homogeneous(True)
        total = lambda kind: len(self.rows.get(kind) or [])
        self._tarjeta_cifra(cifras, "Canales", f"{total('live'):,}",
                            "video-television-symbolic")
        self._tarjeta_cifra(cifras, "Películas", f"{total('movie'):,}",
                            "video-x-generic-symbolic")
        self._tarjeta_cifra(cifras, "Series", f"{total('series'):,}",
                            "view-list-symbolic")
        self._tarjeta_cifra(cifras, "Mi lista",
                            f"{len(self.state.get('favoritos') or []):,}",
                            "emblem-favorite-symbolic")
        self._tarjeta_cifra(cifras, "En curso",
                            f"{len(self.state.get('progreso') or {}):,}",
                            "media-playback-start-symbolic")
        meter(pagina, cifras)

        columnas = caja(False, 14)
        columnas.set_homogeneous(True)

        sesion = caja(True, 10, "panel")
        etiqueta(sesion, "SESIÓN", "eyebrow")
        etiqueta(sesion, "Conexión con el proveedor", "section")
        self._fila_dato(sesion, "Servidor", self.api.host)
        self._fila_dato(sesion, "Usuario", usuario)
        self._fila_dato(sesion, "Estado", resumen(info))
        if vence:
            self._fila_dato(sesion, "Vencimiento", vence)
        maximo = info.get("max_connections")
        if maximo:
            self._fila_dato(sesion, "Conexiones",
                            f"{info.get('active_cons', '0')} de {maximo}")
        formatos = info.get("allowed_output_formats")
        if isinstance(formatos, list) and formatos:
            self._fila_dato(sesion, "Formatos", ", ".join(str(f) for f in formatos))
        acciones = caja(False, 8)
        boton(acciones, "Actualizar cuenta", self._actualizar_cuenta, "primary",
              icono_nombre="view-refresh-symbolic")
        boton(acciones, "Actualizar catálogo", self._recargar_catalogo, "secondary",
              icono_nombre="folder-download-symbolic")
        meter(sesion, acciones)
        meter(columnas, sesion, True)

        datos = caja(True, 10, "panel")
        etiqueta(datos, "EN ESTE EQUIPO", "eyebrow")
        etiqueta(datos, "Tus datos", "section")
        etiqueta(datos, "El catálogo se guarda en caché durante 6 horas para "
                       "abrir la app al instante. El progreso y Mi lista viven "
                       "solo en este equipo.", "muted", wrap=True, max_chars=52)
        self._fila_dato(datos, "En Mi lista", f"{len(self.state.get('favoritos') or []):,} títulos")
        self._fila_dato(datos, "Con progreso", f"{len(self.state.get('progreso') or {}):,} títulos")
        self._fila_dato(datos, "Volumen", f"{self.state.get('volumen', 100)} %")
        acciones2 = caja(False, 8)
        boton(acciones2, "Cerrar sesión", self._cerrar_sesion, "danger",
              icono_nombre="system-log-out-symbolic")
        boton(acciones2, "Borrar progreso", self._borrar_progreso, "ghost")
        meter(datos, acciones2)
        meter(columnas, datos, True)
        meter(pagina, columnas)

        acerca = caja(False, 10, "panel-dark")
        etiqueta(acerca, "AresTV 2.0", "section-sm")
        meter(acerca, caja(False, 0), True)
        etiqueta(acerca, "Reproductor mpv integrado  ·  Xtream Codes", "dim")
        meter(pagina, acerca)
        self.show_all()

    def _tarjeta_cifra(self, padre, nombre, valor, icono_nombre):
        tarjeta = caja(True, 6, "inset")
        fila = caja(False, 8)
        imagen = icono(icono_nombre, 15)
        imagen.get_style_context().add_class("dim")
        meter(fila, imagen)
        etiqueta(fila, nombre, "account-row-label")
        meter(tarjeta, fila)
        etiqueta(tarjeta, valor, "title-sm")
        meter(padre, tarjeta, True)
        return tarjeta

    def _fila_dato(self, padre, nombre, valor):
        fila = caja(False, 12)
        etiqueta(fila, nombre, "account-row-label")
        meter(fila, caja(False, 0), True)
        widget = etiqueta(fila, str(valor), "account-row-value", xalign=1,
                          wrap=True, lineas=2)
        widget.set_justify(Gtk.Justification.RIGHT)
        meter(padre, fila)
        return widget

    def _actualizar_cuenta(self):
        if not self.api:
            return
        self._notificar("Actualizando cuenta…", "info")

        def listo(info):
            self.info = info
            self._notificar("Cuenta actualizada", "check")
            self.account()

        self._hilo(self.api.cuenta, listo,
                   lambda mensaje: self._notificar(mensaje, "error"))

    def _cerrar_sesion(self):
        dialogo = Gtk.MessageDialog(
            transient_for=self, modal=True, text="¿Cerrar sesión?",
            secondary_text="Se olvidarán las credenciales guardadas. Tu lista y "
                           "tu progreso se conservan.",
        )
        dialogo.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialogo.add_button("Cerrar sesión", Gtk.ResponseType.OK)
        dialogo.get_widget_for_response(Gtk.ResponseType.OK).get_style_context().add_class("danger")
        respuesta = dialogo.run()
        dialogo.destroy()
        if respuesta != Gtk.ResponseType.OK:
            return
        self._detener_reproductor(guardar=True)
        self._en_reproductor = False
        self._restaurar_ventana()
        self.api = None
        self.info = {}
        self.rows = {}
        self.groups = {}
        self.catalogo_cargado = False
        self.catalogo_error = None
        self.catalogo_ts = 0
        self.ticket += 1
        self.series_cache.clear()
        self.movie_cache.clear()
        self._clave_actual = None
        try:
            import sesion
            sesion.borrar()
        except Exception:  # noqa: BLE001
            pass
        self._actualizar_chrome()
        self.account()

    def _borrar_progreso(self):
        dialogo = Gtk.MessageDialog(
            transient_for=self, modal=True, text="¿Borrar el progreso de reproducción?",
            secondary_text="Mi lista se conserva. Esta acción no se puede deshacer.",
        )
        dialogo.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialogo.add_button("Borrar progreso", Gtk.ResponseType.OK)
        respuesta = dialogo.run()
        dialogo.destroy()
        if respuesta != Gtk.ResponseType.OK:
            return
        self.state["progreso"] = {}
        self._guardar_estado()
        self._notificar("Progreso borrado", "check")
        self.account()
