import os

import certifi
from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
from pymongo.errors import PyMongoError


MONGODB_URI_KEYS = ("MONGODB_URI", "MONGO_URI", "MONGO_URL")


def mongodb_uri():
    for key in MONGODB_URI_KEYS:
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip().strip('"').strip("'")
    return None


def mongodb_uri_configured():
    return mongodb_uri() is not None


def classify_database_error(error):
    message = str(error)
    lowered = message.lower()
    if isinstance(error, RuntimeError):
        if "MONGODB_URI" in message or "MongoDB connection string" in message:
            return "missing_uri"
        if "DIGIBAYELSA_ADMIN_INITIAL_PASSWORD" in message:
            return "missing_admin_password"
        return "initialization_failed"
    if any(token in lowered for token in ("certificate", "ssl", "tlsv", "tls alert")):
        return "tls_failed"
    if any(token in lowered for token in ("authentication failed", "bad auth", "auth failed")):
        return "auth_failed"
    if any(token in lowered for token in ("dns", "name or service not known", "nodename", "nxdomain")):
        return "dns_failed"
    if any(token in lowered for token in ("timed out", "timeout", "server selection")):
        return "timeout"
    return "connection_failed"


def _client_options(uri):
    options = {
        "appname": "DigiBayelsa",
        "connectTimeoutMS": 20000,
        "socketTimeoutMS": 20000,
        "serverSelectionTimeoutMS": 20000,
        "maxPoolSize": 5,
        "retryWrites": True,
        "retryReads": True,
    }
    if uri.startswith("mongodb+srv://") or "tls=true" in uri.lower() or "ssl=true" in uri.lower():
        options["tls"] = True
        options["tlsCAFile"] = certifi.where()
    return options


class MongoStore:
    def __init__(self, client=None, database_name=None):
        if client is None:
            uri = mongodb_uri()
            if not uri:
                raise RuntimeError("Set MONGODB_URI to a MongoDB database before starting DigiBayelsa.")
            client = MongoClient(uri, **_client_options(uri))
        self.client = client
        database_name = database_name or os.environ.get("MONGODB_DATABASE")
        if database_name:
            self.db = client[database_name]
        else:
            self.db = client.get_default_database("digibayelsa")

    def ping(self):
        try:
            self.db.command("ping")
        except PyMongoError:
            self.client.admin.command("ping")

    def initialize(self):
        self.ping()
        self.db.users.create_index([("username_key", ASCENDING)], unique=True)
        self.db.users.create_index([("email_key", ASCENDING)], unique=True, sparse=True)
        self.db.users.create_index([("phone_key", ASCENDING)], unique=True, sparse=True)
        self.db.business_profiles.create_index([("user_id", ASCENDING)], unique=True)
        self.db.business_profiles.create_index([("market_id", ASCENDING)])
        self.db.business_profiles.create_index([("directory", ASCENDING), ("is_active", ASCENDING)])
        self.db.markets.create_index([("name_key", ASCENDING)], unique=True)
        self.db.streets.create_index(
            [("market_id", ASCENDING), ("name_key", ASCENDING)], unique=True
        )
        self.db.products.create_index([("profile_id", ASCENDING), ("_id", DESCENDING)])
        self.db.product_images.create_index(
            [("product_id", ASCENDING), ("image_order", ASCENDING)], unique=True
        )
        self.db.sessions.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
        self.db.geocode_cache.create_index(
            [("expires_at", ASCENDING)], expireAfterSeconds=0
        )
        self.db.adverts.create_index([("is_active", ASCENDING), ("starts_at", ASCENDING)])
        self.db.adverts.create_index([("ends_at", ASCENDING)])

    def next_id(self, collection_name):
        counter = self.db.counters.find_one_and_update(
            {"_id": collection_name},
            {"$inc": {"value": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return counter["value"]

    def close(self):
        self.client.close()
