#!/usr/bin/env python3
"""Cámara virtual: graba tomas de la vista 3D de un modelo FlexSim fotograma a fotograma.

En lugar de grabar la pantalla, el propio modelo guarda la vista 3D (viewtofile) cada `dt`
segundos de simulación desde el OnMessage de un objeto que no interviene en la lógica. El vídeo
sale a la resolución que se pida y fluido aunque el ordenador no renderice en tiempo real, y la
grabación no depende de la ventana ni del ratón. Todas las tomas salen de UNA ejecución: cada toma
es una «pista» con su propia cadena de mensajes (parámetro 1 del mensaje = número de pista), así
que dos tomas que coinciden en el tiempo se graban a la vez, cada una con su cámara.

Ver references/video.md (método completo, detalles medidos y fallos conocidos).

Configuración (JSON):
    {
      "carpeta": "C:/proyecto/video",            fotogramas en <carpeta>/tomas/<toma>/, scripts en <carpeta>/fs/
      "objeto_camara": "Sink_Auxiliar",          objeto del modelo cuyo OnMessage hace de cámara
      "vista": "VIEW:/active/.../Perspective",   opcional (por defecto, la vista 3D de la pestaña «Modelo»)
      "ancho": 1920, "alto": 1080,                tamaño final; se renderiza `margen_inferior` px más alto
      "margen_inferior": 160,                     y el montaje recorta abajo el contador «FPS» de FlexSim
      "fps": 30, "formato": "jpg",
      "ocultar_astar": true,                      oculta el contorno azul de la rejilla A*
      "reloj_inicio": 0,                          hora del reloj (s) cuando Model.time = 0
      "tomas": [
        {"nombre": "recepcion", "inicio": "10:36", "velocidad": 6, "duracion": 60,
         "c0": [13, 25, 18, -50, 190], "c1": [19, 25, 17, -44, 215], "rotulo": "Recepción"}
      ]
    }
    inicio = hora del modelo («hh:mm[:ss]» o segundos); velocidad = s de simulación por s de vídeo;
    duracion = s de vídeo; c0 → c1 = cámara al empezar y al acabar: [x, y, radio, rx, rz]
    (x, y = punto al que mira; radio = distancia; rx = inclinación, −90 cenital; rz = giro,
    0 = cámara al sur mirando al norte, positivo = gira hacia el este).

Uso:
    python camara_video.py config.json                 escribe fs/camara_instalar.fs, previas.fs y grabar.fs
    python camara_video.py config.json --solo a,b      fs/previas_solo.fs y fs/grabar_solo.fs (solo esas tomas)
    python camara_video.py config.json --hoja          hoja de contacto de las previas (necesita Pillow)
    python camara_video.py config.json --clips         fotogramas → <carpeta>/clips/<toma>.mp4 con reloj y rótulo

En FlexSim (con interfaz), con el modelo abierto, una vista 3D abierta y la consola de script
(Depurar > Consola de Script):
    executefsfile("C:/proyecto/video/fs/camara_instalar.fs", 1);    una vez por sesión de FlexSim
    executefsfile("C:/proyecto/video/fs/previas.fs", 1);            2 fotogramas por toma, para encuadrar
    executefsfile("C:/proyecto/video/fs/grabar.fs", 1);             todas las tomas
El segundo parámetro de executefsfile tiene que ser 1. Cada script resetea el modelo, lo pone a
máxima velocidad y lo para cuando acaba la última toma.
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys

NL = chr(10)
VISTA_DEFECTO = "VIEW:/active/MainPanel/BackPanel/SplitterXPane/SplitterYPane/TabPane/TabControl/Perspective"

# OnMessage: param(1) = objeto que envía, param(2) = número de pista
TRIGGER = """Object current = ownerobject(c);
int k = param(2);
string p = "k" + string.fromNum(k, 0) + "_";
if (current.labels.assert(p + "on", 0).value == 0) { return 0; }
treenode v = node(current.labels["cam_vista"].value);
int n = current.labels[p + "n"].value; int tot = current.labels[p + "total"].value;
double u = 0; if (tot > 1) { u = n / (tot - 1.0); } u = u * u * (3 - 2 * u);
Array cam = [0, 0, 0, 0, 0];
Array nombres = ["x", "y", "r", "rx", "rz"];
for (int i = 1; i <= 5; i++) {
  double a = current.labels[p + "c0" + nombres[i]].value; double b = current.labels[p + "c1" + nombres[i]].value;
  cam[i] = a + (b - a) * u;
}
setcameradirection(v, cam[1], cam[2], cam[3], cam[4], 0, cam[5]);
viewtofile(v, current.labels[p + "dir"].value + "/f" + string.fromNum(100000 + n, 0) + ".%(ext)s", %(w)d, %(h)d);
current.labels[p + "n"].value = n + 1;
if (n + 1 < tot) { senddelayedmessage(current, current.labels[p + "dt"].value, current, k); }
else {
  current.labels[p + "on"].value = 0;
  current.labels["cam_activas"].value -= 1;
  if (current.labels["cam_activas"].value <= 0) { stop(); }
}
return 0;"""


def segundos(v):
    if isinstance(v, (int, float)):
        return float(v)
    partes = [float(x) for x in str(v).split(":")]
    while len(partes) < 3:
        partes.append(0.0)
    return partes[0] * 3600 + partes[1] * 60 + partes[2]


def esc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace(NL, " ")


class Config:
    def __init__(self, ruta):
        c = json.load(io.open(ruta, encoding="utf-8"))
        self.carpeta = c["carpeta"].replace("\\", "/").rstrip("/")
        self.objeto = c["objeto_camara"]
        self.vista = c.get("vista", VISTA_DEFECTO)
        self.ancho, self.alto = int(c.get("ancho", 1920)), int(c.get("alto", 1080))
        self.margen = int(c.get("margen_inferior", 160))
        self.fps = int(c.get("fps", 30))
        self.ext = c.get("formato", "jpg")
        self.ocultar_astar = bool(c.get("ocultar_astar", True))
        self.reloj0 = segundos(c.get("reloj_inicio", 0))
        self.tomas = c["tomas"]
        for i, t in enumerate(self.tomas, 1):
            t["k"] = i
            t["t0"] = segundos(t["inicio"])
        self.fs = os.path.join(self.carpeta, "fs")
        os.makedirs(self.fs, exist_ok=True)


def instalar(cfg):
    codigo = TRIGGER % {"ext": cfg.ext, "w": cfg.ancho, "h": cfg.alto + cfg.margen}
    lineas = ["/* Instala la cámara virtual en el OnMessage de %s (no cambia la lógica del modelo) */" % cfg.objeto,
              'treenode cam = model().find("%s");' % cfg.objeto,
              "if (!objectexists(cam)) return -1;",
              'treenode vn = cam.as(Object).find(">variables").subnodes.assert("messagetrigger");',
              'vn.value = "%s";' % esc(codigo),
              "enablecode(vn, 1); buildnodeflexscript(vn); rebindobjectattributes(cam);"]
    if cfg.ocultar_astar:
        lineas += ["/* el navegador A* dibuja el contorno de su rejilla (rectángulo azul): se oculta */",
                   'treenode nav = model().find("AStarNavigator");',
                   'if (objectexists(nav)) { treenode dm = nav.as(Object).find(">variables/drawMode"); '
                   'if (objectexists(dm)) dm.value = 0; }']
    lineas.append("return 1;")
    return NL.join(lineas) + NL


def grabar(cfg, previa=False, solo=None):
    """Script que resetea el modelo, programa las pistas y lo pone en marcha.

    No borra nada: generar los scripts no debe tocar fotogramas ya grabados (los de las tomas que no
    se regraban). Los fotogramas nuevos sobrescriben a los viejos con el mismo nombre y el clip usa
    solo los `duracion × fps` primeros."""
    lineas = ["/* %s */" % ("Previas: dos fotogramas por toma (inicio y final)" if previa else "Grabación de las tomas"),
              'Object cam = model().find("%s");' % cfg.objeto,
              "resetmodel();",
              'cam.labels.assert("cam_vista", "").value = "%s";' % cfg.vista]
    n_pistas = 0
    for t in cfg.tomas:
        if solo and t["nombre"] not in solo:
            continue
        carpeta = cfg.carpeta + "/tomas/" + ("_previa/" if previa else "") + t["nombre"]
        os.makedirs(carpeta, exist_ok=True)
        dt, tot = t["velocidad"] / float(cfg.fps), int(round(t["duracion"] * cfg.fps))
        if previa:
            dt, tot = t["velocidad"] * t["duracion"], 2
        p = "k%d_" % t["k"]
        lineas.append("/* %s */" % t["nombre"])
        lineas.append('cam.labels.assert("%sdir", "").value = "%s";' % (p, carpeta))
        for nom, val in (("n", 0), ("total", tot), ("dt", dt), ("on", 1)):
            lineas.append('cam.labels.assert("%s%s", 0).value = %r;' % (p, nom, val))
        for pref in ("c0", "c1"):
            for nom, val in zip(("x", "y", "r", "rx", "rz"), t[pref]):
                lineas.append('cam.labels.assert("%s%s%s", 0).value = %r;' % (p, pref, nom, float(val)))
        lineas.append("senddelayedmessage(cam, %r, cam, %d);" % (t["t0"], t["k"]))
        n_pistas += 1
    lineas += ['cam.labels.assert("cam_activas", 0).value = %d;' % n_pistas,
               "runspeed(100000);", "go();", "return %d;" % n_pistas]
    return NL.join(lineas) + NL


def ffmpeg(args_ff):
    exe = args_ff.ffmpeg or os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        sys.exit("No encuentro ffmpeg: --ffmpeg <ruta> o variable FFMPEG")
    return exe


def fuente(nombre):
    ruta = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", nombre).replace("\\", "/")
    return ruta.replace(":", "\\:")


def clip(cfg, t, exe):
    """Fotogramas → mp4 con el reloj del modelo (hh:mm), la velocidad y un rótulo."""
    carpeta = os.path.join(cfg.carpeta, "tomas", t["nombre"])
    salida = os.path.join(cfg.carpeta, "clips", t["nombre"] + ".mp4")
    os.makedirs(os.path.dirname(salida), exist_ok=True)
    reloj = "(%r+%r+%r*n/%d)" % (cfg.reloj0, t["t0"], float(t["velocidad"]), cfg.fps)
    hh = "mod(floor(%s/3600)\\,24)" % reloj
    mm = "mod(floor(%s/60)\\,60)" % reloj
    rotulo = t.get("rotulo", t["nombre"]).replace(":", "\\:").replace("'", "")
    f, fb = fuente("segoeui.ttf"), fuente("segoeuib.ttf")
    vf = ("crop=%d:%d:0:0," % (cfg.ancho, cfg.alto) +
          "drawbox=x=40:y=40:w=420:h=92:color=black@0.45:t=fill,"
          "drawtext=fontfile='%s':text='%%{eif\\:%s\\:d\\:2}\\:%%{eif\\:%s\\:d\\:2}':x=64:y=52:fontsize=56:fontcolor=white,"
          "drawtext=fontfile='%s':text='hora del modelo':x=250:y=62:fontsize=24:fontcolor=white@0.85,"
          "drawtext=fontfile='%s':text='acelerado ×%s':x=250:y=92:fontsize=24:fontcolor=white@0.85,"
          "drawbox=x=0:y=ih-84:w=iw:h=84:color=black@0.45:t=fill,"
          "drawtext=fontfile='%s':text='%s':x=48:y=h-62:fontsize=34:fontcolor=white,format=yuv420p"
          % (fb, hh, mm, f, f, ("%g" % t["velocidad"]).replace(".", ","), f, rotulo))
    total = int(round(t["duracion"] * cfg.fps))
    hay = len([f for f in os.listdir(carpeta) if f.endswith("." + cfg.ext)])
    if hay < total:
        print("   aviso: %s tiene %d de %d fotogramas (¿grabación sin terminar?)" % (t["nombre"], hay, total))
    r = subprocess.run([exe, "-hide_banner", "-y", "-framerate", str(cfg.fps), "-start_number", "100000",
                        "-i", os.path.join(carpeta, "f%06d." + cfg.ext), "-frames:v", str(min(hay, total)),
                        "-vf", vf, "-c:v", "libx264",
                        "-preset", "medium", "-crf", "18", "-r", str(cfg.fps), salida],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        sys.stderr.write(r.stderr.decode("utf-8", "replace")[-2000:])
        sys.exit("ffmpeg falló con la toma " + t["nombre"])
    return salida


def hoja(cfg):
    from PIL import Image, ImageDraw
    W, H = 480, 270
    tomas = [t for t in cfg.tomas if os.path.isdir(os.path.join(cfg.carpeta, "tomas", "_previa", t["nombre"]))]
    im = Image.new("RGB", (2 * W, max(1, len(tomas)) * H), "white")
    for i, t in enumerate(tomas):
        for j in range(2):
            f = os.path.join(cfg.carpeta, "tomas", "_previa", t["nombre"], "f%d.%s" % (100000 + j, cfg.ext))
            if not os.path.exists(f):
                continue
            a = Image.open(f).convert("RGB").crop((0, 0, cfg.ancho, cfg.alto)).resize((W, H))
            ImageDraw.Draw(a).text((6, 6), "%s %s" % (t["nombre"], "inicio" if j == 0 else "final"), fill=(255, 255, 0))
            im.paste(a, (j * W, i * H))
    salida = os.path.join(cfg.carpeta, "tomas", "_previa", "hoja.png")
    im.save(salida)
    return salida


def main():
    ap = argparse.ArgumentParser(description=__doc__.split(NL)[0])
    ap.add_argument("config")
    ap.add_argument("--solo", help="tomas separadas por comas")
    ap.add_argument("--hoja", action="store_true")
    ap.add_argument("--clips", action="store_true")
    ap.add_argument("--ffmpeg")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    except AttributeError:
        pass
    cfg = Config(a.config)
    if a.hoja:
        print("hoja de previas:", hoja(cfg))
        return
    if a.clips:
        exe = ffmpeg(a)
        for t in cfg.tomas:
            carpeta = os.path.join(cfg.carpeta, "tomas", t["nombre"])
            if os.path.isdir(carpeta) and any(f.endswith("." + cfg.ext) for f in os.listdir(carpeta)):
                print("clip:", clip(cfg, t, exe))
        return
    if a.solo:
        solo = [s.strip() for s in a.solo.split(",") if s.strip()]
        faltan = [s for s in solo if s not in [t["nombre"] for t in cfg.tomas]]
        if faltan:
            sys.exit("tomas desconocidas: %s" % faltan)
        io.open(os.path.join(cfg.fs, "previas_solo.fs"), "w", encoding="utf-8", newline=NL).write(grabar(cfg, True, solo))
        io.open(os.path.join(cfg.fs, "grabar_solo.fs"), "w", encoding="utf-8", newline=NL).write(grabar(cfg, False, solo))
        print("fs/previas_solo.fs y fs/grabar_solo.fs:", solo)
        return
    io.open(os.path.join(cfg.fs, "camara_instalar.fs"), "w", encoding="utf-8", newline=NL).write(instalar(cfg))
    io.open(os.path.join(cfg.fs, "previas.fs"), "w", encoding="utf-8", newline=NL).write(grabar(cfg, previa=True))
    io.open(os.path.join(cfg.fs, "grabar.fs"), "w", encoding="utf-8", newline=NL).write(grabar(cfg))
    tot = sum(int(round(t["duracion"] * cfg.fps)) for t in cfg.tomas)
    print("tomas: %d | fotogramas: %d | scripts en %s" % (len(cfg.tomas), tot, cfg.fs))
    for t in cfg.tomas:
        h = int(t["t0"])
        print("  %-20s %02d:%02d:%02d ×%g %4.0f s de vídeo -> %s" % (t["nombre"], h // 3600, h % 3600 // 60, h % 60,
                                                                   t["velocidad"], t["duracion"], t.get("rotulo", "")))


if __name__ == "__main__":
    main()
