from __future__ import annotations

import argparse
import json
import re
import time
from typing import Any, Dict, List, Optional

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


DAY_MAP = {
    "LU": "Lunes",
    "MA": "Martes",
    "MI": "Miércoles",
    "JU": "Jueves",
    "VI": "Viernes",
    "SA": "Sábado",
    "DO": "Domingo",
}
DAY_ORDER = ["LU", "MA", "MI", "JU", "VI", "SA", "DO"]


def clean(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def join_spanish(items: List[str]) -> str:
    """Join with commas, last with 'y'."""
    items = [clean(x) for x in items if clean(x)]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} y {items[1]}"
    return f"{', '.join(items[:-1])} y {items[-1]}"


def format_days(active_codes: List[str]) -> str:
    active_set = {c for c in active_codes if c in DAY_MAP}
    ordered = [c for c in DAY_ORDER if c in active_set]

    if len(ordered) == 7:
        return "Todos los días"
    if not ordered:
        return ""
    names = [DAY_MAP[c] for c in ordered]
    return "Todos los " + join_spanish(names)


def safe_text(page, selector: str, timeout_ms: int = 2500) -> str:
    loc = page.locator(selector)
    if loc.count() == 0:
        return ""
    try:
        return clean(loc.first.inner_text(timeout=timeout_ms))
    except Exception:
        try:
            return clean(loc.first.text_content(timeout=timeout_ms))
        except Exception:
            return ""


def safe_all_text(page, selector: str, timeout_ms: int = 2500) -> str:
    loc = page.locator(selector)
    if loc.count() == 0:
        return ""
    try:
        return clean(loc.first.inner_text(timeout=timeout_ms))
    except Exception:
        try:
            return clean(loc.first.text_content(timeout=timeout_ms))
        except Exception:
            return ""


# ---------------- Field extractors ----------------

def extract_nombre(page) -> str:
    # New requirement
    return safe_text(page, ".CardImage_commerce-name__98H7j")


def extract_valido_hasta(page) -> str:
    """
    Find the correct 'Válido hasta ...' by locating the date icon:
      img[src^="/_next/static/media/date."]
    inside CardInfo_wrapper-detail__oNS0R, then reading text from its row.
    """
    icon = page.locator(
        ".CardInfo_wrapper-detail__oNS0R img[src^='/_next/static/media/date.']"
    ).first

    if icon.count() == 0:
        return ""

    # climb to closest row container
    row = icon.locator("xpath=ancestor::*[self::div or self::li][1]")
    if row.count() == 0:
        row = icon.locator("xpath=ancestor::*[self::div or self::li][2]")
    if row.count() == 0:
        return ""

    text = clean(row.first.inner_text())

    # prefer the "Válido hasta ..." part if present
    m = re.search(r"(Válid[oa]\s+hasta.*)$", text, flags=re.IGNORECASE)
    if m:
        return clean(m.group(1))

    m = re.search(r"(Oferta\s+válida\s+hasta.*)$", text, flags=re.IGNORECASE)
    if m:
        return clean(m.group(1))

    return text


def extract_ciudad(page) -> str:
    return safe_text(page, ".CardInfo_mode-tag__Z7h0h.CardInfo_mode-tag--region__1Ar3t")


def extract_tipo(page) -> str:
    """
    From images inside CardInfo_image-container__uTTR5, using alt attribute.
    Concatenate with commas and last with y.
    """
    alts: List[str] = []
    imgs = page.locator(".CardInfo_image-container__uTTR5 img")
    for i in range(min(imgs.count(), 30)):
        alt = clean(imgs.nth(i).get_attribute("alt") or "")
        if alt:
            alts.append(alt)

    # unique preserve order
    seen = set()
    uniq = []
    for a in alts:
        k = a.lower()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(a)

    return join_spanish(uniq)


def extract_dias(page) -> str:
    """
    If "all days" pill is active, keep that label.
    Else, read active day codes (LU/MA/...) and transform.
    """
    all_days = page.locator(".DiscountDays_wrapper-all-days__JxiZY.DiscountDays_isActive__Xfyzh").first
    if all_days.count() > 0:
        txt = clean(all_days.inner_text() or "")
        return txt or "Todos los días"

    active_codes: List[str] = []
    active = page.locator(".DiscountDays_wrapper-day__mByAm.DiscountDays_isActive__Xfyzh")
    for i in range(min(active.count(), 14)):
        txt = clean(active.nth(i).inner_text() or "").upper()
        if txt in DAY_MAP:
            active_codes.append(txt)

    return format_days(active_codes)


def extract_beneficio(page) -> str:
    # Must be the percent/discount label
    return safe_text(page, ".CardImage_text-uppercase__whXvT")


def extract_detalle_texto(page) -> str:
    """
    Prefer full selector, fallback to base class only.
    """
    full_selector = (
        ".DetailBanner_wrapper-content__18_oK"
        ".DetailBanner_shadowEffect__JCfeD"
        ".DetailBanner_hasScroll__W1oZg"
    )
    txt = safe_all_text(page, full_selector)
    if txt:
        return txt
    return safe_all_text(page, ".DetailBanner_wrapper-content__18_oK")


# ---------------- Enrichment ----------------

def enrich_one(page, row: Dict[str, Any], timeout_ms: int = 45000) -> Dict[str, Any]:
    url = clean(row.get("url_sitio") or "")
    if not url:
        return row

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:
            page.wait_for_load_state("networkidle", timeout=12000)
        except PlaywrightTimeoutError:
            pass

        # Best-effort wait for page blocks
        try:
            page.wait_for_selector(".CardInfo_wrapper-detail__oNS0R", timeout=15000)
        except PlaywrightTimeoutError:
            pass

        # Extract required fields
        nombre = extract_nombre(page)
        valido = extract_valido_hasta(page)
        ciudad = extract_ciudad(page)
        dias = extract_dias(page)
        tipo = extract_tipo(page)
        beneficio = extract_beneficio(page)
        detalle_texto = extract_detalle_texto(page)

        # Apply updates
        if nombre:
            row["Nombre"] = nombre

        row["Valido_hasta"] = valido or row.get("Valido_hasta", "")

        if ciudad:
            row["Ciudad"] = ciudad

        if dias:
            row["Dias"] = dias

        if tipo:
            row["Tipo"] = tipo

        if beneficio:
            row["Beneficio"] = beneficio

        if detalle_texto:
            row["detalle_texto"] = detalle_texto

        return row

    except KeyboardInterrupt:
        raise
    except PlaywrightTimeoutError as e:
        row["detail_error"] = f"timeout: {e}"
        row.setdefault("Valido_hasta", "")
        return row
    except Exception as e:
        row["detail_error"] = str(e)
        row.setdefault("Valido_hasta", "")
        return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="Input JSON (from listing)")
    ap.add_argument("--output", default="falabella_enriched.json")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--delay-sec", type=float, default=0.15)
    ap.add_argument("--limit", type=int, default=0, help="0 = no limit")
    args = ap.parse_args()

    with open(args.input, "r", encoding="utf-8") as f:
        data: List[Dict[str, Any]] = json.load(f)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)
        context = browser.new_context(locale="es-CL")
        page = context.new_page()

        out: List[Dict[str, Any]] = []
        total = len(data) if args.limit == 0 else min(len(data), args.limit)

        try:
            for i, row in enumerate(data[:total], start=1):
                enriched = enrich_one(page, row)
                out.append(enriched)

                if i % 10 == 0 or i == total:
                    print(f"[detail] {i}/{total}")

                time.sleep(args.delay_sec)
        except KeyboardInterrupt:
            print("\n[stop] Interrumpido por usuario (Ctrl+C). Guardando lo recolectado hasta ahora...")

        context.close()
        browser.close()

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(out)} rows -> {args.output}")


if __name__ == "__main__":
    main()