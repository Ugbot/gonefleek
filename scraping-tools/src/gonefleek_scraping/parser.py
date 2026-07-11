from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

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


def _as_float(value: Any) -> float:
    if isinstance(value, dict):
        value = value.get("amount") or value.get("value") or 0
    if value in (None, ""):
        return 0.0
    cleaned = str(value).replace(",", "").replace("£", "").replace("$", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _currency(value: Any) -> tuple[str, bool]:
    if isinstance(value, dict):
        candidate = value.get("currencyCode") or value.get("currency")
        if candidate:
            return str(candidate).upper(), False
    if isinstance(value, str) and len(value) == 3 and value.isalpha():
        return value.upper(), False
    return "GBP", True


def _slug_key(value: str | None) -> str:
    if not value:
        return ""
    path = urlparse(value).path or value
    return path.rstrip("/").rsplit("/", 1)[-1].casefold()


def parse_collection_page(
    html: str,
    *,
    category: str,
    source_url: str,
    max_items: int | None = None,
) -> list[dict[str, Any]]:
    data = extract_next_data(html)
    if data is None:
        return []

    items = _collection_items(data)

    listings: list[dict[str, Any]] = []
    for item in items[:max_items]:
        item_id = str(item.get("id", ""))
        title = item.get("title", "").strip()
        if not title or not item_id:
            continue
        redirect = item.get("redirectUrl", "")
        quantity = int(item.get("units") or 1)
        total_price = _as_float(item.get("totalPrice"))
        unit_price = _as_float(item.get("pricePerUnit"))
        if total_price <= 0 and unit_price > 0:
            total_price = unit_price * quantity
        if unit_price <= 0 and total_price > 0:
            unit_price = total_price / quantity
        currency, currency_inferred = _currency(
            item.get("currency") or item.get("currencyCode") or item.get("totalPrice")
        )
        listings.append(
            {
                "external_id": f"jf-{item_id}",
                "source_url": f"https://www.joinfleek.com{redirect}"
                if redirect
                else source_url,
                "title": title,
                "description": item.get("body", "")
                or f"Scraped from joinfleek.com {category} collection.",
                "supplier_name": "Unknown Supplier",
                "vendor_id": None,
                "category": category,
                "grade": "A/B",
                "quantity": quantity,
                "price": round(total_price, 2),
                "total_price": round(total_price, 2),
                "unit_price": round(unit_price, 4),
                "currency": currency,
                "currency_inferred": currency_inferred,
                "shipping_included": False,
                "country": None,
                "image_url": item.get("imageUrl") or item.get("mobileImageUrl"),
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "supplier_confidence": 0.0,
                "grade_confidence": 0.25,
                "country_confidence": 0.0,
                "price_confidence": 0.65 if item.get("totalPrice") else 0.5,
                "_product_slug": redirect,
            }
        )
    return listings


def parse_product_page(
    html: str, *, source_url: str | None = None
) -> dict[str, Any] | None:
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
        total_price = _as_float(
            price_info.get("totalPriceWithShipping") or price_info.get("totalPrice")
        )
        quantity = int(
            variant.get("inventory_quantity") or product.get("availableQuantity") or 1
        )
    else:
        total_price = _as_float(price_info)
        quantity = 1
    unit_price = total_price / max(quantity, 1)
    currency, currency_inferred = _currency(
        price_info if isinstance(price_info, dict) else product.get("currency")
    )

    slug = product.get("slug") or product.get("handles", {}).get("en", "")
    product_id = str(product.get("id", ""))
    vendor_id = vendor.get("id") or vendor.get("vendorId") or vendor.get("shopId")
    supplier_name = vendor.get("shopName") or vendor.get("name") or "Unknown Supplier"
    country = _country_name(vendor.get("origin"))
    grade = _infer_grade(body, tags)

    return {
        "external_id": f"jf-{product_id}",
        "source_url": source_url
        or (f"https://www.joinfleek.com/products/{slug}" if slug else None),
        "title": product.get("title", "").strip(),
        "description": re.sub(r"<[^>]+>", " ", body).strip()[:500],
        "supplier_name": supplier_name,
        "vendor_id": str(vendor_id) if vendor_id is not None else None,
        "category": _infer_category(product.get("title", ""), tags),
        "grade": grade,
        "quantity": max(quantity, 1),
        "price": round(total_price, 2),
        "total_price": round(total_price, 2),
        "unit_price": round(unit_price, 4),
        "currency": currency,
        "currency_inferred": currency_inferred,
        "shipping_included": bool(variant.get("priceWithShipping")),
        "country": country,
        "image_url": product.get("thumbnail_url"),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "supplier_confidence": 1.0 if supplier_name != "Unknown Supplier" else 0.0,
        "grade_confidence": 0.9 if grade != "A/B" or "grade" in body.lower() else 0.4,
        "country_confidence": 1.0 if country else 0.0,
        "price_confidence": 0.95 if total_price > 0 else 0.0,
        "_product_slug": slug or _slug_key(source_url),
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
    id_by_slug: dict[str, str] = {}

    for page in pages:
        if page.get("page_type") == "collection":
            for listing in parse_collection_page(
                page["html"],
                category=page.get("category", "mixed"),
                source_url=page.get("url", ""),
                max_items=page.get("max_items"),
            ):
                by_id[listing["external_id"]] = listing
                slug = _slug_key(listing.get("_product_slug"))
                if slug:
                    id_by_slug[slug] = listing["external_id"]

    for page in pages:
        if page.get("page_type") != "product":
            continue
        enriched = parse_product_page(page["html"], source_url=page.get("url"))
        if enriched and enriched.get("external_id"):
            slug = _slug_key(enriched.get("_product_slug") or page.get("url"))
            canonical_id = (
                enriched["external_id"]
                if enriched["external_id"] in by_id
                else id_by_slug.get(slug, enriched["external_id"])
            )
            existing = by_id.get(canonical_id, {})
            merged = {
                **existing,
                **{k: v for k, v in enriched.items() if v is not None and v != ""},
            }
            collection_quantity = int(existing.get("quantity") or 0)
            product_quantity = int(enriched.get("quantity") or 0)
            if collection_quantity > 1 and product_quantity <= 1:
                merged["quantity"] = collection_quantity
                merged["unit_price"] = round(
                    float(merged["total_price"]) / collection_quantity,
                    4,
                )
            merged["external_id"] = canonical_id
            merged.pop("_product_slug", None)
            by_id[canonical_id] = merged

    return [
        {k: v for k, v in listing.items() if not k.startswith("_")}
        for listing in by_id.values()
        if listing.get("total_price", listing.get("price", 0)) > 0
        and listing.get("unit_price", 0) > 0
        and listing.get("quantity", 0) > 0
    ]
