from pathlib import Path

from gonefleek_scraping.parser import parse_collection_page, parse_pages

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_product_enrichment_uses_slug_when_product_ids_differ() -> None:
    listings = parse_pages(
        [
            {
                "page_type": "collection",
                "category": "y2k",
                "url": "https://www.joinfleek.com/collections/y2k",
                "html": _fixture("joinfleek_collection.html"),
            },
            {
                "page_type": "product",
                "url": "https://www.joinfleek.com/products/y2k-branded-bundle",
                "html": _fixture("joinfleek_product.html"),
            },
        ]
    )

    assert len(listings) == 1
    listing = listings[0]
    assert listing["external_id"] == "jf-101"
    assert listing["vendor_id"] == "vendor-44"
    assert listing["supplier_name"] == "Archive Wholesale"
    assert listing["country"] == "UK"
    assert listing["grade"] == "B"
    assert listing["total_price"] == 225.0
    assert listing["unit_price"] == 9.0
    assert listing["currency"] == "GBP"
    assert listing["currency_inferred"] is False
    assert listing["shipping_included"] is True


def test_collection_price_per_unit_is_normalized_to_bundle_total() -> None:
    html = _fixture("joinfleek_collection.html").replace(
        '"totalPrice": 240,', '"pricePerUnit": 8.5,'
    )
    listing = parse_collection_page(
        html,
        category="y2k",
        source_url="https://www.joinfleek.com/collections/y2k",
    )[0]

    assert listing["quantity"] == 25
    assert listing["unit_price"] == 8.5
    assert listing["total_price"] == 212.5


def test_collection_bundle_quantity_wins_over_single_variant_stock() -> None:
    product_html = _fixture("joinfleek_product.html").replace(
        '"inventory_quantity": 25',
        '"inventory_quantity": 1',
    )
    listing = parse_pages(
        [
            {
                "page_type": "collection",
                "category": "y2k",
                "url": "https://www.joinfleek.com/collections/y2k",
                "html": _fixture("joinfleek_collection.html"),
            },
            {
                "page_type": "product",
                "url": "https://www.joinfleek.com/products/y2k-branded-bundle",
                "html": product_html,
            },
        ]
    )[0]
    assert listing["quantity"] == 25
    assert listing["unit_price"] == 9.0


def test_quality_gate_rejects_zero_price() -> None:
    html = _fixture("joinfleek_collection.html").replace(
        '"totalPrice": 240,', '"totalPrice": 0,'
    )
    listings = parse_pages(
        [
            {
                "page_type": "collection",
                "category": "y2k",
                "url": "https://www.joinfleek.com/collections/y2k",
                "html": html,
            }
        ]
    )
    assert listings == []
