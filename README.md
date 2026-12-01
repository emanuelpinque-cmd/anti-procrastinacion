# anti-procrastinacion

Vigilante anti-procrastinación para las clases virtuales y las sesiones de estudio.
Corre en Arch Linux + Hyprland (Wayland). **Claude es el vigilante**: mira la pantalla y la cámara
con `claude -p` (usa la suscripción, no una API key) y decide con contexto.

> Estado (2026-11-30): vigilante (clases y estudio), detector local con auto-aprendizaje, integración con
> Super Productivity, app de escritorio, bitácora de todo el día, plan diario con deuda, evaluación
> periódica de Claude y guardián root. Pendiente: bloqueo de sitios a nivel sistema (fase 5) y reportes
> por Telegram (fase 7).

## Defensa en capas (modelo del queso suizo)

Ninguna defensa es perfecta: cada una es una **rebanada de queso suizo, con agujeros**. La idea es
apilarlas para que lo que se escapa por el agujero de una rebanada choque con la siguiente. Van desde
las más rápidas y chicas (segundos, dentro de una sesión) hasta las más lentas y grandes (días), que son
las que **te obligan a sentarte y abrir la app** aunque no quieras.

```mermaid
flowchart TD
    D["😴 Ganas de procrastinar"] --> R1
    R1["🧀 1 · Nivel 0 local<br/>segundos · gratis"] -->|se escapa| R2
    R2["🧀 2 · Revisión de Claude<br/>minutos · Haiku → Sonnet"] -->|se escapa| R3
    R3["🧀 3 · Castigo progresivo + confianza<br/>dentro de la sesión"] -->|se escapa| R4
    R4["🧀 4 · La sesión<br/>plan, descansos, evaluación, auditoría"] -->|no abriste ninguna sesión| R5
    R5["🧀 5 · El día<br/>bitácora + plan diario + popups"] -->|no cumpliste| R6
    R6["🧀 6 · Los días<br/>deuda + evaluación de Claude"] -->|intentás apagarlo| R7
    R7["🧀 7 · El sistema<br/>guardián root + compromiso con Claude"]
```

| # | Rebanada | Escala de tiempo | Qué atrapa | Su agujero (lo tapa la siguiente) |
|---|---|---|---|---|
| 1 | **Nivel 0 local**: lista negra de ventanas, detector de celular y persona (YOLOX), cámara tapada o congelada, disparadores | segundos | Instagram, WhatsApp o Steam al instante; celular en la mano; silla vacía; cámara tapada | No entiende el contexto: un YouTube del tema, un celular apoyado sin usar |
| 2 | **Revisión de Claude**: Haiku mira pantalla + cámara (y la foto de evidencia del celular); Sonnet confirma dudas y castigos fuertes | minutos | Distracciones con contexto ("es un Short de GTA, no tu TP"), la fachada (TP abierto, celular en la mano) | Solo ve momentos; entre revisiones hay huecos |
| 3 | **Castigo progresivo + confianza**: popup → cerrar pestaña → matar la app; cada falta baja la confianza y acerca las revisiones; 40 s de gracia | dentro de la sesión | Reincidir: cuanto más te distraés, más seguido te miran | Solo funciona si hay una sesión abierta |
| 4 | **La sesión**: plan pomodoro/flow sincronizado con SP, descansos con límite ("VOLVÉ"), evaluación al final, reparto de tiempo, auditoría | la sesión | Cortar antes, estirar descansos, "estudiar" sin aprender (la evaluación lo muestra) | Si no abrís ninguna sesión, no existe |
| 5 | **El día**: la bitácora registra todo el día (ocio, tiempo muerto, ausente); el plan diario exige X minutos **verificados** y, si vas atrasado, te persigue con popups que **abren la app** | el día | No sentarte a estudiar; procrastinar fuera de las sesiones (YouTube, saltar entre ventanas) | Un día malo se puede "dejar pasar" |
| 6 | **Los días**: lo que falta vuelve como **deuda +25%** (también como tarea en SP); cada 3 días **Claude evalúa con criterio propio**, detecta trampas en SP y la config y fija un **piso** que no podés bajar | días | Dejar pasar días, inflar SP con tareas chiquitas, bajar objetivos, borrar la deuda | Podrías intentar apagar todo el sistema |
| 7 | **El sistema**: el **guardián (root)** relanza la bitácora si la frenás y registra cada intento como TRAMPA; la regla de compromiso hace que Claude se niegue a desactivarlo; las auditorías y evaluaciones ven los logs | siempre | Apagar servicios, deshabilitarlos, editar la config para aflojar | Con sudo y voluntad se puede romper todo: por eso todo deja rastro |

### Cómo escalan las consecuencias

```
segundos   popup "TE ESTOY VIENDO"  →  se cierra la pestaña  →  se mata la app (Sonnet confirma)
minutos    baja la confianza  →  te revisan más seguido  →  vuelve a subir si te concentrás
sesión     "VOLVÉ" al pasarte del descanso  →  más duro cada 2 min  →  sesión "abandonada" (queda en el reporte)
día        popup "ESTUDIÁ" (abre la app)  →  más seguido y más duro cerca del límite  →  "NO LLEGÁS"
días       deuda +25% para mañana (y tarea en SP)  →  sin racha  →  la evaluación de Claude sube el piso
sistema    apagar algo  →  el guardián lo relanza  →  TRAMPA en el log  →  la evaluación lo ve
```

La recompensa va en sentido contrario: concentrarte sube la confianza (menos revisiones), cumplir el
plan suma **racha** y deja el resto del día libre, **sin culpa**.

## Cómo funciona

| Nivel | Quién | Cuándo | Qué hace |
|---|---|---|---|
| 0 | Local (gratis) | cada 3 s | Ventanas visibles contra las listas, píxeles de la cámara (tapada / congelada / cambio), disparadores |
| 1 | Haiku | disparado o periódico (240–420 s) | Mira la pantalla y la cámara y da un veredicto en JSON |
| 2 | Sonnet | si Haiku duda, tiene baja confianza, ve trampa o se viene un castigo fuerte | Tiene la última palabra |
| 3 | Sonnet | cada 15 min y al final | Resume el tema, arma la evaluación y la corrige |

**Disparadores.** Una ventana o pestaña nueva que no está en la lista blanca, o un cambio grande en la
cámara (por ejemplo, agarrar el celular), adelantan la revisión. Los detectores locales nunca juzgan:
solo avisan, y siempre decide Claude.

**Castigo progresivo:**

1. Popup naranja.
2. Popup rojo y se cierra la pestaña o la ventana culpable.
3. Desde la 3ª vez: popup que tiembla, sonido y se mata la app. Si es el navegador, solo se cierra la pestaña.

Además:

- El contador baja 1 cada 15 minutos seguidos de concentración.
- Chrome nunca se mata, porque Meet está ahí.
- Antes del Ctrl+W se vuelve a leer el título. Si es Meet o algo de la lista blanca, no se cierra nada.
- Las apps de `nunca_matar` (terminal, VS Code...) solo reciben el popup.

**Privacidad.**

- La foto de la cámara se borra apenas se analiza; solo se guarda el veredicto.
- Las llamadas a Claude no cargan `CLAUDE.md` ni los settings.
- `--tools ""`: Claude solo mira y responde, no puede ejecutar nada.

## App de escritorio

Buscá **Vigilante** en el lanzador de Hyprland (ícono del ojo), o corré
`/usr/bin/python3 ~/Projects/anti-procrastinacion/vigilante/app.py`. Tiene dos modos:

- **🎓 Clase virtual:** elegís la materia (del horario o escrita a mano) y la duración. El vigilante de
  clase arranca en ese momento y al final hay evaluación.
- **📚 Estudiar:**
  1. Lista las tareas de Super Productivity con la etiqueta `estudio` (abre SP si está cerrado).
  2. Elegís una tarea y un plan.
  3. **La app le da play a esa tarea en SP** y abre la pantalla de foco de SP (atajo `F`) con la tarea
     corriendo. El vigilante sigue la sesión. Lo demás se maneja desde SP.
  - **Subtarea "General":** si la tarea tiene subtareas, la app registra el tiempo en una subtarea
    "General" (la crea si no existe). Al terminar, **Claude reparte esos minutos** entre las subtareas
    según lo que se vio en cada revisión, y los mueve en SP (comando `moverTiempo`). Lo que no encaja
    queda en "General". Las preguntas de la evaluación quedan etiquetadas por subtema.

Mientras corre, la ventana muestra el estado en vivo (vigilando, descanso o pausa), la **barra de
confianza**, el plan, la última revisión, lo que ve el detector local y un botón **Detener**.
El switch **"Evaluación al final"** activa o desactiva las preguntas (se guarda en
`~/.local/state/vigilante/preferencias.json`). Detener pide dos clics, queda registrado y genera el reporte sin
evaluación. Si cerrás la ventana, el vigilante sigue corriendo.

Archivos: `vigilante/app.py`, `~/.local/share/applications/vigilante.desktop` e ícono en
`~/.local/share/icons/hicolor/scalable/apps/vigilante.svg`.

## Plan de estudio

Al empezar una sesión de estudio elegís cuánto vas a estudiar: **1, 2 o 4 pomodoros** (25 min de foco +
5 de descanso, uno largo de 15 cada 4), **flow de 20, 45 o 90 min**, u otro valor. Si la sesión no
arranca desde la app, te lo pregunta un popup.

- En los bloques de foco te vigila. En los descansos no, y al terminar el descanso salta "VOLVÉ".
- Claude conoce el plan ("pomodoro 2 de 4, quedan 12 min") y lo usa en los mensajes.
- Al cumplir el plan: "¿Seguís?". Podés elegir otro plan o "Terminar por hoy", que lleva a la evaluación.
- Si cortás antes, el reporte dice "plan NO cumplido: hizo X de Y min".
- **Sincronizado con Super Productivity:**
  - La app le da play a la tarea en SP (arranca su contador de tiempo).
  - SP **no deja que los plugins manejen su modo foco**, así que el plan usa su propio reloj.
  - **Si abrís el modo foco/pomodoro de SP**, el vigilante lo detecta y sigue ese timer: el plan se
    cumple cuando SP completa los N pomodoros, y en los descansos de SP no vigila.
  - Si elegís "Terminar", detiene el registro de tiempo de la tarea.
- **Al actualizar el plugin, reiniciá Super Productivity:** la versión vieja queda cargada y responde
  comandos. Desde la 0.6.1 se apaga sola al descargarse.

## Plan diario

Objetivo de minutos de **estudio verificado** por día. Solo cuenta lo que el vigilante vio estudiando,
en sesiones o clases. Lo corre la bitácora, que está siempre prendida.

- Entre `hora_inicio` y `hora_limite`, si vas atrasado respecto del ritmo y no estás en una sesión, **te
  molesta con popups**. Se vuelven más seguidos y más duros cerca del límite, y más si estás en ocio. El
  popup abre la app.
- A la hora límite se cierra el día: lo que faltó pasa como **deuda +25%** al día siguiente. Si cumplís,
  suma racha.
- **Conectado a Super Productivity:**
  - toma tus tareas `estudio` de **Today**, incluidas las instancias de **tareas repetitivas**, y muestra
    el avance verificado de cada una;
  - los popups te sugieren la más atrasada;
  - la deuda aparece en SP como tarea **"Deuda de estudio: N min"** para el día siguiente;
  - con `objetivo_desde_sp = true`, el objetivo es la suma de las estimaciones de esas tareas (entre el
    mínimo del config y el doble).
- **Ver el plan:** la línea de arriba de la app, el botón 📊 Mi día, o `uv run python -m vigilante.plan_diario`.
- Se configura en `[plan_diario]` y `[plan_diario.objetivo_min]`.

## Evaluación periódica de Claude (criterio propio)

Cada 3 días, a las 21:00, **Opus evalúa con su propio criterio** cómo venís. No confía en la config ni en
Super Productivity, porque los podés modificar.

- **Mira:**
  - el estudio verificado, el ocio y el tiempo muerto de cada día;
  - el plan diario y las sesiones con sus notas;
  - las trampas que registró el guardián;
  - **qué cambió entre días** en SP (tareas nuevas o borradas, estimaciones que bajaron, tareas tildadas
    sin tiempo verificado, la deuda borrada) y en la config (objetivos bajados, sitios sacados de la lista
    de ocio, umbrales aflojados). Para eso guarda una foto diaria de SP y de la config.
- **Devuelve:** nota, veredicto de honestidad, las trampas con su evidencia, un mensaje directo y un
  **piso de minutos diarios**. El plan exige como mínimo ese piso los días hábiles: **bajar objetivos en
  la config o en SP no lo baja.**
- Arranca cuando hay al menos 3 días de plan cerrados, y solo mira días desde que empezó el plan.
- **Si la PC está apagada a la hora de la evaluación, corre apenas la prendas** (cualquier hora) y avisa
  que fue atrasada. **Si apagaste la PC antes del cierre del día (22:00)**, al prenderla se cierran todos
  los días pendientes con el estudio verificado de cada uno: apagar la PC no esquiva la deuda.
- Los resultados quedan en `~/.local/share/vigilante/evaluaciones/` (`.md` y `.json`) y te llegan con un
  popup. Para correrla a mano: `uv run python -m vigilante.evaluacion_periodica`.
- Probada con trampas simuladas en SP y en la config: las detectó todas y citó la evidencia.

## Guardián (root)

`instalar/instalar_guardian.sh` (con sudo) instala un servicio de sistema que mantiene viva la
bitácora. Si la frenás, la deshabilitás o la enmascarás, la vuelve a levantar en ~20 s y lo anota como
**TRAMPA** en `/var/log/vigilante/guardian.log`. Frenarlo pide la contraseña de administrador.
Desinstalar: `sudo bash instalar/desinstalar_guardian.sh`. Para que sea realmente obligatorio, la
contraseña de root tiene que tenerla otra persona.

## Bitácora: registro de actividad de todo el día

Programa aparte del vigilante (`vigilante/bitacora.py`). Corre **siempre**, como servicio de usuario que
arranca al iniciar sesión, y es local: sin cámara ni Claude. Consume ~0,1% de CPU y ~16 MB de RAM.

- **Cada 5 s anota** la ventana activa y si estás usando teclado o mouse. Solo **si** los usás, nunca
  qué teclas apretás.
- **Cada día lo resume** en bloques:
  - 📚 estudio;
  - 📺 ocio (YouTube que no es música, redes...);
  - 🎵 música;
  - 🌀 **tiempo muerto** (saltar entre ventanas sin quedarte en ninguna);
  - 💻 otro;
  - 💤 ausente (5+ min sin teclado ni mouse con la PC prendida; un video a pantalla completa no cuenta
    como ausente).
- Además lista los momentos de ocio y de tiempo muerto de 5 min o más, con **qué venía antes**, para
  ver los patrones.
- **Archivos** (fuera de git), en `~/.local/share/vigilante/bitacora/`:
  - `crudo/`: las muestras, que se borran a los 7 días;
  - `dias/AAAA-MM-DD.md` y `.json`: el resumen, que se conserva.
- **Ver el día: botón 📊 Mi día** en la app. Abre en el navegador un **panel visual** (HTML local, nada sale
  de la PC) con:
  - el plan de hoy, con la marca de cuánto deberías llevar;
  - la deuda y la racha;
  - el tiempo activo;
  - **cuándo es la próxima evaluación de Claude**;
  - la línea de tiempo de hoy, con tooltips de qué estabas haciendo;
  - los momentos de ocio y de tiempo muerto;
  - el historial de días apilado por categoría (con vista de tabla);
  - estudio verificado contra objetivo por día;
  - la última evaluación de Claude con sus trampas detectadas;
  - las sesiones con su concentración, nota y link al reporte.

  Por terminal: `uv run python -m vigilante.panel --abrir` (o `uv run python -m vigilante.bitacora hoy`
  para la versión en texto).
- **Servicio:** `systemctl --user status vigilante-bitacora`. La unidad está en `instalar/`.
  - Instalar: copiarla a `~/.config/systemd/user/` y correr
    `systemctl --user enable --now vigilante-bitacora`.
  - Desactivar: `systemctl --user disable --now vigilante-bitacora`.
- **Ventanas desconocidas → Haiku.** Unas pocas veces por día (`clasificar_cada_horas = 4`) y al cerrar
  el día, si un sitio o una app que no está en ninguna lista suma **10+ min**, Haiku decide si es estudio,
  ocio, música u otro. Recibe **solo texto**: títulos de ventana y tus materias, nada de capturas.
  - Guarda la respuesta y un patrón general (por ejemplo, `chess.com → ocio`) en
    `~/.local/share/vigilante/bitacora/clasificaciones.json`, así no vuelve a preguntar.
  - Costo: ~2.000 tokens por tanda, y solo si hay algo nuevo. Queda anotado en `consumo.jsonl`.
- Se configura en `[bitacora]` del `config.toml` (listas de estudio y ocio, umbrales).

## Detector local (ahorro de tokens)

Cada ~10 s, la foto de la cámara pasa por un detector de objetos **local y gratis**: YOLOX-S de
OpenCV Zoo, en `models/yolox_s.onnx`, con OpenCV DNN en el CPU, ~70–90 ms por foto. La RX 570 no
tiene soporte de ROCm, y el CPU alcanza.

- **Celular** visible en 2 muestras seguidas → adelanta una revisión de Claude.
- **Nadie en la silla** durante 45 s → adelanta una revisión. Un falso positivo aislado no cuenta: para
  "volver" hacen falta 2 muestras seguidas con persona.
- **El detector nunca castiga.** Solo avisa, y Claude decide. Su lectura le llega a Claude como pista
  ("detector local: 1 persona, celular 0,62").
- Si Claude dice que está todo bien con el celular a la vista (por ejemplo, apoyado en la mesa), los
  avisos de celular se ignoran 5 min.
- Como el celular y la ausencia quedan cubiertos localmente, **la revisión periódica de seguridad pasó
  a 7–12 min**. Si la pantalla no cambió y el detector te ve en la silla sin celular, se permite saltear
  una revisión más.
- **Fotos cada 3 s en las sesiones de estudio.** La cámara queda abierta y cada foto tarda ~40 ms, sin
  parpadeo de la luz. En las clases virtuales se abre y se cierra cada 10 s, para que Meet pueda usarla.
- **Filtro aprendido + auto-aprendizaje.** Sobre las detecciones de YOLOX, una regresión logística decide
  "celular en uso" mirando el puntaje, el tamaño respecto de la persona, si está dentro de su silueta, etc.
  - Se entrena con fotos etiquetadas (`models/dataset/`) y **con cada revisión de Claude**: Haiku
    responde `celular_en_mano`, y esa respuesta etiqueta la foto que vio el detector y reentrena el filtro.
  - Las falsas alarmas quedan aprendidas.
  - Acierto honesto: 87–90% (la regla fija daba 72%).
  - **Sesión de fotos guiada:** botón 📸 en la app, o `uv run python -m vigilante.aprendizaje sesion`.
    Con popups te pide usar el celular y después dejarlo, y reentrena.
- Probamos YOLOX-M y YOLOX-L: inventan más celulares (4–5 falsas alarmas de 25, contra 0 del S). La GPU
  no mejora el acierto, solo la velocidad, y no hay OpenCL instalado. Se queda S en el CPU.
- Para probarlo: `uv run python -m vigilante.detector 10`. Se configura en `[detector]` del `config.toml`.
- El modelo no está en git (pesa 36 MB). Para bajarlo:
  `curl -L -o models/yolox_s.onnx https://github.com/opencv/opencv_zoo/raw/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx`

## Auditoría al final (debug)

Al terminar cada sesión, un modelo grande revisa todo: **Opus** si el switch "con Opus" de la app está
prendido, **Sonnet** si no. Se activa o desactiva con "Auditoría al final".

- **Recibe:** la línea de tiempo (cada revisión, su motivo, qué dijo Haiku y si Sonnet lo corrigió,
  `celular_en_mano`, castigos, disparos locales), **las fotos con las que se etiquetó el filtro de
  celular** (incluidas las de evidencia, para re-verificarlas a ojo) y los parámetros actuales.
- **Corrige etiquetas** mal puestas (por ejemplo, "era la lapicera, no un celular") y reentrena el filtro.
- **Ajusta parámetros**, solo de una lista permitida y dentro de límites seguros: umbrales del detector,
  confianza, gracia, intervalos. Los ajustes se guardan aparte, en
  `~/.local/state/vigilante/ajustes.json`, con historial en `ajustes_historial.jsonl`. **Para deshacerlos
  todos, se borra `ajustes.json`.**
- Problemas y recomendaciones quedan en la sección "Auditoría" del reporte.
- Costo medido con Sonnet: ~4.000 tokens de entrada y ~4.000 de salida por sesión. Con Opus es más caro.

**Foto de evidencia:** cuando el detector local ve un celular, esa foto exacta viaja a la revisión, así
que guardarlo rápido no sirve. El texto le aclara a Claude que el detector se equivoca seguido (manos,
lapiceras). Si el celular aparece solo en la foto de evidencia, Sonnet confirma antes de castigar. Una
foto anterior al último castigo no cuenta, para no sancionar dos veces el mismo episodio. La app no
muestra cuándo es la próxima revisión.

## Confianza y gracia

En lugar de un "modo alerta" fijo, el vigilante lleva una **confianza** de 0 a 1:

- Cada falta la baja 0,5 (una trampa la baja a 0).
- Cada revisión "concentrado" la sube 0,25.
- El intervalo de revisión va de 30–60 s (confianza 0) a 240–420 s (confianza 1).

Ejemplo: una falta → revisiones cada 2–4 min; con dos "concentrado" vuelve a lo normal.

**Gracia:** después de un castigo hay 40 s para cerrar lo que te marcó, sin nueva revisión ni nuevo
castigo por lo mismo. Si a los 40 s sigue abierto, cuenta como falta nueva. Se configura en `[confianza]`.

**Ventanas aprobadas:** si Claude ya vio una pestaña "sospechosa" (por ejemplo YouTube) y dijo
"concentrado", esa pestaña no vuelve a disparar revisiones.

## Música

YouTube con música de fondo (nightcore incluido) está permitido. Que Claude te vea **eligiendo música**
se tolera `tolerancia = 1` vez; desde la siguiente sale un popup de advertencia. La pestaña de música
nunca se cierra, y el contador vuelve a 0 tras 15 minutos sin cambiar de canción (`[musica]`).
Las pestañas con `titulos_musica` (nightcore, lyrics, playlist, mix, AMV, lofi...) no disparan
revisiones al cambiar de canción; Claude las ve igual en las revisiones periódicas.

## Capturas guardadas

Con `guardar_capturas = true` (`[general]`), la captura de pantalla y la foto de la cámara de cada
revisión quedan en `sesiones/<sesión>/capturas/` y el reporte las enlaza (🖥 / 📷). También quedan
`vigilante.log`, `eventos.jsonl` y `estadisticas.json`. Con `false`, la foto se borra después de analizarla.

## Uso por terminal

```bash
cd ~/Projects/anti-procrastinacion
uv run python -m vigilante --test                 # clase simulada de 5 min, castigos fuertes simulados
uv run python -m vigilante --test --castigos      # igual, pero cierra pestañas de verdad
uv run python -m vigilante --test --minutos 8     # más larga (para ver síntesis y evaluación)
uv run python -m vigilante                        # modo real: horario + sesiones de Super Productivity
uv run python -m vigilante --solo-sp              # solo sesiones de foco de Super Productivity
uv run python -m vigilante --clase "Materia X" --minutos 120   # clase virtual ya (lo que usa la app)
uv run python -m vigilante --solo-sp --una-vez --plan '{"tipo":"pomodoro","cantidad":2}'
```

Cada sesión queda en `sesiones/<fecha>_<materia>/`:

| Archivo | Qué tiene |
|---|---|
| `reporte.md` | El reporte de la clase |
| `eventos.jsonl` | Todo lo que pasó |
| `diapositivas/` | Capturas de la clase |
| `estadisticas.json` | Consumo |

## Configuración (`config.toml`)

- `[[clases]]`: horario semanal (día, inicio, fin, materia, descripción y `modelo_evaluacion` opcional).
- `[listas]`: apps y títulos permitidos, prohibidos y sospechosos, y `nunca_matar`.
- `[modelos]`: modelo y effort por nivel. Medido: el effort casi no cambia nada en Haiku. En Sonnet,
  `low` gasta un 35% menos de salida que el default.
- `[intervalos]`, `[disparadores]` y `[umbrales]`: frecuencia de revisión y sensibilidad.
- `[camara]`: dispositivo y umbrales. Calibrar con `uv run python -m vigilante.camara 20`:
  - la primera muestra es la referencia;
  - moverse y agarrar el celular cambia el valor de `cambio_ref`.
- `[personal]`: tus objetivos y fechas. Claude los usa para los mensajes disuasivos.
- `[superproductivity]`: sesiones de estudio (ver abajo).

En producción (fase 6), la config va a vivir en `/etc/anti-procrastinacion/config.toml` y solo la va a
poder editar root.

## Integración con Super Productivity

El plugin **Vigilante bridge** (`superproductivity-plugin/`) escribe en
`~/.local/state/vigilante/superproductivity.json` la tarea en curso y el estado del modo foco:
`sesion`, `pausa`, `descanso` o `inactivo`. No manda nada a internet.

- **Cuándo vigila:** si le das play a una tarea con la etiqueta `estudio` (las subtareas heredan la
  etiqueta de la madre) **o** si arrancás el modo foco de SP con cualquier tarea. La "materia" pasa a
  ser tu tarea (título, notas, proyecto y subtareas), así Claude juzga si lo que mirás tiene que ver con
  lo que dijiste que ibas a hacer.
- **Descansos y pausas:** no vigila. Pasado el límite (el descanso de SP, o `pausa_minutos` si pausaste
  el timer), salta un popup "VOLVÉ" cada `recordar_cada_minutos`, cada vez más duro. Si la pausa supera
  `max_pausa_minutos` (30), la sesión se cierra como **abandonada**.
- **Al terminar:** mini evaluación (`preguntas = 3`) y reporte. Si cancelás la sesión antes, queda registrado.
- **Durante una clase:** la tarea de SP se suma como contexto.
- **Filtro:** con `solo_etiquetas = ["estudio"]` solo vigila las tareas con esa etiqueta.

**Instalar el plugin:**

```bash
cd superproductivity-plugin && python3 -c "import zipfile; z=zipfile.ZipFile('../vigilante-bridge.zip','w'); [z.write(f) for f in ['manifest.json','plugin.js','icon.svg']]"
```

Después, en Super Productivity:

1. Entrá a Ajustes → Plugins y cargá `vigilante-bridge.zip`.
2. Activalo.
3. Aceptá el permiso de **ejecución de Node**. El plugin solo lo usa para escribir ese archivo con `fs`.

**Canal de comandos (para que Claude organice tus tareas).** El plugin lee
`~/.local/state/vigilante/sp_comandos.json` cada 5 s y ejecuta los comandos con la API oficial:

| Comando | Qué hace |
|---|---|
| `addTag` | Crea una etiqueta |
| `addProject` | Crea un proyecto |
| `addTask` | Crea una tarea, con proyecto, etiquetas, `padre` para subtareas, `dueDay` y estimación |
| `updateTask` | Cambia una tarea |
| `startTask` | Le da play a una tarea |
| `moverTiempo` | Mueve minutos registrados de un día de una tarea a otras (`desde`, `dia`, `hacia`) |
| `startFocus` / `stopFocus` | Pensados para el timer de foco, pero SP 19.3 no permite esas acciones a los plugins |
| `exportar` | Escribe todas las tareas en `sp_export.json` |

```bash
uv run python -m vigilante.sp_cmd exportar               # ver tareas, proyectos y etiquetas
uv run python -m vigilante.sp_cmd archivo comandos.json  # aplicar una lista de comandos
```

**Probar sin SP:**

```bash
uv run python -m vigilante.sp sesion "Ejercicios de la guía 3" "Materia X"
uv run python -m vigilante.sp descanso
uv run python -m vigilante.sp inactivo
uv run python -m vigilante.sp play "Leer apunte" "Materia Y"   # timer de una tarea de estudio, sin modo foco
uv run python -m vigilante.sp stop
```

Versión del plugin: 0.7.0. Para actualizarlo: `Choose Plugin File` con el zip nuevo (reemplaza al
anterior) y volver a aceptar el permiso de Node.

## Consumo medido (2026-11-30)

- Por llamada: ~3.500 tokens de entrada (~750 son las dos imágenes) y ~1.100–1.400 de salida en Haiku
  (razona por su cuenta; no se puede apagar). En Sonnet son ~400–600 de salida.
- Clase de 2,5 h, concentrado la mayor parte del tiempo: unas 60–75 llamadas antes de los disparadores.
  Con disparadores, la revisión periódica es cada 240–420 s, así que deberían ser bastante menos
  (falta medirlo en una clase real).
- Probado y descartado: el Haiku anterior (`claude-haiku-4-5`) tardó 40 s, gastó 3.850 tokens de salida y
  no supo decidir.

## Instalar y desinstalar

- **App, ícono y bitácora** (sin sudo): `bash instalar/instalar_app.sh`
- **Modelo del detector:** ver "Detector local".
- **Plugin de Super Productivity:** ver "Integración con Super Productivity".
- **Guardián** (con sudo): `sudo bash instalar/instalar_guardian.sh`. Para desinstalarlo:
  `sudo bash instalar/desinstalar_guardian.sh`.
- **Datos personales** (nombre, objetivos, fechas, sitios de tu facultad): en `config.local.toml`, que no
  se sube a git y pisa los valores de `config.toml`.
