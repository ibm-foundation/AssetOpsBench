"""Load a manifest into a disposable CouchDB instance.

    python -m couchdb.init_data 1   # scenarios_data/scenario_1/manifest.json
    python -m couchdb.init_data     # scenarios_data/default/manifest.json

An explicit ID selects the scenario folder, then the legacy flat file
``scenario_<id>.json``. Unknown IDs raise FileNotFoundError before a load or
reset. Only an omitted ID selects the default manifest.

Each key names a database. By default the loader rebuilds only collections
with input documents. See ``--help`` for reuse and reset options.

The TSFM model catalogue is validated completely before any database is changed.
``--model-catalog FILE`` or ``AOB_MODEL_CATALOG`` replaces the manifest's catalogue;
see docs/tsfm-model-catalogue.md.
"""

import argparse
import json
import logging
import os

from dotenv import load_dotenv

try:  # works as a package (python -m couchdb.init_data / imports)
    from . import loader, tsfm_catalog
except ImportError:  # works as a script (python3 /couchdb/init_data.py)
    import loader
    import tsfm_catalog

load_dotenv()

logger = logging.getLogger("init_data")

_HERE = os.path.dirname(os.path.abspath(__file__))

SCENARIOS_DATA_DIR = os.environ.get(
    "SCENARIOS_DATA_DIR", os.path.join(_HERE, "scenarios_data")
)
DEFAULT_MANIFEST_FILE = os.environ.get(
    "DEFAULT_MANIFEST", os.path.join(SCENARIOS_DATA_DIR, "default", "manifest.json")
)


# --------------------------------------------------------------------------- #
# Scenario → manifest (filename convention, no scenarios .jsonl needed)
# --------------------------------------------------------------------------- #
def _load_default_manifest() -> tuple:
    """Return the configured default manifest and its directory."""
    if not os.path.isfile(DEFAULT_MANIFEST_FILE):
        raise FileNotFoundError(
            f"default manifest not found: {DEFAULT_MANIFEST_FILE}. "
            "Create scenarios_data/default/manifest.json (or set DEFAULT_MANIFEST)."
        )
    with open(DEFAULT_MANIFEST_FILE) as f:
        return json.load(f), os.path.dirname(DEFAULT_MANIFEST_FILE)


def manifest_path(scenario_id) -> str:
    folder = os.path.join(
        SCENARIOS_DATA_DIR, f"scenario_{scenario_id}", "manifest.json"
    )
    return (
        folder
        if os.path.isfile(folder)
        else os.path.join(SCENARIOS_DATA_DIR, f"scenario_{scenario_id}.json")
    )


def _resolve_manifest(scenario_id) -> tuple:
    """Return (manifest, base_dir).

    scenario_id None → the default manifest. Otherwise the scenario's own manifest
    (folder form scenario_<id>/manifest.json, or legacy flat scenario_<id>.json),
    raising FileNotFoundError if it doesn't exist — an unknown id is never silently
    treated as the default.

    base_dir is the manifest's own folder; the loader resolves its relative data paths
    against that folder, then its parent (so a sibling shared/ corpus is reachable), then
    the couchdb dir. None → couchdb dir only (legacy flat manifests, unchanged).
    """
    if scenario_id is None:
        return _load_default_manifest()
    path = manifest_path(scenario_id)
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"no manifest for scenario {scenario_id}: expected "
            f"{os.path.join(SCENARIOS_DATA_DIR, f'scenario_{scenario_id}', 'manifest.json')} "
            f"or {os.path.join(SCENARIOS_DATA_DIR, f'scenario_{scenario_id}.json')}"
        )
    base_dir = (
        os.path.dirname(path) if os.path.basename(path) == "manifest.json" else None
    )
    with open(path) as f:
        return json.load(f), base_dir


# --------------------------------------------------------------------------- #
# Reset
# --------------------------------------------------------------------------- #
def all_databases() -> list:
    """The databases this loader manages = the default manifest's keys (db name = key)."""
    try:
        manifest, _ = _load_default_manifest()
        return list(manifest.keys())
    except Exception:
        return []


def reset(managed_only: bool = False) -> list:
    """Drop databases for a clean state. Returns the dropped names.

    Default: drop every user database (CouchDB GET /_all_dbs, system DBs excluded).
    ``managed_only=True`` drops only the default-manifest collections.
    """
    targets = all_databases() if managed_only else loader.list_databases()
    dropped = []
    for db in targets:
        code = loader.drop_database(db)
        logger.info("Dropped database '%s' (%s).", db, code)
        dropped.append(db)
    return dropped


# --------------------------------------------------------------------------- #
# TSFM model catalogue selection
# --------------------------------------------------------------------------- #
def _manifest_catalog(source, base_dir):
    """The catalogue a manifest names. None when the source is an explicit empty list."""
    if source == []:
        return None
    if source is None or (
        isinstance(source, str) and source.strip().lower() in ("", "default", "bundled")
    ):
        return tsfm_catalog.read(tsfm_catalog.BUNDLED_CATALOG, "bundled")
    key = tsfm_catalog.COLLECTION
    items = loader.source_items(key, source, loader.collection_config(key), base_dir)
    if len(items) == 1 and isinstance(items[0], str):
        return tsfm_catalog.read(items[0], "manifest")
    cards = []
    for item in items:  # several files or inline cards: identify the combined list
        cards += [item] if isinstance(item, dict) else tsfm_catalog.read(item, "manifest").models
    return tsfm_catalog.Catalog(
        "manifest", "manifest", tsfm_catalog.canonical_sha256(cards), cards
    )


def select_catalog(manifest: dict, base_dir=None, override: str = None):
    """Pick the one catalogue to load, or None when this scenario does not use TSFM.

    Order: ``override`` (--model-catalog), AOB_MODEL_CATALOG, the manifest, the bundled
    catalogue. The first one present is the whole catalogue: nothing is merged, and a bad
    file raises instead of falling through to the next. The environment variable is
    usually set for a whole run, so it only applies to scenarios that load a catalogue.
    """
    requested = tsfm_catalog.COLLECTION in manifest
    env = os.environ.get(tsfm_catalog.ENV_CATALOG, "").strip()
    if override is not None:
        catalog = tsfm_catalog.read(override, "cli")
    elif env and requested:
        catalog = tsfm_catalog.read(env, "environment")
    elif requested:
        catalog = _manifest_catalog(manifest[tsfm_catalog.COLLECTION], base_dir)
    else:
        if env:
            logger.info("%s is set, but this manifest loads no model catalogue.",
                        tsfm_catalog.ENV_CATALOG)
        catalog = None
    return tsfm_catalog.validate(catalog) if catalog else None


# --------------------------------------------------------------------------- #
# Load
# --------------------------------------------------------------------------- #
def init_data(
    scenario_id=None,
    force: bool = True,
    reset_first: bool = False,
    managed_only: bool = False,
    model_catalog: str = None,
    model_inventory: str = None,
    provenance_out: str = None,
) -> dict:
    """Load a scenario's data (or the default) into CouchDB. Returns {collection: (db, n)}.

    Resolve the manifest before any writes. With ``reset_first=True``, reset all user
    databases or just the default manifest's databases if ``managed_only=True``.
    ``force`` independently controls whether to rebuild collections during the load.

    ``model_catalog`` overrides the TSFM catalogue. ``model_inventory`` (or
    TSFM_MODEL_INVENTORY) checks its active models against the provisioned weights. Both
    checks also run before any write. ``provenance_out`` (or AOB_CATALOG_PROVENANCE)
    records which catalogue and inventory were used, for the operator.
    """
    manifest, base_dir = _resolve_manifest(
        scenario_id
    )  # validate first (raises on unknown id)
    catalog = select_catalog(manifest, base_dir, model_catalog)
    inventory = None
    inventory_path = model_inventory or os.environ.get(tsfm_catalog.ENV_INVENTORY, "").strip()
    if catalog and inventory_path:
        inventory = tsfm_catalog.load_inventory(inventory_path)
        tsfm_catalog.check_inventory(catalog, inventory)
    if catalog:
        manifest = {**manifest, tsfm_catalog.COLLECTION: catalog.models}

    if reset_first:
        reset(managed_only=managed_only)
    results = {}
    for key, spec in manifest.items():
        # An override replaces the catalogue, so its database is rebuilt even with --reuse.
        replace = key == tsfm_catalog.COLLECTION and catalog and catalog.origin in (
            "cli", "environment")
        results[key] = loader.load_collection(
            key, spec, drop=bool(force or replace), base_dir=base_dir
        )  # database name = key
        logger.info(
            "Scenario %s: '%s' → %s (%d docs).", scenario_id, key, *results[key]
        )
    if catalog:
        record = tsfm_catalog.provenance(catalog, inventory, scenario_id)
        logger.info("Model catalogue: %s %s (%s), sha256 %s.", catalog.catalog_id or "legacy list",
                    catalog.catalog_version or "", catalog.origin, catalog.sha256)
        out = provenance_out or os.environ.get("AOB_CATALOG_PROVENANCE", "").strip()
        if out:
            with open(out, "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2, sort_keys=True)
    return results


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(
        description="Load CouchDB data for a scenario (default if omitted)."
    )
    p.add_argument(
        "scenario",
        nargs="?",
        default=None,
        help="Load scenario_<id>/manifest.json or legacy scenario_<id>.json. Omit for the default manifest.",
    )
    p.add_argument(
        "--reuse", action="store_true", help="Load documents without first recreating each target database."
    )
    p.add_argument(
        "--reset",
        action="store_true",
        help="Drop all non-system databases before loading, unless restricted by --managed-only.",
    )
    p.add_argument(
        "--reset-only", action="store_true", help="Drop all non-system databases and exit, unless restricted by --managed-only."
    )
    p.add_argument(
        "--managed-only",
        action="store_true",
        help="Limit the reset step to databases named in the default manifest.",
    )
    p.add_argument(
        "--model-catalog",
        metavar="FILE",
        help="Local TSFM catalogue that replaces the manifest's. Takes precedence over AOB_MODEL_CATALOG.",
    )
    p.add_argument(
        "--model-inventory",
        metavar="FILE",
        help="Offline inventory; every active model must be provisioned in it (default: TSFM_MODEL_INVENTORY).",
    )
    p.add_argument(
        "--provenance-out",
        metavar="FILE",
        help="Write the catalogue and inventory identity here (default: AOB_CATALOG_PROVENANCE).",
    )
    a = p.parse_args()

    if a.reset_only:
        for db in reset(managed_only=a.managed_only):
            print(f"dropped\t{db}")
        return

    for key, (db, n) in init_data(
        a.scenario, force=not a.reuse, reset_first=a.reset, managed_only=a.managed_only,
        model_catalog=a.model_catalog, model_inventory=a.model_inventory,
        provenance_out=a.provenance_out,
    ).items():
        print(f"{key}\t{db}\t{n}")


if __name__ == "__main__":
    main()
