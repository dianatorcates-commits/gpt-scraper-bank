
import json
import re
import time
import html
from datetime import date
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

URL = "https://beneficios.internacional.cl/categoria/seccioneshome/restaurantes"
LOG_DIR = Path("debug_html")
LOG_DIR.mkdir(exist_ok=True)

# ─── Carga de archivos de apoyo ───────────────────────────────────────────────

def load_comunas() -> dict:
    """Carga comunas.json y retorna dict {comuna: region}. Ignora la clave 'Comentario'."""
    path = Path("comunas.json")
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if k != "Comentario"}


def load_malls() -> list:
    """Carga malls.json (secuencia de objetos JSON, no array) y retorna lista."""
    path = Path("malls.json")
    if not path.exists():
        return []
    content = path.read_text(encoding="utf-8").strip()
    # El archivo tiene objetos separados por comas sin brackets de array
    content = "[" + content.rstrip(",") + "]"
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        return []


# ─── Utilidades de texto ──────────────────────────────────────────────────────

def save_file(name: str, content: str) -> None:
    path = LOG_DIR / name
    with open(path, "w", encoding="utf-8") as f:
        f.write(content or "")


def normalize_space(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    return text.strip()


def limpiar_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    text = html.unescape(raw_html)
    text = text.replace("\xa0", " ")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    text = re.sub(r"(?i)</div\s*>", "\n", text)
    text = re.sub(r"(?i)</li\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n+", "\n", text)
    text = text.replace("\n", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ─── Playwright helpers ───────────────────────────────────────────────────────

def get_first_html(page, selectors):
    for sel in selectors:
        try:
            loc = page.locator(sel)
            n = loc.count()
            for i in range(n):
                try:
                    raw = loc.nth(i).inner_html(timeout=3000) or ""
                    raw = raw.strip()
                    if raw:
                        return raw, sel
                except Exception:
                    pass
        except Exception:
            pass
    return "", ""


def get_first_text(page, selectors):
    for sel in selectors:
        try:
            loc = page.locator(sel)
            n = loc.count()
            for i in range(n):
                try:
                    txt = loc.nth(i).inner_text(timeout=3000) or ""
                    txt = normalize_space(txt)
                    if txt:
                        return txt, sel
                except Exception:
                    pass
        except Exception:
            pass
    return "", ""


def click_if_exists(page, selectors):
    for sel in selectors:
        try:
            loc = page.locator(sel)
            n = loc.count()
            for i in range(n):
                try:
                    loc.nth(i).click(timeout=2000)
                    page.wait_for_timeout(500)
                    return True, sel
                except Exception:
                    pass
        except Exception:
            pass
    return False, ""


def get_nombre_from_modal(page) -> str:
    """Intenta extraer el nombre del restaurante desde el título del modal."""
    selectors = [
        ".modal-title",
        "h5.modal-title",
        ".modal-header h5",
        ".modal-header h4",
        ".modal-header h3",
        "[class*='card-title']",
        "[class*='commerce-name']",
    ]
    txt, _ = get_first_text(page, selectors)
    return txt


def get_card_image_from_button(btn) -> str:
    candidates = [
        "xpath=ancestor::div[1]//img[contains(@src, '/resource/images/')]",
        "xpath=ancestor::div[2]//img[contains(@src, '/resource/images/')]",
        "xpath=ancestor::div[3]//img[contains(@src, '/resource/images/')]",
        "xpath=ancestor::div[4]//img[contains(@src, '/resource/images/')]",
        "xpath=ancestor::article[1]//img[contains(@src, '/resource/images/')]",
    ]
    for sel in candidates:
        try:
            loc = btn.locator(sel)
            if loc.count() > 0:
                src = loc.first.get_attribute("src") or ""
                if src:
                    return src.strip()
        except Exception:
            pass
    return ""


def close_modal(page) -> None:
    selectors = [
        "text=Cerrar",
        "button:has-text('Cerrar')",
        "[aria-label='Close']",
        "[aria-label='Cerrar']",
    ]
    clicked, _ = click_if_exists(page, selectors)
    if clicked:
        page.wait_for_timeout(500)
        return
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception:
        pass


def open_page_ready(page, timeout_ms=60000) -> None:
    page.goto(URL, wait_until="domcontentloaded", timeout=timeout_ms)
    page.wait_for_timeout(2500)
    try:
        page.mouse.wheel(0, 1800)
    except Exception:
        pass
    page.wait_for_timeout(1000)
    page.wait_for_selector("text=Ver más", timeout=timeout_ms)


def extraer_detalle_comousar_html(page):
    click_if_exists(page, [
        "#headingOne1 button",
        "text=¿Cómo usar el Beneficio?",
        "text=Cómo usar el Beneficio",
        "[href='#collapseOne1']",
        "[data-bs-target='#collapseOne1']",
    ])
    page.wait_for_timeout(500)

    html_selectors = [
        ".my-2 #collapseOne1 #detalle-comousar",
        "#collapseOne1 #detalle-comousar",
        "#detalle-comousar",
        "[id='detalle-comousar']",
    ]
    raw_html, used_selector = get_first_html(page, html_selectors)
    return raw_html, used_selector


def extraer_sucursales_accordion(page) -> str:
    """Abre el segundo tab del acordeón y retorna el texto crudo de sucursales."""
    click_if_exists(page, [
        "#headingOne2 button",
        "[href='#collapseOne2']",
        "[data-bs-target='#collapseOne2']",
        "text=Sucursales",
        "text=Locales",
        "text=Direcciones",
        "text=Dirección",
    ])
    page.wait_for_timeout(500)

    txt, _ = get_first_text(page, [
        "#collapseOne2",
        "#collapseOne2 [id*='sucursal']",
        "#collapseOne2 [id*='detalle']",
        "#collapseOne2 p",
        "#collapseOne2 div",
    ])
    return txt


# ─── Parsers de contenido ─────────────────────────────────────────────────────

def parse_dias(text: str) -> list:
    """Extrae los días de descuento como lista de strings en minúsculas sin tildes."""
    text_lower = text.lower()
    DIAS_PATTERNS = [
        (r"\blunes\b", "lunes"),
        (r"\bmartes\b", "martes"),
        (r"\bmi[eé]rcoles\b", "miercoles"),
        (r"\bjueves\b", "jueves"),
        (r"\bviernes\b", "viernes"),
        (r"\bs[aá]bados?\b", "sabado"),
        (r"\bdomingos?\b", "domingo"),
    ]
    found = []
    for pattern, day_name in DIAS_PATTERNS:
        if re.search(pattern, text_lower):
            found.append(day_name)
    return found


def parse_beneficio(text: str) -> list:
    """Extrae el beneficio como lista: ['XX%', 'Tope $XX.XXX'] (si aplica)."""
    beneficios = []

    m_pct = re.search(r"(\d{1,3})\s*%\s*de\s*descuento", text, re.IGNORECASE)
    if m_pct:
        beneficios.append(f"{m_pct.group(1)}%")

    m_tope = re.search(
        r"(?:tope|m[aá]ximo)\s+(?:de\s+)?descuento\s+\$\s*([\d.,]+)",
        text,
        re.IGNORECASE,
    )
    if m_tope:
        monto_raw = m_tope.group(1).replace(".", "").replace(",", "")
        try:
            monto_int = int(monto_raw)
            # Formato chileno con punto de miles
            monto_str = f"${monto_int:,}".replace(",", ".")
        except ValueError:
            monto_str = f"${monto_raw}"
        beneficios.append(f"Tope {monto_str}")

    return beneficios


def parse_tipo(text: str) -> str:
    """Extrae el tipo de tarjeta del texto ('pagando con X')."""
    m = re.search(r"pagando\s+con\s+(.+?)(?:\.|,|\s{2,}|$)", text, re.IGNORECASE)
    if m:
        return normalize_space(m.group(1)).strip(" .")
    return "Tarjeta de Crédito"


def parse_modalidad(text: str) -> list:
    """Extrae la modalidad (Presencial, Delivery) del texto."""
    text_lower = text.lower()
    modalidades = []
    if "presencial" in text_lower:
        modalidades.append("Presencial")
    if "delivery" in text_lower or "domicilio" in text_lower:
        modalidades.append("Delivery")
    if not modalidades:
        modalidades.append("Presencial")
    return modalidades


def parse_nombre(texto_comousar: str) -> str:
    """Extrae el nombre del restaurante del texto 'como usar'."""
    m = re.search(
        r"(?i)\d{1,3}\s*%\s*de\s*descuento\s+en\s+(?:locales?\s+presenciales?\s+(?:de\s+)?)?(.+?)\s+ubicad[oa]s?\s+en\s*:?",
        texto_comousar,
    )
    if m:
        nombre = normalize_space(m.group(1)).strip(" ,.:;-")
        # Eliminar prefijos residuales de "locales presenciales [de]"
        nombre = re.sub(r"(?i)^(?:locales?\s+presenciales?\s+(?:de\s+)?|de\s+)", "", nombre).strip()
        # Eliminar sufijo de dirección: "Nombre, Av. X 123" → "Nombre"
        m_addr = re.search(
            r",\s*(?:Av\.?\s|Calle\s|Pje\.?\s|Pasaje\s|Camino\s|[A-ZÁÉÍÓÚÑ][a-záéíóúñ\s]+\s+\d)",
            nombre,
        )
        if m_addr:
            nombre = nombre[: m_addr.start()].strip()
        return nombre
    return ""


def parse_valido_hasta(detalle_descripcion: str) -> str:
    """Extrae la fecha de vigencia del detalle_descripcion."""
    # Preferir fecha concreta: "DD de MES de YYYY"
    m = re.search(
        r"(?i)(?:promoci[oó]n\s+)?v[aá]lid[oa]?\s+hasta\s+(?:el\s+)?(\d{1,2}\s+de\s+\w+\s+de\s+\d{4})",
        detalle_descripcion,
    )
    if m:
        return f"Válido hasta el {normalize_space(m.group(1))}"
    # Fallback: capturar hasta Dirección o punto seguido de mayúscula/fin
    m = re.search(
        r"(?i)promoci[oó]n\s+v[aá]lida\s+hasta\s+(?:el\s+)?(.+?)(?:\s+Direcci|\.\s+[A-Z]|$)",
        detalle_descripcion,
    )
    if m:
        fecha = normalize_space(m.group(1)).rstrip(" .")
        return f"Válido hasta {fecha}"
    return ""


def extraer_addresses_str(text: str) -> str:
    """Extrae el bloque de direcciones del texto (después de 'Dirección:' o 'Direcciones:')."""
    m = re.search(r"(?i)Direcci[oó]n(?:es)?:\s*(.+?)(?:\.\s*$|$)", text)
    if m:
        return normalize_space(m.group(1)).rstrip(" .")
    return ""


def find_region_for_commune(commune: str, comunas_map: dict, comunas_lower: dict) -> str:
    """Retorna la región oficial para una comuna dada."""
    if commune in comunas_map:
        return comunas_map[commune]
    canonical = comunas_lower.get(commune.lower())
    if canonical:
        return comunas_map[canonical]
    return ""


def find_mall_for_address(direccion: str, mall_list: list) -> str:
    """Retorna el nombre del mall si la dirección corresponde a uno conocido."""
    dir_lower = direccion.lower()
    for mall in mall_list:
        if mall.get("Nombre", "").lower() in dir_lower:
            return mall["Nombre"]
        for alias in mall.get("aliases", []):
            if alias.lower() in dir_lower:
                return mall["Nombre"]
    return ""


def parse_sucursales(
    addresses_str: str,
    dias_list: list,
    mall_list: list,
    comunas_map: dict,
    comunas_lower: dict,
) -> list:
    """
    Parsea la cadena 'calle 123, Comuna, calle 456, Local 1, Comuna, ...'
    en una lista de dicts con {direccion, comuna, region, dias, mall}.

    La clave para separar dirección de comuna es reconocer los tokens que
    coinciden con una comuna chilena conocida (cargada desde comunas.json).
    """
    if not addresses_str:
        return []

    parts = [p.strip().rstrip(". ") for p in addresses_str.split(",")]
    sucursales = []
    current_parts = []

    for part in parts:
        part = part.strip()
        if not part:
            continue

        canonical_commune = comunas_lower.get(part.lower())
        if canonical_commune:
            # Este token es una comuna: cierra la dirección acumulada
            if current_parts:
                direccion = ", ".join(current_parts).strip().upper()
                region = find_region_for_commune(canonical_commune, comunas_map, comunas_lower)
                mall = find_mall_for_address(direccion, mall_list)
                sucursales.append({
                    "direccion": direccion,
                    "comuna": canonical_commune,
                    "region": region,
                    "dias": dias_list,
                    "mall": mall,
                })
                current_parts = []
        else:
            current_parts.append(part)

    return sucursales


# ─── Scraping principal ───────────────────────────────────────────────────────

def scrape_all(headed=False, timeout_ms=60000, delay_sec=1.0):
    mall_list = load_malls()
    comunas_map = load_comunas()
    comunas_lower = {c.lower(): c for c in comunas_map}
    results = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed)
        context = browser.new_context(viewport={"width": 1440, "height": 2200})
        page = context.new_page()

        open_page_ready(page, timeout_ms=timeout_ms)

        buttons = page.get_by_text("Ver más", exact=True)
        count = buttons.count()
        print(f"Encontrados {count} botones 'Ver más'")

        if count == 0:
            raise RuntimeError("No encontré botones 'Ver más'.")

        for i in range(count):
            try:
                buttons = page.get_by_text("Ver más", exact=True)
                btn = buttons.nth(i)
                btn.scroll_into_view_if_needed(timeout=4000)
                page.wait_for_timeout(500)

                url_imagen = get_card_image_from_button(btn)

                btn.click(timeout=5000)
                page.wait_for_timeout(1500)

                detalle_descripcion, sel_desc = get_first_text(page, [
                    ".row.justify-content-center.text-center.mt-0.mb-1 #detalle-descripcion",
                    "#detalle-descripcion",
                ])

                detalle_comousar_html, sel_como = extraer_detalle_comousar_html(page)
                detalle_texto = limpiar_html(detalle_comousar_html)

                sucursales_raw = extraer_sucursales_accordion(page)

                # Logs de debug
                save_file(f"modal_{i}.html", page.content())
                save_file(f"detalle_comousar_{i}.html", detalle_comousar_html)
                save_file(f"detalle_comousar_{i}.txt", detalle_texto)
                save_file(f"detalle_descripcion_{i}.txt", detalle_descripcion)
                save_file(f"sucursales_{i}.txt", sucursales_raw)
                save_file(f"selectores_{i}.txt",
                          f"detalle_descripcion: {sel_desc}\ndetalle_comousar: {sel_como}\n")

                # ── Parseo de campos ──────────────────────────────────────
                nombre = parse_nombre(detalle_texto)
                if not nombre:
                    nombre = get_nombre_from_modal(page)
                dias_list = parse_dias(detalle_texto) or parse_dias(detalle_descripcion)
                beneficio_list = parse_beneficio(detalle_texto)
                tipo = parse_tipo(detalle_texto)
                modalidad_list = parse_modalidad(detalle_texto)
                valido_hasta = parse_valido_hasta(detalle_descripcion)

                # Direcciones: preferir el segundo tab del acordeón
                # Fallback: buscar bloque 'Dirección:' en los textos extraídos
                if sucursales_raw:
                    addresses_str = sucursales_raw
                else:
                    addresses_str = extraer_addresses_str(detalle_texto)
                    if not addresses_str:
                        addresses_str = extraer_addresses_str(detalle_descripcion)

                sucursales = parse_sucursales(
                    addresses_str, dias_list, mall_list, comunas_map, comunas_lower
                )

                # Ciudad = región de la primera sucursal (o vacío)
                ciudad = sucursales[0]["region"] if sucursales else ""

                results.append({
                    "Bancos": "Banco Internacional",
                    "Nombre": nombre,
                    "Tipo": tipo,
                    "Segmento": "Personas",
                    "Categoria": "Restaurantes",
                    "Ciudad": ciudad,
                    "Sucursales": sucursales,
                    "Modalidad": modalidad_list,
                    "Dias": dias_list,
                    "Beneficio": beneficio_list,
                    "url_imagen": url_imagen,
                    "url_sitio": URL,
                    "detalle_texto": detalle_texto,
                    "Valido_hasta": valido_hasta,
                    "Fecha_extraccion": str(date.today()),
                })

                close_modal(page)
                time.sleep(delay_sec)

            except PlaywrightTimeoutError as e:
                print(f"[timeout] tarjeta {i}: {e}")
                close_modal(page)
            except Exception as e:
                print(f"[error] tarjeta {i}: {e}")
                close_modal(page)

        browser.close()

    return results


def main():
    data = scrape_all(headed=True)

    output = "banco_internacional_restaurantes.json"
    with open(output, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Scraping terminado. Guardados {len(data)} registros en '{output}'")
    print("Logs guardados en ./debug_html/")


if __name__ == "__main__":
    main()
