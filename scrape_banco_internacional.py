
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

# ─── Comunas → Región ────────────────────────────────────────────────────────

COMUNAS_A_REGION = {
    # RM
    "Santiago": "Región Metropolitana de Santiago",
    "Providencia": "Región Metropolitana de Santiago",
    "Las Condes": "Región Metropolitana de Santiago",
    "Ñuñoa": "Región Metropolitana de Santiago",
    "Vitacura": "Región Metropolitana de Santiago",
    "La Florida": "Región Metropolitana de Santiago",
    "Maipú": "Región Metropolitana de Santiago",
    "Maipu": "Región Metropolitana de Santiago",
    "Puente Alto": "Región Metropolitana de Santiago",
    "San Bernardo": "Región Metropolitana de Santiago",
    "Quilicura": "Región Metropolitana de Santiago",
    "Pudahuel": "Región Metropolitana de Santiago",
    "Peñalolén": "Región Metropolitana de Santiago",
    "Penalolen": "Región Metropolitana de Santiago",
    "La Reina": "Región Metropolitana de Santiago",
    "Macul": "Región Metropolitana de Santiago",
    "San Miguel": "Región Metropolitana de Santiago",
    "Lo Barnechea": "Región Metropolitana de Santiago",
    "Huechuraba": "Región Metropolitana de Santiago",
    "Conchalí": "Región Metropolitana de Santiago",
    "Conchali": "Región Metropolitana de Santiago",
    "Recoleta": "Región Metropolitana de Santiago",
    "Independencia": "Región Metropolitana de Santiago",
    "Renca": "Región Metropolitana de Santiago",
    "Cerro Navia": "Región Metropolitana de Santiago",
    "Lo Prado": "Región Metropolitana de Santiago",
    "Quinta Normal": "Región Metropolitana de Santiago",
    "Estación Central": "Región Metropolitana de Santiago",
    "Estacion Central": "Región Metropolitana de Santiago",
    "Cerrillos": "Región Metropolitana de Santiago",
    "Lo Espejo": "Región Metropolitana de Santiago",
    "El Bosque": "Región Metropolitana de Santiago",
    "La Pintana": "Región Metropolitana de Santiago",
    "La Granja": "Región Metropolitana de Santiago",
    "La Cisterna": "Región Metropolitana de Santiago",
    "Pedro Aguirre Cerda": "Región Metropolitana de Santiago",
    "San Joaquín": "Región Metropolitana de Santiago",
    "San Joaquin": "Región Metropolitana de Santiago",
    "San Ramón": "Región Metropolitana de Santiago",
    "San Ramon": "Región Metropolitana de Santiago",
    "Pirque": "Región Metropolitana de Santiago",
    "San José de Maipo": "Región Metropolitana de Santiago",
    "Melipilla": "Región Metropolitana de Santiago",
    "Talagante": "Región Metropolitana de Santiago",
    "El Monte": "Región Metropolitana de Santiago",
    "Padre Hurtado": "Región Metropolitana de Santiago",
    "Peñaflor": "Región Metropolitana de Santiago",
    "Penaflor": "Región Metropolitana de Santiago",
    "Buin": "Región Metropolitana de Santiago",
    "Paine": "Región Metropolitana de Santiago",
    # V Región
    "Valparaíso": "Región de Valparaíso",
    "Valparaiso": "Región de Valparaíso",
    "Viña del Mar": "Región de Valparaíso",
    "Vina del Mar": "Región de Valparaíso",
    "Quilpué": "Región de Valparaíso",
    "Quilpue": "Región de Valparaíso",
    "Villa Alemana": "Región de Valparaíso",
    "San Antonio": "Región de Valparaíso",
    "Quillota": "Región de Valparaíso",
    "Los Andes": "Región de Valparaíso",
    # VIII Región
    "Concepción": "Región del Biobío",
    "Concepcion": "Región del Biobío",
    "Talcahuano": "Región del Biobío",
    "Chiguayante": "Región del Biobío",
    "San Pedro de la Paz": "Región del Biobío",
    "Hualpén": "Región del Biobío",
    "Hualpen": "Región del Biobío",
    "Penco": "Región del Biobío",
    "Coronel": "Región del Biobío",
    "Los Ángeles": "Región del Biobío",
    "Los Angeles": "Región del Biobío",
    # Ñuble
    "Chillán": "Región de Ñuble",
    "Chillan": "Región de Ñuble",
    # II Región
    "Antofagasta": "Región de Antofagasta",
    "Calama": "Región de Antofagasta",
    # IX Región
    "Temuco": "Región de La Araucanía",
    "Padre Las Casas": "Región de La Araucanía",
    # X Región
    "Puerto Montt": "Región de Los Lagos",
    "Osorno": "Región de Los Lagos",
    "Puerto Varas": "Región de Los Lagos",
    # XIV Región
    "Valdivia": "Región de Los Ríos",
    # I Región
    "Iquique": "Región de Tarapacá",
    "Alto Hospicio": "Región de Tarapacá",
    # XV Región
    "Arica": "Región de Arica y Parinacota",
    # III Región
    "Copiapó": "Región de Atacama",
    "Copiapo": "Región de Atacama",
    # IV Región
    "La Serena": "Región de Coquimbo",
    "Coquimbo": "Región de Coquimbo",
    # VI Región
    "Rancagua": "Región del Libertador General Bernardo O'Higgins",
    "San Fernando": "Región del Libertador General Bernardo O'Higgins",
    # VII Región
    "Talca": "Región del Maule",
    "Curicó": "Región del Maule",
    "Curico": "Región del Maule",
    "Linares": "Región del Maule",
    # XI Región
    "Coyhaique": "Región de Aysén",
    # XII Región
    "Punta Arenas": "Región de Magallanes y de la Antártica Chilena",
}

_COMUNAS_LOWER = {c.lower(): c for c in COMUNAS_A_REGION}


# ─── Carga de archivos de apoyo ───────────────────────────────────────────────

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
        r"(?i)\d{1,3}\s*%\s*de\s*descuento\s+en\s+(?:locales?\s+presenciales?\s+)?(.+?)\s+ubicad[oa]s?\s+en\s*:?",
        texto_comousar,
    )
    if m:
        nombre = normalize_space(m.group(1)).strip(" ,.:;-")
        # Eliminar posibles restos de "locales presenciales" si quedaron
        nombre = re.sub(r"(?i)^locales?\s+presenciales?\s+", "", nombre).strip()
        return nombre
    return ""


def parse_valido_hasta(detalle_descripcion: str) -> str:
    """Extrae la fecha de vigencia del detalle_descripcion."""
    m = re.search(
        r"(?i)promoci[oó]n\s+v[aá]lida\s+hasta\s+(?:el\s+)?(.+?)(?:\s+Direcci|$)",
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


def find_region_for_commune(commune: str) -> str:
    """Retorna la región oficial para una comuna dada."""
    if commune in COMUNAS_A_REGION:
        return COMUNAS_A_REGION[commune]
    canonical = _COMUNAS_LOWER.get(commune.lower())
    if canonical:
        return COMUNAS_A_REGION[canonical]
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


def parse_sucursales(addresses_str: str, dias_list: list, mall_list: list) -> list:
    """
    Parsea la cadena 'calle 123, Comuna, calle 456, Local 1, Comuna, ...'
    en una lista de dicts con {direccion, comuna, region, dias, mall}.

    La clave para separar dirección de comuna es reconocer los tokens que
    coinciden con una comuna chilena conocida (sin dígitos, nombre en mapa).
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

        canonical_commune = _COMUNAS_LOWER.get(part.lower())
        if canonical_commune:
            # Este token es una comuna: cierra la dirección acumulada
            if current_parts:
                direccion = ", ".join(current_parts).strip().upper()
                region = find_region_for_commune(canonical_commune)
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

                # Logs de debug
                save_file(f"modal_{i}.html", page.content())
                save_file(f"detalle_comousar_{i}.html", detalle_comousar_html)
                save_file(f"detalle_comousar_{i}.txt", detalle_texto)
                save_file(f"detalle_descripcion_{i}.txt", detalle_descripcion)
                save_file(f"selectores_{i}.txt",
                          f"detalle_descripcion: {sel_desc}\ndetalle_comousar: {sel_como}\n")

                # ── Parseo de campos ──────────────────────────────────────
                nombre = parse_nombre(detalle_texto)
                dias_list = parse_dias(detalle_texto) or parse_dias(detalle_descripcion)
                beneficio_list = parse_beneficio(detalle_texto)
                tipo = parse_tipo(detalle_texto)
                modalidad_list = parse_modalidad(detalle_texto)
                valido_hasta = parse_valido_hasta(detalle_descripcion)

                # Direcciones: preferir las del bloque 'Dirección:' en detalle_texto
                addresses_str = extraer_addresses_str(detalle_texto)
                if not addresses_str:
                    addresses_str = extraer_addresses_str(detalle_descripcion)

                sucursales = parse_sucursales(addresses_str, dias_list, mall_list)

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
