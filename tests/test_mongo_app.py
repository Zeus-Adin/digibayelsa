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
from mongo_store import MongoStore, classify_database_error, mongodb_uri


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
        mongo_app.MAIL_SENDER = None
        if self.original_password is None:
            os.environ.pop("DIGIBAYELSA_ADMIN_INITIAL_PASSWORD", None)
        else:
            os.environ["DIGIBAYELSA_ADMIN_INITIAL_PASSWORD"] = self.original_password

    def register_shop(self, username="test-shop", market_id=None, client=None, directory="shop"):
        client = client or self.client
        digits = f"{abs(hash(username)) % 10_000_000:07d}"
        return client.post(
            "/api/auth/register",
            json={
                "business_name": f"{username} Shop",
                "username": username,
                "password": "test-business-password-123",
                "market_id": market_id,
                "directory": directory,
                "email": f"{username}@example.com",
                "phone": f"0803{digits}",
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

    def approve_account(self, username):
        admin = mongo_app.app.test_client()
        login = admin.post(
            "/api/auth/login",
            json={"username": "admin", "password": "test-admin-password-123"},
        )
        if login.status_code != 200:
            login = admin.post(
                "/api/auth/login",
                json={"username": "admin", "password": "test-admin-password-456"},
            )
        self.assertEqual(login.status_code, 200)
        if login.get_json()["user"]["must_change_password"]:
            changed = admin.post(
                "/api/auth/password",
                json={
                    "current_password": "test-admin-password-123",
                    "new_password": "test-admin-password-456",
                },
            )
            self.assertEqual(changed.status_code, 200)
        account = next(
            item for item in admin.get("/api/admin/accounts").get_json()
            if item["username"] == username
        )
        response = admin.post(f"/api/admin/accounts/{account['id']}/approve")
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()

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
        self.assertEqual(self.client.get("/api/products").get_json(), [])
        self.approve_account("test-shop")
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

    def test_admin_can_schedule_homepage_adverts_by_day_or_week(self):
        public = self.client.get("/api/adverts")
        self.assertEqual(public.status_code, 200)
        self.assertEqual(public.get_json(), [])
        self.assertEqual(
            self.client.post("/api/admin/adverts", data={"business_name": "Nope"}).status_code,
            401,
        )

        admin = self.admin_client()
        banner = b"\x89PNG\r\n\x1a\nhomepage-banner"
        created = admin.post(
            "/api/admin/adverts",
            data={
                "business_name": "Swali Fresh Fish",
                "caption": "Daily catch at stall 12.",
                "billing_period": "daily",
                "duration_units": "2",
                "amount_paid": "5000",
                "bannerImage": (io.BytesIO(banner), "banner.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        advert = created.get_json()
        self.assertEqual(advert["status"], "live")
        self.assertEqual(advert["billing_period"], "daily")
        self.assertEqual(self.client.get(advert["image"]).data, banner)

        weekly = admin.post(
            "/api/admin/adverts",
            data={
                "business_name": "Kpansia Weave",
                "caption": "Handmade baskets this week.",
                "billing_period": "weekly",
                "duration_units": "1",
                "bannerImage": (io.BytesIO(banner), "banner.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(weekly.status_code, 201, weekly.get_json())

        live = self.client.get("/api/adverts").get_json()
        self.assertEqual({item["business_name"] for item in live}, {"Swali Fresh Fish", "Kpansia Weave"})
        self.assertNotIn("amount_paid", live[0])

        paused = admin.post(
            f"/api/admin/adverts/{advert['id']}",
            json={"is_active": False},
        )
        self.assertEqual(paused.status_code, 200)
        self.assertEqual(paused.get_json()["status"], "paused")
        self.assertEqual(
            [item["business_name"] for item in self.client.get("/api/adverts").get_json()],
            ["Kpansia Weave"],
        )

        self.store.db.adverts.update_one(
            {"_id": weekly.get_json()["id"]},
            {"$set": {"ends_at": "2020-01-01T00:00:00+00:00"}},
        )
        self.assertEqual(self.client.get("/api/adverts").get_json(), [])

        exported = json.loads(admin.get("/api/admin/export?format=json").data)
        self.assertEqual(len(exported["adverts"]), 2)
        deleted = admin.delete(f"/api/admin/adverts/{advert['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.store.db.adverts.count_documents({}), 1)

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

    def test_missing_mongodb_uri_returns_json_database_errors(self):
        original_uri = os.environ.pop("MONGODB_URI", None)
        original_mongo_uri = os.environ.pop("MONGO_URI", None)
        original_mongo_url = os.environ.pop("MONGO_URL", None)
        mongo_app.configure_store(None, initialize=False)
        try:
            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 503)
            self.assertEqual(health.get_json()["reason"], "missing_uri")
            products = self.client.get("/api/products")
            self.assertEqual(products.status_code, 503)
            self.assertEqual(products.get_json()["code"], "database_unavailable")
            login = self.client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "test-admin-password-123"},
            )
            self.assertEqual(login.status_code, 503)
            self.assertEqual(login.get_json()["reason"], "missing_uri")
            session = self.client.get("/api/auth/me")
            self.assertEqual(session.status_code, 200)
            self.assertIsNone(session.get_json()["user"])
        finally:
            if original_uri is not None:
                os.environ["MONGODB_URI"] = original_uri
            if original_mongo_uri is not None:
                os.environ["MONGO_URI"] = original_mongo_uri
            if original_mongo_url is not None:
                os.environ["MONGO_URL"] = original_mongo_url

    def test_mongodb_uri_helpers_strip_quotes_and_classify_errors(self):
        original_uri = os.environ.get("MONGODB_URI")
        os.environ["MONGODB_URI"] = '  "mongodb+srv://cluster.example/digibayelsa"  '
        try:
            self.assertEqual(mongodb_uri(), "mongodb+srv://cluster.example/digibayelsa")
        finally:
            if original_uri is None:
                os.environ.pop("MONGODB_URI", None)
            else:
                os.environ["MONGODB_URI"] = original_uri
        self.assertEqual(
            classify_database_error(RuntimeError("Set MONGODB_URI to a MongoDB database before starting DigiBayelsa.")),
            "missing_uri",
        )
        self.assertEqual(
            classify_database_error(RuntimeError("Set DIGIBAYELSA_ADMIN_INITIAL_PASSWORD before the first Vercel deployment.")),
            "missing_admin_password",
        )

    def test_hotels_fast_food_and_schools_are_separate_directories(self):
        sent = []
        mongo_app.MAIL_SENDER = lambda email, subject, body: sent.append((email, subject, body))
        try:
            missing = self.client.post(
                "/api/auth/register",
                json={
                    "business_name": "No Contact Hotel",
                    "username": "no-contact",
                    "password": "test-business-password-123",
                    "directory": "hotel",
                },
            )
            self.assertEqual(missing.status_code, 400)

            hotel_client = mongo_app.app.test_client()
            created = self.register_shop("creek-hotel", client=hotel_client, directory="hotel")
            self.assertEqual(created.status_code, 201, created.get_json())
            self.assertEqual(created.get_json()["user"]["profile"]["directory"], "hotel")
            self.assertTrue(created.get_json()["confirmation_email_sent"])
            self.assertEqual(sent[0][0], "creek-hotel@example.com")

            image = b"\x89PNG\r\n\x1a\nhotel-suite-photo"
            listing = hotel_client.post(
                "/api/products",
                data={
                    "productName": "Garden suite",
                    "productCategory": "Rooms",
                    "productPrice": "45000",
                    "productImage": (io.BytesIO(image), "suite.png", "image/png"),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(listing.status_code, 201, listing.get_json())
            self.assertEqual(self.client.get("/api/products").get_json(), [])
            self.assertEqual(self.client.get("/api/directory/hotel").get_json(), [])
            self.approve_account("creek-hotel")
            hotels = self.client.get("/api/directory/hotel").get_json()
            self.assertEqual(hotels[0]["business_name"], "creek-hotel Shop")
            self.assertEqual(hotels[0]["products"][0]["name"], "Garden suite")
            self.assertEqual(self.client.get("/api/directory/fast_food").get_json(), [])
            self.assertEqual(self.client.get("/api/directory/school").get_json(), [])

            token = None
            user = self.store.db.users.find_one({"username_key": "creek-hotel"})
            # Recover the raw token by issuing a known confirmation in this test.
            token = mongo_app._issue_email_confirmation(self.store, user["_id"])
            confirmed = self.client.post("/api/auth/confirm", json={"token": token})
            self.assertEqual(confirmed.status_code, 200)
            self.assertTrue(self.client.get("/api/directory/hotel").get_json()[0]["verified"])
        finally:
            mongo_app.MAIL_SENDER = None

    def test_owner_dashboard_can_manage_listings(self):
        self.assertEqual(self.client.get("/dashboard.html").status_code, 200)
        self.assertEqual(self.client.get("/api/owner/dashboard").status_code, 401)

        owner = mongo_app.app.test_client()
        created = self.register_shop("owner-shop", client=owner)
        self.assertEqual(created.status_code, 201, created.get_json())
        photo = b"\x89PNG\r\n\x1a\nowner-dashboard-photo"
        uploaded = self.upload_product(owner, "Garden eggs", [photo])
        self.assertEqual(uploaded.status_code, 201, uploaded.get_json())
        product_id = uploaded.get_json()["id"]

        dashboard = owner.get("/api/owner/dashboard")
        self.assertEqual(dashboard.status_code, 200, dashboard.get_json())
        payload = dashboard.get_json()
        self.assertEqual(payload["directory"], "shop")
        self.assertEqual(payload["products"][0]["name"], "Garden eggs")
        self.assertIn("Fresh food", payload["categories"])

        updated = owner.post(
            f"/api/products/{product_id}",
            data={
                "productName": "Garden eggs basket",
                "productCategory": "Fresh food",
                "productPrice": "2200",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(updated.status_code, 200, updated.get_json())
        self.assertEqual(updated.get_json()["name"], "Garden eggs basket")
        self.assertEqual(updated.get_json()["price"], 2200)
        self.assertEqual(updated.get_json()["storage_used_bytes"], len(photo))

        replacement = b"\x89PNG\r\n\x1a\nreplacement-owner-photo"
        replaced = owner.post(
            f"/api/products/{product_id}",
            data={
                "productName": "Garden eggs basket",
                "productCategory": "Fresh food",
                "productPrice": "2200",
                "productImage": (io.BytesIO(replacement), "new.png", "image/png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(replaced.status_code, 200, replaced.get_json())
        self.assertEqual(replaced.get_json()["storage_used_bytes"], len(replacement))
        self.assertEqual(owner.get(replaced.get_json()["images"][0]).data, replacement)

        stranger = mongo_app.app.test_client()
        self.assertEqual(self.register_shop("other-shop", client=stranger).status_code, 201)
        blocked = stranger.post(
            f"/api/products/{product_id}",
            data={
                "productName": "Stolen listing",
                "productCategory": "Fresh food",
                "productPrice": "1000",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(blocked.status_code, 404)
        self.assertEqual(stranger.delete(f"/api/products/{product_id}").status_code, 404)

        deleted = owner.delete(f"/api/products/{product_id}")
        self.assertEqual(deleted.status_code, 200, deleted.get_json())
        self.assertEqual(deleted.get_json()["storage_used_bytes"], 0)
        self.assertEqual(owner.get("/api/owner/dashboard").get_json()["products"], [])
        self.assertEqual(self.client.get("/api/products").get_json(), [])

    def test_admin_can_list_edit_and_approve_accounts(self):
        self.assertEqual(self.client.get("/admin-accounts.html").status_code, 200)
        self.assertEqual(self.client.get("/api/admin/accounts").status_code, 401)

        owner = mongo_app.app.test_client()
        created = self.register_shop("pending-shop", client=owner)
        self.assertEqual(created.status_code, 201, created.get_json())
        self.assertFalse(created.get_json()["user"]["approved"])
        photo = b"\x89PNG\r\n\x1a\npending-account-photo"
        self.assertEqual(self.upload_product(owner, "Pending eggs", [photo]).status_code, 201)
        self.assertEqual(self.client.get("/api/products").get_json(), [])
        self.assertEqual(owner.get("/api/owner/dashboard").get_json()["products"][0]["name"], "Pending eggs")

        admin = self.admin_client()
        accounts = admin.get("/api/admin/accounts").get_json()
        pending = next(item for item in accounts if item["username"] == "pending-shop")
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(admin.get("/api/admin/summary").get_json()["pending"], 1)

        edited = admin.post(
            f"/api/admin/accounts/{pending['id']}",
            json={
                "username": "pending-shop",
                "business_name": "Pending Shop Updated",
                "email": "pending-shop@example.com",
                "phone": pending["phone"],
                "plan": "Pro",
                "approved": False,
                "account_active": True,
                "profile_active": True,
                "suspended": False,
                "verified": False,
                "email_verified": False,
            },
        )
        self.assertEqual(edited.status_code, 200, edited.get_json())
        self.assertEqual(edited.get_json()["business_name"], "Pending Shop Updated")
        self.assertEqual(edited.get_json()["plan"], "Pro")

        approved = admin.post(f"/api/admin/accounts/{pending['id']}/approve")
        self.assertEqual(approved.status_code, 200, approved.get_json())
        self.assertEqual(approved.get_json()["status"], "approved")
        public_products = self.client.get("/api/products").get_json()
        self.assertEqual(public_products[0]["name"], "Pending eggs")
        self.assertEqual(public_products[0]["shop"], "Pending Shop Updated")
        self.assertEqual(admin.get("/api/admin/summary").get_json()["pending"], 0)


if __name__ == "__main__":
    unittest.main()
