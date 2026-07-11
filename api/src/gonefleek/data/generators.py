import json
import logging
import random
import re
from pathlib import Path

from faker import Faker
from pydantic import ValidationError

from gonefleek.config import settings
from gonefleek.data.schemas import ScrapedDataset, ScrapedListing
from gonefleek.schemas import AuctionType

logger = logging.getLogger(__name__)

_FIELD_ALIASES: dict[str, list[str]] = {
    "external_id": ["external_id", "id", "listing_id", "sku"],
    "source_url": ["source_url", "url", "listing_url", "page_url"],
    "title": ["title", "name", "listing_title", "product_name"],
    "description": ["description", "details", "summary", "body"],
    "supplier_name": ["supplier_name", "vendor", "seller", "supplier", "shop_name"],
    "vendor_id": ["vendor_id", "supplier_id", "seller_id", "shop_id"],
    "category": ["category", "type", "product_category", "collection"],
    "grade": ["grade", "condition", "quality_grade", "grading"],
    "quantity": ["quantity", "qty", "pieces", "unit_count", "moq"],
    "price": ["price", "list_price", "asking_price", "bundle_price", "amount"],
    "total_price": ["total_price", "bundle_total", "price_with_shipping"],
    "unit_price": ["unit_price", "price_per_piece", "price_per_unit"],
    "currency": ["currency", "currency_code"],
    "currency_inferred": ["currency_inferred"],
    "shipping_included": ["shipping_included"],
    "country": ["country", "origin_country", "supplier_country", "location"],
    "image_url": ["image_url", "image", "thumbnail", "photo_url", "cover_image"],
    "scraped_at": ["scraped_at", "captured_at", "fetched_at"],
    "supplier_confidence": ["supplier_confidence"],
    "grade_confidence": ["grade_confidence"],
    "country_confidence": ["country_confidence"],
    "price_confidence": ["price_confidence"],
}


class ScrapedDataLoader:
    def __init__(self, scraped_dir: Path | None = None) -> None:
        self.scraped_dir = scraped_dir or settings.scraped_dir

    def list_files(self) -> list[str]:
        if not self.scraped_dir.exists():
            return []
        return sorted(path.name for path in self.scraped_dir.glob("*.json"))

    def load_file(self, filename: str) -> ScrapedDataset:
        path = self._resolve_path(filename)
        raw = json.loads(path.read_text(encoding="utf-8"))
        listings = self._extract_listings(raw)
        normalized = [self._normalize_record(record) for record in listings]
        metadata = raw if isinstance(raw, dict) else {}
        return ScrapedDataset(
            source=metadata.get("source", "joinfleek.com"),
            scraped_at=metadata.get("scraped_at"),
            listings=normalized,
        )

    def load_all(self) -> list[ScrapedDataset]:
        datasets: list[ScrapedDataset] = []
        for filename in self.list_files():
            try:
                datasets.append(self.load_file(filename))
            except (OSError, json.JSONDecodeError, ValidationError) as exc:
                logger.warning("Skipping scraped file %s: %s", filename, exc)
        return datasets

    def _resolve_path(self, filename: str) -> Path:
        safe_name = Path(filename).name
        if safe_name != filename:
            raise ValueError("filename must not include path separators")
        path = self.scraped_dir / safe_name
        if not path.exists():
            raise FileNotFoundError(f"Scraped file not found: {safe_name}")
        return path

    def _extract_listings(self, raw: object) -> list[dict]:
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
        if isinstance(raw, dict):
            for key in ("listings", "items", "products", "results", "data"):
                value = raw.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        raise ValueError("Scraped JSON must be a list or contain a listings array")

    def _normalize_record(self, record: dict) -> ScrapedListing:
        payload: dict[str, object] = {}
        for target, aliases in _FIELD_ALIASES.items():
            for alias in aliases:
                if alias in record and record[alias] not in (None, ""):
                    payload[target] = record[alias]
                    break

        if "title" not in payload:
            raise ValueError("scraped record missing title")
        if "supplier_name" not in payload:
            raise ValueError(f"scraped record missing supplier: {payload.get('title')}")
        if "category" not in payload:
            payload["category"] = self._infer_category(str(payload["title"]))
        if "quantity" not in payload:
            payload["quantity"] = self._infer_quantity(str(payload["title"]), record)
        if "price" not in payload and "total_price" not in payload:
            raise ValueError(f"scraped record missing price: {payload.get('title')}")

        payload["quantity"] = int(payload["quantity"])
        if "price" in payload:
            payload["price"] = float(
                str(payload["price"]).replace(",", "").replace("£", "").replace("$", "")
            )
        for key in ("total_price", "unit_price"):
            if key in payload:
                payload[key] = float(
                    str(payload[key]).replace(",", "").replace("£", "").replace("$", "")
                )
        return ScrapedListing.model_validate(payload)

    def _infer_category(self, title: str) -> str:
        lowered = title.lower()
        if any(word in lowered for word in ("denim", "jean", "levi")):
            return "denim"
        if any(word in lowered for word in ("tee", "t-shirt", "shirt")):
            return "tees"
        if any(word in lowered for word in ("jacket", "coat", "puffer")):
            return "outerwear"
        if any(word in lowered for word in ("y2k", "2000")):
            return "y2k"
        if any(word in lowered for word in ("sport", "nike", "adidas")):
            return "sportswear"
        return "mixed"

    def _infer_quantity(self, title: str, record: dict) -> int:
        for key in ("bundle_size", "pieces", "units"):
            if key in record and record[key]:
                return int(record[key])
        match = re.search(r"(\d{1,4})\s*(pc|pcs|piece|pieces)", title.lower())
        if match:
            return int(match.group(1))
        return 25


class SyntheticDataGenerator:
    CATEGORIES = {
        "denim": {
            "titles": [
                "Levi's 501 Mixed Waist Bale",
                "Carhartt Double Knee Work Denim Bundle",
                "Vintage Straight Leg Denim Box",
            ],
            "grades": ["A", "A/B", "B"],
            "qty_range": (30, 120),
            "price_per_piece": (6.0, 14.0),
        },
        "tees": {
            "titles": [
                "Branded Sportswear Tee Bundle",
                "Single Stitch Graphic Tee Lot",
                "NFL/NBA Throwback Tee Mix",
            ],
            "grades": ["A/B", "B", "B/C"],
            "qty_range": (40, 150),
            "price_per_piece": (2.5, 7.0),
        },
        "y2k": {
            "titles": [
                "Y2K Velour Tracksuit Bundle",
                "Early 2000s Branded Hoodie Lot",
                "Butterfly Top Y2K Bale",
            ],
            "grades": ["A/B", "B/C"],
            "qty_range": (25, 90),
            "price_per_piece": (4.0, 11.0),
        },
        "sportswear": {
            "titles": [
                "Nike/Adidas Branded Fleece Bundle",
                "Vintage Football Shirt Mystery Box",
                "NBA Starter Jacket Collection",
            ],
            "grades": ["A", "A/B", "B"],
            "qty_range": (20, 80),
            "price_per_piece": (5.0, 16.0),
        },
        "outerwear": {
            "titles": [
                "Leather Jacket Vintage Mix",
                "Puffer Jacket Grade B Clearance",
                "Wool Coat European Vintage Bale",
            ],
            "grades": ["A/B", "B", "B/C"],
            "qty_range": (15, 60),
            "price_per_piece": (8.0, 22.0),
        },
    }

    SUPPLIER_PREFIXES = [
        "Vintage",
        "Retro",
        "Archive",
        "Thrift",
        "Wholesale",
        "Deadstock",
        "Curated",
    ]
    SUPPLIER_SUFFIXES = [
        "Collective",
        "Depot",
        "Vault",
        "Traders",
        "Exports",
        "Supply",
        "Warehouse",
    ]
    COUNTRIES = ["UK", "Pakistan", "India", "USA", "Netherlands", "Thailand", "Italy"]
    BUYER_NAMES = [
        "Denim District",
        "Retro Rack",
        "Street Archive",
        "Loop Resale",
        "North Quarter Vintage",
        "Railway Reworks",
        "Campus Thrift Co",
        "Brick Lane Buyers",
        "Pacific Pickers",
        "Midwest Bale Club",
    ]

    def __init__(self, seed: int | None = None) -> None:
        self._faker = Faker("en_GB")
        if seed is not None:
            Faker.seed(seed)
            random.seed(seed)

    def generate_suppliers(self, count: int) -> list[dict[str, str]]:
        suppliers: list[dict[str, str]] = []
        used_emails: set[str] = set()
        for _ in range(count):
            name = f"{random.choice(self.SUPPLIER_PREFIXES)} {random.choice(self.SUPPLIER_SUFFIXES)}"
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            email = f"{slug}@supplier.synthetic"
            while email in used_emails:
                email = f"{slug}-{random.randint(10, 99)}@supplier.synthetic"
            used_emails.add(email)
            suppliers.append({"name": name, "email": email, "role": "supplier"})
        return suppliers

    def generate_buyers(self, count: int) -> list[dict[str, str]]:
        buyers: list[dict[str, str]] = []
        pool = self.BUYER_NAMES.copy()
        random.shuffle(pool)
        for index in range(count):
            if index < len(pool):
                name = pool[index]
            else:
                name = f"{self._faker.company()} Resale"
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            buyers.append(
                {
                    "name": name,
                    "email": f"{slug}@buyer.synthetic",
                    "role": "buyer",
                }
            )
        return buyers

    def generate_lots(self, count: int, supplier_names: list[str]) -> list[dict]:
        lots: list[dict] = []
        for index in range(count):
            category = random.choice(list(self.CATEGORIES.keys()))
            profile = self.CATEGORIES[category]
            quantity = random.randint(*profile["qty_range"])
            price_per_piece = random.uniform(*profile["price_per_piece"])
            ask_price = round(quantity * price_per_piece, 2)
            reserve_ratio = random.uniform(0.55, 0.8)
            reserve_price = round(ask_price * reserve_ratio, 2)
            auction_type = random.choice([AuctionType.ENGLISH, AuctionType.DUTCH])
            floor_price = (
                round(reserve_price * random.uniform(0.9, 1.05), 2)
                if auction_type == AuctionType.DUTCH
                else 0.0
            )

            title = random.choice(profile["titles"])
            supplier_name = random.choice(supplier_names)
            lots.append(
                {
                    "external_id": f"synthetic-{index + 1:04d}",
                    "title": f"{title} ({quantity} pcs)",
                    "description": (
                        f"Synthetic liquidation lot generated for hackathon demos. "
                        f"Supplier {supplier_name} clearing {category} inventory."
                    ),
                    "supplier_name": supplier_name,
                    "category": category,
                    "grade": random.choice(profile["grades"]),
                    "quantity": quantity,
                    "price": ask_price,
                    "reserve_price": reserve_price,
                    "floor_price": floor_price,
                    "auction_type": auction_type.value,
                    "country": random.choice(self.COUNTRIES),
                    "image_url": f"https://picsum.photos/seed/gonefleek-{index}/640/480",
                }
            )
        return lots
