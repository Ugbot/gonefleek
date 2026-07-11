from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from bs4 import BeautifulSoup


def extract_next_data(html: str) -> dict[str, Any] | None:
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        return None
    return json.loads(script.string)


def _collection_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    gci = (
        data.get("props", {})
        .get("pageProps", {})
        .get("collection", {})
        .get("getCollectionItems", {})
    )
    items = gci.get("items")
    if isinstance(items, list):
        return items
    nested = gci.get("data")
    if isinstance(nested, dict):
        nested_items = nested.get("items")
        if isinstance(nested_items, list):
            return nested_items
    return []


def extract_collection_slugs(html: str, *, max_items: int = 10) -> list[str]:
    data = extract_next_data(html)
    if data is None:
        return []
    items = _collection_items(data)
    slugs: list[str] = []
    for item in items[:max_items]:
        redirect = item.get("redirectUrl")
        if redirect:
            slugs.append(redirect)
    return slugs


def _infer_grade(body: str, tags: list[str]) -> str:
    body_lower = body.lower()
    for grade in ("a/b", "ab", "b/c", "bc", "a", "b", "c"):
        if f"grade: {grade}" in body_lower or f"grade {grade}" in body_lower:
            return grade.upper().replace("AB", "A/B").replace("BC", "B/C")
    for tag in tags:
        tag_lower = tag.lower()
        if tag_lower in {"a", "b", "c", "ab", "a/b", "b/c"}:
            return tag_lower.upper().replace("AB", "A/B").replace("BC", "B/C")
    return "A/B"


def _country_name(origin_code: str | None) -> str | None:
    mapping = {
        "UK": "UK",
        "GB": "UK",
        "US": "USA",
        "USA": "USA",
        "PK": "Pakistan",
        "IN": "India",
        "NL": "Netherlands",
        "TH": "Thailand",
        "IT": "Italy",
        "FR": "France",
        "DE": "Germany",
    }
    if not origin_code:
        return None
    return mapping.get(origin_code.upper(), origin_code)


def parse_collection_page(html: str, *, category: str, source_url: str) -> list[dict[str, Any]]:
    data = extract_next_data(html)
    if data is None:
        return []

    items = _collection_items(data)

    listings: list[dict[str, Any]] = []
    for item in items:
        item_id = str(item.get("id", ""))
        title = item.get("title", "").strip()
        if not title or not item_id:
            continue
        redirect = item.get("redirectUrl", "")
        listings.append({
            "external_id": f"jf-{item_id}",
            "source_url": f"https://www.joinfleek.com{redirect}" if redirect else source_url,
            "title": title,
            "description": item.get("body", "") or f"Scraped from joinfleek.com {category} collection.",
            "supplier_name": "Unknown Supplier",
            "category": category,
            "grade": "A/B",
            "quantity": int(item.get("units") or 1),
            "price": float(item.get("totalPrice") or item.get("pricePerUnit") or 0),
            "country": None,
            "image_url": item.get("imageUrl") or item.get("mobileImageUrl"),
            "scraped_at": datetime.now(timezone.utc).isoformat(),
            "_product_slug": redirect,
        })
    return listings


def parse_product_page(html: str) -> dict[str, Any] | None:
    data = extract_next_data(html)
    if data is None:
        return None

    product = data.get("props", {}).get("pageProps", {}).get("productInfo")
    if not product:
        return None

    vendor = product.get("vendor") or {}
    body = product.get("body") or ""
    tags = product.get("tags") or []
    variant = (product.get("variants") or [{}])[0]
    price_info = variant.get("priceWithShipping") or variant.get("price") or {}

    if isinstance(price_info, dict):
        price = float(price_info.get("totalPrice") or price_info.get("totalPriceWithShipping") or 0)
        quantity = int(variant.get("inventory_quantity") or product.get("availableQuantity") or 1)
    else:
        price = float(price_info or 0)
        quantity = 1

    slug = product.get("slug") or product.get("handles", {}).get("en", "")
    product_id = str(product.get("id", ""))

    return {
        "external_id": f"jf-{product_id}",
        "source_url": f"https://www.joinfleek.com/products/{slug}" if slug else None,
        "title": product.get("title", "").strip(),
        "description": re.sub(r"<[^>]+>", " ", body).strip()[:500],
        "supplier_name": vendor.get("shopName") or vendor.get("name") or "Unknown Supplier",
        "category": _infer_category(product.get("title", ""), tags),
        "grade": _infer_grade(body, tags),
        "quantity": max(quantity, 1),
        "price": price,
        "country": _country_name(vendor.get("origin")),
        "image_url": product.get("thumbnail_url"),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }


def _infer_category(title: str, tags: list[str]) -> str:
    lowered = title.lower()
    tag_text = " ".join(tags).lower()
    combined = f"{lowered} {tag_text}"
    if any(word in combined for word in ("denim", "jean", "levi")):
        return "denim"
    if any(word in combined for word in ("tee", "t-shirt", "shirt")):
        return "tees"
    if any(word in combined for word in ("jacket", "coat", "puffer", "outerwear")):
        return "outerwear"
    if any(word in combined for word in ("y2k", "2000")):
        return "y2k"
    if any(word in combined for word in ("sport", "nike", "adidas", "fleece")):
        return "sportswear"
    return "mixed"


def parse_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}

    for page in pages:
        if page.get("page_type") == "collection":
            for listing in parse_collection_page(
                page["html"],
                category=page.get("category", "mixed"),
                source_url=page.get("url", ""),
            ):
                by_id[listing["external_id"]] = listing

    for page in pages:
        if page.get("page_type") != "product":
            continue
        enriched = parse_product_page(page["html"])
        if enriched and enriched.get("external_id"):
            existing = by_id.get(enriched["external_id"], {})
            merged = {**existing, **{k: v for k, v in enriched.items() if v}}
            merged.pop("_product_slug", None)
            by_id[enriched["external_id"]] = merged

    return [
        {k: v for k, v in listing.items() if not k.startswith("_")}
        for listing in by_id.values()
        if listing.get("price", 0) > 0
    ]
