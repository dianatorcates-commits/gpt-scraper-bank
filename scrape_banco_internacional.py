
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

    # una sola línea para JSON
    text = text.replace("\n", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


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


def parse_detalle_descripcion(text: str):
    text = normalize_space(text)

    dias = ""
    vigencia = ""
    direccion = ""

    m_dia = re.search(
        r"(?i)\b(lunes|martes|miércoles|miercoles|jueves|viernes|sábado|sabado|domingo)s?\b",
        text,
    )
    if m_dia:
        dias = m_dia.group(1).capitalize()
        dias = dias.replace("Miercoles", "Miércoles").replace("Sabado", "Sábado")

    m_vig = re.search(
        r"(?i)(promoci[oó]n\s+v[aá]lida\s+hasta\s+.*?)(?=\s+direcciones?:|$)",
        text,
    )
    if m_vig:
        vigencia = normalize_space(m_vig.group(1)).rstrip(" .")

    m_dir = re.search(r"(?i)direcciones?:\s*(.+)$", text)
    if m_dir:
        direccion = normalize_space(m_dir.group(1)).rstrip(" .")

    return dias, vigencia, direccion


def parse_nombre_y_beneficio(text: str):
    text = normalize_space(text)
    if not text:
        return "", ""

    beneficio = ""
    nombre = ""

    m_beneficio = re.search(r"(?i)(\d{1,3}\s*%)\s*de\s*descuento", text)
    if m_beneficio:
        beneficio = re.sub(r"\s+", "", m_beneficio.group(1))

    m_nombre = re.search(
        r"(?i)\d{1,3}\s*%\s*de\s*descuento\s+en\s+(.+?)(?=\s+ubicad[oa]s?\s+en\s*:|\s+ubicad[oa]s?\s+en\b|,\s*pagando\s+con|\s+pagando\s+con|$)",
        text,
    )
    if m_nombre:
        nombre = normalize_space(m_nombre.group(1)).strip(" ,.:;-")
        nombre = re.sub(r"(?i)^local(?:es)?\s+presenciales?\s+", "", nombre).strip()

    return nombre, beneficio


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
    # Primero intentamos abrir el acordeón/tab, pero aunque falle
    # igual probamos leer el DOM.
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


def scrape_all(headed=False, timeout_ms=60000, delay_sec=1.0):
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

                # Logs útiles
                save_file(f"modal_{i}.html", page.content())
                save_file(f"detalle_comousar_{i}.html", detalle_comousar_html)
                save_file(f"detalle_comousar_{i}.txt", detalle_texto)
                save_file(f"detalle_descripcion_{i}.txt", detalle_descripcion)
                save_file(f"selectores_{i}.txt", f"detalle_descripcion: {sel_desc}\ndetalle_comousar: {sel_como}\n")

                dias, vigencia, direccion = parse_detalle_descripcion(detalle_descripcion)
                nombre, beneficio = parse_nombre_y_beneficio(detalle_texto)

                results.append(
                    {
                        "Banco": "Banco Internacional",
                        "Nombre": nombre,
                        "Categoria": "Restaurantes",
                        "Dias": dias,
                        "Vigencia": vigencia,
                        "Direccion": direccion,
                        "Beneficio": beneficio,
                        "url_imagen": url_imagen,
                        "url_sitio": URL,
                        "detalle_descripcion": detalle_descripcion,
                        "detalle_texto": detalle_texto,
                        "Fecha_extraccion": str(date.today()),
                    }
                )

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

    output = "banco_internacional_limpio_v2.json"
    with open(output, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Scraping terminado. Guardados {len(data)} registros en {output}")
    print("Logs guardados en ./debug_html/")


if __name__ == "__main__":
    main()
