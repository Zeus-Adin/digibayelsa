import base64
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

import mongomock

import mongo_app
from migrate_sqlite_to_mongo import migrate
from mongo_store import MongoStore


class MongoAppTest(unittest.TestCase):
    def setUp(self):
        self.original_password = os.environ.get("DIGIBAYELSA_ADMIN_INITIAL_PASSWORD")
        os.environ["DIGIBAYELSA_ADMIN_INITIAL_PASSWORD"] = "test-admin-password-123"
        self.store = MongoStore(mongomock.MongoClient(), "test_marketplace")
        mongo_app.configure_store(self.store)
        mongo_app.GEOCODER = None
        mongo_app.app.config.update(TESTING=True)
        self.client = mongo_app.app.test_client()

    def tearDown(self):
        self.store.close()
        mongo_app.configure_store(None, initialize=False)
        mongo_app.GEOCODER = None
        if self.original_password is None:
            os.environ.pop("DIGIBAYELSA_ADMIN_INITIAL_PASSWORD", None)
        else:
            os.environ["DIGIBAYELSA_ADMIN_INITIAL_PASSWORD"] = self.original_password

    def register_shop(self, username="test-shop", market_id=None, client=None):
        client = client or self.client
        return client.post(
            "/api/auth/register",
            json={
                "business_name": f"{username} Shop",
                "username": username,
                "password": "test-business-password-123",
                "market_id": market_id,
            },
        )

    def admin_client(self):
        response = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "test-admin-password-123"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["user"]["must_change_password"])
        self.assertEqual(self.client.get("/api/admin/summary").status_code, 403)
        response = self.client.post(
            "/api/auth/password",
            json={
                "current_password": "test-admin-password-123",
                "new_password": "test-admin-password-456",
            },
        )
        self.assertEqual(response.status_code, 200)
        return self.client

    def upload_product(self, client, name, images):
        payload = {
            "productName": name,
            "productCategory": "Fresh food",
            "productPrice": "1500",
            "productImage": [
                (io.BytesIO(image), f"photo-{index}.png", "image/png")
                for index, image in enumerate(images)
            ],
        }
        return client.post("/api/products", data=payload, content_type="multipart/form-data")

    def test_registration_defaults_to_basic_and_shop_can_pin_town(self):
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["database"], "mongodb")
        response = self.register_shop()
        self.assertEqual(response.status_code, 201)
        user = response.get_json()["user"]
        self.assertEqual(user["profile"]["storage_limit_bytes"], 5 * 1024 * 1024)
        mongo_app.GEOCODER = lambda _lat, _lon: ("Tombia", "Tombia, Bayelsa")

        response = self.client.post(
            "/api/profile/location",
            json={"latitude": 4.65, "longitude": 6.08, "consent": False},
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/api/profile/location",
            json={"latitude": 4.65, "longitude": 6.08, "consent": True},
        )
        self.assertEqual(response.status_code, 200)
        location = response.get_json()["user"]["profile"]["location"]
        self.assertEqual(location["town"], "Tombia")
        self.assertEqual(location["latitude"], 4.65)
        photo = b"\x89PNG\r\n\x1a\npublic-town-photo"
        self.assertEqual(
            self.upload_product(self.client, "Town Item", [photo]).status_code,
            201,
        )
        public_product = self.client.get("/api/products").get_json()[0]
        self.assertEqual(public_product["town"], "Tombia")
        self.assertNotIn("latitude", public_product)

        response = self.client.delete("/api/profile/location")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["user"]["profile"]["location"])

    def test_product_images_round_trip_and_byte_quota_is_enforced(self):
        response = self.register_shop()
        self.assertEqual(response.status_code, 201)
        profile_id = response.get_json()["user"]["profile"]["id"]
        photo = b"\x89PNG\r\n\x1a\nvalid-test-photo"
        self.store.db.business_profiles.update_one(
            {"_id": profile_id},
            {"$set": {"storage_limit_bytes": len(photo) * 2}},
        )

        response = self.upload_product(self.client, "Two Photos", [photo, photo])
        self.assertEqual(response.status_code, 201, response.get_json())
        product = response.get_json()
        self.assertEqual(len(product["images"]), 2)
        self.assertEqual(product["storage_used_bytes"], len(photo) * 2)
        self.assertEqual(
            self.client.get(product["images"][1]).data,
            photo,
        )

        response = self.upload_product(self.client, "Over Quota", [photo])
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["code"], "storage_limit_reached")

    def test_admin_can_create_market_street_and_bulk_upgrade(self):
        admin = self.admin_client()
        market = admin.post("/api/admin/markets", json={"name": "Test Market"})
        self.assertEqual(market.status_code, 201)
        market_id = market.get_json()["id"]
        street = admin.post(
            "/api/admin/streets",
            json={"name": "Main Street", "market_id": market_id},
        )
        self.assertEqual(street.status_code, 201)

        profile_ids = []
        business_client = mongo_app.app.test_client()
        for username in ("bulk-shop-1", "bulk-shop-2", "untouched-shop"):
            result = self.register_shop(username, market_id, business_client)
            self.assertEqual(result.status_code, 201)
            profile_ids.append(result.get_json()["user"]["profile"]["id"])
        self.store.db.business_profiles.update_one(
            {"_id": profile_ids[0]},
            {"$set": {"location": {
                "town": "Tombia",
                "display_name": "Tombia, Bayelsa",
                "latitude": 4.65,
                "longitude": 6.08,
            }}},
        )

        response = admin.post(
            "/api/admin/profiles/bulk-plan",
            json={"profile_ids": profile_ids[:2], "plan": "Pro"},
        )
        self.assertEqual(response.status_code, 200)
        profiles = {item["id"]: item for item in admin.get("/api/admin/profiles").get_json()}
        self.assertEqual(profiles[profile_ids[0]]["storage_limit_bytes"], 20 * 1024 * 1024)
        self.assertEqual(profiles[profile_ids[1]]["storage_limit_bytes"], 20 * 1024 * 1024)
        self.assertEqual(profiles[profile_ids[2]]["storage_limit_bytes"], 5 * 1024 * 1024)
        self.assertEqual(profiles[profile_ids[0]]["location"]["town"], "Tombia")
        self.assertNotIn("latitude", profiles[profile_ids[0]]["location"])

    def test_admin_exports_and_guarded_reset_preserve_admin_access(self):
        admin = self.admin_client()
        business_client = mongo_app.app.test_client()
        self.assertEqual(self.register_shop(client=business_client).status_code, 201)
        image = b"\x89PNG\r\n\x1a\nexport-test-photo"
        self.assertEqual(self.upload_product(business_client, "Export Photo", [image]).status_code, 201)

        json_export = admin.get("/api/admin/export?format=json")
        self.assertEqual(json_export.status_code, 200)
        exported = json.loads(json_export.data)
        self.assertEqual(len(exported["business_profiles"]), 1)
        self.assertNotIn("password_hash", exported["users"][0])
        self.assertEqual(
            exported["product_images"][0]["image_blob_base64"],
            base64.b64encode(image).decode(),
        )

        csv_export = admin.get("/api/admin/export?format=csv")
        self.assertEqual(csv_export.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(csv_export.data)) as archive:
            self.assertIn("business_profiles.csv", archive.namelist())
            self.assertIn("image_blob_base64", archive.read("product_images.csv").decode())

        sql_export = admin.get("/api/admin/export?format=postgresql")
        self.assertEqual(sql_export.status_code, 200)
        self.assertIn(b"::jsonb", sql_export.data)
        self.assertNotIn(b"password_hash", sql_export.data)

        refused = admin.post("/api/admin/reset", json={"confirmation": "wrong"})
        self.assertEqual(refused.status_code, 400)
        reset = admin.post(
            "/api/admin/reset",
            json={"confirmation": "RESET DIGIBAYELSA"},
        )
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(reset.get_json()["deleted"]["business_accounts"], 1)
        self.assertEqual(self.store.db.users.count_documents({"role": "admin"}), 1)
        self.assertEqual(self.store.db.business_profiles.count_documents({}), 0)
        self.assertEqual(self.store.db.markets.count_documents({}), 0)
        self.assertEqual(admin.get("/api/auth/me").get_json()["user"]["role"], "admin")
        self.assertEqual(admin.get("/api/markets").get_json(), [])

    def test_sqlite_import_preserves_profiles_photos_and_current_records(self):
        with tempfile.TemporaryDirectory() as directory:
            sqlite_path = Path(directory) / "legacy.sqlite3"
            connection = sqlite3.connect(sqlite_path)
            connection.executescript(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY, username TEXT, password_salt TEXT,
                    password_hash TEXT, role TEXT, must_change_password INTEGER,
                    is_active INTEGER, created_at TEXT
                );
                CREATE TABLE markets (
                    id INTEGER PRIMARY KEY, name TEXT, is_active INTEGER, created_at TEXT
                );
                CREATE TABLE streets (
                    id INTEGER PRIMARY KEY, name TEXT, market_id INTEGER, created_at TEXT
                );
                CREATE TABLE business_profiles (
                    id INTEGER PRIMARY KEY, user_id INTEGER, business_name TEXT,
                    market_id INTEGER, street_id INTEGER, plan TEXT, upload_limit INTEGER,
                    storage_limit_bytes INTEGER, is_active INTEGER, suspended INTEGER,
                    created_at TEXT
                );
                CREATE TABLE products (
                    id INTEGER PRIMARY KEY, name TEXT, shop_name TEXT, category TEXT,
                    price INTEGER, market TEXT, image_blob BLOB, image_mime TEXT,
                    profile_id INTEGER, created_at TEXT
                );
                CREATE TABLE product_images (
                    product_id INTEGER, image_order INTEGER, image_blob BLOB, image_mime TEXT
                );
                CREATE TABLE sessions (
                    token_hash TEXT, user_id INTEGER, expires_at TEXT, created_at TEXT
                );
                """
            )
            now = "2026-01-01T00:00:00+00:00"
            photo = b"\x89PNG\r\n\x1a\nmigration-photo"
            connection.execute(
                "INSERT INTO users VALUES (1,'admin','salt','hash','admin',0,1,?)",
                (now,),
            )
            connection.execute("INSERT INTO markets VALUES (2,'Tombia Market',1,?)", (now,))
            connection.execute("INSERT INTO streets VALUES (3,'Market Road',2,?)", (now,))
            connection.execute(
                "INSERT INTO business_profiles VALUES (4,5,'Legacy Shop',2,3,'Basic',20,5242880,1,0,?)",
                (now,),
            )
            connection.execute(
                "INSERT INTO users VALUES (5,'legacy-shop','salt','hash','business',0,1,?)",
                (now,),
            )
            connection.execute(
                "INSERT INTO products VALUES (6,'Legacy Item','Legacy Shop','Fresh food',100,'Tombia Market',?,'image/png',4,?)",
                (photo, now),
            )
            connection.execute(
                "INSERT INTO product_images VALUES (6,0,?,'image/png')", (photo,)
            )
            connection.execute(
                "INSERT INTO sessions VALUES ('token-hash',5,?,?)",
                ("2099-01-01T00:00:00+00:00", now),
            )
            connection.commit()
            connection.close()

            target = MongoStore(mongomock.MongoClient(), "migrated")
            try:
                counts = migrate(sqlite_path, target)
                self.assertEqual(counts["business_profiles"], 1)
                profile = target.db.business_profiles.find_one({"_id": 4})
                self.assertEqual(profile["storage_used_bytes"], len(photo))
                saved_image = target.db.product_images.find_one({"product_id": 6})
                self.assertEqual(saved_image["image_blob"], photo)
                self.assertEqual(target.db.sessions.count_documents({}), 1)
            finally:
                target.close()


if __name__ == "__main__":
    unittest.main()
