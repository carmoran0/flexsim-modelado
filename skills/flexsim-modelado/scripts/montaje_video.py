#!/usr/bin/env python3
"""Monta un vídeo por escenas: voz grabada + clips (animaciones y tomas de FlexSim), sincronizados.

Para cada escena:
  1. Toma la voz (recorta el silencio del principio y del final y normaliza el volumen). Si falta,
     puede generar una voz sintética de Windows para revisar el montaje (no para entregar).
  2. La transcribe con faster-whisper (tiempos por palabra) y la alinea con el texto de la escena:
     así sabe en qué segundo empieza cada frase aunque el narrador cambie alguna palabra.
  3. Coloca cada pieza en la frase indicada («desde»). Dentro de una animación con «frases»
     (segundo de la animación → frase), cada tramo se acelera o frena entre 0,7× y 1,4×, o se
     congela, para que lo que aparece coincida con lo que se dice. Una toma dura al menos
     `min_toma` s (si no cabe, acorta la pieza anterior).
  4. Une las piezas, pone la voz y un fundido corto, y al final une las escenas y escribe un .srt
     con el texto de las escenas y los tiempos de la voz.

Plan (JSON):
    {
      "trabajo": "C:/proyecto/video/_trabajo",
      "salida": "C:/proyecto/video/salida/video.mp4",
      "ffmpeg": "C:/ruta/ffmpeg.exe",                (opcional: también variable FFMPEG o el PATH)
      "idioma": "es", "vocabulario": "FlexSim, OTIF, FEFO, AMR",
      "voz_sintetica": "Microsoft Helena Desktop",   (opcional; sin ella, una escena sin audio es un error)
      "fps": 30, "ancho": 1920, "alto": 1080, "min_toma": 5, "cola": 0.8, "fundido": 0.35,
      "escenas": [
        {"nombre": "03", "audio": "C:/proyecto/video/audio/escena03.m4a",
         "texto": "Los camiones no llegan porque sí... Después el equipo de recepción inspecciona el lote...",
         "piezas": [
           {"tipo": "toma", "clip": "C:/proyecto/video/clips/recepcion.mp4", "desde": null, "desfase": 0},
           {"tipo": "anim", "clip": "C:/proyecto/anim/03.mp4", "desde": "Después el equipo de recepción",
            "frases": [[0, "Después el equipo de recepción inspecciona el lote"], [6.5, "El lote queda en cuarentena"]]}
         ]}
      ]
    }
    desde: null = al empezar la escena; "primeras palabras de una frase del texto"; "@fin" = cuando
    acaba la pieza anterior; "@3.5" = a los 3,5 s. En vez de «frases» se puede dar «frases_de»: un
    archivo con líneas «a-b «frase»» (el formato del comentario inicial de las animaciones HTML).

Uso:
    python montaje_video.py plan.json                    montaje completo
    python montaje_video.py plan.json --escena 03        solo esa escena (<trabajo>/escena_03.mp4)
    python montaje_video.py plan.json --rehacer          vuelve a transcribir y a codificar
    python montaje_video.py plan.json --textos guion.md  escribe el texto de cada escena para grabarlo

Necesita ffmpeg y, para alinear la voz, faster-whisper (pip install faster-whisper). Sin
faster-whisper reparte las frases en proporción al número de palabras (peor sincronía).
"""
import argparse
import difflib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import wave

NL = chr(10)


# ------------------------------------------------------------------ utilidades
class Montaje:
    def __init__(self, plan_ruta):
        self.p = json.load(io.open(plan_ruta, encoding="utf-8"))
        self.trab = self.p["trabajo"]
        os.makedirs(self.trab, exist_ok=True)
        self.ffmpeg = self.p.get("ffmpeg") or os.environ.get("FFMPEG") or shutil.which("ffmpeg")
        if not self.ffmpeg or not os.path.exists(self.ffmpeg):
            sys.exit("No encuentro ffmpeg: \"ffmpeg\" en el plan, variable FFMPEG o en el PATH")
        self.fps = int(self.p.get("fps", 30))
        self.ancho, self.alto = int(self.p.get("ancho", 1920)), int(self.p.get("alto", 1080))
        self.min_toma = float(self.p.get("min_toma", 5))
        self.cola = float(self.p.get("cola", 0.8))
        self.fundido = float(self.p.get("fundido", 0.35))
        self.modelo = None

    def ff(self, args):
        r = subprocess.run([self.ffmpeg, "-hide_banner", "-y"] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            sys.stderr.write(r.stderr.decode("utf-8", "replace")[-3000:])
            raise RuntimeError("ffmpeg falló: " + " ".join(args[:6]))

    def duracion(self, ruta):
        if ruta.lower().endswith(".wav"):
            with wave.open(ruta) as w:
                return w.getnframes() / float(w.getframerate())
        r = subprocess.run([self.ffmpeg, "-hide_banner", "-i", ruta], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr.decode("utf-8", "replace"))
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def norm(palabra):
    s = unicodedata.normalize("NFD", palabra.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", s)


def palabras(texto):
    return [p for p in (norm(w) for w in re.split(r"[\s\-–—/]+", texto)) if p]


def frases_de_archivo(ruta):
    """[(segundo, frase)] de líneas «a-b «frase»» (el comentario inicial de una animación HTML)."""
    t = io.open(ruta, encoding="utf-8").read()
    m = re.search(r"<script>\s*/\*(.*?)\*/", t, re.S)
    bloque = m.group(1) if m else t
    return [(float(a), re.sub(r"\s+", " ", f).strip())
            for a, _, f in re.findall(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\s+«(.*?)»", bloque, re.S)]


# ------------------------------------------------------------------ voz
def voz_sintetica(m, texto, ruta, voz):
    """Voz de Windows (System.Speech) para revisar el montaje sin grabación."""
    t = texto.replace(" %", " por ciento").replace("%", " por ciento").replace("±", " más menos ")
    tmp = ruta + ".txt"
    io.open(tmp, "w", encoding="utf-8").write(t)
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$s.SelectVoice('%s'); $s.Rate = 1; $s.SetOutputToWaveFile('%s'); "
          "$s.Speak([IO.File]::ReadAllText('%s', [Text.Encoding]::UTF8)); $s.Dispose()"
          % (voz.replace("'", "''"), ruta.replace("'", "''"), tmp.replace("'", "''")))
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


def preparar_voz(m, esc, rehacer):
    nombre = esc["nombre"]
    fuente, origen = esc.get("audio"), "grabación"
    if not fuente or not os.path.exists(fuente):
        voz = m.p.get("voz_sintetica")
        if not voz:
            sys.exit("Falta el audio de la escena %s (y no hay \"voz_sintetica\" en el plan)" % nombre)
        fuente, origen = os.path.join(m.trab, "tts_%s.wav" % nombre), "voz sintética"
        if rehacer or not os.path.exists(fuente):
            voz_sintetica(m, esc["texto"], fuente, voz)
    salida = os.path.join(m.trab, "voz_%s.wav" % nombre)
    if rehacer or not os.path.exists(salida) or os.path.getmtime(salida) < os.path.getmtime(fuente):
        m.ff(["-i", fuente, "-af",
              "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.15,"
              "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.25,areverse,"
              "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "1", salida])
    return salida, origen


def transcribir(m, esc, wav, rehacer):
    """[(palabra, inicio, fin)] con faster-whisper, o [] si no está instalado."""
    js = os.path.join(m.trab, "voz_%s.json" % esc["nombre"])
    if not rehacer and os.path.exists(js) and os.path.getmtime(js) > os.path.getmtime(wav):
        return json.load(io.open(js, encoding="utf-8"))
    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError:
        print("   aviso: sin faster-whisper; las frases se colocan en proporción al texto")
        return []
    if m.modelo is None:
        # CPU int8: va bien con el modelo «small»; en GPU suelen faltar las DLL de CUDA (cublas)
        m.modelo = WhisperModel(m.p.get("modelo_whisper", "small"), device="cpu", compute_type="int8")
    # se pasa el audio ya decodificado (16 kHz): evita depender de la versión de PyAV
    w16 = os.path.join(m.trab, "voz16_%s.wav" % esc["nombre"])
    m.ff(["-i", wav, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", w16])
    with wave.open(w16) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = m.modelo.transcribe(pcm, language=m.p.get("idioma", "es"), word_timestamps=True, vad_filter=False,
                                  initial_prompt=m.p.get("vocabulario") or None)
    out = [(w.word.strip(), w.start, w.end) for s in segs for w in s.words]
    json.dump(out, io.open(js, "w", encoding="utf-8"), ensure_ascii=False)
    return out


class Alineacion:
    """Hace corresponder cada palabra del texto con un instante de la grabación."""

    def __init__(self, texto, oidas, dur):
        self.g = palabras(texto)
        oidas = [(norm(p), a, b) for p, a, b in oidas if norm(p)]
        self.t = [None] * len(self.g)
        if oidas:
            sm = difflib.SequenceMatcher(None, self.g, [p for p, _, _ in oidas], autojunk=False)
            for i, j, k in sm.get_matching_blocks():
                for d in range(k):
                    self.t[i + d] = oidas[j + d][1]
        conocidos = [(i, x) for i, x in enumerate(self.t) if x is not None]
        if not conocidos:
            self.t = [dur * i / max(1, len(self.g)) for i in range(len(self.g))]
            return
        for i in range(len(self.t)):
            if self.t[i] is None:
                antes = [c for c in conocidos if c[0] < i]
                despues = [c for c in conocidos if c[0] > i]
                if antes and despues:
                    (i0, t0), (i1, t1) = antes[-1], despues[0]
                    self.t[i] = t0 + (t1 - t0) * (i - i0) / (i1 - i0)
                elif antes:
                    self.t[i] = min(dur, antes[-1][1] + 0.3 * (i - antes[-1][0]))
                else:
                    self.t[i] = max(0.0, despues[0][1] - 0.3 * (despues[0][0] - i))

    def buscar(self, frase, desde=0):
        f = palabras(frase)[:6]
        if not f:
            return None
        mejor, pos = 0.0, None
        for i in range(desde, len(self.g)):
            r = difflib.SequenceMatcher(None, f, self.g[i:i + len(f)]).ratio()
            if r > mejor:
                mejor, pos = r, i
        return pos if mejor >= 0.6 else None

    def instante(self, frase, desde=0):
        i = self.buscar(frase, desde)
        return None if i is None else max(0.0, self.t[i] - 0.15)


# ------------------------------------------------------------------ escenas
def tramos(m, esc, al, dur):
    piezas = []
    for p in esc["piezas"]:
        desde = p.get("desde")
        if desde is None:
            ini = 0.0
        elif desde == "@fin":
            ini = None
        elif str(desde).startswith("@"):
            ini = float(str(desde)[1:])
        else:
            ini = al.instante(desde)
            if ini is None:
                print("   aviso: no encuentro «%s» en la escena %s; entra cuando acaba la pieza anterior"
                      % (desde, esc["nombre"]))
        piezas.append(dict(p, ini=ini, desfase=float(p.get("desfase", 0))))
    for k, p in enumerate(piezas):
        if p["ini"] is None:
            ant = piezas[k - 1] if k else None
            p["ini"] = 0.0 if ant is None else ant["ini"] + (m.duracion(ant["clip"]) if ant["tipo"] == "anim" else 8.0)
    for k, p in enumerate(piezas):
        p["fin"] = piezas[k + 1]["ini"] if k + 1 < len(piezas) else dur
        if p["fin"] <= p["ini"] + 0.5:
            p["fin"] = p["ini"] + 0.5
    for k in range(1, len(piezas)):
        p, ant = piezas[k], piezas[k - 1]
        if p["tipo"] == "toma" and p["fin"] - p["ini"] < m.min_toma:
            p["ini"] = max(ant["ini"] + 3.0, p["fin"] - m.min_toma)
            ant["fin"] = p["ini"]
    for k in range(1, len(piezas)):
        piezas[k]["ini"] = piezas[k - 1]["fin"]
    return [p for p in piezas if p["fin"] - p["ini"] > 0.2]


def anclas(pieza, al):
    """[(segundo de la animación, segundo de la escena)] de las frases de la animación en su tramo."""
    frases = pieza.get("frases") or (frases_de_archivo(pieza["frases_de"]) if pieza.get("frases_de") else [])
    ini, fin = pieza["ini"], pieza["fin"]
    out, desde = [], 0
    for t_anim, frase in frases:
        i = al.buscar(frase, desde)
        if i is None:
            continue
        t = max(0.0, al.t[i] - 0.15)
        if ini - 0.5 <= t < fin:
            out.append((float(t_anim), max(t, ini)))
            desde = i
    if out and abs(out[0][1] - ini) < 1.5:
        out[0] = (out[0][0], ini)
    if not out or out[0][1] > ini + 0.05:
        t0 = out[0][0] - (out[0][1] - ini) if out else pieza["desfase"]
        out.insert(0, (max(0.0, t0), ini))
    limpio = [out[0]]
    for a, s in out[1:]:
        if a > limpio[-1][0] + 0.3 and s > limpio[-1][1] + 0.3:
            limpio.append((a, s))
    return limpio


def trozo(m, src, src_ini, src_dur, out_dur, salida, velocidad=1.0):
    vf = ("trim=start=%.3f:duration=%.3f,setpts=(PTS-STARTPTS)*%.4f,fps=%d,scale=%d:%d,"
          "tpad=stop_mode=clone:stop_duration=%.3f,trim=duration=%.3f,setpts=PTS-STARTPTS,format=yuv420p"
          % (src_ini, max(0.04, src_dur), velocidad, m.fps, m.ancho, m.alto, max(0.0, out_dur) + 1, out_dur))
    m.ff(["-i", src, "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-r", str(m.fps), salida])


def escena(m, esc, rehacer):
    wav, origen = preparar_voz(m, esc, rehacer)
    dur_voz = m.duracion(wav)
    oidas = transcribir(m, esc, wav, rehacer)
    al = Alineacion(esc["texto"], oidas, dur_voz)
    dur = dur_voz + m.cola
    piezas = tramos(m, esc, al, dur)
    carpeta = os.path.join(m.trab, "escena_%s" % esc["nombre"])
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    os.makedirs(carpeta)
    lista, informe = [], []
    for k, p in enumerate(piezas):
        largo = p["fin"] - p["ini"]
        d_src = m.duracion(p["clip"])
        if p["tipo"] != "anim":
            sal = os.path.join(carpeta, "%02d.mp4" % k)
            ini_src = min(p["desfase"], max(0.0, d_src - 1))
            trozo(m, p["clip"], ini_src, min(largo, d_src - ini_src), largo, sal)
            lista.append(sal)
            informe.append("%5.1f-%5.1f %s %s" % (p["ini"], p["fin"], p["tipo"], os.path.basename(p["clip"])))
            continue
        an = anclas(p, al)
        cortes = an + [(d_src, p["fin"])]
        for j in range(len(an)):
            (a0, s0), (a1, s1) = cortes[j], cortes[j + 1]
            dur_out, dur_src = s1 - s0, max(0.04, min(a1, d_src) - a0)
            if j == len(an) - 1:
                vel, dur_src = 1.0, min(dur_src, dur_out)       # último tramo: a su ritmo; congela o corta
            else:
                vel = min(1.4, max(0.7, dur_out / dur_src))     # ajusta el ritmo a la voz
            sal = os.path.join(carpeta, "%02d_%02d.mp4" % (k, j))
            trozo(m, p["clip"], a0, dur_src, dur_out, sal, vel)
            lista.append(sal)
        informe.append("%5.1f-%5.1f anim %s (%d anclas)" % (p["ini"], p["fin"], os.path.basename(p["clip"]), len(an)))
    txt = os.path.join(carpeta, "lista.txt")
    io.open(txt, "w", encoding="utf-8").write("".join("file '%s'%s" % (os.path.basename(x), NL) for x in lista))
    mudo = os.path.join(carpeta, "imagen.mp4")
    m.ff(["-f", "concat", "-safe", "0", "-i", txt, "-c", "copy", mudo])
    salida = os.path.join(m.trab, "escena_%s.mp4" % esc["nombre"])
    f = m.fundido
    m.ff(["-i", mudo, "-i", wav, "-filter_complex",
          "[0:v]trim=duration=%.3f,setpts=PTS-STARTPTS,fade=t=in:st=0:d=%.2f,fade=t=out:st=%.3f:d=%.2f[v];"
          "[1:a]apad=whole_dur=%.3f,afade=t=out:st=%.3f:d=%.2f[a]" % (dur, f, dur - f, f, dur, dur - f, f),
          "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-r", str(m.fps),
          "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", "%.3f" % dur, salida])
    subs, k = [], 0                       # subtítulos: texto de la escena con los tiempos de la voz
    for tok in esc["texto"].split():
        c = len(palabras(tok))
        if c == 0:
            if subs:
                subs[-1] = (subs[-1][0] + " " + tok, subs[-1][1], subs[-1][2])
            continue
        i0, i1 = min(k, len(al.t) - 1), min(k + c - 1, len(al.t) - 1)
        subs.append((tok, al.t[i0], al.t[i1] + 0.35))
        k += c
    return {"nombre": esc["nombre"], "salida": salida, "duracion": dur, "origen": origen, "piezas": informe,
            "subs": subs}


def srt(resultados, ruta):
    def ts(x):
        h, r = divmod(max(0.0, x), 3600)
        mi, s = divmod(r, 60)
        return ("%02d:%02d:%06.3f" % (h, mi, s)).replace(".", ",")

    def dos_lineas(txt, ancho=46):
        if len(txt) <= ancho:
            return txt
        mitad = len(txt) // 2
        cortes = [i for i, ch in enumerate(txt) if ch == " "]
        if not cortes:
            return txt
        i = min(cortes, key=lambda c: abs(c - mitad))
        return txt[:i] + NL + txt[i + 1:]

    bloques, base = [], 0.0
    for r in resultados:
        grupo, g0, g1 = [], None, None
        for p, a, b in r["subs"]:
            if g0 is None:
                g0 = a
            grupo.append(p)
            g1 = b
            if b - g0 > 6 or len(" ".join(grupo)) > 80 or (p.endswith((".", "?", "!", ":", ";")) and b - g0 > 1.5):
                bloques.append([base + g0, base + g1, " ".join(grupo)])
                grupo, g0 = [], None
        if grupo:
            bloques.append([base + g0, base + g1, " ".join(grupo)])
        base += r["duracion"]
    for i in range(len(bloques) - 1):
        bloques[i][1] = min(bloques[i][1], bloques[i + 1][0] - 0.04)
    io.open(ruta, "w", encoding="utf-8").write(NL.join(
        "%d" % (i + 1) + NL + ts(a) + " --> " + ts(b) + NL + dos_lineas(t) + NL for i, (a, b, t) in enumerate(bloques)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split(NL)[0])
    ap.add_argument("plan")
    ap.add_argument("--escena", action="append", help="nombre de la escena (se puede repetir)")
    ap.add_argument("--rehacer", action="store_true")
    ap.add_argument("--textos", help="escribe en este .md el texto de cada escena, para grabar la voz")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    except AttributeError:
        pass
    m = Montaje(a.plan)
    escenas = m.p["escenas"]
    if a.textos:
        md = ["# Textos para grabar la voz", "", "Un archivo de audio por escena. Se puede decir con otras palabras:",
              "el montaje busca en la grabación dónde empieza cada frase.", ""]
        for e in escenas:
            md += ["## Escena %s" % e["nombre"], "", e["texto"], ""]
        io.open(a.textos, "w", encoding="utf-8").write(NL.join(md))
        print("escrito", a.textos)
        return
    if a.escena:
        escenas = [e for e in escenas if e["nombre"] in a.escena]
    res = []
    for e in escenas:
        print("escena %s..." % e["nombre"], flush=True)
        r = escena(m, e, a.rehacer)
        print("   %.1f s (%s)" % (r["duracion"], r["origen"]))
        for x in r["piezas"]:
            print("   " + x)
        res.append(r)
    if a.escena:
        return
    txt = os.path.join(m.trab, "escenas.txt")
    io.open(txt, "w", encoding="utf-8").write("".join("file '%s'%s" % (os.path.basename(r["salida"]), NL) for r in res))
    final = m.p["salida"]
    os.makedirs(os.path.dirname(os.path.abspath(final)), exist_ok=True)
    m.ff(["-f", "concat", "-safe", "0", "-i", txt, "-c", "copy", "-movflags", "+faststart", final])
    srt(res, os.path.splitext(final)[0] + ".srt")
    total = sum(r["duracion"] for r in res)
    print("vídeo: %s  %d:%02d" % (final, total // 60, total % 60))
    sinteticas = [r["nombre"] for r in res if r["origen"] != "grabación"]
    if sinteticas:
        print("AVISO: escenas con voz sintética:", sinteticas)


if __name__ == "__main__":
    main()
