"""Level 1 (Haiku routine review) and level 2 (Sonnet escalation).

Both look at the screen capture and the camera photo directly. The local
level only gives them context; Claude makes the call.
"""

import logging

from . import claude_cli

log = logging.getLogger("revision")

VEREDICTOS = ["concentrado", "musica", "distraido", "ausente", "celular", "trampa", "dudoso"]
ACCIONES = ["ninguna", "avisar", "cerrar_pestana", "cerrar_ventana", "matar"]

ESQUEMA = {
    "type": "object",
    "properties": {
        "veredicto": {"type": "string", "enum": VEREDICTOS},
        "confianza": {"type": "number", "minimum": 0, "maximum": 1},
        "pantalla_ve": {"type": "string"},
        "camara_ve": {"type": "string"},
        "explicacion": {"type": "string"},
        "accion": {"type": "string", "enum": ACCIONES},
        "mensaje": {"type": "string"},
        "ventana_culpable": {"type": "integer", "minimum": -1},
        "celular_en_mano": {"type": "boolean"},
    },
    "required": ["veredicto", "confianza", "pantalla_ve", "camara_ve", "celular_en_mano", "explicacion", "accion", "mensaje", "ventana_culpable"],
}

SISTEMA = """Sos el vigilante anti-procrastinación de un estudiante de Ingeniería en Computación \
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
Respondé solo con el JSON pedido."""


def armar_contexto(ctx):
    """Compact text context. ctx is a dict built by the orchestrator."""
    lineas = []
    lineas.append("Materia: %s. %s" % (ctx["materia"], ctx["descripcion"]))
    if ctx.get("sp"):
        lineas.append(ctx["sp"])
    if ctx.get("plan"):
        lineas.append(ctx["plan"])
    if ctx.get("tema"):
        lineas.append("Tema de la clase de hoy (hasta ahora): " + ctx["tema"])
    lineas.append("Hora: %s. Minutos de clase transcurridos: %d." % (ctx["hora"], ctx["minutos"]))
    lineas.append("Ventanas visibles (la [0] es la enfocada):")
    i = 0
    for v in ctx["ventanas"]:
        lineas.append("  [%d] %s %r (monitor %d, lista: %s)" % (i, v["clase"], v["titulo"][:90],
                                                               v["monitor"], v["clasificacion"]))
        i = i + 1
    if ctx.get("camara_nota"):
        lineas.append("Cámara: " + ctx["camara_nota"])
    if ctx.get("historial"):
        lineas.append("Últimas revisiones: " + ctx["historial"])
    if ctx.get("eventos_locales"):
        lineas.append("Eventos locales recientes: " + ctx["eventos_locales"])
    if ctx.get("tipicas"):
        lineas.append("Sus distracciones típicas en clases anteriores: " + ctx["tipicas"])
    per = ctx.get("personal", {})
    if per:
        lineas.append("Sobre él: " + per.get("quien", ""))
        if per.get("objetivos"):
            lineas.append("Sus objetivos: " + "; ".join(per["objetivos"]))
        if per.get("proximas_fechas"):
            lineas.append("Próximas fechas: " + "; ".join(per["proximas_fechas"]))
        if per.get("debilidades"):
            lineas.append("Sus debilidades conocidas: " + ", ".join(per["debilidades"]))
    lineas.append("Reincidencias en esta clase: %d." % ctx["reincidencias"])
    # So the message matches what will really happen
    siguiente = ctx["reincidencias"] + 1
    if siguiente == 1:
        castigo = "solo un popup de aviso (todavía no se cierra nada)"
    elif siguiente == 2:
        castigo = "popup y se cierra la pestaña o ventana culpable"
    else:
        castigo = "popup fuerte con sonido; se cierra la pestaña (o se mata la app si no es el navegador)"
    lineas.append("Si lo marcás distraído, el castigo que se aplica es: %s. Que tu mensaje no prometa otra cosa."
                  % castigo)
    return "\n".join(lineas)


def _imagenes(ruta_pantalla, ruta_camara, evidencia=None):
    imgs = [("Captura de pantalla:", ruta_pantalla)]
    if ruta_camara:
        imgs.append(("Foto de la cámara (ahora):", ruta_camara))
    if evidencia:
        # The exact photo where the local detector saw a phone (he may have hidden it since)
        imgs.append(("Foto de la cámara de hace %d s. Un detector local automático, que se equivoca seguido "
                     "(confunde manos, lapiceras o la cara con un celular), creyó ver un celular en ESTA foto. "
                     "Verificá vos: solo si en esta foto se ve claramente un celular en la mano, cuenta aunque "
                     "ahora ya no esté. Si no se ve un celular claro, ignorá al detector:"
                     % evidencia[1], evidencia[0]))
    return imgs


def revisar(cfg, ctx, ruta_pantalla, ruta_camara, forzar_sonnet=False, evidencia=None):
    """Haiku first; Sonnet if doubtful, low confidence, cheating or before a strong punishment.

    Returns (resultado_final_or_None, lista_de_info_de_llamadas).
    resultado_final gets an extra key "modelo" with who had the last word.
    """
    modelos = cfg["modelos"]
    timeout = modelos.get("timeout_segundos", 90)
    umbral = cfg["umbrales"]["confianza_minima"]
    texto = armar_contexto(ctx)
    llamadas = []

    haiku, info = claude_cli.consultar(modelos["rutina"], SISTEMA, texto,
                                       _imagenes(ruta_pantalla, ruta_camara, evidencia), ESQUEMA, timeout,
                                       modelos.get("effort_rutina", ""))
    info["nivel"] = 1
    llamadas.append(info)
    if haiku is None:
        log.warning("Haiku falló: %s", info["error"])
        return None, llamadas
    haiku["modelo"] = modelos["rutina"]
    log.info("Haiku: %s (%.2f) %s", haiku["veredicto"], haiku["confianza"], haiku["explicacion"])

    # Would this verdict lead to a strong punishment? (3rd time or more)
    castigo_fuerte = haiku["veredicto"] not in ("concentrado", "dudoso") and ctx["reincidencias"] >= 2
    # Phone seen only in the evidence photo (not now): a second opinion before punishing
    solo_evidencia = evidencia is not None and haiku["veredicto"] == "celular"

    escalar = False
    if forzar_sonnet:
        escalar = True
    elif haiku["veredicto"] == "dudoso":
        escalar = True
    elif haiku["confianza"] < umbral:
        escalar = True
    elif haiku["veredicto"] == "trampa":
        escalar = True
    elif castigo_fuerte:
        escalar = True
    elif solo_evidencia:
        escalar = True

    if not escalar:
        return haiku, llamadas

    texto2 = texto + "\n\nUna primera revisión rápida (otro modelo) dijo: %s, confianza %.2f, \"%s\". " \
        "Vos tenés la última palabra: revisá las imágenes con cuidado." % (
            haiku["veredicto"], haiku["confianza"], haiku["explicacion"])
    sonnet, info2 = claude_cli.consultar(modelos["escalamiento"], SISTEMA, texto2,
                                         _imagenes(ruta_pantalla, ruta_camara, evidencia), ESQUEMA, timeout,
                                         modelos.get("effort_escalamiento", ""))
    info2["nivel"] = 2
    llamadas.append(info2)
    if sonnet is None:
        # Sonnet failed: keep Haiku's verdict, but never punish hard on Haiku alone
        log.warning("Sonnet falló: %s. Me quedo con Haiku sin castigo fuerte.", info2["error"])
        haiku["sin_confirmar"] = True
        return haiku, llamadas
    sonnet["modelo"] = modelos["escalamiento"]
    sonnet["haiku"] = haiku["veredicto"]
    log.info("Sonnet: %s (%.2f) %s", sonnet["veredicto"], sonnet["confianza"], sonnet["explicacion"])
    return sonnet, llamadas
