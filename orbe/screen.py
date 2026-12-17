"""Captura de pantalla y conversión de coordenadas.

Claude trabaja en el espacio de píxeles de las capturas que le devolvemos. macOS mueve el
ratón en *puntos* (en Retina, 1 punto = 2 píxeles físicos). Esta clase reduce cada captura a
un tamaño fijo y traduce en ambos sentidos.
"""

from __future__ import annotations

import base64
import io
import os
import subprocess
import tempfile

import Quartz
from PIL import Image

from anthropic.tools import ToolError


class Screen:
    def __init__(self, max_long_edge: int = 1280, jpeg_quality: int = 85) -> None:
        bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        self.pt_w = int(bounds.size.width)
        self.pt_h = int(bounds.size.height)
        scale = min(1.0, max_long_edge / max(self.pt_w, self.pt_h))
        # Tamaño fijo de todas las capturas de la sesión, con la proporción de la pantalla.
        self.shot_w = round(self.pt_w * scale)
        self.shot_h = round(self.pt_h * scale)
        self.jpeg_quality = jpeg_quality

    # ---- coordenadas -------------------------------------------------------------------

    def to_points(self, coordinate: list[int] | tuple[int, int]) -> tuple[float, float]:
        """Píxeles de captura -> puntos de pantalla. Rechaza puntos fuera de la captura."""
        x, y = coordinate
        if not (0 <= x < self.shot_w and 0 <= y < self.shot_h):
            raise ToolError(f"[{x}, {y}] está fuera de la captura de {self.shot_w}x{self.shot_h}")
        return x * self.pt_w / self.shot_w, y * self.pt_h / self.shot_h

    def to_shot(self, x_pt: float, y_pt: float) -> tuple[int, int]:
        """Puntos de pantalla -> píxeles de captura."""
        return round(x_pt * self.shot_w / self.pt_w), round(y_pt * self.shot_h / self.pt_h)

    # ---- captura -----------------------------------------------------------------------

    def _capture(self, rect_pt: tuple[int, int, int, int] | None = None) -> Image.Image:
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            cmd = ["screencapture", "-x", "-t", "png"]
            if rect_pt:
                cmd.append("-R{},{},{},{}".format(*rect_pt))
            cmd.append(path)
            subprocess.run(cmd, check=True, timeout=10)
            img = Image.open(path)
            img.load()
            return img.convert("RGB")
        except subprocess.CalledProcessError as exc:
            raise ToolError(
                "No se pudo capturar la pantalla. ¿Tiene el terminal permiso de Grabación de pantalla?"
            ) from exc
        finally:
            os.unlink(path)

    def _encode(self, img: Image.Image) -> str:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.jpeg_quality)
        return base64.b64encode(buf.getvalue()).decode()

    def screenshot_b64(self) -> str:
        img = self._capture().resize((self.shot_w, self.shot_h), Image.LANCZOS)
        return self._encode(img)

    def zoom_b64(self, region: list[int]) -> str:
        """Captura una región (en píxeles de captura) a resolución completa, escalada para
        caber en el tamaño de una captura normal, conservando la proporción."""
        if len(region) != 4:
            raise ToolError("region debe ser [x0, y0, x1, y1]")
        x0, y0, x1, y1 = region
        if x1 <= x0 or y1 <= y0:
            raise ToolError("region vacía: x1 > x0 e y1 > y0")
        px0, py0 = self.to_points((x0, y0))
        px1, py1 = self.to_points((min(x1, self.shot_w - 1), min(y1, self.shot_h - 1)))
        rect = (int(px0), int(py0), max(1, int(px1 - px0)), max(1, int(py1 - py0)))
        img = self._capture(rect)
        img.thumbnail((self.shot_w, self.shot_h), Image.LANCZOS)
        return self._encode(img)
