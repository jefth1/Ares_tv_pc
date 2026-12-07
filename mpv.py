"""Control de mpv: incrustado en una ventana X11, con IPC JSON y parada limpia."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path


class MpvError(Exception):
    pass


class MpvPlayer:
    def __init__(self, wid=None, volume=100):
        self.wid = wid
        self.volume = max(0, min(130, int(volume or 100)))
        self.proc = None
        self.temp = None
        self.socket_path = None
        self.embedded = wid is not None
        self._lock = threading.Lock()
        self._request_id = 0

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    @property
    def returncode(self):
        return None if self.proc is None else self.proc.returncode

    def start(self, url, start=0, title="AresTV", live=False):
        self.stop()
        mpv = shutil.which("mpv")
        if not mpv:
            local = Path(__file__).resolve().parent / "mpv.exe"
            if local.exists():
                mpv = str(local)
        if not mpv:
            raise MpvError("mpv no está instalado. Instálalo para reproducir el contenido.")
        self.temp = Path(tempfile.mkdtemp(prefix="arestv-"))
        os.chmod(self.temp, 0o700)
        self.socket_path = self.temp / "player"
        args = [
            mpv, "--no-config", "--no-terminal", "--no-input-default-bindings",
            "--no-osc", "--no-osd-bar", "--force-window=yes",
            "--keep-open=no", "--idle=no", f"--volume={self.volume}",
            "--hwdec=auto-safe", "--cache=yes",
            "--demuxer-max-bytes=64MiB", "--demuxer-readahead-secs=20",
            "--network-timeout=20", "--user-agent=AresTV/1.0",
            f"--title={title}",
            f"--input-ipc-server={self.socket_path}",
        ]
        if live:
            args.extend(["--cache-secs=3", "--cache-pause=no"])
        env = None
        if self.wid is not None:
            args.append(f"--wid={int(self.wid)}")
            # mpv no captura ratón ni teclado ni toca el cursor: los eventos
            # llegan a la interfaz, que muestra/oculta controles y cursor.
            args.extend(["--input-cursor=no", "--input-vo-keyboard=no",
                         "--cursor-autohide=no"])
            if os.name == "posix":
                # En una sesión Wayland mpv prefiere su backend Wayland, que
                # ignora --wid y abre una ventana aparte: el vídeo se ve fuera
                # del reproductor y en pantalla completa queda en negro.
                # Se fuerza X11 (XWayland), igual que la interfaz GTK.
                env = dict(os.environ)
                env.pop("WAYLAND_DISPLAY", None)
                env.pop("WAYLAND_SOCKET", None)
                args.append("--gpu-context=x11egl,x11vk,x11")
        if start and start > 0:
            args.append(f"--start={max(0, float(start)):.1f}")
        self.proc = subprocess.Popen(
            args + ["--playlist=-"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env=env,
        )
        try:
            self.proc.stdin.write((url + "\n").encode("utf-8"))
            self.proc.stdin.close()
        except (OSError, ValueError) as error:
            self.stop()
            raise MpvError("No se pudo enviar el contenido al reproductor.") from error
        # Espera breve a que mpv cree el socket; no bloquea la interfaz más de 1 s.
        limite = time.time() + 1.0
        while time.time() < limite and self.running:
            if self.socket_path.exists():
                return
            time.sleep(0.04)
        if not self.running and self.returncode not in (None, 0):
            codigo = self.returncode
            self.stop()
            raise MpvError(f"mpv terminó con el código {codigo}.")

    def _conectar(self):
        if not self.socket_path or not self.socket_path.exists():
            return None
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(0.45)
            sock.connect(str(self.socket_path))
            return sock
        except OSError:
            return None

    def batch(self, comandos):
        """Ejecuta varios comandos en una sola conexión y devuelve sus datos en orden."""
        if not self.running or not comandos:
            return [None] * len(comandos)
        with self._lock:
            sock = self._conectar()
            if sock is None:
                return [None] * len(comandos)
            respuestas = {}
            try:
                with sock:
                    for comando in comandos:
                        self._request_id += 1
                        rid = self._request_id
                        carga = {"command": list(comando), "request_id": rid}
                        sock.sendall((json.dumps(carga) + "\n").encode("utf-8"))
                        respuestas[rid] = None
                    pendientes = set(respuestas)
                    lector = sock.makefile("rb")
                    while pendientes:
                        linea = lector.readline()
                        if not linea:
                            break
                        try:
                            mensaje = json.loads(linea)
                        except ValueError:
                            continue
                        rid = mensaje.get("request_id")
                        if rid in pendientes:
                            pendientes.discard(rid)
                            respuestas[rid] = (mensaje.get("data")
                                               if mensaje.get("error") == "success"
                                               else None)
            except (OSError, ValueError):
                pass
            return [respuestas.get(rid) for rid in list(respuestas)]

    def command(self, *args):
        return self.batch([args])[0]

    def get(self, propiedad):
        return self.command("get_property", propiedad)

    def set(self, propiedad, valor):
        return self.command("set_property", propiedad, valor)

    def seek(self, segundos, modo="relative"):
        return self.command("seek", segundos, modo)

    def position(self):
        datos = self.batch([
            ("get_property", "time-pos"),
            ("get_property", "duration"),
            ("get_property", "percent-pos"),
        ])
        pos, dur, pct = datos
        return pos, dur, pct

    def tracks(self):
        pistas = self.get("track-list")
        return pistas if isinstance(pistas, list) else []

    def stop(self):
        proc = self.proc
        self.proc = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    try:
                        self._request_id += 1
                        sock = self._conectar()
                        if sock:
                            with sock:
                                sock.sendall((json.dumps({
                                    "command": ["quit"],
                                    "request_id": self._request_id,
                                }) + "\n").encode("utf-8"))
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=0.6)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        try:
                            proc.wait(timeout=0.8)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
            except OSError:
                pass
        if self.temp:
            shutil.rmtree(self.temp, ignore_errors=True)
        self.temp = None
        self.socket_path = None
