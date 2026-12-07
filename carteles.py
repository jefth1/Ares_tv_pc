"""Carátulas y fondos: descarga acotada, caché y dibujo con esquinas redondeadas."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
import math
import cairo
import requests
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib

pool = ThreadPoolExecutor(max_workers=6)
cache = OrderedDict()
cache_hd = OrderedDict()
MAX_CACHE = 160
MAX_CACHE_HD = 10


def _descargar(url, max_px):
    if urlsplit(url).scheme != "https":
        return None
    limite = 12_000_000 if max_px > 600 else 5_000_000
    with requests.get(url, timeout=(4, 9), stream=True,
                      headers={"User-Agent": "AresTV/1.0"}) as response:
        response.raise_for_status()
        loader = GdkPixbuf.PixbufLoader()
        loader.connect(
            "size-prepared",
            lambda l, w, h: l.set_size(
                max(1, int(w * min(1, max_px / max(w, h)))),
                max(1, int(h * min(1, max_px / max(w, h)))),
            ),
        )
        size = 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > limite:
                raise ValueError("Imagen demasiado grande")
            loader.write(chunk)
        loader.close()
        return loader.get_pixbuf()


def _recordar(store, key, pix, limite):
    store[key] = pix
    store.move_to_end(key)
    while len(store) > limite:
        store.popitem(last=False)


class Cartel(Gtk.DrawingArea):
    """Dibuja una imagen recortada o contenida, con placeholder y caché."""

    def __init__(self, source=None, height=180, radius=12, fit="cover",
                 max_px=360, placeholder=True, scrim=None, width=None):
        super().__init__()
        self.set_size_request(width or 40, height)
        self.radius = radius
        self.fit = fit
        self.max_px = max_px
        self.placeholder = placeholder
        self.scrim = scrim
        self.pix = None
        self.future = None
        self.alive = True
        self.connect("destroy", self._cerrar)
        self.connect("draw", self._dibujar)
        self._cargar(source)

    def _cerrar(self, *_):
        self.alive = False
        if self.future:
            self.future.cancel()

    def _cargar(self, source):
        if not source:
            return
        if isinstance(source, GdkPixbuf.Pixbuf):
            self.pix = source
            return
        if isinstance(source, Path):
            try:
                self.pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(source), 1600, 1600, True)
            except GLib.Error:
                self.pix = None
            return
        if not isinstance(source, str) or not source.startswith("https://"):
            return
        store = cache_hd if self.max_px > 600 else cache
        limite = MAX_CACHE_HD if self.max_px > 600 else MAX_CACHE
        key = (source, self.max_px)
        if key in store:
            self.pix = store[key]
            store.move_to_end(key)
            return
        self.future = pool.submit(_descargar, source, self.max_px)
        self.future.add_done_callback(
            lambda f: GLib.idle_add(self._recibir, key, store, limite, f))

    def _recibir(self, key, store, limite, future):
        if not self.alive or future.cancelled():
            return False
        try:
            pix = future.result()
        except Exception as exc:
            return False
        if pix:
            _recordar(store, key, pix, limite)
            self.pix = pix
            self.queue_draw()
        return False

    def _redondo(self, cr, w, h):
        r = min(self.radius, w / 2, h / 2)
        if r <= 0:
            cr.rectangle(0, 0, w, h)
            return
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _dibujar(self, _widget, cr):
        w = max(1, self.get_allocated_width())
        h = max(1, self.get_allocated_height())
        self._redondo(cr, w, h)
        cr.clip()
        if self.placeholder:
            grad = cairo.LinearGradient(0, 0, w, h)
            grad.add_color_stop_rgb(0, 0.106, 0.125, 0.173)
            grad.add_color_stop_rgb(1, 0.137, 0.157, 0.208)
            cr.set_source(grad)
            cr.paint()
            if not self.pix:
                cr.set_source_rgba(1, 1, 1, 0.045)
                r = min(w, h) * 0.12
                cx, cy = w / 2, h / 2
                cr.arc(cx, cy, r, 0, 2 * math.pi)
                cr.fill()
                cr.set_source_rgba(1, 1, 1, 0.10)
                cr.move_to(cx - r * 0.22, cy - r * 0.38)
                cr.line_to(cx + r * 0.42, cy)
                cr.line_to(cx - r * 0.22, cy + r * 0.38)
                cr.close_path()
                cr.fill()
        if self.pix:
            pw, ph = self.pix.get_width(), self.pix.get_height()
            if pw <= 0 or ph <= 0:
                return False
            if self.fit == "contain":
                margen = 0.06
                escala = min((w * (1 - margen * 2)) / pw, (h * (1 - margen * 2)) / ph)
            else:
                escala = max(w / pw, h / ph)
            dw, dh = pw * escala, ph * escala
            cr.save()
            cr.translate((w - dw) / 2, (h - dh) / 2)
            cr.scale(escala, escala)
            Gdk.cairo_set_source_pixbuf(cr, self.pix, 0, 0)
            cr.paint()
            cr.restore()
        if self.scrim:
            self._dibujar_scrim(cr, w, h)
        return False

    def _dibujar_scrim(self, cr, w, h):
        if self.scrim == "hero":
            horizontal = cairo.LinearGradient(0, 0, w, 0)
            horizontal.add_color_stop_rgba(0.0, 0.055, 0.063, 0.082, 0.55)
            horizontal.add_color_stop_rgba(0.55, 0.055, 0.063, 0.082, 0.22)
            horizontal.add_color_stop_rgba(1.0, 0.055, 0.063, 0.082, 0.0)
            cr.set_source(horizontal)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            vertical = cairo.LinearGradient(0, 0, 0, h)
            vertical.add_color_stop_rgba(0.0, 0.055, 0.063, 0.082, 0.0)
            vertical.add_color_stop_rgba(0.55, 0.055, 0.063, 0.082, 0.10)
            vertical.add_color_stop_rgba(1.0, 0.055, 0.063, 0.082, 0.55)
            cr.set_source(vertical)
            cr.rectangle(0, 0, w, h)
            cr.fill()
        else:
            vertical = cairo.LinearGradient(0, 0, 0, h)
            vertical.add_color_stop_rgba(0.0, 0.055, 0.063, 0.082, 0.10)
            vertical.add_color_stop_rgba(0.5, 0.055, 0.063, 0.082, 0.42)
            vertical.add_color_stop_rgba(1.0, 0.055, 0.063, 0.082, 0.94)
            cr.set_source(vertical)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            horizontal = cairo.LinearGradient(0, 0, w, 0)
            horizontal.add_color_stop_rgba(0.0, 0.055, 0.063, 0.082, 0.90)
            horizontal.add_color_stop_rgba(0.48, 0.055, 0.063, 0.082, 0.72)
            horizontal.add_color_stop_rgba(0.72, 0.055, 0.063, 0.082, 0.30)
            horizontal.add_color_stop_rgba(1.0, 0.055, 0.063, 0.082, 0.0)
            cr.set_source(horizontal)
            cr.rectangle(0, 0, w, h)
            cr.fill()
