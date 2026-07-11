import argparse
import asyncio

from gonefleek.database import init_db
from gonefleek.ontology import OntologyStatus, ontology_sync
from gonefleek.ontology.client import QLeverError


async def _reconcile() -> int:
    await init_db()
    try:
        await ontology_sync.reconcile()
    except QLeverError:
        return 1
    finally:
        await ontology_sync.stop()
    return 0 if ontology_sync.status == OntologyStatus.READY else 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Maintain the internal GoneFleek ontology projection."
    )
    parser.add_argument(
        "command",
        choices=("reconcile",),
        help="Replace the QLever market graph with the current SQLite state.",
    )
    parser.parse_args()
    raise SystemExit(asyncio.run(_reconcile()))
