"""El icono de Orbe, dibujado en vectorial: el orbe brillante con la flecha del agente,
sobre un fondo oscuro con la forma redondeada de los iconos de macOS."""

from __future__ import annotations

from AppKit import (
    NSAffineTransform,
    NSBezierPath,
    NSColor,
    NSColorSpace,
    NSGradient,
    NSGraphicsContext,
    NSImage,
    NSMakeRect,
    NSShadow,
)

ARROW = [(0, 0), (0, 22), (6, 17), (10, 26), (14, 24), (10, 15), (17, 15)]


def rgb(r, g, b, a=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)


def draw_icon(size: float = 1024) -> NSImage:
    def draw(rect):
        s = rect.size.width
        # Fondo: la retícula de iconos de macOS deja ~10 % de margen alrededor.
        inset = s * 0.098
        box = NSMakeRect(inset, inset, s - 2 * inset, s - 2 * inset)
        radius = box.size.width * 0.225
        bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(box, radius, radius)
        NSGraphicsContext.saveGraphicsState()
        drop = NSShadow.alloc().init()
        drop.setShadowColor_(rgb(0, 0, 0, 0.35))
        drop.setShadowBlurRadius_(s * 0.02)
        drop.setShadowOffset_((0, -s * 0.008))
        drop.set()
        rgb(0.06, 0.05, 0.10).set()
        bg.fill()
        NSGraphicsContext.restoreGraphicsState()
        NSGradient.alloc().initWithStartingColor_endingColor_(
            rgb(0.16, 0.12, 0.28), rgb(0.04, 0.04, 0.08)).drawInBezierPath_angle_(bg, -90)

        # Orbe con resplandor
        cx, cy, r = s * 0.48, s * 0.53, s * 0.235
        orb = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(cx - r, cy - r, 2 * r, 2 * r))
        NSGraphicsContext.saveGraphicsState()
        glow = NSShadow.alloc().init()
        glow.setShadowColor_(rgb(0.55, 0.35, 1.0, 0.9))
        glow.setShadowBlurRadius_(s * 0.09)
        glow.setShadowOffset_((0, 0))
        glow.set()
        rgb(0.45, 0.35, 1.0).set()
        orb.fill()
        NSGraphicsContext.restoreGraphicsState()
        NSGradient.alloc().initWithColors_atLocations_colorSpace_(
            [rgb(0.98, 0.85, 1.0), rgb(0.85, 0.45, 0.98), rgb(0.55, 0.35, 1.0),
             rgb(0.22, 0.50, 1.0), rgb(0.15, 0.35, 0.95)],
            [0.0, 0.25, 0.55, 0.85, 1.0],
            NSColorSpace.sRGBColorSpace(),
        ).drawInBezierPath_relativeCenterPosition_(orb, (-0.38, 0.42))

        # Flecha del agente, blanca, apuntando al orbe desde abajo a la derecha
        k = s * 0.0135
        ox, oy = cx + r * 0.25, cy - r * 0.05
        arrow = NSBezierPath.bezierPath()
        for i, (x, y) in enumerate(ARROW):
            point = (ox + x * k, oy - y * k)
            arrow.moveToPoint_(point) if i == 0 else arrow.lineToPoint_(point)
        arrow.closePath()
        arrow.setLineJoinStyle_(1)
        NSGraphicsContext.saveGraphicsState()
        shade = NSShadow.alloc().init()
        shade.setShadowColor_(rgb(0.05, 0.02, 0.2, 0.55))
        shade.setShadowBlurRadius_(s * 0.025)
        shade.setShadowOffset_((s * 0.006, -s * 0.012))
        shade.set()
        rgb(1, 1, 1).set()
        arrow.fill()
        NSGraphicsContext.restoreGraphicsState()
        arrow.setLineWidth_(s * 0.008)
        rgb(0.30, 0.20, 0.65).set()
        arrow.stroke()
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_((size, size), False, draw)
