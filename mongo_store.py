import os

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument


class MongoStore:
    def __init__(self, client=None, database_name=None):
        if client is None:
            uri = os.environ.get("MONGODB_URI")
            if not uri:
                raise RuntimeError("Set MONGODB_URI to a MongoDB database before starting DigiBayelsa.")
            client = MongoClient(
                uri,
                appname="DigiBayelsa",
                connectTimeoutMS=5000,
                maxPoolSize=5,
                serverSelectionTimeoutMS=5000,
            )
        self.client = client
        database_name = database_name or os.environ.get("MONGODB_DATABASE")
        if database_name:
            self.db = client[database_name]
        else:
            self.db = client.get_default_database("digibayelsa")

    def initialize(self):
        self.client.admin.command("ping")
        self.db.users.create_index([("username_key", ASCENDING)], unique=True)
        self.db.business_profiles.create_index([("user_id", ASCENDING)], unique=True)
        self.db.business_profiles.create_index([("market_id", ASCENDING)])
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
