# Vídeo del modelo: tomas de FlexSim y montaje con la voz

Cómo grabar un vídeo de presentación de un modelo FlexSim (tomas de la vista 3D con el modelo en
marcha) y montarlo con animaciones y la voz del usuario, sin grabar la pantalla. Probado con
FlexSim 2027 en Windows: 10 tomas, 17 animaciones y 12 grabaciones de voz → 8:25 de vídeo a
1920 × 1080.

## Índice

1. Por qué no grabar la pantalla
2. Flujo
3. La cámara virtual (`scripts/camara_video.py`)
4. Elegir la hora de cada toma (`scripts/actividad.py`)
5. Encuadrar: previas y hoja de contacto
6. Grabar y convertir en clips
7. Montar con la voz (`scripts/montaje_video.py`)
8. Detalles medidos de la interfaz de FlexSim
9. Fallos conocidos

## 1. Por qué no grabar la pantalla

- Un modelo grande no se renderiza a 30 fps en un portátil: grabada la pantalla, la toma sale a
  tirones, y depende de que nadie toque la ventana durante minutos.
- `viewtofile(vista, ruta, ancho, alto)` guarda la vista 3D a cualquier resolución aunque la
  ventana sea más pequeña o esté tapada. Si el propio modelo la llama cada `dt` segundos de
  simulación, el vídeo sale fluido a `dt × fps` segundos de simulación por segundo de vídeo, por
  lento que renderice el ordenador (medido: unos 10 fotogramas por segundo a 1920 × 1240 con una
  RTX 3050 portátil; 14.000 fotogramas en unos 25 minutos).
- La interfaz sí hace falta: sin interfaz (FlexSimPy con `showGUI=False`) no hay vista 3D, y con
  `showGUI=True` tampoco se abre ninguna sola (`createview` de la plantilla `Perspective` desde
  `evaluate()` falla). Se abre el modelo en FlexSim, se abre una vista 3D (Vista > Modelo 3D) y
  se ejecutan los scripts desde la consola de script.

## 2. Flujo

1. **Guion**: qué se ve en cada escena y en qué frase entra cada pieza (animación o toma).
2. **Horas con movimiento** (`actividad.py`): una toma a una hora tranquila sale vacía.
3. **Configuración de tomas** (JSON) → `camara_video.py` genera los `.fs`.
4. **Previas** (2 fotogramas por toma) → hoja de contacto → corregir cámaras.
5. **Grabación** de todas las tomas en una ejecución → `camara_video.py --clips`.
6. **Voz**: un archivo por escena (`montaje_video.py --textos` escribe lo que hay que leer).
   Mientras no la haya, la voz sintética de Windows sirve para revisar el montaje.
7. **Montaje** (`montaje_video.py`) → vídeo y `.srt`. Revisar fotogramas en los puntos de entrada.

## 3. La cámara virtual

`scripts/camara_video.py config.json` escribe en `<carpeta>/fs/`:

- `camara_instalar.fs`: pone el código de la cámara en el `OnMessage` de un objeto que no
  interviene en la lógica (`objeto_camara`, p. ej. un Sink auxiliar fuera de la nave) y oculta el
  contorno azul de la rejilla A\*. Una vez por sesión de FlexSim (o tras reabrir el modelo).
- `previas.fs` y `grabar.fs`: resetean el modelo, cargan en etiquetas del objeto cámara los datos
  de cada toma, programan el primer mensaje de cada una a su hora (`senddelayedmessage(cam, t0,
  cam, k)`), `runspeed(100000)` y `go()`.

En cada mensaje, el trigger interpola la cámara entre `c0` y `c1` (suavizado), la coloca con
`setcameradirection`, guarda el fotograma y se reenvía el mensaje `dt` segundos después. El
parámetro del mensaje es el número de pista: varias tomas que coinciden en el tiempo se graban en
la misma ejecución, cada una con su cámara. Cuando acaba la última pista, `stop()`.

Cámara = `[x, y, radio, rx, rz]`: punto al que mira, distancia, inclinación (−90 cenital, −45 a
−55 suele ir bien) y giro (0 = cámara al sur mirando al norte; positivo = la cámara gira hacia el
este; 180 = desde el norte). Para que un recurso se vea bien: radio 15-25 m; para la nave
entera de 100 × 60 m: radio ~75 con inclinación −50.

Velocidad: personas y carretillas de cerca, ×3-×6; zonas, ×6-×8; nave entera, ×20. Duración: más
de lo que dure la frase en la voz (el montaje recorta; si falta, congela el último fotograma).

## 4. Elegir la hora de cada toma

Lo que más estropeó la primera grabación: recepción a las 05:55 y cámara de frío a las 07:15, y no
pasaba nada en pantalla. `scripts/actividad.py modelo.fsm --objetos "A,B,C" --grupo zona ...`
simula sin interfaz a pasos de 30 s con las semillas por defecto (las que usa la interfaz tras
«Reiniciar», así que la grabación ve lo mismo) y da las ventanas de 5 min con más entradas y
salidas de cada grupo, con el detalle paso a paso de la mejor. Elige objetos que se VEAN: el
separador que llena las cintas, la playa de donde salen las carretillas, la estantería a la que
entran. Después, una previa a esa hora para confirmarlo.

## 5. Encuadrar

`previas.fs` graba solo 2 fotogramas por toma (el primero a la hora de inicio con `c0`, el
segundo al final con `c1`) en `tomas/_previa/`, en segundos. `camara_video.py config.json --hoja`
monta una hoja de contacto (inicio | final de cada toma) para revisarla de un vistazo. Se
corrige la configuración, se regenera y se repite. Una toma suelta: `--solo nombre` →
`previas_solo.fs` / `grabar_solo.fs`.

## 6. Grabar y convertir en clips

`grabar.fs` (o `grabar_solo.fs`). Se puede seguir el avance contando fotogramas en
`tomas/<toma>/`. Después, `camara_video.py config.json --clips` (ffmpeg en el PATH, en
`--ffmpeg` o en la variable `FFMPEG`): recorta la franja de abajo, pone el reloj del modelo
(hh:mm calculado del número de fotograma), la velocidad y un rótulo, y deja
`clips/<toma>.mp4`.

Los fotogramas ocupan mucho (JPG a 1920 × 1240: ~0,4 MB; 14.000 fotogramas ≈ 6 GB). Borrarlos
solo cuando los clips estén bien: sin ellos no se pueden cambiar los rótulos. Generar los
scripts no borra fotogramas (un generador anterior vaciaba todas las carpetas al regenerar y se
perdieron las tomas ya grabadas: ver errores.md).

## 7. Montar con la voz

`scripts/montaje_video.py plan.json`: una entrada por escena con su texto, su audio y sus piezas
(clip, tipo, frase de entrada). Lo que hace y por qué:

- **Voz**: recorta el silencio del principio y del final (las notas de voz del móvil traen
  0,9-1,6 s) y normaliza a −16 LUFS.
- **Alineación**: faster-whisper («small», CPU int8) da el tiempo de cada palabra; se alinea con
  el texto de la escena (`difflib`), así que el narrador puede decirlo con sus palabras. La
  pieza entra en la primera palabra de su frase `desde`. Comprobado en 5 puntos de entrada: todos
  caían en la palabra correcta.
- **Animaciones al ritmo de la voz**: si la pieza trae `frases` (segundo de la animación →
  frase), cada tramo entre frases se acelera o frena entre 0,7× y 1,4× y, si no basta, se congela
  o se corta. `frases_de` lee el formato «0-4 «frase»» del comentario inicial de una animación HTML.
- **Tomas**: a velocidad normal desde `desfase`, con duración mínima `min_toma` (si la frase
  siguiente llega antes, la pieza anterior se acorta).
- **Subtítulos**: el texto de la escena (bien escrito, con «FlexSim», nombres propios...) con los
  tiempos de la voz; la transcripción automática se equivoca con los términos técnicos.
- **Audios con otro nombre** (notas de voz «1 dic a las 10-23 p. m..m4a»): ordenarlos por la
  hora del nombre y, antes de usarlos, transcribirlos y comparar cada uno con el texto de todas
  las escenas para confirmar a cuál corresponde (los 12 casaron con su escena, 0,90-0,99).

## 8. Detalles medidos de la interfaz de FlexSim

- **La vista 3D** de la pestaña «Modelo»:
  `VIEW:/active/MainPanel/BackPanel/SplitterXPane/SplitterYPane/TabPane/TabControl/Perspective`
  (también `activedocumentnode()` desde la consola). Sus ajustes de cámara están en
  `>viewsettings` (`viewpointx`, `viewpointy`, `viewpointradius`, `viewpointrx`, `viewpointrz`,
  `viewfield`, `viewhidealllabels`...): `vista.find(">viewpointx")` no existe.
- **`setcameradirection(vista, x, y, radio, rx, ry, rz)`**: el tercer parámetro es la distancia
  (`viewpointradius`), no la z.
- **`viewtofile`** acepta .png, .bmp y .jpg (comprobado). JPG: ~0,4-0,5 MB por fotograma.
- **Contador «FPS»** verde: se dibuja en la imagen, abajo a la izquierda, a ~125-140 px del borde
  inferior, y no hay ajuste para quitarlo. Se renderiza 160 px más alto y se recorta.
- **Rectángulo azul** alrededor del modelo: el contorno de la rejilla del navegador A\*. Se oculta
  con `AStarNavigator > variables/drawMode = 0`.
- **Nombres de los objetos** sobre el modelo: «Modo presentación» en las propiedades de la vista
  (`viewhidealllabels = 1`).
- **Consola de script** (Depurar > Consola de Script): `executefsfile(ruta, 1)`; el resultado del
  `return` sale en «Valor». Para leer resultados largos, escribirlos a un fichero
  (`fileopen(ruta, "w")`, `fpt(texto)`, `fileclose()`). En su editor, Ctrl+A no selecciona todo:
  Ctrl+Inicio y luego Ctrl+Mayús+Fin, y Supr.
- **El reloj de FlexSim** de la barra de ejecución empieza en la fecha y hora de inicio del modelo
  (por defecto 8:00), no en 00:00: el reloj del clip se calcula aparte (`reloj_inicio`).
- **Automatizar la interfaz** (clics y teclado desde otro programa): con dos monitores, las
  capturas pueden salir del otro; y si el usuario usa el ordenador a la vez, el foco cambia entre
  acciones. Lanzar cada script con una sola acción y dejar que el modelo trabaje solo.

## 9. Fallos conocidos

Ver errores.md, filas 53-59: diálogo «cannot be found» que bloquea FlexSimPy (ruta relativa),
`executefsfile` que no hace nada (segundo parámetro), tomas vacías (hora sin actividad), scripts
que borran lo grabado, contador FPS y rectángulo azul en el vídeo, faster-whisper que no abre el
audio (PyAV) o no encuentra CUDA.
