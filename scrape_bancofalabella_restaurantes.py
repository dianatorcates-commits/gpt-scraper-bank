# scrape_bancofalabella_restaurantes.py
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
    Page,
    Request,
)

BASE = "https://www.bancofalabella.cl"
LIST_URL = f"{BASE}/descuentos/restaurantes"

# Contentful endpoints (NO llevan token en URL; el sitio lo manda por header Authorization)
ORDERED_BENEFITS_URL = (
    "https://cdn.contentful.com/spaces/p6eyia4djstu/environments/master/entries"
    "?content_type=orderedBenefits"
    "&fields.title=Todos"
    "&select=fields.benefits,sys.id,sys.type"
    "&include=5"
)

# “SearchBar” del otro space (sirve para obtener días desde el texto "Nombre - Lunes, ...")
SEARCHBAR_URL = (
    "https://cdn.contentful.com/spaces/s6vonmy5x76n/environments/master/entries"
    "?content_type=searchBar&include=3&sys.id=5Po1oJQTRwrxLBktekZxi1"
)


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
    detalle_texto: str  # NUEVO


def clean(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def abs_url(href: str, base: str = BASE) -> str:
    href = (href or "").strip()
    if not href:
        return ""
    return urljoin(base, href)


def safe_get(d: Dict[str, Any], path: str, default: Any = "") -> Any:
    """safe_get(d, 'fields.title')"""
    cur: Any = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def extract_first_str_field(fields: Dict[str, Any], keys: Iterable[str]) -> str:
    for k in keys:
        v = fields.get(k)
        if isinstance(v, str) and clean(v):
            return clean(v)
    return ""


def is_link(obj: Any) -> bool:
    return isinstance(obj, dict) and obj.get("sys", {}).get("type") == "Link"


def link_id(obj: Any) -> str:
    if not is_link(obj):
        return ""
    return obj.get("sys", {}).get("id", "") or ""


def build_maps(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Returns:
      entry_by_id: {id: entry}
      asset_by_id: {id: asset}
    """
    entry_by_id: Dict[str, Any] = {}
    asset_by_id: Dict[str, Any] = {}

    for item in payload.get("items", []) or []:
        if isinstance(item, dict) and "sys" in item and "id" in item["sys"]:
            entry_by_id[item["sys"]["id"]] = item

    includes = payload.get("includes", {}) or {}
    for e in includes.get("Entry", []) or []:
        if isinstance(e, dict) and "sys" in e and "id" in e["sys"]:
            entry_by_id[e["sys"]["id"]] = e

    for a in includes.get("Asset", []) or []:
        if isinstance(a, dict) and "sys" in a and "id" in a["sys"]:
            asset_by_id[a["sys"]["id"]] = a

    return entry_by_id, asset_by_id


def resolve_asset_url(asset: Optional[Dict[str, Any]]) -> str:
    if not asset:
        return ""
    file_url = safe_get(asset, "fields.file.url", "")
    # contentful sometimes returns //images.ctfassets.net/...
    if isinstance(file_url, str) and file_url.startswith("//"):
        return "https:" + file_url
    return clean(file_url) if isinstance(file_url, str) else ""


def sniff_auth_headers_from_live_requests(page: Page, timeout_ms: int = 25_000) -> Dict[str, str]:
    """
    Captures Authorization header that the site uses for Contentful calls.
    Returns a small headers dict we can reuse with page.request.get().
    """
    found: Dict[str, str] = {}

    def on_request(req: Request) -> None:
        nonlocal found
        url = req.url or ""
        if "cdn.contentful.com/spaces/" not in url:
            return

        h = {k.lower(): v for k, v in (req.headers or {}).items()}
        auth = h.get("authorization", "")
        if auth and not found:
            # Keep only what we need
            found = {
                "authorization": auth,
                "accept": h.get("accept", "application/json, text/plain, */*"),
                "accept-language": h.get("accept-language", "es-CL,es;q=0.9,en;q=0.8"),
                "user-agent": h.get("user-agent", ""),
                "origin": BASE,
                "referer": page.url,
            }

    page.on("request", on_request)

    # Load and wait for network activity
    page.goto(LIST_URL, wait_until="domcontentloaded", timeout=45_000)

    # Give time for JS to fire Contentful requests
    t0 = time.time()
    while (time.time() - t0) * 1000 < timeout_ms:
        if found:
            return found
        page.wait_for_timeout(250)

    raise RuntimeError(
        "No pude capturar Authorization desde requests a Contentful.\n"
        "Sugerencias:\n"
        "- Ejecuta con --headed y revisa si sale un banner/captcha/cookies.\n"
        "- Abre DevTools y recarga.\n"
        "- Luego reintenta."
    )


def fetch_json(page: Page, url: str, headers: Dict[str, str], timeout_ms: int = 45_000) -> Dict[str, Any]:
    r = page.request.get(url, headers=headers, timeout=timeout_ms)
    ct = (r.headers.get("content-type") or "").lower()
    if r.status != 200:
        raise RuntimeError(f"GET {url} -> status={r.status} content-type={ct}")
    try:
        return r.json()
    except Exception:
        # Save body for debug
        body = r.text()
        with open("falabella_debug_non_json.txt", "w", encoding="utf-8") as f:
            f.write(body)
        raise RuntimeError(
            f"GET {url} devolvió status=200 pero no JSON (content-type={ct}). "
            f"Guardé falabella_debug_non_json.txt"
        )


def parse_days_from_searchbar(searchbar_payload: Dict[str, Any]) -> Dict[str, str]:
    """
    Builds map: url_path -> "Lunes, Martes, ..."
    From includes.Entry contentType 'link': fields.text looks like "Milá - Sábado, Domingo, ..."
    and fields.url is "/descuentos/detalle/..."
    """
    entry_by_id, _ = build_maps(searchbar_payload)
    days_by_url: Dict[str, str] = {}

    # Filter only contentType 'link'
    for e in entry_by_id.values():
        ct = safe_get(e, "sys.contentType.sys.id", "")
        if ct != "link":
            continue
        text = safe_get(e, "fields.text", "")
        url = safe_get(e, "fields.url", "")
        if not isinstance(text, str) or not isinstance(url, str):
            continue
        url = clean(url)
        if not url.startswith("/descuentos/detalle/"):
            continue

        # Split: "Nombre - Lunes, Martes..."
        parts = [p.strip() for p in text.split(" - ", 1)]
        if len(parts) == 2 and parts[1]:
            days_by_url[url] = clean(parts[1])

    return days_by_url


def looks_like_restaurants(entry: Dict[str, Any]) -> bool:
    """
    Heurística: busca 'restaur' en strings relevantes.
    (Porque el modelo de Contentful puede cambiar)
    """
    fields = entry.get("fields", {}) or {}
    hay = []

    for k, v in fields.items():
        if isinstance(v, str):
            hay.append(v)
        elif isinstance(v, dict):
            # sometimes metadata
            for kk, vv in v.items():
                if isinstance(vv, str):
                    hay.append(vv)

    blob = " ".join(hay).lower()
    return "restaur" in blob


def pick_best_url_sitio(entry: Dict[str, Any]) -> str:
    """
    Try to extract a URL or slug from entry fields.
    Fallback: empty (we later try to fill by matching name/day map if possible).
    """
    fields = entry.get("fields", {}) or {}

    # Common patterns
    direct_url = extract_first_str_field(fields, ["url", "link", "href", "ctaUrl", "cta_url"])
    if direct_url:
        return abs_url(direct_url, BASE)

    slug = extract_first_str_field(fields, ["slug", "permalink"])
    if slug:
        # Typical detail route
        if slug.startswith("/"):
            return abs_url(slug, BASE)
        return f"{BASE}/descuentos/detalle/{slug}"

    return ""


def pick_best_image(entry: Dict[str, Any], asset_by_id: Dict[str, Any]) -> str:
    fields = entry.get("fields", {}) or {}

    # Try common asset fields
    for key in ["image", "banner", "logo", "cardImage", "thumbnail", "img", "imagen"]:
        v = fields.get(key)
        if is_link(v):
            aid = link_id(v)
            return resolve_asset_url(asset_by_id.get(aid))
        # sometimes nested: { sys: Link } inside dict
        if isinstance(v, dict) and is_link(v.get("sys")):
            aid = link_id(v.get("sys"))
            return resolve_asset_url(asset_by_id.get(aid))

    return ""


def build_benefit_text(entry: Dict[str, Any]) -> str:
    fields = entry.get("fields", {}) or {}

    title = extract_first_str_field(fields, ["title", "titulo", "name", "nombre"])
    subtitle = extract_first_str_field(fields, ["subtitle", "bajada", "descripcionCorta", "shortDescription"])
    discount = extract_first_str_field(fields, ["discount", "benefit", "beneficio", "label", "tagline"])

    parts = [p for p in [discount, title, subtitle] if p]
    return clean(" | ".join(dict.fromkeys(parts)))


def extract_nombre(entry: Dict[str, Any]) -> str:
    fields = entry.get("fields", {}) or {}
    return extract_first_str_field(fields, ["partner", "brand", "name", "nombre", "title", "titulo"])


def extract_detail_text_from_page(page: Page) -> str:
    """
    Robust "best effort" detail extraction:
    - Try a few likely selectors
    - Fallback to main text (without header/nav)
    """
    selectors = [
        "main",
        "article",
        "section",
        "div[class*='detail']",
        "div[class*='Detalle']",
        "div[class*='richtext']",
        "div[class*='RichText']",
    ]

    for sel in selectors:
        loc = page.locator(sel).first
        if loc.count():
            txt = clean(loc.inner_text())
            if len(txt) >= 80:
                return txt

    # fallback: body text
    try:
        return clean(page.locator("body").inner_text())
    except Exception:
        return ""


def scrape_all(
    headless: bool = True,
    delay_sec: float = 0.15,
    max_items: int = 120,
    max_detail: int = 60,
    timeout_list_ms: int = 45_000,
    timeout_detail_ms: int = 45_000,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen: set[str] = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(locale="es-CL")
        page = context.new_page()

        # 1) Capture Authorization from live Contentful calls
        print(f"[nav] goto {LIST_URL}")
        headers = sniff_auth_headers_from_live_requests(page, timeout_ms=timeout_list_ms)
        print("[auth] captured authorization header for Contentful ✔")

        # 2) Fetch orderedBenefits (all benefits)
        ordered = fetch_json(page, ORDERED_BENEFITS_URL, headers=headers)
        entry_by_id, asset_by_id = build_maps(ordered)

        # 3) Optional: fetch searchBar (for Dias mapping)
        days_by_url: Dict[str, str] = {}
        try:
            searchbar = fetch_json(page, SEARCHBAR_URL, headers=headers)
            days_by_url = parse_days_from_searchbar(searchbar)
            print(f"[days] mapped days for {len(days_by_url)} detail urls from searchBar")
        except Exception as e:
            print(f"[days] warning: no pude obtener searchBar para días ({e})")

        # 4) Resolve benefits list
        items = ordered.get("items", []) or []
        if not items:
            raise RuntimeError("orderedBenefits no trajo items.")

        root = items[0]
        benefit_links = safe_get(root, "fields.benefits", [])
        if not isinstance(benefit_links, list) or not benefit_links:
            raise RuntimeError("orderedBenefits no trae fields.benefits (lista vacía).")

        benefit_entry_ids = [link_id(x) for x in benefit_links if link_id(x)]
        print(f"[list] benefits in orderedBenefits: {len(benefit_entry_ids)}")

        # 5) Build base objects (filter to restaurants)
        base: List[Benefit] = []
        for bid in benefit_entry_ids:
            entry = entry_by_id.get(bid)
            if not entry or not isinstance(entry, dict):
                continue

            # Filter to restaurants (heuristic)
            if not looks_like_restaurants(entry):
                continue

            nombre = extract_nombre(entry)
            beneficio = build_benefit_text(entry)
            url_sitio = pick_best_url_sitio(entry)
            url_imagen = pick_best_image(entry, asset_by_id)

            # Dias: try from entry first, fallback to searchbar map by url
            fields = entry.get("fields", {}) or {}
            dias = extract_first_str_field(fields, ["days", "dias", "schedule", "dayText", "day_text"])
            if not dias and url_sitio:
                path = urlparse(url_sitio).path
                dias = days_by_url.get(path, "")

            b = Benefit(
                Nombre=nombre,
                Tipo="",                 # Falabella a veces no expone "Tipo" en el listing
                Segmento="Personas",
                Categoria="Restaurantes",
                Ciudad="",               # si aparece en detalle, se completa ahí
                Dias=dias,
                Beneficio=beneficio,
                url_imagen=url_imagen,
                url_sitio=url_sitio,
                detalle_texto="",
            )

            key = (b.url_sitio or b.Nombre).strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            base.append(b)

            if len(base) >= max_items:
                break

        print(f"[list] restaurants candidates: {len(base)} (max_items={max_items})")

        # 6) Detail loop (like Tenpo): go to url_sitio and extract detail text (+ backfill fields)
        for i, b in enumerate(base, 1):
            if not b.url_sitio:
                # If we couldn't infer url from entry, skip detail
                results.append(asdict(b))
                continue

            if i > max_detail:
                results.append(asdict(b))
                continue

            print(f"[detail {i}/{min(len(base), max_detail)}] {b.Nombre} -> {b.url_sitio}")

            try:
                page.goto(b.url_sitio, wait_until="domcontentloaded", timeout=timeout_detail_ms)
            except PlaywrightTimeoutError:
                print(f"  [warn] timeout loading detail: {b.url_sitio}")
                results.append(asdict(b))
                time.sleep(delay_sec)
                continue

            # wait a bit for client render
            page.wait_for_timeout(500)

            detalle = extract_detail_text_from_page(page)

            # Backfill common fields from visible card-like elements if empty
            nombre2 = b.Nombre
            if not nombre2:
                # common: h1/h2
                for sel in ["h1", "h2", "p[class*='title']", "p[class*='Title']"]:
                    loc = page.locator(sel).first
                    if loc.count():
                        t = clean(loc.inner_text())
                        if t:
                            nombre2 = t
                            break

            beneficio2 = b.Beneficio
            if not beneficio2:
                # try strong texts
                for sel in ["strong", "h2", "h3", "p"]:
                    loc = page.locator(sel).first
                    if loc.count():
                        t = clean(loc.inner_text())
                        if t and len(t) <= 120:
                            beneficio2 = t
                            break

            # Try to fill image if missing
            url_imagen2 = b.url_imagen
            if not url_imagen2:
                img = page.locator("img").first
                if img.count():
                    src = img.get_attribute("src") or ""
                    url_imagen2 = abs_url(src, b.url_sitio)

            updated = Benefit(
                Nombre=nombre2,
                Tipo=b.Tipo,
                Segmento=b.Segmento,
                Categoria=b.Categoria,
                Ciudad=b.Ciudad,
                Dias=b.Dias,
                Beneficio=beneficio2,
                url_imagen=url_imagen2,
                url_sitio=b.url_sitio,
                detalle_texto=detalle,
            )
            results.append(asdict(updated))

            time.sleep(delay_sec)

        browser.close()

    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="beneficios_bancofalabella_restaurantes.json")
    ap.add_argument("--headed", action="store_true", help="Run with visible browser")
    ap.add_argument("--delay-sec", type=float, default=0.15)
    ap.add_argument("--max-items", type=int, default=120)
    ap.add_argument("--max-detail", type=int, default=60)
    ap.add_argument("--timeout-list-ms", type=int, default=45_000)
    ap.add_argument("--timeout-detail-ms", type=int, default=45_000)
    args = ap.parse_args()

    try:
        data = scrape_all(
            headless=not args.headed,
            delay_sec=args.delay_sec,
            max_items=args.max_items,
            max_detail=args.max_detail,
            timeout_list_ms=args.timeout_list_ms,
            timeout_detail_ms=args.timeout_detail_ms,
        )
    except KeyboardInterrupt:
        print("\n[stop] Interrumpido por usuario (CTRL+C).")
        sys.exit(130)

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"[ok] Saved {len(data)} rows -> {args.output}")


if __name__ == "__main__":
    main()