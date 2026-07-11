from enum import StrEnum
from urllib.parse import quote

from rdflib import Namespace, URIRef

GF = Namespace("https://gonefleek.local/ontology#")
RESOURCE_ROOT = "urn:gonefleek:"
MARKET_GRAPH = URIRef(f"{RESOURCE_ROOT}graph:market")


class ResourceKind(StrEnum):
    PARTICIPANT = "participant"
    LOT = "lot"
    BID = "bid"
    PRICE_OBSERVATION = "price-observation"
    OFFER = "offer"
    PURCHASE = "purchase"
    CONSIGNMENT = "consignment"
    CONSIGNMENT_FILL = "consignment-fill"
    SELLER_POLICY = "seller-policy"
    DISCOUNT_TIER = "discount-tier"
    SEMANTIC_TAG = "semantic-tag"
    OFFER_BUNDLE = "offer-bundle"
    BUNDLE_COMPONENT = "bundle-component"


def resource_iri(kind: ResourceKind, entity_id: int) -> URIRef:
    return URIRef(f"{RESOURCE_ROOT}{kind.value}:{entity_id}")


def dynamic_category_iri(category: str) -> URIRef:
    normalized = " ".join(category.strip().casefold().split())
    return URIRef(f"{RESOURCE_ROOT}category:{quote(normalized, safe='')}")
