from __future__ import annotations

import argparse
import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Optional
from urllib.parse import urljoin

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright


BASE_URL = "https://banco.santander.cl"
START_URL = f"{BASE_URL}/beneficios/descuentos-restaurantes"

CARD_COL_SELECTOR = "div.col-12.col-sm-6.col-md-4.col-lg-4.mb-12.mb-md-32"
DETAIL_CONTAINER = "#detail-promo"  # in Santander.html this exists and starts hidden


@dataclass(frozen=True)
class Benefit:
    Nombre: str
    Tipo: str
    Segmento: str
    Categoria: str
    Ciudad: str
    Dias: str
    Beneficio: str
    url_imagen: str
    url_sitio: str
    detalle_texto: str


def clean(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def absolute_url(url: str | None, base: str) -> str:
    if not url:
        return ""
    return urljoin(base, url.strip())


def join_with_y(items: list[str]) -> str:
    items = [clean(x) for x in items if clean(x)]
    seen = set()
    uniq: list[str] = []
    for x in items:
        k = x.lower()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(x)

    if not uniq:
        return ""
    if len(uniq) == 1:
        return uniq[0]
    if len(uniq) == 2:
        return f"{uniq[0]} y {uniq[1]}"
    return f"{', '.join(uniq[:-1])} y {uniq[-1]}"


def safe_text(locator) -> str:
    try:
        if locator.count():
            return clean(locator.first.inner_text())
    except Exception:
        pass
    try:
        if locator.count():
            return clean(locator.first.text_content())
    except Exception:
        pass
    return ""


def safe_attr(locator, name: str) -> str:
    try:
        if locator.count():
            return clean(locator.first.get_attribute(name))
    except Exception:
        pass
    return ""


def wait_for_cards(page: Page, timeout_ms: int = 60_000) -> None:
    page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    try:
        page.wait_for_load_state("networkidle", timeout=12_000)
    except PlaywrightTimeoutError:
        pass
    page.wait_for_selector(CARD_COL_SELECTOR, state="attached", timeout=timeout_ms)


def extract_tipo_global(page: Page) -> str:
    """
    En Santander, la sección de tarjetas elegibles suele tener imágenes con alt,
    a menudo con clase 'h-180-px' en el HTML.
    """
    imgs = page.locator("img.h-180-px")
    alts: list[str] = []
    for i in range(min(imgs.count(), 80)):
        alt = clean(imgs.nth(i).get_attribute("alt"))
        if alt:
            alts.append(alt)

    return join_with_y(alts) or "Tarjetas Santander"


def close_detail_overlay(page: Page) -> None:
    """
    Cierra el overlay (best effort). Santander puede variar el botón cerrar.
    """
    # ESC (frecuentemente funciona)
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
    except Exception:
        pass

    close_selectors = [
        f"{DETAIL_CONTAINER} .str-close",
        f"{DETAIL_CONTAINER} .close",
        f"{DETAIL_CONTAINER} .btn-close",
        f"{DETAIL_CONTAINER} button:has-text('Cerrar')",
        f"{DETAIL_CONTAINER} a:has-text('Cerrar')",
        f"{DETAIL_CONTAINER} [aria-label*='Cerrar' i]",
        f"{DETAIL_CONTAINER} [title*='Cerrar' i]",
    ]

    for sel in close_selectors:
        try:
            loc = page.locator(sel).first
            if loc.count():
                loc.click(timeout=1200)
                page.wait_for_timeout(120)
                break
        except Exception:
            continue

    # Espera corta a que vuelva a hidden/hide (si aplica)
    try:
        page.wait_for_function(
            """() => {
                const el = document.querySelector('#detail-promo');
                if (!el) return true;
                const txt = (el.innerText || '').trim();
                // hidden if has class hide OR no text
                return el.classList.contains('hide') || txt.length === 0;
            }""",
            timeout=2500,
        )
    except Exception:
        pass


def open_and_extract_detail_text(page: Page, card_locator, idx: int, timeout_ms: int = 10_000) -> str:
    """
    Click card -> espera que #detail-promo tenga contenido -> extrae texto.
    """
    # Scroll into view
    try:
        card_locator.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass

    # Click
    try:
        card_locator.click(timeout=3000)
    except Exception:
        try:
            card_locator.click(timeout=3000, force=True)
        except Exception:
            return ""

    # Espera que el contenedor exista
    try:
        page.wait_for_selector(DETAIL_CONTAINER, state="attached", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        return ""

    # Espera a que se llene (no vacío)
    try:
        page.wait_for_function(
            """() => {
                const el = document.querySelector('#detail-promo');
                if (!el) return false;
                const txt = (el.innerText || '').trim();
                return txt.length > 40;
            }""",
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        # debug si falla
        try:
            with open(f"santander_detail_fail_{idx}.html", "w", encoding="utf-8") as f:
                f.write(page.content())
        except Exception:
            pass
        return ""

    # Extrae texto completo del overlay
    try:
        detail_text = clean(page.locator(DETAIL_CONTAINER).inner_text())
    except Exception:
        detail_text = clean(page.locator(DETAIL_CONTAINER).text_content())

    # Cierra overlay
    close_detail_overlay(page)
    return detail_text


def extract_cards_basic(page: Page, tipo_global: str) -> list[dict]:
    cards = page.locator(CARD_COL_SELECTOR)
    out: list[dict] = []

    for idx in range(cards.count()):
        card = cards.nth(idx)

        # Nombre e imagen desde figure img
        logo_img = card.locator("figure img").first
        nombre = clean(safe_attr(logo_img, "alt"))
        url_imagen = absolute_url(safe_attr(logo_img, "src"), base=page.url)

        # Beneficio y días
        beneficio = safe_text(card.locator(".dcto .fw-bold").first)
        dias = safe_text(card.locator(".dcto .fw-light").first)

        # Ciudad
        ciudad = safe_text(card.locator(".icon-promo p").first)

        out.append(
            {
                "Nombre": nombre,
                "Tipo": tipo_global,
                "Segmento": "Personas",
                "Categoria": "Restaurantes",
                "Ciudad": clean(ciudad),
                "Dias": clean(dias),
                "Beneficio": clean(beneficio),
                "url_imagen": url_imagen,
                "url_sitio": START_URL,
                "detalle_texto": "",
            }
        )

    return out


def scrape_all(
    headless: bool,
    timeout_ms: int,
    delay_sec: float,
    with_detail: bool,
    limit: int | None,
) -> list[dict]:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            locale="es-CL",
            timezone_id="America/Santiago",
            viewport={"width": 1366, "height": 768},
        )
        page = context.new_page()

        page.goto(START_URL, wait_until="domcontentloaded", timeout=timeout_ms)
        wait_for_cards(page, timeout_ms=timeout_ms)

        tipo_global = extract_tipo_global(page)
        print("[info] Tipo global =", tipo_global)

        rows = extract_cards_basic(page, tipo_global=tipo_global)
        print(f"[info] cards detectadas = {len(rows)}")

        cards = page.locator(CARD_COL_SELECTOR)
        max_cards = cards.count() if limit is None else min(limit, cards.count())

        if with_detail:
            for i in range(max_cards):
                if i % 5 == 0:
                    print(f"[detail] {i+1}/{max_cards} ...")

                detail_text = open_and_extract_detail_text(page, cards.nth(i), idx=i + 1, timeout_ms=10_000)
                rows[i]["detalle_texto"] = detail_text

                time.sleep(delay_sec)

        context.close()
        browser.close()

    # Dedup por nombre+beneficio+ciudad+dias
    seen = set()
    out: list[dict] = []
    for r in rows[:max_cards]:
        key = (r.get("Nombre", ""), r.get("Beneficio", ""), r.get("Ciudad", ""), r.get("Dias", ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)

    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="santander_restaurantes.json")
    ap.add_argument("--headed", action="store_true", help="Recomendado (Santander bloquea headless).")
    ap.add_argument("--timeout-ms", type=int, default=70_000)
    ap.add_argument("--delay-sec", type=float, default=0.12)
    ap.add_argument("--with-detail", action="store_true", help="Hace click y extrae detalle desde overlay #detail-promo")
    ap.add_argument("--limit", type=int, default=None, help="Limita número de cards a procesar (para testing)")
    args = ap.parse_args()

    data = scrape_all(
        headless=not args.headed,
        timeout_ms=args.timeout_ms,
        delay_sec=args.delay_sec,
        with_detail=args.with_detail,
        limit=args.limit,
    )

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"[ok] Saved {len(data)} rows -> {args.output}")


if __name__ == "__main__":
    main()
