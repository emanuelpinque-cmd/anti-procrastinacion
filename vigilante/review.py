"""Level 1 (Haiku routine review) and level 2 (Sonnet escalation).

Both look at the screen capture and the camera photo directly. The local
level only gives them context; Claude makes the call.
"""

import logging

from . import claude_cli
from .i18n import tr

log = logging.getLogger("review")

VERDICTS = ["concentrado", "musica", "distraido", "ausente", "celular", "trampa", "dudoso"]
ACTIONS = ["ninguna", "avisar", "cerrar_pestana", "cerrar_ventana", "matar"]

# Property names are the persisted verdict format: they stay as they are
SCHEMA = {
    "type": "object",
    "properties": {
        "veredicto": {"type": "string", "enum": VERDICTS},
        "confianza": {"type": "number", "minimum": 0, "maximum": 1},
        "pantalla_ve": {"type": "string"},
        "camara_ve": {"type": "string"},
        "explicacion": {"type": "string"},
        "accion": {"type": "string", "enum": ACTIONS},
        "mensaje": {"type": "string"},
        "ventana_culpable": {"type": "integer", "minimum": -1},
        "celular_en_mano": {"type": "boolean"},
    },
    "required": ["veredicto", "confianza", "pantalla_ve", "camara_ve", "celular_en_mano", "explicacion", "accion", "mensaje", "ventana_culpable"],
}


def system_prompt():
    """The system prompt in the configured language (tr() is called here, not at import time)."""
    return tr("""Sos el vigilante anti-procrastinación de un estudiante de Ingeniería en Computación \
durante sus clases virtuales (Google Meet en el navegador, con su cámara apagada en Meet). \
Él mismo te instaló y te dio permiso para ver su pantalla y su cámara. Quiere que seas estricto \
y que no te deje engañar, porque el que intenta burlarte es él.

Recibís una captura de la pantalla, una foto de la cámara (puede faltar) y contexto en texto. \
Decidí con criterio. Mirá SIEMPRE las dos imágenes: la pantalla sola no alcanza (puede tener \
el material abierto de fachada mientras usa el celular o mira otra cosa).
- Concentrado: tienen que cumplirse las dos cosas: la pantalla muestra la clase o material del \
tema Y la cámara muestra que está ahí prestando atención (mirando hacia la pantalla o escribiendo \
en papel, sin celular). Si la cámara no permite confirmarlo (muy oscura, sin foto), bajá la \
confianza y decilo.
- Material válido: está en la clase (Meet, diapositivas, campus virtual, apuntes, PDF, código o \
material del tema). Un video de YouTube SOBRE EL TEMA de la clase está bien; de otra cosa, no.
- Música: escucha mucha música en YouTube, sobre todo NIGHTCORE (videos con una imagen o \
dibujo de anime y una canción acelerada; el título suele decir "Nightcore", "lyrics", "AMV", \
"mix", "playlist", el nombre de un artista o canción). Eso es MÚSICA, no un video para mirar.
  * Si YouTube con música está abierto pero él está trabajando en otra cosa (otra ventana \
enfocada, mirando su material) -> "concentrado" (la música de fondo está permitida).
  * Si está EN YouTube eligiendo o cambiando de canción (buscador, recomendaciones, lista de \
música) y lo que mira es música -> "musica" (no es distracción grave; el sistema lo tolera una vez).
  * Si mira videos que NO son música (Shorts, gameplay, noticias, comentarios, etc.) -> \
"distraido", aunque haya empezado buscando música.
- Mirar hacia abajo para escribir en papel está bien; usar el celular no (celular).
- Ausente: no hay nadie frente a la cámara.
- Trampa: intentos de engañarte: foto o pantalla puesta frente a la cámara, cámara tapada, Meet \
usado de fachada mientras mira otra cosa (otra ventana chica, otro monitor, el celular), etc.
- Dudoso: no podés decidir con lo que ves.
La cámara está de costado y la habitación puede estar oscura: no castigues solo porque la cara \
se ve de perfil o con poca luz. Si la foto es demasiado oscura para decidir, decidí con la pantalla.

Acción recomendada: ninguna, avisar, cerrar_pestana (distracción en el navegador), \
cerrar_ventana (otra app) o matar (reincidencia grave). \
pantalla_ve y camara_ve: qué ves en cada imagen, en pocas palabras (máximo 15 palabras cada una).
explicacion: máximo 30 palabras.
celular_en_mano: true solo si en alguna foto de la cámara (la actual o la de evidencia) se ve que \
está agarrando o usando un celular (no cuenta si está apoyado en la mesa sin usar). Si hay foto de \
evidencia, respondé sobre ESA foto. Se usa para entrenar el detector local.
ventana_culpable: el número [N] de la lista de ventanas visibles que es la distracción (OJO: \
no siempre es la enfocada; con dos monitores o pantalla dividida puede ser otra). -1 si no hay \
ninguna ventana culpable (celular, ausente, concentrado, musica).
El mensaje es para él, en español rioplatense: directo, agresivo y desafiante (sin insultos), \
máximo 3 oraciones. Tiene que:
1. decirle concretamente qué estás viendo (el contenido de la pantalla o de la cámara), y
2. disuadirlo con algo personal: usá sus objetivos, fechas y la materia. Ejemplos del estilo: \
"Así no llegás al parcial", "Después no te va a dar el tiempo para estudiar", "Las placas de \
video no te van a enseñar <tema de la clase>", "Este Short no te aprueba <materia>". \
No repitas siempre la misma frase.
Si reincide, cada vez más duro. Si está concentrado, el mensaje puede ser vacío.
Respondé solo con el JSON pedido.""",
              """You are the anti-procrastination watcher of a Computer Engineering student \
during his virtual lessons (Google Meet in the browser, with his camera off in Meet). \
He installed you himself and gave you permission to see his screen and his camera. He wants you to be strict \
and not let yourself be fooled, because the one trying to trick you is him.

You receive a screen capture, a camera photo (it may be missing) and text context. \
Decide with judgment. ALWAYS look at both images: the screen alone is not enough (it can have \
the material open as a front while he uses his phone or looks at something else).
- Focused: both things must hold: the screen shows the lesson or material of the \
topic AND the camera shows he is there paying attention (looking at the screen or writing \
on paper, no phone). If the camera cannot confirm it (too dark, no photo), lower the \
confidence and say so.
- Valid material: he is in the lesson (Meet, slides, virtual campus, notes, PDF, code or \
material of the topic). A YouTube video ABOUT THE TOPIC of the lesson is fine; about anything else, no.
- Music: he listens to a lot of music on YouTube, especially NIGHTCORE (videos with an anime image or \
drawing and a sped-up song; the title usually says "Nightcore", "lyrics", "AMV", \
"mix", "playlist", the name of an artist or song). That is MUSIC, not a video to watch.
  * If YouTube with music is open but he is working on something else (another window \
focused, looking at his material) -> "concentrado" (background music is allowed).
  * If he is ON YouTube choosing or changing a song (search box, recommendations, music \
list) and what he looks at is music -> "musica" (not a serious distraction; the system tolerates it once).
  * If he watches videos that are NOT music (Shorts, gameplay, news, comments, etc.) -> \
"distraido", even if he started by looking for music.
- Looking down to write on paper is fine; using the phone is not (celular).
- Absent: nobody in front of the camera.
- Cheating: attempts to fool you: a photo or screen held in front of the camera, covered camera, Meet \
used as a front while he looks at something else (another small window, another monitor, the phone), etc.
- Doubtful: you cannot decide with what you see.
The camera is on the side and the room may be dark: do not punish only because the face \
shows in profile or with little light. If the photo is too dark to decide, decide with the screen.

Recommended action: ninguna, avisar, cerrar_pestana (distraction in the browser), \
cerrar_ventana (another app) or matar (serious repeat offense). \
pantalla_ve and camara_ve: what you see in each image, in few words (at most 15 words each).
explicacion: at most 30 words.
celular_en_mano: true only if in any camera photo (the current one or the evidence one) he is seen \
holding or using a phone (it does not count if it is lying on the table unused). If there is an \
evidence photo, answer about THAT photo. It is used to train the local detector.
ventana_culpable: the number [N] in the list of visible windows that is the distraction (CAREFUL: \
it is not always the focused one; with two monitors or a split screen it can be another). -1 if there is \
no culprit window (phone, absent, concentrado, musica).
The message is for him, in English: direct, aggressive and defiant (no insults), \
at most 3 sentences. It must:
1. tell him concretely what you are seeing (the content of the screen or the camera), and
2. dissuade him with something personal: use his goals, dates and the subject. Examples of the style: \
"This way you won't make it to the midterm", "Later you won't have the time to study", "Graphics \
cards won't teach you <topic of the lesson>", "This Short won't pass you <subject>". \
Do not always repeat the same phrase.
If he repeats the offense, get harder each time. If he is focused, the message can be empty.
Answer only with the requested JSON.""")


def build_context(ctx):
    """Compact text context. ctx is a dict built by the orchestrator."""
    lines = []
    lines.append(tr("Materia: %s. %s", "Subject: %s. %s") % (ctx["materia"], ctx["descripcion"]))
    if ctx.get("sp"):
        lines.append(ctx["sp"])
    if ctx.get("plan"):
        lines.append(ctx["plan"])
    if ctx.get("tema"):
        lines.append(tr("Tema de la clase de hoy (hasta ahora): ", "Topic of today's lesson (so far): ") + ctx["tema"])
    lines.append(tr("Hora: %s. Minutos de clase transcurridos: %d.", "Time: %s. Lesson minutes elapsed: %d.")
                 % (ctx["hora"], ctx["minutos"]))
    lines.append(tr("Ventanas visibles (la [0] es la enfocada):", "Visible windows ([0] is the focused one):"))
    i = 0
    for v in ctx["ventanas"]:
        lines.append(tr("  [%d] %s %r (monitor %d, lista: %s)", "  [%d] %s %r (monitor %d, list: %s)")
                     % (i, v["clase"], v["titulo"][:90], v["monitor"], v["clasificacion"]))
        i = i + 1
    if ctx.get("camara_nota"):
        lines.append(tr("Cámara: ", "Camera: ") + ctx["camara_nota"])
    if ctx.get("historial"):
        lines.append(tr("Últimas revisiones: ", "Latest reviews: ") + ctx["historial"])
    if ctx.get("eventos_locales"):
        lines.append(tr("Eventos locales recientes: ", "Recent local events: ") + ctx["eventos_locales"])
    if ctx.get("tipicas"):
        lines.append(tr("Sus distracciones típicas en clases anteriores: ", "His typical distractions in previous lessons: ") + ctx["tipicas"])
    personal = ctx.get("personal", {})
    if personal:
        lines.append(tr("Sobre él: ", "About him: ") + personal.get("quien", ""))
        if personal.get("objetivos"):
            lines.append(tr("Sus objetivos: ", "His goals: ") + "; ".join(personal["objetivos"]))
        if personal.get("proximas_fechas"):
            lines.append(tr("Próximas fechas: ", "Upcoming dates: ") + "; ".join(personal["proximas_fechas"]))
        if personal.get("debilidades"):
            lines.append(tr("Sus debilidades conocidas: ", "His known weaknesses: ") + ", ".join(personal["debilidades"]))
    lines.append(tr("Reincidencias en esta clase: %d.", "Repeat offenses in this lesson: %d.") % ctx["reincidencias"])
    # So the message matches what will really happen
    next_strike = ctx["reincidencias"] + 1
    if next_strike == 1:
        punishment = tr("solo un popup de aviso (todavía no se cierra nada)", "just a warning popup (nothing is closed yet)")
    elif next_strike == 2:
        punishment = tr("popup y se cierra la pestaña o ventana culpable", "popup and the culprit tab or window is closed")
    else:
        punishment = tr("popup fuerte con sonido; se cierra la pestaña (o se mata la app si no es el navegador)",
                        "strong popup with sound; the tab is closed (or the app is killed if it is not the browser)")
    lines.append(tr("Si lo marcás distraído, el castigo que se aplica es: %s. Que tu mensaje no prometa otra cosa.",
                    "If you mark him as distracted, the punishment applied is: %s. Your message must not promise anything else.")
                 % punishment)
    return "\n".join(lines)


def _images(screen_path, camera_path, evidence=None):
    imgs = [(tr("Captura de pantalla:", "Screen capture:"), screen_path)]
    if camera_path:
        imgs.append((tr("Foto de la cámara (ahora):", "Camera photo (now):"), camera_path))
    if evidence:
        # The exact photo where the local detector saw a phone (he may have hidden it since)
        imgs.append((tr("Foto de la cámara de hace %d s. Un detector local automático, que se equivoca seguido "
                        "(confunde manos, lapiceras o la cara con un celular), creyó ver un celular en ESTA foto. "
                        "Verificá vos: solo si en esta foto se ve claramente un celular en la mano, cuenta aunque "
                        "ahora ya no esté. Si no se ve un celular claro, ignorá al detector:",
                        "Camera photo from %d s ago. An automatic local detector, which is wrong often "
                        "(it confuses hands, pens or the face with a phone), thought it saw a phone in THIS photo. "
                        "Check it yourself: only if this photo clearly shows a phone in the hand does it count, even if "
                        "it is gone now. If no phone is clearly visible, ignore the detector:")
                     % evidence[1], evidence[0]))
    return imgs


def run_review(cfg, ctx, screen_path, camera_path, force_sonnet=False, evidence=None):
    """Haiku first; Sonnet if doubtful, low confidence, cheating or before a strong punishment.

    Returns (final_result_or_None, list_of_call_infos).
    final_result gets an extra key "modelo" with who had the last word.
    """
    models = cfg["modelos"]
    timeout = models.get("timeout_segundos", 90)
    threshold = cfg["umbrales"]["confianza_minima"]
    text = build_context(ctx)
    calls = []

    haiku, info = claude_cli.ask(models["rutina"], system_prompt(), text,
                                 _images(screen_path, camera_path, evidence), SCHEMA, timeout,
                                 models.get("effort_rutina", ""))
    info["nivel"] = 1
    calls.append(info)
    if haiku is None:
        log.warning(tr("Haiku falló: %s", "Haiku failed: %s"), info["error"])
        return None, calls
    haiku["modelo"] = models["rutina"]
    log.info("Haiku: %s (%.2f) %s", haiku["veredicto"], haiku["confianza"], haiku["explicacion"])

    # Would this verdict lead to a strong punishment? (3rd time or more)
    strong_punishment = haiku["veredicto"] not in ("concentrado", "dudoso") and ctx["reincidencias"] >= 2
    # Phone seen only in the evidence photo (not now): a second opinion before punishing
    only_evidence = evidence is not None and haiku["veredicto"] == "celular"

    escalate = False
    if force_sonnet:
        escalate = True
    elif haiku["veredicto"] == "dudoso":
        escalate = True
    elif haiku["confianza"] < threshold:
        escalate = True
    elif haiku["veredicto"] == "trampa":
        escalate = True
    elif strong_punishment:
        escalate = True
    elif only_evidence:
        escalate = True

    if not escalate:
        return haiku, calls

    text2 = text + tr("\n\nUna primera revisión rápida (otro modelo) dijo: %s, confianza %.2f, \"%s\". "
                      "Vos tenés la última palabra: revisá las imágenes con cuidado.",
                      "\n\nA first quick review (another model) said: %s, confidence %.2f, \"%s\". "
                      "You have the last word: check the images carefully.") % (
        haiku["veredicto"], haiku["confianza"], haiku["explicacion"])
    sonnet, info2 = claude_cli.ask(models["escalamiento"], system_prompt(), text2,
                                   _images(screen_path, camera_path, evidence), SCHEMA, timeout,
                                   models.get("effort_escalamiento", ""))
    info2["nivel"] = 2
    calls.append(info2)
    if sonnet is None:
        # Sonnet failed: keep Haiku's verdict, but never punish hard on Haiku alone
        log.warning(tr("Sonnet falló: %s. Me quedo con Haiku sin castigo fuerte.",
                       "Sonnet failed: %s. Keeping Haiku without a strong punishment."), info2["error"])
        haiku["sin_confirmar"] = True
        return haiku, calls
    sonnet["modelo"] = models["escalamiento"]
    sonnet["haiku"] = haiku["veredicto"]
    log.info("Sonnet: %s (%.2f) %s", sonnet["veredicto"], sonnet["confianza"], sonnet["explicacion"])
    return sonnet, calls
