#!/usr/bin/env python3
"""Genera docs/social-preview.png (1280x640), la imagen de vista previa social del repositorio.

Uso:
    python tools/social_preview.py [salida.png]

Requiere Pillow. La escena es una nave vista desde arriba: filas de estanterías
con palés, una carretilla, un AMR, luz de lucernarios y el nombre en el pasillo
central. Se dibuja a 2x en un lienzo mayor que la imagen, se gira como una cámara
cenital, se recorta y se reduce al final. El azar va sembrado: cada ejecución
da la misma imagen.
"""
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H, SS = 1280, 640, 2            # imagen final y sobremuestreo
CW, CH = 1700, 1100                # lienzo antes de girar y recortar (px de diseño)
ANGLE = -7                         # giro de la cámara, en grados
SEED = 8
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "docs" / "social-preview.png"

NAME = "flexsim-modelado"
TAGLINE = "Construye modelos de FlexSim con FlexScript y verifícalos ejecutándolos en FlexSim real."
URL = "github.com/carmoran0/flexsim-modelado"

# --- Paleta --------------------------------------------------------------
FLOOR = (168, 168, 162)            # hormigón pulido
INK = (24, 26, 28)
INK_SOFT = (30, 32, 34)
INK_MUTED = (60, 62, 64)
SAFETY = (226, 184, 36)            # líneas del pasillo y protectores de cabecero
BEAM = (222, 98, 36)               # largueros
UPRIGHT = (36, 80, 156)            # puntales
RACK_FLOOR = (70, 72, 74)          # suelo bajo las estanterías
SHADOW = (40, 42, 44)
FORKLIFT = (232, 176, 40)
FORKLIFT_DARK = (196, 146, 30)
CARTON = [(182, 142, 96), (166, 128, 86), (196, 160, 114), (172, 154, 124), (188, 136, 88), (204, 186, 150)]

# --- Nave (px de diseño, lienzo sin girar) --------------------------------
AISLE_Y0, AISLE_Y1 = 470, 676      # pasillo central, donde va el nombre
ROW = 88                           # dos estanterías espalda con espalda
GAP = 62                           # pasillo entre filas
BAY = 92                           # vano entre puntales: dos palés de frente
RACK_X0, RACK_X1 = 120, CW + 40
TEXT_X = 300

# --- Fuentes -------------------------------------------------------------
FONT_DIRS = [
    "C:/Windows/Fonts/",
    "/usr/share/fonts/truetype/dejavu/",
    "/System/Library/Fonts/Supplemental/",
    "/Library/Fonts/",
]
TITLE = [("bahnschrift.ttf", "Bold SemiCondensed"), ("DejaVuSansCondensed-Bold.ttf", None),
         ("Arial Narrow Bold.ttf", None), ("arialbd.ttf", None)]
BODY = [("bahnschrift.ttf", "SemiLight SemiCondensed"), ("DejaVuSansCondensed.ttf", None),
        ("Arial Narrow.ttf", None), ("arial.ttf", None)]
SMALL = [("bahnschrift.ttf", "SemiLight"), ("DejaVuSans.ttf", None), ("Arial.ttf", None), ("arial.ttf", None)]


def font(choices, size):
    for name, variation in choices:
        for d in FONT_DIRS:
            p = Path(d) / name
            if p.exists():
                f = ImageFont.truetype(str(p), round(size * SS))
                if variation:
                    try:
                        f.set_variation_by_name(variation)
                    except (OSError, ValueError):
                        pass
                return f
    return ImageFont.load_default()


def fit(choices, size, text, max_width):
    """La fuente más grande, hasta `size`, con la que `text` cabe en `max_width` px de diseño."""
    f = font(choices, size)
    while size > 8 and f.getlength(text) / SS > max_width:
        size -= 1
        f = font(choices, size)
    return f


# --- Utilidades ----------------------------------------------------------
def px(v):
    return round(v * SS)


def box(x0, y0, x1, y1):
    return [(x0 * SS, y0 * SS), (x1 * SS, y1 * SS)]


def clamp(v):
    return max(0, min(255, round(v)))


def smooth_noise(w, h, cell, amp, rnd):
    """Ruido suave en modo L centrado en 128 (±amp/2): rejilla aleatoria ampliada con bicúbica."""
    gw, gh = max(2, w // cell), max(2, h // cell)
    grid = Image.frombytes("L", (gw, gh), rnd.randbytes(gw * gh))
    return grid.resize((w, h), Image.BICUBIC).point(lambda v: clamp(128 + (v / 255 - 0.5) * amp))


def concrete(w, h, rnd):
    """Hormigón pulido: manchas grandes, vetas pequeñas y grano fino."""
    n = smooth_noise(w, h, 260, 14, rnd)
    n = ImageChops.add(n, smooth_noise(w, h, 24, 5, rnd), 1.0, -128)
    grain = Image.frombytes("L", (w, h), rnd.randbytes(w * h)).point(lambda v: clamp(128 + (v / 255 - 0.5) * 6))
    n = ImageChops.add(n, grain, 1.0, -128)
    return Image.merge("RGB", [n.point(lambda v, c=c: clamp(c + v - 128)) for c in FLOOR])


def soft_shadow(img, shapes, offset, blur, alpha, color=SHADOW):
    """Sombra difusa de una lista de rectángulos (x0, y0, x1, y1), desplazada `offset`."""
    m = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(m)
    for x0, y0, x1, y1 in shapes:
        d.rectangle(box(x0 + offset[0], y0 + offset[1], x1 + offset[0], y1 + offset[1]), fill=alpha)
    img.paste(color, (0, 0), m.filter(ImageFilter.GaussianBlur(px(blur))))


# --- Objetos -------------------------------------------------------------
def pallet(d, x0, y0, x1, y1, rnd, shadow=True):
    """Palé visto desde arriba: cajas, juntas entre ellas y el brillo del film."""
    c = rnd.choice(CARTON)
    if shadow:
        d.rectangle(box(x0 + 3, y0 + 4, x1 + 3, y1 + 4), fill=(0, 0, 0, 60))
    d.rectangle(box(x0, y0, x1, y1), fill=c)
    seam = tuple(int(v * 0.8) for v in c)
    nx, ny = rnd.choice(((2, 2), (2, 3), (3, 2), (1, 2)))
    for i in range(1, nx):
        x = x0 + (x1 - x0) * i / nx + rnd.uniform(-1.5, 1.5)
        d.line(box(x, y0, x, y1), fill=seam, width=px(0.8))
    for j in range(1, ny):
        y = y0 + (y1 - y0) * j / ny + rnd.uniform(-1.5, 1.5)
        d.line(box(x0, y, x1, y), fill=seam, width=px(0.8))
    d.polygon([(x0 * SS, y0 * SS), (x1 * SS, y0 * SS), ((x0 + (x1 - x0) * 0.35) * SS, y1 * SS)],
              fill=(255, 255, 255, 22))


def rack_rows():
    """Filas de estanterías (y0, y1) por encima y por debajo del pasillo central."""
    rows = []
    y = AISLE_Y0 - 18
    while y > -120:
        rows.append((y - ROW, y))
        y -= ROW + GAP
    y = AISLE_Y1 + 18
    while y < CH + 120:
        rows.append((y, y + ROW))
        y += ROW + GAP
    return rows


def racks(img, rows, rnd):
    soft_shadow(img, [(RACK_X0, y0, RACK_X1, y1) for y0, y1 in rows], (16, 22), 9, 150)
    d = ImageDraw.Draw(img, "RGBA")
    for y in (AISLE_Y0, AISLE_Y1):
        d.rectangle(box(0, y - 4, CW, y + 4), fill=SAFETY)
    for y0, y1 in rows:
        mid = (y0 + y1) / 2
        d.rectangle(box(RACK_X0, y0, RACK_X1, y1), fill=RACK_FLOOR)
        x = RACK_X0
        while x < RACK_X1:
            for hy0, hy1 in ((y0, mid - 1), (mid + 1, y1)):
                for k in range(2):
                    if rnd.random() < 0.1:          # ubicación vacía
                        continue
                    px0 = x + 5 + k * BAY / 2 + rnd.uniform(-1.5, 1.5)
                    pallet(d, px0, hy0 + 4 + rnd.uniform(-1, 1),
                           px0 + BAY / 2 - 10 + rnd.uniform(-2, 1), hy1 - 4 + rnd.uniform(-1, 1), rnd)
            x += BAY
        for y in (y0, mid - 1.5, y1 - 3):
            d.rectangle(box(RACK_X0, y, RACK_X1, y + 3), fill=BEAM)
        x = RACK_X0
        while x <= RACK_X1:
            d.rectangle(box(x - 3, y0 - 1, x + 3, y0 + 5), fill=UPRIGHT)
            d.rectangle(box(x - 3, y1 - 5, x + 3, y1 + 1), fill=UPRIGHT)
            x += BAY
        d.rectangle(box(RACK_X0 - 10, y0 - 2, RACK_X0 - 2, y1 + 2), fill=SAFETY)


def forklift(img, x, cy, rnd):
    """Carretilla contrapesada vista desde arriba con un palé en las horquillas (hacia la izquierda)."""
    y0, y1 = cy - 18, cy + 18
    soft_shadow(img, [(x, y0 - 1, x + 114, y1 + 1)], (6, 8), 4, 115, (30, 30, 30))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle(box(x + 46, y0, x + 114, y1), radius=px(8), fill=FORKLIFT)            # chasis
    d.rounded_rectangle(box(x + 97, y0 + 1, x + 114, y1 - 1), radius=px(7), fill=FORKLIFT_DARK)  # contrapeso
    d.rectangle(box(x + 56, y0 + 3, x + 92, y1 - 3), fill=(44, 44, 46))                         # tejadillo
    for y in (cy - 8, cy, cy + 8):
        d.line(box(x + 57, y, x + 91, y), fill=(92, 92, 96), width=px(1.2))
    d.ellipse(box(x + 100, cy - 2.5, x + 105, cy + 2.5), fill=(240, 120, 40))                   # rotativo
    d.rectangle(box(x + 39, y0 - 1, x + 46, y1 + 1), fill=(58, 58, 62))                         # mástil
    pallet(d, x, y0 - 1, x + 38, y1 + 1, rnd, shadow=False)


def amr(img, cx, cy, rnd):
    """AMR de palés: plataforma clara con su carga y el lídar delante (hacia la derecha)."""
    soft_shadow(img, [(cx - 40, cy - 26, cx + 40, cy + 26)], (6, 9), 4, 90, (30, 30, 30))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle(box(cx - 40, cy - 26, cx + 40, cy + 26), radius=px(10), fill=(236, 238, 240))
    pallet(d, cx - 30, cy - 20, cx + 30, cy + 20, rnd, shadow=False)
    d.ellipse(box(cx + 32, cy - 3, cx + 38, cy + 3), fill=(40, 42, 46))


def skylights(img):
    """Luz de los lucernarios: parches cálidos y difusos; fuera de ellos la nave queda en penumbra."""
    m = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(m)
    for gx in range(0, CW, 420):
        for gy in range(-60, CH, 300):
            d.rectangle(box(gx + 140, gy, gx + 330, gy + 150), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(px(40)))
    lit = img.point([clamp(v * 1.18 + t) for t in (10, 6, -6) for v in range(256)])
    return Image.composite(lit, img.point(lambda v: clamp(v * 0.84)), m)


def copy(img):
    """Nombre, frase y dirección, alineados en el pasillo central."""
    d = ImageDraw.Draw(img)
    room = 880                                   # hasta antes del AMR
    d.text((px(TEXT_X), px(AISLE_Y0 + 104)), NAME, font=fit(TITLE, 104, NAME, room), fill=INK, anchor="ls")
    d.text((px(TEXT_X + 4), px(AISLE_Y0 + 144)), TAGLINE, font=fit(BODY, 23, TAGLINE, room), fill=INK_SOFT, anchor="ls")
    d.text((px(TEXT_X + 4), px(AISLE_Y0 + 174)), URL, font=font(SMALL, 17), fill=INK_MUTED, anchor="ls")


def camera(img):
    """Gira el lienzo como una cámara cenital y recorta el encuadre final."""
    w, h = img.size
    img = img.rotate(ANGLE, resample=Image.BICUBIC, center=(w / 2, h / 2))
    left, top = round(w / 2 - px(70) - px(W) / 2), round(h / 2 + px(50) - px(H) / 2)
    return img.crop((left, top, left + px(W), top + px(H)))


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    rnd = random.Random(SEED)
    img = concrete(px(CW), px(CH), rnd)
    rows = rack_rows()
    racks(img, rows, rnd)
    below = [r for r in rows if r[0] > AISLE_Y1]          # de arriba abajo
    forklift(img, 584, (below[0][1] + below[1][0]) / 2, rnd)
    amr(img, 1240, AISLE_Y1 - 46, rnd)
    img = skylights(img)
    copy(img)
    img = camera(img).resize((W, H), Image.LANCZOS)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, optimize=True)
    print(f"{out} {img.size[0]}x{img.size[1]}")


if __name__ == "__main__":
    main()
