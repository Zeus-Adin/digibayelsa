import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from mongo_store import MongoStore


ROOT = Path(__file__).resolve().parent
COLLECTIONS = (
    "users",
    "markets",
    "streets",
    "business_profiles",
    "products",
    "product_images",
    "sessions",
)


def _iso_or_datetime(value):
    if not value:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def _sqlite_rows(connection, table):
    return [dict(row) for row in connection.execute(f"SELECT * FROM {table}")]


def migrate(sqlite_path, store, dry_run=False):
    sqlite_path = Path(sqlite_path).resolve()
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"SQLite source database not found: {sqlite_path}")
    uri = f"file:{sqlite_path.as_posix()}?mode=ro"
    source = sqlite3.connect(uri, uri=True)
    source.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"]
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        required = {"users", "markets", "streets", "business_profiles", "products", "sessions"}
        missing = required - tables
        if missing:
            raise RuntimeError(f"SQLite database is missing tables: {', '.join(sorted(missing))}")
        users = _sqlite_rows(source, "users")
        markets = _sqlite_rows(source, "markets")
        streets = _sqlite_rows(source, "streets")
        profiles = _sqlite_rows(source, "business_profiles")
        products = _sqlite_rows(source, "products")
        sessions = _sqlite_rows(source, "sessions")
        images = _sqlite_rows(source, "product_images") if "product_images" in tables else []
        if not images:
            images = [
                {
                    "product_id": product["id"],
                    "image_order": 0,
                    "image_blob": product["image_blob"],
                    "image_mime": product["image_mime"],
                }
                for product in products
                if product.get("image_blob")
            ]
        product_count_by_profile = {}
        product_profile_by_id = {}
        for product in products:
            profile_id = product.get("profile_id")
            product_profile_by_id[product["id"]] = profile_id
            if profile_id is not None:
                product_count_by_profile[profile_id] = (
                    product_count_by_profile.get(profile_id, 0) + 1
                )
        storage_by_profile = {}
        for image in images:
            profile_id = product_profile_by_id.get(image["product_id"])
            if profile_id is not None:
                storage_by_profile[profile_id] = (
                    storage_by_profile.get(profile_id, 0)
                    + len(image["image_blob"])
                )

        documents = {
            "users": [
                {
                    "_id": row["id"],
                    "username": row["username"],
                    "username_key": row["username"].casefold(),
                    "password_salt": row["password_salt"],
                    "password_hash": row["password_hash"],
                    "role": row["role"],
                    "must_change_password": bool(row["must_change_password"]),
                    "is_active": bool(row["is_active"]),
                    "created_at": row["created_at"],
                }
                for row in users
            ],
            "markets": [
                {
                    "_id": row["id"],
                    "name": row["name"],
                    "name_key": row["name"].casefold(),
                    "is_active": bool(row["is_active"]),
                    "created_at": row["created_at"],
                }
                for row in markets
            ],
            "streets": [
                {
                    "_id": row["id"],
                    "name": row["name"],
                    "name_key": row["name"].casefold(),
                    "market_id": row["market_id"],
                    "created_at": row["created_at"],
                }
                for row in streets
            ],
            "business_profiles": [
                {
                    "_id": row["id"],
                    "user_id": row["user_id"],
                    "business_name": row["business_name"],
                    "market_id": row["market_id"],
                    "street_id": row["street_id"],
                    "plan": row["plan"],
                    "upload_limit": row.get("upload_limit", 20),
                    "storage_limit_bytes": row.get("storage_limit_bytes", 5 * 1024 * 1024),
                    "storage_used_bytes": storage_by_profile.get(row["id"], 0),
                    "product_count": product_count_by_profile.get(row["id"], 0),
                    "is_active": bool(row["is_active"]),
                    "suspended": bool(row["suspended"]),
                    "location": None,
                    "created_at": row["created_at"],
                }
                for row in profiles
            ],
            "products": [
                {
                    "_id": row["id"],
                    "name": row["name"],
                    "shop_name": row["shop_name"],
                    "category": row["category"],
                    "price": row["price"],
                    "market": row.get("market", ""),
                    "profile_id": row.get("profile_id"),
                    "created_at": row["created_at"],
                }
                for row in products
            ],
            "product_images": [
                {
                    "_id": f"{row['product_id']}:{row['image_order']}",
                    "product_id": row["product_id"],
                    "image_order": row["image_order"],
                    "image_blob": bytes(row["image_blob"]),
                    "image_mime": row["image_mime"],
                }
                for row in images
            ],
            "sessions": [
                {
                    "_id": row["token_hash"],
                    "user_id": row["user_id"],
                    "expires_at": _iso_or_datetime(row["expires_at"]),
                    "created_at": row["created_at"],
                }
                for row in sessions
            ],
        }
    finally:
        source.close()

    counts = {name: len(records) for name, records in documents.items()}
    if dry_run:
        return counts

    store.initialize()
    occupied = {
        name: store.db[name].count_documents({})
        for name in COLLECTIONS
        if store.db[name].count_documents({})
    }
    if occupied or store.db.meta.find_one({"_id": "initialized"}):
        raise RuntimeError(
            "MongoDB destination is not empty. Import only into a fresh database."
        )

    imported = []
    try:
        for collection_name in COLLECTIONS:
            records = documents[collection_name]
            if records:
                imported.append(collection_name)
                store.db[collection_name].insert_many(records, ordered=True)
        for collection_name in ("users", "markets", "streets", "business_profiles", "products"):
            maximum = max(
                (document["_id"] for document in documents[collection_name]),
                default=0,
            )
            if maximum:
                store.db.counters.update_one(
                    {"_id": collection_name},
                    {"$set": {"value": maximum}},
                    upsert=True,
                )
        store.db.meta.insert_one({
            "_id": "initialized",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "migrated_from": str(sqlite_path),
        })
    except Exception:
        for collection_name in imported:
            store.db[collection_name].delete_many({})
        store.db.counters.delete_many({})
        store.db.meta.delete_one({"_id": "initialized"})
        raise
    return counts


def main():
    parser = argparse.ArgumentParser(
        description="Copy the existing SQLite DigiBayelsa database into a fresh MongoDB database."
    )
    parser.add_argument(
        "--sqlite",
        default=str(ROOT / "digibioth.sqlite3"),
        help="Read-only SQLite source database path.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Count source records without connecting to or changing MongoDB.",
    )
    arguments = parser.parse_args()
    if arguments.dry_run:
        class NoDatabase:
            pass

        counts = migrate(arguments.sqlite, NoDatabase(), dry_run=True)
    else:
        store = MongoStore()
        try:
            counts = migrate(arguments.sqlite, store)
        finally:
            store.close()
    for collection_name, count in counts.items():
        print(f"{collection_name}: {count}")
    if not arguments.dry_run:
        print("MongoDB import completed. The SQLite source was not modified.")


if __name__ == "__main__":
    main()
