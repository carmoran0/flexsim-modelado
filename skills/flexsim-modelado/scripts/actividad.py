#!/usr/bin/env python3
"""¿A qué hora pasa algo en esta zona? Busca los momentos de más movimiento para elegir las tomas.

Una toma grabada a una hora tranquila sale vacía (medido: recepción a las 05:55 no tenía nada;
a las 10:36 un camión descargaba y un lote llenaba las cintas). Este script abre el mismo .fsm que
se va a grabar, lo simula sin interfaz a pasos cortos con las semillas por defecto (las mismas
que usa la interfaz tras «Reiniciar») y cuenta entradas y salidas de cada objeto en cada paso.

    py -3.12 actividad.py modelo.fsm --objetos "Processor_Descarga,Separator_Liberacion" --grupo recepcion
                          --objetos "Queue_Buffer_Frio,Rack_Frio" --grupo frio
                          [--desde 5 --hasta 15] [--paso 30] [--ventana 300] [--json actividad.json]

Para cada grupo saca las ventanas de `--ventana` segundos con más movimientos (entradas +
salidas de sus objetos) y el detalle paso a paso de la mejor. Necesita FlexSimPy (ver
references/flexsimpy.md): rutas con --fspy/--programa/--base o FLEXSIMPY_DIR, FLEXSIM_PROGRAM y
FLEXSIM_BASE_MODEL, como flexsim_check.py.
"""
import argparse
import io
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from flexsim_check import Sesion  # noqa: E402


def hhmm(t):
    t = int(t)
    return "%02d:%02d:%02d" % (t // 3600 % 24, t % 3600 // 60, t % 60)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    ap.add_argument("fsm")
    ap.add_argument("--objetos", action="append", required=True, help="nombres separados por comas (uno por grupo)")
    ap.add_argument("--grupo", action="append", help="nombre de cada grupo, en el mismo orden que --objetos")
    ap.add_argument("--desde", type=float, default=0, help="hora del modelo (h)")
    ap.add_argument("--hasta", type=float, default=24, help="hora del modelo (h)")
    ap.add_argument("--paso", type=float, default=30, help="s")
    ap.add_argument("--ventana", type=float, default=300, help="s")
    ap.add_argument("--json")
    ap.add_argument("--fspy", default=os.environ.get("FLEXSIMPY_DIR", ""))
    ap.add_argument("--programa", default=os.environ.get("FLEXSIM_PROGRAM", r"C:\Program Files\Autodesk\FlexSim 2027\program"))
    ap.add_argument("--base", default=os.environ.get("FLEXSIM_BASE_MODEL", ""))
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    except AttributeError:
        pass
    if not a.fspy:
        sys.exit("Falta --fspy (carpeta con FlexSimPy.pyd) o FLEXSIMPY_DIR")
    grupos = [[o.strip() for o in g.split(",") if o.strip()] for g in a.objetos]
    nombres_g = (a.grupo or []) + ["grupo%d" % (i + 1) for i in range(len(grupos))][len(a.grupo or []):]
    todos = sorted({o for g in grupos for o in g})
    consulta = ("string r = \"\"; Array n = [%s]; for (int i = 1; i <= n.length; i++) { Object o = model().find(n[i]); "
                "if (!objectexists(o)) { r = r + \"-1;-1;-1|\"; continue; } "
                "r = r + string.fromNum(o.stats.input.value) + \";\" + string.fromNum(o.stats.output.value) + \";\" "
                "+ string.fromNum(o.subnodes.length) + \"|\"; } return r;" % ", ".join('"%s"' % o for o in todos))
    # ruta absoluta ANTES de arrancar FlexSim: al abrir el modelo base cambia el directorio de trabajo
    # y una ruta relativa se buscaría en la carpeta del modelo base (sale un diálogo que bloquea)
    fsm = os.path.abspath(a.fsm).replace("\\", "/")
    if not os.path.exists(fsm):
        sys.exit("No existe el modelo: " + fsm)
    json_salida = os.path.abspath(a.json) if a.json else None
    s = Sesion(a.fspy, a.programa, a.base or None)
    s.c.open(fsm)
    s.c.reset()
    t = a.desde * 3600
    if t > 0:
        s.c.runToTime(t)
    filas, previo = [], None
    while t < a.hasta * 3600:
        t += a.paso
        s.c.runToTime(t)
        v = [[float(x) for x in f.split(";")] for f in (s.x(consulta) or "").split("|") if f]
        actual = dict(zip(todos, v))
        faltan = [o for o, x in actual.items() if x[0] < 0]
        if faltan:
            print("No existen en el modelo:", faltan)
            os._exit(1)
        if previo:
            filas.append({"t": t, **{o: [actual[o][0] - previo[o][0], actual[o][1] - previo[o][1], actual[o][2]]
                                     for o in todos}})
        previo = actual
    ancho = max(1, int(round(a.ventana / a.paso)))
    resultado = {}
    for nombre, g in zip(nombres_g, grupos):
        mov = [sum(f[o][0] + f[o][1] for o in g) for f in filas]
        ventanas = sorted(((sum(mov[i:i + ancho]), filas[i]["t"] - a.paso) for i in range(max(1, len(mov) - ancho + 1))),
                          reverse=True)
        elegidas = []
        for m, t0 in ventanas:                      # las mejores, sin solaparse
            if m <= 0 or len(elegidas) >= 5:
                break
            if all(abs(t0 - e[1]) >= a.ventana for e in elegidas):
                elegidas.append((m, t0))
        resultado[nombre] = [{"inicio": hhmm(t0), "inicio_s": t0, "movimientos": m} for m, t0 in elegidas]
        print("== %s (%s)" % (nombre, ", ".join(g)))
        for e in resultado[nombre]:
            print("   %s  %d movimientos en %d s" % (e["inicio"], e["movimientos"], a.ventana))
        if elegidas:
            t0 = elegidas[0][1]
            print("   detalle de la mejor (entradas/salidas/contenido):")
            for f in filas:
                if t0 < f["t"] <= t0 + a.ventana:
                    print("     %s  " % hhmm(f["t"]) + "  ".join("%s %d/%d/%d" % (o, *f[o]) for o in g))
    if json_salida:
        json.dump({"grupos": dict(zip(nombres_g, grupos)), "mejores": resultado, "filas": filas},
                  io.open(json_salida, "w", encoding="utf-8"), ensure_ascii=False)
    os._exit(0)                                     # FlexSimPy suele morir al cerrar: salir sin su limpieza


if __name__ == "__main__":
    main()
