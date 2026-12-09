# anti-procrastinacion

> 🇬🇧 [Read in English: README.md](README.md)

**Un vigilante anti-procrastinación donde Claude es el que te mira.** Mientras estás en una clase virtual o en
una sesión de estudio, mira tu pantalla y tu cámara con `claude -p` (usa tu suscripción de Claude, no una API
key) y juzga lo que ve *con contexto*: un video de YouTube del tema está bien, un celular en la mano detrás de
un PDF abierto no. Si te distraés, escala (popup, cierra la pestaña, mata la app); si te concentrás, te tiene
más confianza y mira menos seguido. Alrededor de ese núcleo hay un detector local de objetos, un planificador de
estudio pomodoro/flow, una bitácora de todo el día, un objetivo diario de estudio con deuda, una evaluación
periódica de Claude y un guardián root, para que esquivar al vigilante cueste más que ponerte a estudiar.

Corre en Arch Linux + Hyprland (Wayland), está escrito en Python y todo queda en tu máquina, salvo las llamadas
a Claude.

> Estado (2026-11-30): vigilante de clases y estudio, detector local con auto-aprendizaje, integración con
> Super Productivity, app de escritorio, bitácora de todo el día, plan diario con deuda, evaluación periódica de
> Claude y guardián root. **Pendiente:** bloqueo de sitios a nivel sistema (fase 5) y reportes por Telegram
> (fase 7).

## Índice

- [Características](#características)
- [Defensa en capas (modelo del queso suizo)](#defensa-en-capas-modelo-del-queso-suizo)
- [Cómo es una revisión](#cómo-es-una-revisión)
- [Modo clase virtual](#modo-clase-virtual)
- [Sesiones de estudio](#sesiones-de-estudio)
- [Chequeos locales y detector de celular/persona](#chequeos-locales-y-detector-de-celularpersona)
- [Revisiones de Claude](#revisiones-de-claude)
- [Confianza, gracia y castigo progresivo](#confianza-gracia-y-castigo-progresivo)
- [Capturas de clase, síntesis y evaluación final](#capturas-de-clase-síntesis-y-evaluación-final)
- [Auditoría al final de la sesión](#auditoría-al-final-de-la-sesión)
- [Bitácora y panel "Mi día"](#bitácora-y-panel-mi-día)
- [Plan diario con deuda](#plan-diario-con-deuda)
- [Evaluación periódica de Claude](#evaluación-periódica-de-claude)
- [Guardián root y la idea del compromiso](#guardián-root-y-la-idea-del-compromiso)
- [App de escritorio](#app-de-escritorio)
- [Integración con Super Productivity](#integración-con-super-productivity)
- [Ahorro de tokens](#ahorro-de-tokens)
- [Privacidad](#privacidad)
- [Requisitos](#requisitos)
- [Instalación](#instalación)
- [Configuración](#configuración)
- [Uso por terminal](#uso-por-terminal)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Dónde quedan los datos](#dónde-quedan-los-datos)
- [Pendiente](#pendiente)

## Características

| Área | Qué te da |
|---|---|
| **Vigilancia** | Claude (primero Haiku, Sonnet para confirmar) revisa pantalla + cámara y devuelve un veredicto estructurado |
| **Nivel 0 local** | Chequeos gratis cada 3 s: lista negra de ventanas, cámara tapada o congelada, detector YOLOX de celular y persona |
| **Clases virtuales** | Horario semanal o "empezar ya"; capturas de diapositivas, síntesis del tema, evaluación final |
| **Sesiones de estudio** | Planes pomodoro o flow, descansos medidos con el reloj de pared, recordatorios "VOLVÉ", mini evaluación |
| **Super Productivity** | Plugin que informa la tarea en curso y recibe comandos (crear tareas, mover tiempo registrado...) |
| **Sistema de confianza** | Cada falta baja la confianza y acerca las revisiones; concentrarte la sube; 40 s de gracia tras un castigo |
| **Castigo progresivo** | Popup, después cerrar la pestaña, después matar la app (Sonnet confirma los fuertes) |
| **Filtro auto-aprendido** | El filtro de "celular en uso" se reentrena con las respuestas de Claude |
| **Auditoría** | Al final de cada sesión un modelo grande revisa la línea de tiempo, corrige etiquetas y ajusta parámetros |
| **Bitácora** | Todo el día, local, ~0,1% de CPU: estudio / ocio / música / tiempo muerto / otro / ausente |
| **"Mi día"** | Panel visual: plan, deuda, racha, línea de tiempo, historial, sesiones |
| **Plan diario** | Minutos de estudio verificados por día; popups que abren la app si vas atrasado; deuda con interés |
| **Evaluación periódica** | Cada 3 días Claude te juzga con criterio propio, detecta trampas y fija un piso mínimo |
| **Guardián root** | Servicio de sistema que revive la bitácora y registra cada intento de manipularlo |
| **App de escritorio** | App Tk: pestañas de clase virtual, estudio y plan |
| **Bilingüe** | `[general] language = "en" \| "es"` para popups, app, reportes y prompts de Claude |

## Defensa en capas (modelo del queso suizo)

Ninguna defensa es perfecta: cada una es una **rebanada de queso suizo, con agujeros**. La idea es apilarlas
para que lo que se escapa por el agujero de una rebanada choque con la siguiente. Van desde las más rápidas y
chicas (segundos, dentro de una sesión) hasta las más lentas y grandes (días), que son las que **te obligan a
sentarte y abrir la app** aunque no quieras.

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
| 3 | **Castigo progresivo + confianza**: popup → cerrar pestaña → matar la app; cada falta baja la confianza y acerca las revisiones; 40 s de gracia | dentro de la sesión | Reincidir: cuanto más te distraés, más seguido te miran | Solo anda si hay una sesión abierta |
| 4 | **La sesión**: plan pomodoro/flow sincronizado con Super Productivity, descansos con límite ("VOLVÉ"), evaluación al final, reparto de tiempo, auditoría | la sesión | Cortar antes, estirar descansos, "estudiar" sin aprender (la evaluación lo muestra) | Si no abrís ninguna sesión, no existe |
| 5 | **El día**: la bitácora registra todo el día (ocio, tiempo muerto, ausente); el plan diario exige X minutos **verificados** y, si vas atrasado, te persigue con popups que **abren la app** | el día | No sentarte a estudiar; procrastinar fuera de las sesiones (YouTube, saltar entre ventanas) | Un día malo se puede "dejar pasar" |
| 6 | **Los días**: lo que falta vuelve como **deuda +25%** (también como tarea en Super Productivity); cada 3 días **Claude evalúa con criterio propio**, detecta trampas en Super Productivity y en la config, y fija un **piso** que no podés bajar | días | Dejar pasar días, inflar Super Productivity con tareas chiquitas, bajar objetivos, borrar la deuda | Podrías intentar apagar todo el sistema |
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

La recompensa va en sentido contrario: concentrarte sube la confianza (menos revisiones), y cumplir el plan
suma **racha** y deja el resto del día libre, **sin culpa**.

## Cómo es una revisión

| Nivel | Quién | Cuándo | Qué hace |
|---|---|---|---|
| 0 | Local (gratis) | cada 3 s | Ventanas visibles contra las listas, píxeles de la cámara (tapada / congelada / cambio), disparadores |
| 1 | Haiku | disparado o periódico (7–12 min con confianza máxima, 30–60 s con confianza 0) | Mira pantalla + cámara y da un veredicto en JSON |
| 2 | Sonnet | si Haiku duda, tiene baja confianza, ve trampa o se viene un castigo fuerte | Tiene la última palabra |
| 3 | Sonnet | cada 15 min y al final | Resume el tema, arma la evaluación y la corrige |

**Disparadores.** Una ventana o pestaña nueva que no está en la lista blanca, o un cambio grande en la cámara
(por ejemplo, agarrar el celular), adelantan la revisión. Los detectores locales nunca juzgan: solo avisan, y
siempre decide Claude.

## Modo clase virtual

Pensado para clases en Google Meet (o similar) dentro del navegador.

- **Origen:** un horario semanal en `[[lessons]]` del `config.toml` (día, inicio, fin, materia, descripción y un
  modelo de evaluación opcional por clase), o "empezar ya" desde la app / terminal
  (`--lesson "Materia A" --minutes 120`).
- **Mientras corre:** chequeos de nivel 0 cada 3 s, revisiones de Claude, la cámara se abre y se cierra cada
  10 s para que Meet también pueda usarla, captura de diapositivas cada 3 min y resumen del tema cada 15 min.
- **Meet está protegido:** Chrome nunca se mata (Meet vive ahí) y antes del `Ctrl+W` se vuelve a leer el título;
  si es Meet o algo de la lista blanca, no se cierra nada.
- **Al final:** una evaluación sobre lo que realmente se dijo en clase, un reporte en Markdown y, si está
  activada, la auditoría.
- Si hay una tarea de Super Productivity en curso durante la clase, se suma como contexto.

## Sesiones de estudio

Las sesiones de estudio se manejan con tareas de [Super Productivity](https://super-productivity.com/) (SP) o se
arrancan desde la app. El vigilante empieza cuando le das play a una tarea con la etiqueta `estudio` (las
subtareas heredan la etiqueta de la madre) **o** cuando arrancás el modo foco de SP con cualquier tarea. La tarea
pasa a ser la "materia" (título, notas, proyecto y subtareas), así Claude juzga si lo que mirás tiene que ver con
lo que dijiste que ibas a hacer.

### Plan de estudio

Al empezar una sesión de estudio elegís cuánto vas a estudiar: **1, 2 o 4 pomodoros** (25 min de foco + 5 de
descanso, uno largo de 15 cada 4), **flow de 20, 45 o 90 min**, u otro valor. Si la sesión no arranca desde la
app, te lo pregunta un popup.

- En los bloques de foco te vigila. En los descansos no, y al terminar el descanso salta "VOLVÉ".
- **Los descansos corren con el reloj de pared.** Pasado el límite (el descanso de SP, o `pause_minutes` si
  pausaste el timer), salta un popup "VOLVÉ" cada `remind_every_minutes`, cada vez más duro. Si la pausa supera
  `max_pause_minutes` (30), la sesión se cierra como **abandonada**.
- Claude conoce el plan ("pomodoro 2 de 4, quedan 12 min") y lo usa en los mensajes.
- Al cumplir el plan: "¿Seguís?". Podés elegir otro plan o "Terminar por hoy", que lleva a la evaluación.
- Si cortás antes, el reporte dice "plan NO cumplido: hizo X de Y min".
- Detener desde la app pide dos clics, queda registrado y genera el reporte sin evaluación.

### Timer de Super Productivity

- La app le da play a la tarea en SP (arranca su contador de tiempo) y abre la pantalla de foco de SP (`F`).
- SP **no deja que los plugins manejen su modo foco**, así que el plan usa su propio reloj.
- **Si abrís el modo foco/pomodoro de SP**, el vigilante lo detecta y sigue ese timer: el plan se cumple cuando
  SP completa los N pomodoros, y en los descansos de SP no vigila.
- Si elegís "Terminar", detiene el registro de tiempo de la tarea.

### La subtarea "General" y el reparto de tiempo

Si la tarea tiene subtareas, la app registra el tiempo en una subtarea "General" (la crea si no existe). Al
terminar, **Claude reparte esos minutos** entre las subtareas según lo que se vio en cada revisión, y los mueve
en SP (comando `moveTime`). Lo que no encaja queda en "General". Las preguntas de la evaluación quedan
etiquetadas por subtema.

### Mini evaluación

Al terminar una sesión de estudio hay una mini evaluación (`questions = 3`) y un reporte. Si cancelás la sesión
antes, también queda registrado. La evaluación se activa o desactiva con el switch **"Evaluación al final"** de
la app.

## Chequeos locales y detector de celular/persona

**Nivel 0 (gratis, cada 3 s).** Las ventanas visibles se comparan con las listas de `[lists]` (apps y títulos
permitidos y prohibidos, títulos de música, títulos sospechosos, apps que nunca se matan). A los píxeles de la
cámara se les busca lente tapada (brillo y contraste), imagen congelada (cuadros casi idénticos) y cambios
grandes respecto de la última revisión. Cámara tapada o congelada se trata como trampa.

**Detector YOLOX.** Cada ~10 s, la foto de la cámara pasa por un detector de objetos **local y gratis**: YOLOX-S
de OpenCV Zoo (`models/yolox_s.onnx`), con OpenCV DNN en el CPU, ~70–90 ms por foto. (La GPU del autor no tiene
soporte de ROCm, y el CPU alcanza.)

- **Celular** visible en 2 muestras seguidas → adelanta una revisión de Claude.
- **Nadie en la silla** durante 45 s → adelanta una revisión. Un falso positivo aislado no cuenta: para
  "volver" hacen falta 2 muestras seguidas con persona.
- **El detector nunca castiga.** Solo avisa, y Claude decide. Su lectura le llega a Claude como pista
  ("detector local: 1 persona, celular 0,62").
- Si Claude dice que está todo bien con el celular a la vista (por ejemplo, apoyado en la mesa), los avisos de
  celular se ignoran 5 min.
- Como el celular y la ausencia quedan cubiertos localmente, **la revisión periódica de seguridad es solo cada
  7–12 min**. Si la pantalla no cambió y el detector te ve en la silla sin celular, se permite saltear una
  revisión más.
- **Fotos cada 3 s en las sesiones de estudio.** La cámara queda abierta y cada foto tarda ~40 ms, sin parpadeo
  de la luz. En las clases virtuales se abre y se cierra cada 10 s, para que Meet pueda usarla.
- Probamos YOLOX-M y YOLOX-L y los descartamos: inventan más celulares (4–5 falsas alarmas de 25, contra 0 del
  S). La GPU no mejora el acierto, solo la velocidad. Se queda S en el CPU.

### Filtro auto-aprendido

Sobre las detecciones de YOLOX, una regresión logística decide "celular en uso" mirando el puntaje, el tamaño
respecto de la persona, si está dentro de su silueta, etc.

- Se entrena con fotos etiquetadas (`models/dataset/`) y **con cada revisión de Claude**: Haiku responde
  `phone_in_hand`, y esa respuesta etiqueta la foto que vio el detector y reentrena el filtro.
- Las falsas alarmas quedan aprendidas.
- Acierto honesto: 87–90% (la regla fija daba 72%).
- **Sesión de fotos guiada:** botón 📸 en la app, o `uv run python -m vigilante.learning session`. Con popups te
  pide usar el celular y después dejarlo, y reentrena.
- Para probar el detector: `uv run python -m vigilante.detector 10`. Se configura en `[detector]`.

### Foto de evidencia del celular

Cuando el detector local ve un celular, esa foto exacta viaja a la revisión, así que guardarlo rápido no sirve.
El texto le aclara a Claude que el detector se equivoca seguido (manos, lapiceras). Si el celular aparece solo en
la foto de evidencia, Sonnet confirma antes de castigar. Una foto anterior al último castigo no cuenta, para no
sancionar dos veces el mismo episodio.

## Revisiones de Claude

Cada revisión le manda a Claude (vía `claude -p`) una captura de pantalla, una foto de la cámara y contexto en
texto (materia, tema hasta ahora, ventanas abiertas, plan, historial reciente, lectura del detector local, tus
objetivos personales). Responde con un veredicto JSON estructurado:

| Campo | Significado |
|---|---|
| `verdict` | `focused`, `music`, `distracted`, `absent`, `phone`, `cheat`, `doubtful` |
| `confidence` | Confianza de 0 a 1 |
| `screen_sees` / `camera_sees` | Qué ve en la pantalla / en la cámara |
| `phone_in_hand` | Si hay un celular en uso (también etiqueta el filtro del detector) |
| `explanation` | El razonamiento |
| `action` | `none`, `warn` (popup), `close_tab`, `close_window`, `kill` |
| `message` | El texto del popup |
| `culprit_window` | Qué ventana es la culpable |

**Escalamiento Haiku → Sonnet.** Haiku hace la revisión de rutina. Sonnet revisa de nuevo, con la última
palabra, si Haiku dice `doubtful`, tiene confianza menor a `min_confidence` (0,7), ve una `cheat`, vendría un
castigo fuerte (3ª falta o más) o el celular aparece solo en la foto de evidencia.

**Seguridad.** Las llamadas usan `--tools ""` (Claude solo mira y responde, no puede ejecutar nada), no cargan
`CLAUDE.md` ni los settings y corren en una carpeta vacía.

**Música.** YouTube con música de fondo (nightcore incluido) está permitido. Que Claude te vea **eligiendo
música** se tolera `tolerance = 1` vez; desde la siguiente sale un popup de advertencia. La pestaña de música
nunca se cierra, y el contador vuelve a 0 tras 15 minutos sin cambiar de canción (`[music]`). Las pestañas con
`music_titles` (nightcore, lyrics, playlist, mix, AMV, lofi...) no disparan revisiones al cambiar de canción;
Claude las ve igual en las revisiones periódicas.

**Ventanas aprobadas.** Si Claude ya vio una pestaña "sospechosa" (por ejemplo YouTube) y dijo "concentrado",
esa pestaña no vuelve a disparar revisiones.

**Modelos y effort** se definen por nivel en `[models]`. Medido: el effort casi no cambia nada en Haiku; en
Sonnet, `low` gasta un 35% menos de salida que el default.

## Confianza, gracia y castigo progresivo

En lugar de un "modo alerta" fijo, el vigilante lleva una **confianza** de 0 a 1:

- Cada falta la baja 0,5 (una trampa la baja a 0).
- Cada revisión "concentrado" la sube 0,25.
- El intervalo de revisión va de 30–60 s (confianza 0) a 420–720 s (confianza 1).

Ejemplo: una falta → revisiones cada 2–4 min; con dos "concentrado" seguidos vuelve a lo normal.

**Gracia.** Después de un castigo hay 40 s para cerrar lo que te marcó, sin nueva revisión ni nuevo castigo por
lo mismo. Si a los 40 s sigue abierto, cuenta como falta nueva. Se configura en `[trust]`.

**Castigo progresivo:**

1. Popup naranja.
2. Popup rojo y se cierra la pestaña o la ventana culpable.
3. Desde la 3ª vez: popup que tiembla, sonido y se mata la app. Si es el navegador, solo se cierra la pestaña.

Además:

- El contador de faltas baja 1 cada 15 minutos seguidos de concentración.
- Chrome nunca se mata, porque Meet está ahí.
- Antes del Ctrl+W se vuelve a leer el título. Si es Meet o algo de la lista blanca, no se cierra nada.
- Las apps de `never_kill` (terminal, VS Code...) solo reciben el popup.

## Capturas de clase, síntesis y evaluación final

- **Capturas.** Durante una clase se guarda una captura de pantalla cada 3 minutos (`slides/`), que
  alimenta el resumen.
- **Síntesis.** Cada 15 minutos Sonnet resume el tema y los puntos clave de la clase hasta ese momento. Claude lo
  usa como contexto en las revisiones siguientes.
- **Evaluación final.** Al terminar, Sonnet arma una evaluación (opción múltiple y respuestas escritas) a partir
  del tema y de las distracciones típicas de la sesión, una ventana te hace las preguntas y Sonnet corrige las
  respuestas. La nota y sus comentarios van al reporte.
- **Reporte.** `report.md` tiene la línea de tiempo, el porcentaje de concentración, los castigos, el tema, el
  resultado de la evaluación y la auditoría.
- **Capturas guardadas.** Con `save_captures = true` (`[general]`), la captura de pantalla y la foto de la
  cámara de cada revisión quedan en `sessions/<session>/captures/` y el reporte las enlaza (🖥 / 📷). También
  quedan `vigilante.log`, `events.jsonl` y `stats.json`. Con `false`, la foto se borra después de
  analizarla.

## Auditoría al final de la sesión

Al terminar cada sesión, un modelo grande revisa todo: **Opus** si el switch "con Opus" de la app está prendido,
**Sonnet** si no. Se activa o desactiva con "Auditoría al final".

- **Recibe:** la línea de tiempo (cada revisión, su motivo, qué dijo Haiku y si Sonnet lo corrigió,
  `phone_in_hand`, castigos, disparos locales), **las fotos con las que se etiquetó el filtro de celular**
  (incluidas las de evidencia, para re-verificarlas a ojo) y los parámetros actuales.
- **Corrige etiquetas** mal puestas (por ejemplo, "era la lapicera, no un celular") y reentrena el filtro.
- **Ajusta parámetros**, solo de una lista permitida y dentro de límites seguros: umbrales del detector,
  confianza, gracia, intervalos. Los ajustes se guardan aparte, en `~/.local/state/vigilante/adjustments.json`, con
  historial en `adjustments_history.jsonl`. **Para deshacerlos todos, se borra `adjustments.json`.**
- Problemas y recomendaciones quedan en la sección "Auditoría" del reporte.
- Costo medido con Sonnet: ~4.000 tokens de entrada y ~4.000 de salida por sesión. Con Opus es más caro.

## Bitácora y panel "Mi día"

Programa aparte (`vigilante/activity_log.py`). Corre **siempre**, como servicio de usuario que arranca al
iniciar sesión, y es local: sin cámara ni Claude. Consume ~0,1% de CPU y ~16 MB de RAM.

- **Cada 5 s anota** la ventana activa y si estás usando teclado o mouse. Solo **si** los usás, nunca qué teclas
  apretás.
- **Cada día lo resume** en bloques:
  - 📚 estudio;
  - 📺 ocio (YouTube que no es música, redes...);
  - 🎵 música;
  - 🌀 **tiempo muerto** (saltar entre ventanas sin quedarte en ninguna);
  - 💻 otro;
  - 💤 ausente (5+ min sin teclado ni mouse con la PC prendida; un video a pantalla completa no cuenta como
    ausente).
- Además lista los momentos de ocio y de tiempo muerto de 5 min o más, con **qué venía antes**, para ver los
  patrones.
- **Ventanas desconocidas → Haiku.** Unas pocas veces por día (`classify_every_hours = 4`) y al cerrar el día,
  si un sitio o una app que no está en ninguna lista suma **10+ min**, Haiku decide si es estudio, ocio, música
  u otro. Recibe **solo texto**: títulos de ventana y tus materias, nada de capturas.
  - Guarda la respuesta y un patrón general (por ejemplo, `chess.com → ocio`) en
    `~/.local/share/vigilante/activity_log/classifications.json`, así no vuelve a preguntar.
  - Costo: ~2.000 tokens por tanda, y solo si hay algo nuevo. Queda anotado en `usage.jsonl`.
- Se configura en `[activity_log]` (listas de estudio y ocio, umbrales).
- **Servicio:** `systemctl --user status vigilante-bitacora`. La unidad está en `install/`.

### Panel "Mi día"

El botón **📊 Mi día** de la app abre en el navegador un **panel visual** (HTML local, nada sale de la PC) con:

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

Por terminal: `uv run python -m vigilante.panel --open`, o `uv run python -m vigilante.activity_log today` para
la versión en texto.

## Plan diario con deuda

Objetivo de minutos de **estudio verificado** por día. Solo cuenta lo que el vigilante vio estudiando, en
sesiones o clases. Lo corre la bitácora, que está siempre prendida.

- Entre `start_time` y `deadline_time`, si vas atrasado respecto del ritmo y no estás en una sesión, **te molesta
  con popups**. Se vuelven más seguidos y más duros cerca del límite, y más si estás en ocio. El popup abre la
  app.
- A la hora límite se cierra el día: lo que faltó pasa como **deuda +25%** al día siguiente. Si cumplís, suma
  racha. Los días con objetivo 0 son libres.
- **Conectado a Super Productivity:**
  - toma tus tareas `estudio` de **Today**, incluidas las instancias de **tareas repetitivas**, y muestra el
    avance verificado de cada una;
  - los popups te sugieren la más atrasada;
  - la deuda aparece en SP como tarea **"Deuda de estudio: N min"** para el día siguiente;
  - con `target_from_sp = true`, el objetivo es la suma de las estimaciones de esas tareas (entre el mínimo
    del config y el doble).
- **Si la PC estaba apagada:** si apagaste la PC antes del cierre del día (22:00), al prenderla se cierran todos
  los días pendientes con el estudio verificado de cada uno: apagar la PC no esquiva la deuda.
- **Ver el plan:** la línea de arriba de la app, el botón 📊 Mi día, o `uv run python -m vigilante.daily_plan`.
- Se configura en `[daily_plan]` y `[daily_plan.target_min]` (minutos por día de la semana).

## Evaluación periódica de Claude

Cada 3 días, a las 21:00, **Opus evalúa con su propio criterio** cómo venís. No confía en la config ni en Super
Productivity, porque los podés modificar.

- **Mira:**
  - el estudio verificado, el ocio y el tiempo muerto de cada día;
  - el plan diario y las sesiones con sus notas;
  - las trampas que registró el guardián;
  - **qué cambió entre días** en SP (tareas nuevas o borradas, estimaciones que bajaron, tareas tildadas sin
    tiempo verificado, la deuda borrada) y en la config (objetivos bajados, sitios sacados de la lista de ocio,
    umbrales aflojados). Para eso guarda una foto diaria de SP y de la config.
- **Devuelve:** nota, veredicto de honestidad, las trampas con su evidencia, un mensaje directo y un **piso de
  minutos diarios**. El plan exige como mínimo ese piso los días hábiles: **bajar objetivos en la config o en SP
  no lo baja.**
- Arranca cuando hay al menos 3 días de plan cerrados, y solo mira días desde que empezó el plan.
- **Si la PC está apagada a la hora de la evaluación, corre apenas la prendas** (a cualquier hora) y avisa que
  fue atrasada.
- Los resultados quedan en `~/.local/share/vigilante/evaluations/` (`.md` y `.json`) y te llegan con un popup.
  Para correrla a mano: `uv run python -m vigilante.periodic_evaluation`.
- Probada con trampas simuladas en SP y en la config: las detectó todas y citó la evidencia.
- Se configura en `[periodic_evaluation]` (`enabled`, `every_days`, `time`).

## Guardián root y la idea del compromiso

`install/install_guardian.sh` (con sudo) instala un servicio de sistema que mantiene viva la bitácora. Si la
frenás, la deshabilitás o la enmascarás, la vuelve a levantar en ~20 s y lo anota como **TRAMPA** en
`/var/log/vigilante/guardian.log`. Frenar el guardián pide la contraseña de administrador. Para desinstalar:
`sudo bash install/uninstall_guardian.sh`.

**La idea del compromiso.** Todo esto solo sirve como mecanismo de compromiso si no lo podés deshacer por
capricho. Para eso, **la contraseña de root tendría que tenerla otra persona**. Si no hay nadie, una segunda
opción es pedirle a tu propio Claude Code (en un archivo de instrucciones privado del proyecto) que se niegue a
desactivar o aflojar el sistema. Así lo usa el autor. Es una traba social, no técnica: con sudo y voluntad se
puede romper todo, por eso cada intento deja un rastro que leen las auditorías y la evaluación periódica.

## App de escritorio

Buscá **Vigilante** en el menú de aplicaciones (ícono del ojo), o corré
`/usr/bin/python3 ~/Projects/anti-procrastinacion/vigilante/app.py`. Tiene tres pestañas:

- **🎓 Clase virtual:** elegís la materia (del horario o escrita a mano) y la duración. El vigilante de clase
  arranca en ese momento y al final hay evaluación.
- **📚 Estudiar:**
  1. Lista las tareas de Super Productivity con la etiqueta `estudio` (abre SP si está cerrado).
  2. Elegís una tarea y un plan.
  3. **La app le da play a esa tarea en SP** y abre la pantalla de foco de SP con la tarea corriendo. El
     vigilante sigue la sesión. Lo demás se maneja desde SP.
- **📅 Plan:** ver y configurar el plan diario de estudio (objetivo por día de la semana, hora límite, etc.).

Mientras corre una sesión, la ventana muestra el estado en vivo (vigilando, descanso o pausa), la **barra de
confianza**, el plan, la última revisión, lo que ve el detector local y un botón **Detener**. Detener pide dos
clics y queda registrado. Si cerrás la ventana, el vigilante sigue corriendo.

Otros controles: los switches **"Evaluación al final"**, **"Auditoría al final"** y **"con Opus"** (se guardan en
`~/.local/state/vigilante/preferences.json`), el botón 📊 Mi día y la sesión de fotos guiada 📸 para el filtro
de celular. La app no muestra cuándo es la próxima revisión.

Archivos: `vigilante/app.py`, `~/.local/share/applications/vigilante.desktop` e ícono en
`~/.local/share/icons/hicolor/scalable/apps/vigilante.svg`.

## Integración con Super Productivity

El plugin **Vigilante bridge** (`superproductivity-plugin/`) escribe en
`~/.local/state/vigilante/superproductivity.json` la tarea en curso y el estado del modo foco: `session`,
`pause`, `break` o `idle`. No manda nada a internet.

- **Cuándo vigila:** si le das play a una tarea con la etiqueta `estudio`, o si arrancás el modo foco de SP con
  cualquier tarea. Con `only_tags = ["estudio"]` solo vigila las tareas con esa etiqueta.
- **Descansos y pausas:** no vigila. Pasado el límite salta un popup "VOLVÉ" (ver
  [Sesiones de estudio](#sesiones-de-estudio)).

### Instalar el plugin

```bash
cd superproductivity-plugin && python3 -c "import zipfile; z=zipfile.ZipFile('../vigilante-bridge.zip','w'); [z.write(f) for f in ['manifest.json','plugin.js','icon.svg']]"
```

Después, en Super Productivity:

1. Entrá a Ajustes → Plugins y cargá `vigilante-bridge.zip`.
2. Activalo.
3. Aceptá el permiso de **ejecución de Node**. El plugin solo lo usa para escribir ese archivo con `fs`.

Versión del plugin: 0.7.0. Para actualizarlo: `Choose Plugin File` con el zip nuevo (reemplaza al anterior) y
volver a aceptar el permiso de Node. **Al actualizar el plugin, reiniciá Super Productivity:** la versión vieja
queda cargada y responde comandos (desde la 0.6.1 se apaga sola al descargarse).

### Canal de comandos (para que Claude organice tus tareas)

El plugin lee `~/.local/state/vigilante/sp_commands.json` cada 5 s y ejecuta los comandos con la API oficial:

| Comando | Qué hace |
|---|---|
| `addTag` | Crea una etiqueta |
| `addProject` | Crea un proyecto |
| `addTask` | Crea una tarea, con proyecto, etiquetas, `parent` para subtareas, `dueDay` y estimación |
| `updateTask` | Cambia una tarea |
| `startTask` | Le da play a una tarea |
| `moveTime` | Mueve minutos registrados de un día de una tarea a otras (`from_task`, `day`, `to`) |
| `startFocus` / `stopFocus` | Pensados para el timer de foco, pero SP 19.3 no permite esas acciones a los plugins |
| `export` | Escribe todas las tareas en `sp_export.json` |

```bash
uv run python -m vigilante.sp_cmd export                  # ver tareas, proyectos y etiquetas
uv run python -m vigilante.sp_cmd file comandos.json      # aplicar una lista de comandos
```

**Probar sin SP:**

```bash
uv run python -m vigilante.sp session "Ejercicios de la guía 3" "Materia A"
uv run python -m vigilante.sp break
uv run python -m vigilante.sp idle
uv run python -m vigilante.sp play "Leer apunte" "Materia B"   # timer de una tarea de estudio, sin modo foco
uv run python -m vigilante.sp stop
```

## Ahorro de tokens

Usar una suscripción en vez de una API key esconde el costo, pero los límites existen. El diseño achica la
cantidad de llamadas a Claude y su tamaño:

- **Primero lo local.** El nivel 0 y el detector YOLOX son gratis y deciden *cuándo* llamar a Claude. Los
  disparadores (ventana nueva, cambio de cámara, celular visto, silla vacía) adelantan una revisión; sin ellos,
  las revisiones son raras (7–12 min).
- **Salteo por hash de pantalla.** A cada captura se le calcula un hash perceptual (dHash). Si la pantalla no
  cambió (distancia <= `hash_distance`) y el detector te ve en la silla sin celular, se saltea la revisión
  (`skip_reviews`, con un máximo de `max_consecutive_skips` salteos seguidos para que Haiku igual vea la
  cámara).
- **Modelo barato primero.** Haiku hace las revisiones de rutina; Sonnet solo interviene ante duda, baja
  confianza, trampas o castigos fuertes.
- **Configuración de effort.** `[models]` tiene un effort por nivel (`effort_routine`, `effort_escalation`,
  `effort_synthesis`...). La síntesis va en `low`, el escalamiento en `medium` (tiene la última palabra sobre los
  castigos, no bajarlo de ahí).
- **Llamadas livianas.** Sin `CLAUDE.md`, sin MCP, con system prompt propio y `--tools ""`: ~1k tokens de
  sobrecarga en vez de ~9,5k por llamada. La imagen de la cámara se achica (`claude_width`, 480 px por defecto).
- **Solo texto cuando se puede.** El clasificador de la bitácora y la evaluación periódica no mandan imágenes.

Consumo medido (2026-11-30):

- Por llamada: ~3.500 tokens de entrada (~750 son las dos imágenes) y ~1.100–1.400 de salida en Haiku (razona
  por su cuenta; no se puede apagar). En Sonnet son ~400–600 de salida.
- Clase de 2,5 h, concentrado la mayor parte del tiempo: unas 60–75 llamadas antes de los disparadores. Con
  disparadores, la revisión periódica es cada 7–12 min, así que deberían ser bastante menos (falta medirlo en
  una clase real).
- Probado y descartado: el Haiku anterior (`claude-haiku-4-5`) tardó 40 s, gastó 3.850 tokens de salida y no
  supo decidir.

## Privacidad

- **Todo queda en tu máquina, salvo las llamadas a Claude.** El detector, la bitácora, el plan diario, el panel
  y el guardián son locales.
- La foto de la cámara se borra apenas se analiza; solo se guarda el veredicto (salvo que pongas
  `save_captures = true`).
- La bitácora registra **si** usás teclado o mouse, nunca qué teclas.
- El clasificador de ventanas desconocidas le manda a Claude **solo texto** (títulos y materias).
- Las llamadas a Claude no cargan `CLAUDE.md` ni los settings, y `--tools ""` hace que Claude solo mire y
  responda.
- Los datos personales (nombre, objetivos, fechas, sitios de tu facultad) van en `config.local.toml`, que no se
  sube a git. Las sesiones, los modelos y la config local están en el `.gitignore`.
- El plugin de Super Productivity solo escribe archivos locales y no manda nada a internet.

## Requisitos

- Arch Linux (o similar) con **Hyprland** (Wayland): la lista y el control de ventanas usan `hyprctl`, las
  capturas usan `grim`.
- Python 3.12+ manejado con [uv](https://docs.astral.sh/uv/) (numpy, OpenCV y Pillow se instalan desde
  `pyproject.toml`), más el `python3` del sistema con Tk para las interfaces.
- El CLI de [Claude Code](https://claude.com/claude-code), con sesión iniciada con una suscripción (`claude -p`
  tiene que andar).
- Una cámara web (`/dev/video0` por defecto).
- [Super Productivity](https://super-productivity.com/) (opcional, pero necesario para las sesiones de estudio
  manejadas por tareas).
- `systemd` (servicios de usuario, más un servicio de sistema para el guardián) y `notify-send`.
- El modelo del detector `models/yolox_s.onnx` (36 MB, no está en git):

```bash
curl -L -o models/yolox_s.onnx https://github.com/opencv/opencv_zoo/raw/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx
```

## Instalación

```bash
git clone <este repo> ~/Projects/anti-procrastinacion
cd ~/Projects/anti-procrastinacion
uv sync
```

1. **App, ícono y bitácora** (sin sudo): `bash install/install_app.sh`. Instala la entrada del menú y el
   ícono, y habilita el servicio de usuario `vigilante-bitacora`. Para desactivar el servicio:
   `systemctl --user disable --now vigilante-bitacora`.
2. **Modelo del detector:** ver [Requisitos](#requisitos).
3. **Plugin de Super Productivity:** ver [Instalar el plugin](#instalar-el-plugin).
4. **Guardián** (con sudo): `sudo bash install/install_guardian.sh`. Para desinstalarlo:
   `sudo bash install/uninstall_guardian.sh`.
5. **Datos personales** (nombre, objetivos, fechas): en `config.local.toml`.

## Configuración

Todo está en `config.toml`. Los valores personales van en **`config.local.toml`**, que no se sube a git y
**pisa a `config.toml` sección por sección**. Si existe `/etc/anti-procrastinacion/config.toml`, se usa ese como
base (la idea es que sea un archivo editable solo por root; ver [Pendiente](#pendiente)).

Los nombres de secciones y claves están en inglés. Los nombres viejos en español (`[listas]`, `apps_permitidas`, ...) todavía se leen automáticamente por la capa de compatibilidad (`vigilante/compat.py`), y los archivos de config y de datos viejos nunca se modifican. Acá va qué configura cada sección:

| Sección | Qué configura |
|---|---|
| `[general]` | **`language = "en" \| "es"`**: idioma de popups, app, reportes y prompts que se le mandan a Claude (por defecto `en`). `sessions_folder`, `tick_seconds` (período del nivel 0), `skip_reviews` / `max_consecutive_skips`, `audit` (auditoría final), `save_captures` |
| `[[lessons]]` | Horario semanal: `day`, `start`, `end`, `subject`, `description`, `quiz_model` opcional |
| `[lists]` | `allowed_apps`, `allowed_titles`, `forbidden_apps`, `forbidden_titles`, `music_titles`, `suspicious_titles`, `never_kill` (apps que solo reciben popup) |
| `[models]` | Modelo por nivel (`routine`, `escalation`, `synthesis`, `quiz`, `audit`, `audit_opus`, `periodic_evaluation`), `effort_*` de cada uno, `timeout_seconds` |
| `[intervals]` | Rangos de revisión (`review_min/max/cap`, `alert_min/max`), períodos de síntesis y de captura, `suspicion_advance` |
| `[triggers]` | `enabled`, `wait_seconds`, `min_between_seconds`, `new_window`, `camera_threshold` |
| `[detector]` | YOLOX: `enabled`, `min_threshold`, `phone_threshold`, `prob_threshold`, `phone_samples`, `absent_seconds`, `ignore_minutes` |
| `[trust]` | `drop_per_miss` (-0,5), `recovery` (+0,25), `grace_seconds` (40) |
| `[thresholds]` | `min_confidence` (por debajo, escala a Sonnet), `hash_distance` (distancia dHash para "pantalla sin cambios") |
| `[camera]` | Dispositivo, resolución, `claude_width`, umbrales de tapada/congelada, períodos de muestreo, cámara abierta en estudio |
| `[music]` | `tolerance`, `forget_minutes` |
| `[punishments]` | `reset_minutes` (el contador de faltas baja cada N minutos concentrado), `sound` |
| `[personal]` | `who`, `goals`, `next_dates`, `weaknesses`: Claude los usa para los mensajes disuasivos |
| `[superproductivity]` | `enabled`, `study_tags`, `study_projects`, `only_tags`, `only_projects`, límites de descanso y pausa, `quiz`, `questions` |
| `[plan]` | `pomodoro_minutes`, `break_minutes`, `long_break_minutes` |
| `[daily_plan]` | Plan diario: `since`, `start_time`, `deadline_time`, `pace_tolerance`, `remind_every_min`, `interest`, `debt_in_sp`, `target_from_sp`, `max_debt_min`; `[daily_plan.target_min]` = minutos por día de la semana |
| `[periodic_evaluation]` | `enabled`, `every_days`, `time` |
| `[activity_log]` | `absent_s`, `dead_window_s`, `dead_changes`, `classify_every_hours`, `classify_min_min`, listas de apps y títulos de estudio y ocio |
| `[reports]`, `[telegram]` | Nombre del reporte; Telegram es un lugar reservado (ver [Pendiente](#pendiente)) |

Ejemplo de `config.local.toml`:

```toml
[general]
language = "es"

[personal]
who = "estudiante universitario"
goals = ["aprobar las materias del cuatrimestre"]
next_dates = ["parcial de Materia A: 2027-04-15"]
weaknesses = ["YouTube", "el celular"]
```

**Calibrar la cámara:** `uv run python -m vigilante.camera 20`. La primera muestra es la referencia; moverte o
agarrar el celular cambia el valor de `cambio_ref`.

## Uso por terminal

```bash
cd ~/Projects/anti-procrastinacion
uv run python -m vigilante --test                       # clase simulada de 5 min, castigos fuertes simulados
uv run python -m vigilante --test --punishments         # igual, pero cierra pestañas de verdad
uv run python -m vigilante --test --minutes 8           # más larga (para ver síntesis y evaluación)
uv run python -m vigilante                              # modo real: horario + sesiones de Super Productivity
uv run python -m vigilante --sp-only                    # solo sesiones de foco de Super Productivity
uv run python -m vigilante --lesson "Materia A" --minutes 120   # clase virtual ya (lo que usa la app)
uv run python -m vigilante --sp-only --once --plan '{"type":"pomodoro","count":2}'
```

Los flags viejos en español (`--minutos`, `--castigos`, `--solo-sp`, `--sin-castigos`, `--clase`,
`--descripcion`, `--una-vez`) siguen andando como alias.

Otros puntos de entrada:

| Comando | Qué hace |
|---|---|
| `python -m vigilante.activity_log run \| today \| summary AAAA-MM-DD \| classify [min]` | Corre el servicio de la bitácora (por defecto), muestra hoy, muestra un día, clasifica ventanas desconocidas |
| `python -m vigilante.panel --open` | Arma y abre el panel "Mi día" |
| `python -m vigilante.daily_plan` | Muestra el estado del plan de hoy |
| `python -m vigilante.periodic_evaluation` | Corre a mano la evaluación periódica de Claude |
| `python -m vigilante.learning import \| train \| status \| session` | Entrenamiento del filtro de celular (`session` = sesión de fotos guiada) |
| `python -m vigilante.detector 10` / `python -m vigilante.camera 20` | Probar el detector / calibrar la cámara (N muestras) |
| `python -m vigilante.sp_cmd export \| file <json>` | Canal de comandos de Super Productivity |
| `python -m vigilante.sp session\|break\|pause\|idle\|play\|stop ...` | Simula el estado de Super Productivity |

Los verbos viejos en español (`registrar`, `hoy`, `resumen`, `clasificar`, `importar`, `entrenar`, `estado`,
`sesion`, `exportar`, `archivo`, `--abrir`) se siguen aceptando. La unidad de systemd todavía llama a
`registrar`.

### Salida de cada sesión

Cada sesión queda en una carpeta `sessions/<fecha>_<materia>/`:

| Archivo | Qué tiene |
|---|---|
| `report.md` | El reporte de la clase o sesión |
| `events.jsonl` | Todo lo que pasó |
| `slides/` | Capturas de la clase |
| `captures/` | Pantalla + cámara de cada revisión (si `save_captures = true`) |
| `stats.json` | Consumo y contadores |
| `vigilante.log` | Log |

## Estructura del proyecto

```
anti-procrastinacion/
├── config.toml                  # configuración pública (config.local.toml la pisa, fuera de git)
├── vigilante/
│   ├── __main__.py              # el vigilante: bucle principal (Watcher), niveles 0-3, sesiones
│   ├── app.py                   # app de escritorio Tk (pestañas clase virtual / estudio / plan)
│   ├── actions.py               # popups, sonido, cerrar pestaña / ventana, matar proceso
│   ├── punishments.py           # contador de faltas y escalamiento
│   ├── screen.py                # capturas, ventanas activa/visibles, dHash, clasificación de ventanas
│   ├── camera.py                # cámara: captura, análisis de tapada / congelada / cambio
│   ├── detector.py              # detector YOLOX de celular y persona
│   ├── learning.py              # filtro auto-aprendido de "celular en uso" (regresión logística)
│   ├── review.py                # revisión de Claude: contexto, esquema del veredicto, Haiku → Sonnet
│   ├── synthesis.py             # resumen del tema, evaluación, corrección, reparto de tiempo
│   ├── audit.py                 # auditoría final y ajuste de parámetros
│   ├── report.py                # reporte de la sesión en Markdown
│   ├── session_log.py           # carpeta de la sesión, eventos JSONL, logging
│   ├── claude_cli.py            # envoltorio fino de `claude -p`
│   ├── plan.py / plan_gui.py    # planes pomodoro / flow y la ventana para elegirlos
│   ├── activity_log.py          # bitácora de todo el día (bitacora.py es un shim de compatibilidad)
│   ├── daily_plan.py            # objetivo diario, deuda, racha, popups
│   ├── periodic_evaluation.py   # evaluación de Claude cada N días, piso
│   ├── panel.py                 # panel HTML "Mi día"
│   ├── sp.py / sp_cmd.py        # estado de Super Productivity y canal de comandos
│   ├── evaluation_gui.py        # ventana de la evaluación
│   ├── popup.py                 # ventanas de popup
│   ├── config.py                # carga de la config (config.toml + config.local.toml)
│   └── i18n.py                  # elección de idioma (en / es)
├── superproductivity-plugin/    # plugin "Vigilante bridge" (manifest.json, plugin.js, icon.svg)
├── install/                    # scripts de instalación, unidades systemd, guardián, entrada de menú, ícono
└── models/                      # yolox_s.onnx, dataset etiquetado, filtro aprendido (fuera de git)
```

## Dónde quedan los datos

| Qué | Dónde |
|---|---|
| Sesiones (reportes, eventos, capturas) | `sessions/` en el proyecto (fuera de git) |
| Estado en vivo, preferencias, ajustes, canal con SP | `~/.local/state/vigilante/` |
| Bitácora (`activity_log/raw/` muestras, se borran a los 7 días; `activity_log/days/` resúmenes diarios, se conservan) | `~/.local/share/vigilante/activity_log/` |
| Historial del plan diario, config del plan, panel | `~/.local/share/vigilante/` (`daily_plan.json`, `plan_config.json`, `panel.html`) |
| Evaluaciones de Claude y fotos diarias de SP / config | `~/.local/share/vigilante/evaluations/`, `~/.local/share/vigilante/snapshots/` |
| Modelo del detector, dataset, filtro aprendido | `models/` en el proyecto (fuera de git) |
| Log del guardián | `/var/log/vigilante/guardian.log` |
| Config personal | `config.local.toml` (fuera de git) |

Los nombres de archivos, carpetas y claves son en inglés desde la migración. Los archivos viejos con nombres en español (`plan_diario.json`, `ajustes.json`, `sesiones/`...) todavía se leen automáticamente (capa de compatibilidad, `vigilante/compat.py`), y los archivos de datos viejos nunca se modifican, se renombran ni se borran.

## Pendiente

Todavía sin implementar:

- **Fase 5: bloqueo de sitios a nivel sistema.**
- **Fase 6: configuración editable solo por root**, para que no puedas tocar `config.toml` (el cargador ya
  prefiere `/etc/anti-procrastinacion/config.toml` si existe; lo que falta es el endurecimiento).
- **Fase 7: reportes por Telegram.** La sección `[telegram]` existe pero está desactivada y todavía no hace nada.
- Medir la cantidad real de llamadas en una clase con los disparadores activados.

## Licencia

Publicado bajo la [licencia MIT](LICENSE).
