from rdflib import Literal

from gonefleek.config import settings
from gonefleek.ontology.client import QLeverClient, QLeverError


class SemanticMatchingService:
    def __init__(self, client: QLeverClient) -> None:
        self._client = client

    async def close(self) -> None:
        await self._client.close()

    async def expand_labels(self, labels: list[str]) -> set[str]:
        normalized = {label.casefold() for label in labels if label.strip()}
        if not normalized:
            return set()
        values = " ".join(Literal(label).n3() for label in sorted(normalized))
        try:
            result = await self._client.query(
                f"""
                PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
                SELECT DISTINCT ?relatedLabel WHERE {{
                  VALUES ?requestedLabel {{ {values} }}
                  {{
                    ?concept skos:prefLabel ?label .
                    ?concept (skos:broader|^skos:broader)* ?related .
                    ?related skos:prefLabel ?relatedLabel .
                  }}
                  UNION
                  {{
                    GRAPH <urn:gonefleek:graph:market> {{
                      ?concept skos:prefLabel ?label .
                      ?concept (skos:broader|^skos:broader)* ?related .
                      ?related skos:prefLabel ?relatedLabel .
                    }}
                  }}
                  FILTER(LCASE(STR(?label)) = STR(?requestedLabel))
                }}
                """
            )
        except QLeverError:
            return normalized
        expanded = set(normalized)
        for binding in result.get("results", {}).get("bindings", []):
            value = binding.get("relatedLabel", {}).get("value")
            if value:
                expanded.add(str(value).casefold())
        return expanded


semantic_matching = SemanticMatchingService(
    QLeverClient(
        settings.qlever_url,
        settings.qlever_access_token,
        settings.ontology_timeout_seconds,
    )
)
