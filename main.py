#!/usr/bin/env python3
"""
ITEE -> WhatsApp Automation
============================

Flujo:
    ITEE -> Login -> Calendario -> JS validado -> tareas futuras
    -> WhatsApp Web -> grupo -> enviar

Ejecutar:
    python main.py
"""

import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
    Page,
    BrowserContext,
)

# --------------------------------------------------------------------------
# Configuración
# --------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
BROWSER_DATA_DIR = BASE_DIR / "browser_data"
JS_FILE = BASE_DIR / "extract_tasks.js"

ITEE_URL = "https://itee-virtual.com/"
ITEE_DASHBOARD_URL = "https://itee-virtual.com/my/"
ITEE_CALENDAR_URL = "https://itee-virtual.com/calendar/view.php?view=month"
WHATSAPP_URL = "https://web.whatsapp.com/"

# Tiempos de espera (ms)
NAV_TIMEOUT = 30_000
LOGIN_TIMEOUT = 60_000
CALENDAR_TIMEOUT = 30_000
WHATSAPP_LOAD_TIMEOUT = 180_000  # puede requerir escanear QR la primera vez
WHATSAPP_SEARCH_TIMEOUT = 30_000
WHATSAPP_ITEM_TIMEOUT = 8_000  # espera corta para ver si el chat ya está a la vista


class StageError(Exception):
    """Error asociado a una etapa específica del flujo."""

    def __init__(self, stage: str, message: str):
        self.stage = stage
        self.message = message
        super().__init__(f"[{stage}] {message}")


def cargar_configuracion() -> dict:
    load_dotenv(BASE_DIR / ".env")

    email = os.getenv("ITE_EMAIL")
    password = os.getenv("ITE_PASSWORD")
    grupo = os.getenv("WHATSAPP_GROUP")

    faltantes = [
        nombre
        for nombre, valor in (
            ("ITE_EMAIL", email),
            ("ITE_PASSWORD", password),
            ("WHATSAPP_GROUP", grupo),
        )
        if not valor
    ]

    if faltantes:
        raise StageError(
            "1",
            "Faltan variables en .env: " + ", ".join(faltantes),
        )

    return {"email": email, "password": password, "grupo": grupo}


MESES_ES = {
    1: "enero",
    2: "febrero",
    3: "marzo",
    4: "abril",
    5: "mayo",
    6: "junio",
    7: "julio",
    8: "agosto",
    9: "septiembre",
    10: "octubre",
    11: "noviembre",
    12: "diciembre",
}


def fecha_actual_es() -> str:
    """Fecha real del sistema formateada en español (ej. '16 de agosto de 2026')."""
    hoy = date.today()
    return f"{hoy.day} de {MESES_ES[hoy.month]} de {hoy.year}"


def construir_mensaje_sin_tareas() -> str:
    return (
        "📋 REVISIÓN DEL CALENDARIO\n"
        "\n"
        "Revisión completada correctamente.\n"
        "\n"
        f"📅 Fecha: {fecha_actual_es()}\n"
        "\n"
        "No se encontraron tareas futuras registradas en el calendario.\n"
        "\n"
        "Todo está al día."
    )


# --------------------------------------------------------------------------
# Etapa 1-3: ITEE / Login / Calendario
# --------------------------------------------------------------------------

def hay_sesion_activa(page: Page) -> bool:
    """Revisa si ya existe una sesión iniciada en ITEE."""
    try:
        page.goto(ITEE_DASHBOARD_URL, timeout=NAV_TIMEOUT, wait_until="domcontentloaded")
    except PlaywrightTimeoutError:
        raise StageError("1", f"No se pudo abrir {ITEE_DASHBOARD_URL} (timeout).")

    # Si Moodle nos redirige a login/index.php, no hay sesión.
    if "login" in page.url:
        return False

    # Si existe un formulario de login visible en la página, tampoco hay sesión.
    if page.locator("#username, #password").count() > 0 and "login" in page.url:
        return False

    return True


def iniciar_sesion(page: Page, email: str, password: str) -> None:
    try:
        if "login" not in page.url:
            page.goto(
                "https://itee-virtual.com/login/index.php",
                timeout=NAV_TIMEOUT,
                wait_until="domcontentloaded",
            )

        page.wait_for_selector("#username", timeout=LOGIN_TIMEOUT)
        page.fill("#username", email)
        page.fill("#password", password)
        page.click("#loginbtn")

        # Esperamos a salir de la página de login (redirección al dashboard).
        page.wait_for_url(lambda url: "login" not in url, timeout=LOGIN_TIMEOUT)
    except PlaywrightTimeoutError as e:
        raise StageError("2", f"No se pudo iniciar sesión en ITEE: {e}")
    except Exception as e:
        raise StageError("2", f"Error inesperado durante el login: {e}")

    # Verificación final: si seguimos en una URL de login, algo falló
    # (credenciales incorrectas, captcha, etc.)
    if "login" in page.url:
        raise StageError(
            "2",
            "El login no tuvo éxito (¿credenciales incorrectas en .env?).",
        )


def ir_a_calendario(page: Page) -> None:
    try:
        page.goto(
            ITEE_CALENDAR_URL, timeout=NAV_TIMEOUT, wait_until="domcontentloaded"
        )
        page.wait_for_selector(
            'td[data-region="day"]', timeout=CALENDAR_TIMEOUT
        )
    except PlaywrightTimeoutError as e:
        raise StageError("3", f"El calendario de ITEE no cargó a tiempo: {e}")
    except Exception as e:
        raise StageError("3", f"Error inesperado al abrir el calendario: {e}")


# --------------------------------------------------------------------------
# Etapa 4: Extracción (JS validado)
# --------------------------------------------------------------------------

def extraer_tareas(page: Page) -> dict:
    try:
        codigo_js = JS_FILE.read_text(encoding="utf-8")
    except OSError as e:
        raise StageError("4", f"No se pudo leer {JS_FILE.name}: {e}")

    try:
        resultado = page.evaluate(codigo_js)
    except Exception as e:
        raise StageError("4", f"Error ejecutando el JS de extracción: {e}")

    if resultado is None or "cantidad" not in resultado:
        raise StageError("4", "El JS de extracción no devolvió un resultado válido.")

    return resultado


# --------------------------------------------------------------------------
# Etapa 5-6: WhatsApp Web
# --------------------------------------------------------------------------

def abrir_whatsapp(context: BrowserContext) -> Page:
    page = context.new_page()
    try:
        print("[5] Abriendo WhatsApp Web...")
        page.goto(WHATSAPP_URL, timeout=NAV_TIMEOUT, wait_until="domcontentloaded")

        # #pane-side es el contenedor de la lista de chats. Su aparición indica
        # que la sesión ya está vinculada (o que hay que escanear el QR).
        panel_chats = page.locator("#pane-side")
        try:
            panel_chats.wait_for(state="visible", timeout=15_000)
        except PlaywrightTimeoutError:
            print(
                "[5] No se detectó sesión de WhatsApp Web. "
                "Escanea el código QR con tu teléfono para vincular la sesión..."
            )
            panel_chats.wait_for(state="visible", timeout=WHATSAPP_LOAD_TIMEOUT)
        print("[5] Panel de chats visible. Esperando a que se listen los chats...")

        # El panel puede aparecer vacío mientras WhatsApp sincroniza los chats
        # del teléfono. Esperamos a que se liste al menos un chat real antes
        # de intentar buscar. Usamos 'span[title]' (el nombre del chat, con
        # tooltip) en vez de un rol ARIA específico, porque WhatsApp cambia
        # esos atributos entre versiones y span[title] es mucho más estable.
        try:
            page.locator('#pane-side span[title]').first.wait_for(
                state="visible", timeout=WHATSAPP_LOAD_TIMEOUT
            )
        except PlaywrightTimeoutError:
            raise StageError(
                "5",
                "WhatsApp Web abrió pero la lista de chats nunca terminó de "
                "sincronizar (revisa la conexión del teléfono vinculado).",
            )
        print("[5] Lista de chats cargada.")
    except StageError:
        raise
    except PlaywrightTimeoutError as e:
        raise StageError("5", f"WhatsApp Web no cargó a tiempo: {e}")
    except Exception as e:
        raise StageError("5", f"Error inesperado abriendo WhatsApp Web: {e}")

    return page


def _localizar_primero(page: Page, selectores: list, timeout: int):
    """Prueba varios selectores en orden y devuelve el primero visible."""
    ultimo_error = None
    for selector in selectores:
        loc = page.locator(selector)
        try:
            loc.wait_for(state="visible", timeout=timeout)
            return loc
        except PlaywrightTimeoutError as e:
            ultimo_error = e
            continue
    raise ultimo_error


def _localizar_item_grupo(page: Page, nombre_grupo: str, timeout: int):
    """Busca el chat por dos vías distintas (texto exacto o atributo title)
    dentro del panel lateral, y devuelve el primero que aparezca visible.
    Devuelve None si ninguna coincide dentro del timeout."""
    panel = page.locator("#pane-side")
    candidatos = [
        panel.get_by_text(nombre_grupo, exact=True).first,
        panel.locator(f'span[title="{nombre_grupo}"]').first,
    ]
    for candidato in candidatos:
        try:
            candidato.wait_for(state="visible", timeout=timeout)
            return candidato
        except PlaywrightTimeoutError:
            continue
    return None


def _fila_clicable(item):
    """Sube desde el span del nombre hasta el contenedor real de la fila
    (el que tiene 'tabindex', usado por WhatsApp para hacerla accesible por
    teclado). Ese contenedor es el que realmente dispara la apertura del
    chat; el span del nombre solo resalta la fila al hacerle clic."""
    fila = item.locator("xpath=ancestor::div[@tabindex][1]")
    try:
        if fila.count() > 0:
            return fila.first
    except Exception:
        pass
    return item


def _abrir_chat_con_reintentos(page: Page, item, nombre_grupo: str) -> str:
    """Intenta abrir el chat con varias estrategias de clic sobre el
    contenedor real de la fila, esperando (sin volver a hacer clic de
    inmediato) a que el encabezado del chat cambie al grupo esperado.
    Devuelve el texto final del encabezado."""
    fila = _fila_clicable(item)
    titulo_encabezado = page.locator("header span[dir='auto']").first

    def titulo_actual() -> str:
        try:
            titulo_encabezado.wait_for(state="visible", timeout=1_500)
            return titulo_encabezado.inner_text().strip()
        except PlaywrightTimeoutError:
            return ""

    estrategias = ("normal", "forzado", "mouse")

    for estrategia in estrategias:
        try:
            fila.scroll_into_view_if_needed(timeout=5_000)
        except Exception:
            pass

        try:
            if estrategia == "normal":
                fila.click(timeout=5_000)
            elif estrategia == "forzado":
                fila.click(timeout=5_000, force=True)
            else:  # mouse: clic real en las coordenadas del elemento
                box = fila.bounding_box()
                if box:
                    page.mouse.click(
                        box["x"] + box["width"] / 2,
                        box["y"] + box["height"] / 2,
                    )
        except Exception:
            pass

        # Esperamos (sin volver a hacer clic) a que el encabezado se
        # actualice. Hacer clic de nuevo demasiado pronto puede caer sobre
        # la fila ya abierta y "deseleccionarla".
        limite = 10_000
        transcurrido = 0
        while transcurrido < limite:
            page.wait_for_timeout(500)
            transcurrido += 500
            if titulo_actual() == nombre_grupo:
                return nombre_grupo

    return titulo_actual()


def buscar_y_abrir_grupo(page: Page, nombre_grupo: str) -> None:
    try:
        print(f"[5] Buscando '{nombre_grupo}' en la lista visible...")
        item = _localizar_item_grupo(page, nombre_grupo, WHATSAPP_ITEM_TIMEOUT)

        if item is None:
            print("[5] No estaba a la vista. Usando el buscador...")
            # '#side' es el contenedor de la barra lateral completa; dentro
            # de él, el único campo editable (cuando no hay chat abierto) es
            # el buscador, así que no dependemos de atributos como
            # 'data-tab' que WhatsApp puede cambiar entre versiones.
            buscador = _localizar_primero(
                page,
                [
                    '#side div[contenteditable="true"]',
                    'div[contenteditable="true"][data-tab="3"]',
                    'div[contenteditable="true"][aria-label*="Buscar" i]',
                    'div[contenteditable="true"][aria-label*="Search" i]',
                ],
                WHATSAPP_SEARCH_TIMEOUT,
            )
            buscador.click()
            # Limpiamos cualquier texto previo antes de escribir.
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            buscador.type(nombre_grupo, delay=50)

            item = _localizar_item_grupo(page, nombre_grupo, WHATSAPP_SEARCH_TIMEOUT)
            if item is None:
                raise StageError(
                    "5",
                    f"No se encontró el grupo '{nombre_grupo}' tras buscarlo "
                    "en WhatsApp. Verifica que el nombre en WHATSAPP_GROUP "
                    "coincida exactamente con el del grupo.",
                )

        print("[5] Grupo encontrado. Abriendo el chat...")
        texto_titulo = _abrir_chat_con_reintentos(page, item, nombre_grupo)

        # Limpiamos el buscador para futuras ejecuciones (si se usó).
        page.keyboard.press("Escape")

        print(f"[5] Chat abierto: '{texto_titulo}'")
        if texto_titulo != nombre_grupo:
            raise StageError(
                "5",
                f"No se pudo confirmar la apertura del chat '{nombre_grupo}' "
                f"(el encabezado muestra '{texto_titulo}'). Verifica el "
                "nombre exacto del grupo en WHATSAPP_GROUP.",
            )
    except StageError:
        raise
    except PlaywrightTimeoutError as e:
        raise StageError(
            "5",
            f"No se encontró el grupo '{nombre_grupo}' en WhatsApp: {e}",
        )
    except Exception as e:
        raise StageError("5", f"Error inesperado buscando el grupo: {e}")


def enviar_mensaje(page: Page, mensaje: str) -> None:
    try:
        caja_mensaje = _localizar_primero(
            page,
            [
                'footer div[contenteditable="true"][data-tab="10"]',
                'footer div[contenteditable="true"][aria-label*="mensaje" i]',
                'footer div[contenteditable="true"][aria-label*="message" i]',
            ],
            WHATSAPP_SEARCH_TIMEOUT,
        )
        print("[6] Escribiendo el mensaje...")
        caja_mensaje.click()

        lineas = mensaje.split("\n")
        for i, linea in enumerate(lineas):
            if linea:
                page.keyboard.type(linea, delay=10)
            if i < len(lineas) - 1:
                page.keyboard.press("Shift+Enter")

        # Cerramos cualquier popup de sugerencia (emoji, autocompletado) que
        # pueda haber quedado abierto por el texto escrito, para que no se
        # trague el intento de envío.
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)  # deja que el botón de enviar se habilite

        print("[6] Enviando...")

        def intentar_click_enviar() -> bool:
            for selector in (
                'button[aria-label*="Enviar" i]',
                'button[aria-label*="Send" i]',
                'span[data-icon="send"]',
                'span[data-icon="wds-ic-send-filled"]',
            ):
                loc = page.locator(selector)
                try:
                    loc.wait_for(state="visible", timeout=3_000)
                    loc.first.click()
                    return True
                except PlaywrightTimeoutError:
                    continue
            return False

        # Preferimos hacer clic en el botón de "Enviar" en vez de depender
        # solo de la tecla Enter, porque un popup de sugerencias abierto
        # puede consumir el Enter sin enviar el mensaje. Reintentamos un
        # par de veces por si el botón tarda en habilitarse.
        enviado_con_boton = intentar_click_enviar()
        if not enviado_con_boton:
            page.keyboard.press("Enter")

        # Verificación: confirmamos que la caja de mensaje quedó vacía,
        # señal de que el mensaje realmente se envió (y no se quedó
        # escrito sin mandar por un popup interceptando el Enter/clic).
        def caja_vacia() -> bool:
            try:
                caja_mensaje.wait_for(state="visible", timeout=3_000)
                return caja_mensaje.inner_text().strip() == ""
            except PlaywrightTimeoutError:
                return True  # si ya no existe la caja, asumimos que se envió

        if not caja_vacia():
            # Reintento: puede que el primer clic/Enter no haya surtido
            # efecto por un popup o por timing. Probamos una vez más.
            page.keyboard.press("Escape")
            if not intentar_click_enviar():
                page.keyboard.press("Enter")
            page.wait_for_timeout(1_000)

        if not caja_vacia():
            raise StageError(
                "6",
                "El mensaje parece seguir escrito en el cuadro de texto "
                "(no se detectó el envío tras dos intentos). Puede que un "
                "popup de sugerencias haya interceptado la acción.",
            )
    except StageError:
        raise
    except PlaywrightTimeoutError as e:
        raise StageError("6", f"No se pudo escribir el mensaje: {e}")
    except Exception as e:
        raise StageError("6", f"Error inesperado enviando el mensaje: {e}")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main() -> int:
    try:
        config = cargar_configuracion()
    except StageError as e:
        print(f"ERROR {e}")
        return 1

    BROWSER_DATA_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_DATA_DIR),
            headless=False,
            viewport={"width": 1280, "height": 800},
        )

        try:
            page = context.pages[0] if context.pages else context.new_page()

            # --- Etapa 1: ITEE ---
            print("[1] Abriendo ITEE...")
            sesion_activa = hay_sesion_activa(page)

            # --- Etapa 2: Login ---
            if not sesion_activa:
                print("[2] Sin sesión activa. Iniciando sesión...")
                iniciar_sesion(page, config["email"], config["password"])
            else:
                print("[2] Sesión activa detectada. Se omite el login.")

            # --- Etapa 3: Calendario ---
            print("[3] Abriendo calendario...")
            ir_a_calendario(page)

            # --- Etapa 4: Extracción ---
            print("[4] Extrayendo tareas futuras...")
            resultado = extraer_tareas(page)

            cantidad = resultado.get("cantidad", 0)
            mensaje = resultado.get("mensaje", "")

            print(f"[4] Tareas encontradas: {cantidad}")

            if cantidad == 0 or not mensaje:
                print("No hay tareas futuras. Se enviará mensaje de revisión completa.")
                mensaje = construir_mensaje_sin_tareas()

            # --- Etapa 5: WhatsApp ---
            print("[5] Abriendo WhatsApp Web...")
            wa_page = abrir_whatsapp(context)

            print(f"[5] Buscando grupo '{config['grupo']}'...")
            buscar_y_abrir_grupo(wa_page, config["grupo"])

            # --- Etapa 6: Envío ---
            print("[6] Enviando mensaje...")
            enviar_mensaje(wa_page, mensaje)

            print("[6] Mensaje enviado correctamente.")
            resultado_final = 0

        except StageError as e:
            print(f"ERROR EN ETAPA {e.stage}: {e.message}")
            resultado_final = 1
        except Exception as e:
            print(f"ERROR INESPERADO: {e}")
            resultado_final = 1

        # No cerramos Chrome automáticamente: lo dejamos abierto para poder
        # revisar qué pasó (haya terminado bien o con error). Se cierra
        # solo cuando el usuario lo confirme aquí.
        try:
            input(
                "\nProceso terminado. Chrome quedará abierto. "
                "Presiona Enter en esta terminal para cerrarlo..."
            )
        except (EOFError, KeyboardInterrupt):
            pass

        context.close()
        return resultado_final


if __name__ == "__main__":
    sys.exit(main())