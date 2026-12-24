import base64
import csv
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from mongo_store import MongoStore


ROOT = Path(__file__).resolve().parent
MEGABYTE = 1024 * 1024
MAX_IMAGE_SIZE = 8 * MEGABYTE
MAX_PRODUCT_IMAGES = 3
MAX_REQUEST_SIZE = MAX_IMAGE_SIZE * MAX_PRODUCT_IMAGES + 64 * 1024
SESSION_HOURS = 12
PASSWORD_ITERATIONS = 310_000
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_CATEGORIES = {
    "Fresh food",
    "Home & living",
    "Fashion",
    "Food & drink",
    "Services",
}
PLAN_STORAGE_LIMITS = {
    "Basic": 5 * MEGABYTE,
    "Pro": 20 * MEGABYTE,
    "Business": 100 * MEGABYTE,
}
DEFAULT_MARKETS = ("Swali Markets", "Kpansia Market", "Tombia Market")
STATIC_FILES = {
    "admin.css",
    "admin.html",
    "admin.js",
    "app.js",
    "index.html",
    "styles.css",
}
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
app = Flask("digibayelsa")
app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_SIZE
_store = None
_initialized = False


def hash_password(password, salt=None):
    salt_bytes = secrets.token_bytes(16) if salt is None else bytes.fromhex(salt)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt_bytes, PASSWORD_ITERATIONS
    )
    return salt_bytes.hex(), digest.hex()


def verify_password(password, salt, expected_hash):
    _, actual_hash = hash_password(password, salt)
    return hmac.compare_digest(actual_hash, expected_hash)


def configure_store(store, initialize=True):
    global _store, _initialized
    _store = store
    _initialized = False
    if initialize:
        return initialize_database()
    return None


def initialize_database():
    global _store, _initialized
    if _store is None:
        _store = MongoStore()
    if _initialized:
        return None
    _store.initialize()
    if _store.db.meta.find_one({"_id": "initialized"}):
        _initialized = True
        return None
    now = datetime.now(timezone.utc).isoformat()
    for market_name in DEFAULT_MARKETS:
        _store.db.markets.update_one(
            {"name_key": market_name.casefold()},
            {
                "$setOnInsert": {
                    "_id": _store.next_id("markets"),
                    "name": market_name,
                    "name_key": market_name.casefold(),
                    "is_active": True,
                    "created_at": now,
                }
            },
            upsert=True,
        )

    initial_password = None
    admin = _store.db.users.find_one({"username_key": "admin"})
    if admin is None:
        configured_password = os.environ.get("DIGIBAYELSA_ADMIN_INITIAL_PASSWORD")
        if configured_password is None and os.environ.get("VERCEL"):
            raise RuntimeError(
                "Set DIGIBAYELSA_ADMIN_INITIAL_PASSWORD before the first Vercel deployment."
            )
        password = configured_password or secrets.token_urlsafe(18)
        if len(password) < 12:
            raise RuntimeError(
                "DIGIBAYELSA_ADMIN_INITIAL_PASSWORD must contain at least 12 characters."
            )
        salt, password_hash = hash_password(password)
        user_id = _store.next_id("users")
        _store.db.users.insert_one(
            {
                "_id": user_id,
                "username": "admin",
                "username_key": "admin",
                "password_salt": salt,
                "password_hash": password_hash,
                "role": "admin",
                "must_change_password": True,
                "is_active": True,
                "created_at": now,
            }
        )
        if configured_password is None:
            initial_password = password

    _store.db.meta.update_one(
        {"_id": "initialized"},
        {"$set": {"completed_at": now}},
        upsert=True,
    )
    _initialized = True
    return initial_password


def get_store():
    if _store is None or not _initialized:
        initialize_database()
    return _store


def _market_id(store, value):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Choose a valid market.")
    if isinstance(value, str) and not value.isdigit():
        raise ValueError("Choose a valid market.")
    market_id = int(value)
    if store.db.markets.find_one({"_id": market_id, "is_active": True}) is None:
        raise ValueError("That market is not available.")
    return market_id


def _street_id(store, value, market_id):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Choose a valid street.")
    if isinstance(value, str) and not value.isdigit():
        raise ValueError("Choose a valid street.")
    street_id = int(value)
    if store.db.streets.find_one(
        {"_id": street_id, "market_id": market_id}
    ) is None:
        raise ValueError("The street must belong to the selected market.")
    return street_id


def _user_view(store, user_id):
    user = store.db.users.find_one({"_id": int(user_id)})
    if user is None:
        return None
    profile_doc = store.db.business_profiles.find_one({"user_id": user["_id"]})
    profile = None
    if profile_doc is not None:
        market = (
            store.db.markets.find_one({"_id": profile_doc.get("market_id")})
            if profile_doc.get("market_id") is not None
            else None
        )
        street = (
            store.db.streets.find_one({"_id": profile_doc.get("street_id")})
            if profile_doc.get("street_id") is not None
            else None
        )
        profile = {
            "id": profile_doc["_id"],
            "business_name": profile_doc["business_name"],
            "market_id": profile_doc.get("market_id"),
            "market": market["name"] if market else None,
            "street_id": profile_doc.get("street_id"),
            "street": street["name"] if street else None,
            "plan": profile_doc.get("plan", "Basic"),
            "upload_limit": profile_doc.get("upload_limit", 20),
            "product_count": profile_doc.get("product_count", 0),
            "storage_limit_bytes": profile_doc.get(
                "storage_limit_bytes", PLAN_STORAGE_LIMITS["Basic"]
            ),
            "storage_used_bytes": profile_doc.get("storage_used_bytes", 0),
            "active": bool(profile_doc.get("is_active", True)),
            "suspended": bool(profile_doc.get("suspended", False)),
            "location": profile_doc.get("location"),
        }
    return {
        "id": user["_id"],
        "username": user["username"],
        "role": user["role"],
        "must_change_password": bool(user.get("must_change_password", False)),
        "active": bool(user.get("is_active", True)),
        "profile": profile,
    }


def _current_user():
    token = request.cookies.get("digibioth_session")
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session = get_store().db.sessions.find_one(
        {"_id": token_hash, "expires_at": {"$gt": datetime.now(timezone.utc)}}
    )
    return _user_view(get_store(), session["user_id"]) if session else None


def _auth_error(status, message, code=None):
    result = {"error": message}
    if code:
        result["code"] = code
    return jsonify(result), status


def _authenticated_user(role=None):
    user = _current_user()
    if user is None:
        return None, _auth_error(401, "Please sign in to continue.", "authentication_required")
    if user["must_change_password"] and request.path not in (
        "/api/auth/password",
        "/api/auth/logout",
        "/api/auth/me",
    ):
        return None, _auth_error(
            403,
            "Change the temporary password before using the dashboard.",
            "password_change_required",
        )
    if not user["active"]:
        return None, _auth_error(403, "This account is deactivated. Contact an administrator.")
    profile = user["profile"]
    if profile and not profile["active"]:
        return None, _auth_error(403, "This business profile is inactive. Contact an administrator.")
    if profile and profile["suspended"]:
        return None, _auth_error(403, "This business profile is suspended. Contact an administrator.")
    if role and user["role"] != role:
        return None, _auth_error(403, "You do not have permission to perform this action.")
    return user, None


def _set_session_cookie(response, token, max_age):
    response.set_cookie(
        "digibioth_session",
        token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=os.environ.get("DIGIBAYELSA_SECURE_COOKIES") == "1"
        or bool(os.environ.get("VERCEL")),
        samesite="Strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _issue_session(user_id):
    store = get_store()
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    store.db.sessions.insert_one(
        {
            "_id": token_hash,
            "user_id": int(user_id),
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS),
        }
    )
    return token, _user_view(store, user_id)


def _insert_user(store, username, password, role, must_change_password=False):
    salt, password_hash = hash_password(password)
    user_id = store.next_id("users")
    store.db.users.insert_one(
        {
            "_id": user_id,
            "username": username,
            "username_key": username.casefold(),
            "password_salt": salt,
            "password_hash": password_hash,
            "role": role,
            "must_change_password": bool(must_change_password),
            "is_active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    return user_id


def _profile_location(store, profile_doc):
    location = profile_doc.get("location")
    if not location:
        return None
    return {
        "town": location["town"],
        "display_name": location.get("display_name", location["town"]),
        "updated_at": location.get("updated_at"),
    }


def _product_view(store, product):
    profile = (
        store.db.business_profiles.find_one({"_id": product.get("profile_id")})
        if product.get("profile_id") is not None
        else None
    )
    user = (
        store.db.users.find_one({"_id": profile["user_id"]})
        if profile is not None
        else None
    )
    if profile is not None and (
        not profile.get("is_active", True)
        or profile.get("suspended", False)
        or user is None
        or not user.get("is_active", True)
    ):
        return None
    market = (
        store.db.markets.find_one({"_id": profile.get("market_id")})
        if profile and profile.get("market_id") is not None
        else None
    )
    street = (
        store.db.streets.find_one({"_id": profile.get("street_id")})
        if profile and profile.get("street_id") is not None
        else None
    )
    images = list(
        store.db.product_images.find({"product_id": product["_id"]}).sort("image_order", 1)
    )
    image_urls = [
        f"/api/products/{product['_id']}/images/{image['image_order']}"
        for image in images
    ]
    location = profile.get("location") if profile else None
    return {
        "id": product["_id"],
        "name": product["name"],
        "shop": profile["business_name"] if profile else product["shop_name"],
        "category": product["category"],
        "price": product["price"],
        "market": market["name"] if market else product.get("market", ""),
        "street": street["name"] if street else "",
        "town": location.get("town", "") if location else "",
        "image": image_urls[0] if image_urls else f"/api/products/{product['_id']}/image",
        "images": image_urls,
    }


def _parse_image_uploads():
    fields = request.form
    name = fields.get("productName", "").strip()
    category = fields.get("productCategory", "")
    try:
        price = int(fields.get("productPrice", ""))
    except ValueError:
        return None, (jsonify({"error": "Enter a valid whole-number price."}), 400)
    if (
        not name
        or len(name) > 120
        or category not in ALLOWED_CATEGORIES
        or not 1 <= price <= 1_000_000_000_000
    ):
        return None, (
            jsonify({"error": "Enter a product name, supported category, and positive whole-number price."}),
            400,
        )
    images = request.files.getlist("productImage")
    if not 1 <= len(images) <= MAX_PRODUCT_IMAGES:
        return None, (jsonify({"error": "Choose between 1 and 3 product photos."}), 400)
    parsed_images = []
    for uploaded in images:
        image_bytes = uploaded.read(MAX_IMAGE_SIZE + 1)
        image_mime = uploaded.mimetype
        if image_mime not in ALLOWED_IMAGE_TYPES:
            return None, (jsonify({"error": "Choose PNG, JPEG, or WebP product photos."}), 415)
        if not image_bytes or len(image_bytes) > MAX_IMAGE_SIZE:
            return None, (jsonify({"error": "Product photos must be 8 MB or smaller each."}), 413)
        valid_signature = (
            image_mime == "image/png" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
            or image_mime == "image/jpeg" and image_bytes.startswith(b"\xff\xd8\xff")
            or image_mime == "image/webp"
            and image_bytes.startswith(b"RIFF")
            and image_bytes[8:12] == b"WEBP"
        )
        if not valid_signature:
            return None, (jsonify({"error": "A selected file does not match its image format."}), 415)
        parsed_images.append((image_bytes, image_mime))
    return (name, category, price, parsed_images), None


@app.before_request
def enforce_same_origin_posts():
    if request.method not in ("POST", "DELETE") or not request.path.startswith("/api/"):
        return None
    origin = request.headers.get("Origin")
    if origin and urlparse(origin).netloc != request.host:
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    return None


@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "The request is too large."}), 413


@app.get("/")
def home():
    return send_from_directory(ROOT, "index.html")


@app.get("/<path:asset>")
def static_asset(asset):
    if asset not in STATIC_FILES:
        return jsonify({"error": "Page not found."}), 404
    return send_from_directory(ROOT, asset)


@app.get("/api/auth/me")
def auth_me():
    return jsonify({"user": _current_user()})


@app.get("/api/health")
def health_check():
    try:
        get_store().client.admin.command("ping")
    except (PyMongoError, RuntimeError):
        app.logger.exception("MongoDB health check failed")
        return jsonify({"status": "unavailable"}), 503
    return jsonify({"status": "ok", "database": "mongodb"})


@app.get("/api/markets")
def public_markets():
    markets = get_store().db.markets.find({"is_active": True}).sort("name_key", 1)
    return jsonify([{"id": item["_id"], "name": item["name"]} for item in markets])


@app.get("/api/products")
def public_products():
    store = get_store()
    products = []
    for product in store.db.products.find().sort("_id", -1):
        item = _product_view(store, product)
        if item is not None:
            products.append(item)
    return jsonify(products)


@app.get("/api/products/<int:product_id>/image")
@app.get("/api/products/<int:product_id>/images/<int:image_order>")
def product_image(product_id, image_order=0):
    if not 0 <= image_order <= 2:
        return jsonify({"error": "Product image not found."}), 404
    store = get_store()
    product = store.db.products.find_one({"_id": product_id})
    image = store.db.product_images.find_one(
        {"product_id": product_id, "image_order": image_order}
    )
    if product is None or image is None:
        return jsonify({"error": "Product image not found."}), 404
    if product.get("profile_id") is not None:
        profile = store.db.business_profiles.find_one({"_id": product["profile_id"]})
        user = store.db.users.find_one({"_id": profile["user_id"]}) if profile else None
        if (
            profile is None
            or not profile.get("is_active", True)
            or profile.get("suspended", False)
            or user is None
            or not user.get("is_active", True)
        ):
            return jsonify({"error": "Product image not found."}), 404
    response = Response(image["image_blob"], mimetype=image["image_mime"])
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    username = data.get("username")
    password = data.get("password")
    if (
        not isinstance(username, str)
        or not isinstance(password, str)
        or not username.strip()
        or len(password) > 256
    ):
        return jsonify({"error": "Enter a valid username and password."}), 400
    store = get_store()
    user = store.db.users.find_one({"username_key": username.strip().casefold()})
    if user is None or not verify_password(
        password, user["password_salt"], user["password_hash"]
    ):
        return jsonify({"error": "The username or password is incorrect."}), 401
    view = _user_view(store, user["_id"])
    if not view["active"] or (
        view["profile"] and (not view["profile"]["active"] or view["profile"]["suspended"])
    ):
        return jsonify({"error": "This account is inactive or suspended. Contact an administrator."}), 403
    token, view = _issue_session(user["_id"])
    response = jsonify({"user": view})
    return _set_session_cookie(response, token, SESSION_HOURS * 3600)


@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    username = data.get("username")
    password = data.get("password")
    business_name = data.get("business_name")
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username.strip()):
        return jsonify({
            "error": "Username must be 3–32 characters: letters, numbers, dots, dashes, or underscores."
        }), 400
    username = username.strip()
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        return jsonify({"error": "Choose a password with 12 to 256 characters."}), 400
    if not isinstance(business_name, str) or not 2 <= len(business_name.strip()) <= 80:
        return jsonify({"error": "Shop name must be between 2 and 80 characters."}), 400
    store = get_store()
    try:
        market_id = _market_id(store, data.get("market_id"))
        user_id = _insert_user(store, username, password, "business")
        profile_id = store.next_id("business_profiles")
        store.db.business_profiles.insert_one({
            "_id": profile_id,
            "user_id": user_id,
            "business_name": business_name.strip(),
            "market_id": market_id,
            "street_id": None,
            "plan": "Basic",
            "upload_limit": 20,
            "storage_limit_bytes": PLAN_STORAGE_LIMITS["Basic"],
            "storage_used_bytes": 0,
            "product_count": 0,
            "is_active": True,
            "suspended": False,
            "location": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except DuplicateKeyError:
        return jsonify({"error": "That username is already in use."}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except PyMongoError:
        app.logger.exception("Unable to create business profile")
        return jsonify({"error": "The shop account could not be created."}), 500
    token, view = _issue_session(user_id)
    response = jsonify({"user": view})
    response.status_code = 201
    return _set_session_cookie(response, token, SESSION_HOURS * 3600)


@app.post("/api/auth/logout")
def logout():
    token = request.cookies.get("digibioth_session")
    if token:
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        get_store().db.sessions.delete_one({"_id": token_hash})
    response = jsonify({"ok": True})
    return _set_session_cookie(response, "", 0)


@app.post("/api/auth/password")
def change_password():
    user = _current_user()
    if user is None:
        return _auth_error(401, "Sign in before changing the password.")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    current_password = data.get("current_password")
    new_password = data.get("new_password")
    if not isinstance(current_password, str) or not isinstance(new_password, str):
        return jsonify({"error": "Enter your current and new passwords."}), 400
    if not 12 <= len(new_password) <= 256:
        return jsonify({"error": "New password must contain 12 to 256 characters."}), 400
    store = get_store()
    stored = store.db.users.find_one({"_id": user["id"]})
    if not verify_password(current_password, stored["password_salt"], stored["password_hash"]):
        return jsonify({"error": "Current password is incorrect."}), 400
    if hmac.compare_digest(current_password, new_password):
        return jsonify({"error": "Choose a new password different from the current one."}), 400
    salt, password_hash = hash_password(new_password)
    store.db.users.update_one(
        {"_id": user["id"]},
        {"$set": {
            "password_salt": salt,
            "password_hash": password_hash,
            "must_change_password": False,
        }},
    )
    store.db.sessions.delete_many({"user_id": user["id"]})
    token, updated_user = _issue_session(user["id"])
    response = jsonify({"user": updated_user})
    return _set_session_cookie(response, token, SESSION_HOURS * 3600)


@app.post("/api/profile/market")
def connect_profile_to_market():
    user, error = _authenticated_user("business")
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    store = get_store()
    try:
        market_id = _market_id(store, data.get("market_id"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    store.db.business_profiles.update_one(
        {"user_id": user["id"]},
        {"$set": {"market_id": market_id, "street_id": None}},
    )
    return jsonify({"user": _user_view(store, user["id"])})


def _admin_user():
    return _authenticated_user("admin")


@app.get("/api/admin/summary")
def admin_summary():
    user, error = _admin_user()
    if error:
        return error
    store = get_store()
    profiles = list(store.db.business_profiles.find())
    return jsonify({
        "businesses": len(profiles),
        "active": sum(
            bool(profile.get("is_active", True)) and not profile.get("suspended", False)
            for profile in profiles
        ),
        "suspended": sum(bool(profile.get("suspended", False)) for profile in profiles),
        "products": store.db.products.count_documents({"profile_id": {"$ne": None}}),
        "markets": store.db.markets.count_documents({"is_active": True}),
        "streets": store.db.streets.count_documents({}),
    })


@app.get("/api/admin/markets")
def admin_markets():
    user, error = _admin_user()
    if error:
        return error
    store = get_store()
    result = []
    for market in store.db.markets.find().sort("name_key", 1):
        result.append({
            "id": market["_id"],
            "name": market["name"],
            "is_active": market.get("is_active", True),
            "street_count": store.db.streets.count_documents({"market_id": market["_id"]}),
            "business_count": store.db.business_profiles.count_documents(
                {"market_id": market["_id"]}
            ),
        })
    return jsonify(result)


@app.get("/api/admin/streets")
def admin_streets():
    user, error = _admin_user()
    if error:
        return error
    store = get_store()
    result = []
    for street in store.db.streets.find().sort([("market_id", 1), ("name_key", 1)]):
        market = store.db.markets.find_one({"_id": street["market_id"]})
        result.append({
            "id": street["_id"],
            "name": street["name"],
            "market_id": street["market_id"],
            "market_name": market["name"] if market else "",
            "business_count": store.db.business_profiles.count_documents(
                {"street_id": street["_id"]}
            ),
        })
    return jsonify(result)


@app.get("/api/admin/profiles")
def admin_profiles():
    user, error = _admin_user()
    if error:
        return error
    store = get_store()
    result = []
    for profile in store.db.business_profiles.find().sort("_id", -1):
        account = store.db.users.find_one({"_id": profile["user_id"]})
        market = (
            store.db.markets.find_one({"_id": profile.get("market_id")})
            if profile.get("market_id") is not None
            else None
        )
        street = (
            store.db.streets.find_one({"_id": profile.get("street_id")})
            if profile.get("street_id") is not None
            else None
        )
        result.append({
            "id": profile["_id"],
            "business_name": profile["business_name"],
            "market_id": profile.get("market_id"),
            "street_id": profile.get("street_id"),
            "plan": profile.get("plan", "Basic"),
            "storage_limit_bytes": profile.get(
                "storage_limit_bytes", PLAN_STORAGE_LIMITS["Basic"]
            ),
            "storage_used_bytes": profile.get("storage_used_bytes", 0),
            "profile_active": bool(profile.get("is_active", True)),
            "suspended": bool(profile.get("suspended", False)),
            "created_at": profile.get("created_at"),
            "user_id": profile["user_id"],
            "username": account["username"] if account else "",
            "account_active": bool(account and account.get("is_active", True)),
            "market_name": market["name"] if market else None,
            "street_name": street["name"] if street else None,
            "product_count": profile.get("product_count", 0),
            "location": _profile_location(store, profile),
        })
    return jsonify(result)


@app.post("/api/admin/markets")
def create_market():
    user, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    name = data.get("name") if isinstance(data, dict) else None
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 80:
        return jsonify({"error": "Market name must be between 2 and 80 characters."}), 400
    name = name.strip()
    store = get_store()
    market_id = store.next_id("markets")
    try:
        store.db.markets.insert_one({
            "_id": market_id,
            "name": name,
            "name_key": name.casefold(),
            "is_active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except DuplicateKeyError:
        return jsonify({"error": "A market with that name already exists."}), 409
    return jsonify({"id": market_id, "name": name}), 201


@app.post("/api/admin/streets")
def create_street():
    user, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    name = data.get("name")
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 80:
        return jsonify({"error": "Street name must be between 2 and 80 characters."}), 400
    store = get_store()
    try:
        market_id = _market_id(store, data.get("market_id"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if market_id is None:
        return jsonify({"error": "Choose the market this street belongs to."}), 400
    name = name.strip()
    street_id = store.next_id("streets")
    try:
        store.db.streets.insert_one({
            "_id": street_id,
            "name": name,
            "name_key": name.casefold(),
            "market_id": market_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except DuplicateKeyError:
        return jsonify({"error": "That street already exists in this market."}), 409
    market = store.db.markets.find_one({"_id": market_id})
    return jsonify({
        "id": street_id,
        "name": name,
        "market_id": market_id,
        "market_name": market["name"],
        "business_count": 0,
    }), 201


@app.post("/api/products")
def create_product():
    user, error = _authenticated_user("business")
    if error:
        return error
    fields, error = _parse_image_uploads()
    if error:
        return error
    name, category, price, images = fields
    requested_bytes = sum(len(image_bytes) for image_bytes, _ in images)
    store = get_store()
    profile = store.db.business_profiles.find_one({"user_id": user["id"]})
    if profile is None:
        return jsonify({"error": "No business profile is connected to this account."}), 403
    if not profile.get("is_active", True) or profile.get("suspended", False):
        return jsonify({"error": "This business profile is inactive or suspended."}), 403
    profile_before = store.db.business_profiles.find_one_and_update(
        {
            "_id": profile["_id"],
            "is_active": True,
            "suspended": False,
            "$expr": {
                "$lte": [
                    {
                        "$add": [
                            {"$ifNull": ["$storage_used_bytes", 0]},
                            requested_bytes,
                        ]
                    },
                    "$storage_limit_bytes",
                ]
            },
        },
        {"$inc": {"storage_used_bytes": requested_bytes, "product_count": 1}},
        return_document=ReturnDocument.BEFORE,
    )
    if profile_before is None:
        profile = store.db.business_profiles.find_one({"_id": profile["_id"]})
        used_bytes = profile.get("storage_used_bytes", 0)
        limit_bytes = profile.get(
            "storage_limit_bytes", PLAN_STORAGE_LIMITS["Basic"]
        )
        return jsonify({
            "error": "Your photo storage is full. Ask the administrator to upgrade your plan.",
            "code": "storage_limit_reached",
            "used_bytes": used_bytes,
            "limit_bytes": limit_bytes,
            "requested_bytes": requested_bytes,
        }), 403

    product_id = store.next_id("products")
    product = {
        "_id": product_id,
        "name": name,
        "shop_name": profile["business_name"],
        "category": category,
        "price": price,
        "market": "",
        "profile_id": profile["_id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    image_documents = [
        {
            "_id": f"{product_id}:{image_order}",
            "product_id": product_id,
            "image_order": image_order,
            "image_blob": image_bytes,
            "image_mime": image_mime,
        }
        for image_order, (image_bytes, image_mime) in enumerate(images)
    ]
    try:
        store.db.products.insert_one(product)
        store.db.product_images.insert_many(image_documents)
    except PyMongoError:
        store.db.product_images.delete_many({"product_id": product_id})
        store.db.products.delete_one({"_id": product_id})
        store.db.business_profiles.update_one(
            {"_id": profile["_id"]},
            {"$inc": {"storage_used_bytes": -requested_bytes, "product_count": -1}},
        )
        app.logger.exception("Database error while saving a product")
        return jsonify({"error": "The product could not be saved to the database."}), 500
    result = _product_view(store, product)
    result["storage_used_bytes"] = profile_before.get("storage_used_bytes", 0) + requested_bytes
    return jsonify(result), 201


@app.post("/api/admin/profiles/<int:profile_id>")
def update_profile(profile_id):
    user, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    plan = data.get("plan")
    if not isinstance(plan, str) or plan not in PLAN_STORAGE_LIMITS:
        return jsonify({"error": "Choose Basic, Pro, or Business."}), 400
    bool_fields = ("profile_active", "suspended", "account_active")
    if any(not isinstance(data.get(field), bool) for field in bool_fields):
        return jsonify({"error": "Set profile, suspension, and account states explicitly."}), 400
    store = get_store()
    try:
        market_id = _market_id(store, data.get("market_id"))
        street_id = _street_id(store, data.get("street_id"), market_id)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    profile = store.db.business_profiles.find_one({"_id": profile_id})
    if profile is None:
        return jsonify({"error": "Business profile not found."}), 404
    store.db.business_profiles.update_one(
        {"_id": profile_id},
        {"$set": {
            "plan": plan,
            "storage_limit_bytes": PLAN_STORAGE_LIMITS[plan],
            "is_active": data["profile_active"],
            "suspended": data["suspended"],
            "market_id": market_id,
            "street_id": street_id,
        }},
    )
    store.db.users.update_one(
        {"_id": profile["user_id"]},
        {"$set": {"is_active": data["account_active"]}},
    )
    return jsonify({"ok": True})


@app.post("/api/admin/profiles/bulk-plan")
def update_profiles_plan():
    user, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    plan = data.get("plan")
    if not isinstance(plan, str) or plan not in PLAN_STORAGE_LIMITS:
        return jsonify({"error": "Choose Basic, Pro, or Business."}), 400
    profile_ids = data.get("profile_ids")
    if (
        not isinstance(profile_ids, list)
        or not profile_ids
        or len(profile_ids) > 1000
        or any(
            isinstance(profile_id, bool)
            or not isinstance(profile_id, int)
            or profile_id <= 0
            for profile_id in profile_ids
        )
    ):
        return jsonify({"error": "Select between 1 and 1000 valid business profiles."}), 400
    if len(set(profile_ids)) != len(profile_ids):
        return jsonify({"error": "A business profile can only be selected once."}), 400
    store = get_store()
    matched = store.db.business_profiles.count_documents({"_id": {"$in": profile_ids}})
    if matched != len(profile_ids):
        return jsonify({"error": "One or more selected business profiles no longer exist."}), 404
    store.db.business_profiles.update_many(
        {"_id": {"$in": profile_ids}},
        {"$set": {
            "plan": plan,
            "storage_limit_bytes": PLAN_STORAGE_LIMITS[plan],
        }},
    )
    return jsonify({"ok": True, "updated": len(profile_ids), "plan": plan})


GEOCODER = None


def _nominatim_town(store, latitude, longitude):
    endpoint = os.environ.get(
        "GEOCODER_ENDPOINT", "https://nominatim.openstreetmap.org/reverse"
    )
    cache_id = f"{latitude:.4f},{longitude:.4f}"
    cache = store.db.geocode_cache.find_one(
        {"_id": cache_id, "expires_at": {"$gt": datetime.now(timezone.utc)}}
    )
    if cache:
        return cache["town"], cache["display_name"]
    if GEOCODER is not None:
        town, display_name = GEOCODER(latitude, longitude)
    else:
        if "nominatim.openstreetmap.org" in endpoint:
            now = datetime.now(timezone.utc)
            rate_id = "nominatim-rate-limit"
            try:
                store.db.geocode_cache.update_one(
                    {"_id": rate_id},
                    {"$setOnInsert": {"next_allowed_at": now - timedelta(seconds=1)}},
                    upsert=True,
                )
            except DuplicateKeyError:
                pass
            slot = store.db.geocode_cache.find_one_and_update(
                {"_id": rate_id, "next_allowed_at": {"$lte": now}},
                {"$set": {"next_allowed_at": now + timedelta(seconds=1)}},
                return_document=ReturnDocument.BEFORE,
            )
            if slot is None:
                raise TimeoutError("Please wait a moment before requesting another town lookup.")
        query = urlencode({
            "format": "jsonv2",
            "lat": f"{latitude:.6f}",
            "lon": f"{longitude:.6f}",
            "zoom": "10",
            "addressdetails": "1",
        })
        request_url = f"{endpoint}?{query}"
        http_request = Request(
            request_url,
            headers={
                "Accept": "application/json",
                "User-Agent": os.environ.get(
                    "GEOCODER_USER_AGENT",
                    "DIGIBAYELSA/1.0 (shop owner location lookup)",
                ),
            },
        )
        try:
            with urlopen(http_request, timeout=6) as response:
                result = json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
            raise RuntimeError("The town lookup service is unavailable. Try again later.") from error
        address = result.get("address", {})
        town = (
            address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("municipality")
        )
        display_name = result.get("display_name", town or "")
    if not isinstance(town, str) or not town.strip():
        raise LookupError("A town could not be identified for this location.")
    town = town.strip()
    display_name = display_name.strip() if isinstance(display_name, str) else town
    store.db.geocode_cache.replace_one(
        {"_id": cache_id},
        {
            "_id": cache_id,
            "town": town,
            "display_name": display_name,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=30),
        },
        upsert=True,
    )
    return town, display_name


@app.post("/api/profile/location")
def pin_shop_location():
    user, error = _authenticated_user("business")
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get("consent") is not True:
        return jsonify({"error": "Consent is required before requesting a town lookup."}), 400
    latitude = data.get("latitude")
    longitude = data.get("longitude")
    if (
        isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
        or not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return jsonify({"error": "Enter valid GPS coordinates."}), 400
    store = get_store()
    profile = store.db.business_profiles.find_one({"user_id": user["id"]})
    if profile is None:
        return jsonify({"error": "No business profile is connected to this account."}), 403
    try:
        town, display_name = _nominatim_town(store, latitude, longitude)
    except TimeoutError as error:
        return jsonify({"error": str(error)}), 429, {"Retry-After": "1"}
    except LookupError as error:
        return jsonify({"error": str(error)}), 422
    except RuntimeError as error:
        return jsonify({"error": str(error)}), 502
    location = {
        "latitude": round(float(latitude), 6),
        "longitude": round(float(longitude), 6),
        "town": town,
        "display_name": display_name,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    store.db.business_profiles.update_one(
        {"_id": profile["_id"]},
        {"$set": {"location": location}},
    )
    return jsonify({"user": _user_view(store, user["id"])})


@app.delete("/api/profile/location")
def clear_shop_location():
    user, error = _authenticated_user("business")
    if error:
        return error
    store = get_store()
    profile = store.db.business_profiles.find_one({"user_id": user["id"]})
    if profile is None:
        return jsonify({"error": "No business profile is connected to this account."}), 403
    store.db.business_profiles.update_one(
        {"_id": profile["_id"]}, {"$set": {"location": None}}
    )
    return jsonify({"user": _user_view(store, user["id"])})


EXPORT_COLLECTIONS = (
    "markets",
    "streets",
    "users",
    "business_profiles",
    "products",
    "product_images",
)


def _export_document(document):
    result = dict(document)
    result["id"] = result.pop("_id")
    if "password_salt" in result or "password_hash" in result:
        result.pop("password_salt", None)
        result.pop("password_hash", None)
    if "image_blob" in result:
        result["image_blob_base64"] = base64.b64encode(
            bytes(result.pop("image_blob"))
        ).decode("ascii")
    return result


def _export_records(store):
    exported = {}
    for collection_name in EXPORT_COLLECTIONS:
        records = []
        for document in store.db[collection_name].find().sort("_id", 1):
            if collection_name == "users":
                document = {
                    key: value
                    for key, value in document.items()
                    if key not in {"password_salt", "password_hash"}
                }
            records.append(_export_document(document))
        exported[collection_name] = records
    return exported


def _csv_archive(exported):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for collection_name, records in exported.items():
            csv_output = io.StringIO(newline="")
            if records:
                fields = sorted({key for record in records for key in record})
                writer = csv.DictWriter(csv_output, fieldnames=fields)
                writer.writeheader()
                for record in records:
                    writer.writerow({
                        key: json.dumps(value, separators=(",", ":"), ensure_ascii=False)
                        if isinstance(value, (dict, list))
                        else value
                        for key, value in record.items()
                    })
            archive.writestr(
                f"{collection_name}.csv",
                csv_output.getvalue().encode("utf-8"),
            )
    return output.getvalue()


def _postgres_dump(exported):
    statements = [
        "CREATE TABLE IF NOT EXISTS digibayelsa_export (",
        "  collection_name TEXT NOT NULL,",
        "  document_id TEXT NOT NULL,",
        "  document JSONB NOT NULL,",
        "  PRIMARY KEY (collection_name, document_id)",
        ");",
    ]
    for collection_name, records in exported.items():
        for record in records:
            document_id = str(record["id"])
            document_json = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
            escaped_collection = collection_name.replace("'", "''")
            escaped_id = document_id.replace("'", "''")
            escaped_json = document_json.replace("'", "''")
            statements.append(
                "INSERT INTO digibayelsa_export "
                "(collection_name, document_id, document) VALUES "
                f"('{escaped_collection}', '{escaped_id}', '{escaped_json}'::jsonb);"
            )
    return ("\n".join(statements) + "\n").encode("utf-8")


@app.get("/api/admin/export")
def export_database():
    user, error = _admin_user()
    if error:
        return error
    format_name = request.args.get("format", "").lower()
    if format_name not in {"csv", "json", "postgresql"}:
        return jsonify({"error": "Choose csv, json, or postgresql export."}), 400
    exported = _export_records(get_store())
    if format_name == "csv":
        payload = _csv_archive(exported)
        mime_type = "application/zip"
        suffix = "csv.zip"
    elif format_name == "postgresql":
        payload = _postgres_dump(exported)
        mime_type = "application/sql"
        suffix = "postgresql.sql"
    else:
        payload = json.dumps(exported, ensure_ascii=False).encode("utf-8")
        mime_type = "application/json"
        suffix = "json"
    response = send_file(
        io.BytesIO(payload),
        mimetype=mime_type,
        as_attachment=True,
        download_name=f"digibayelsa-export-{datetime.now(timezone.utc):%Y%m%d}.{suffix}",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/admin/reset")
def reset_application_data():
    user, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get("confirmation") != "RESET DIGIBAYELSA":
        return jsonify({
            "error": "Type RESET DIGIBAYELSA exactly to confirm the full data reset."
        }), 400
    store = get_store()
    admin_users = list(store.db.users.find({"role": "admin"}, {"_id": 1}))
    admin_ids = [admin["_id"] for admin in admin_users]
    removed = {
        "markets": store.db.markets.count_documents({}),
        "streets": store.db.streets.count_documents({}),
        "business_profiles": store.db.business_profiles.count_documents({}),
        "business_accounts": store.db.users.count_documents({"role": "business"}),
        "products": store.db.products.count_documents({}),
        "product_images": store.db.product_images.count_documents({}),
    }
    store.db.product_images.delete_many({})
    store.db.products.delete_many({})
    store.db.business_profiles.delete_many({})
    store.db.streets.delete_many({})
    store.db.markets.delete_many({})
    store.db.users.delete_many({"role": "business"})
    store.db.sessions.delete_many({"user_id": {"$nin": admin_ids}})
    store.db.geocode_cache.delete_many({})
    if admin_ids:
        store.db.counters.update_one(
            {"_id": "users"},
            {"$set": {"value": max(admin_ids)}},
            upsert=True,
        )
    for collection_name in ("markets", "streets", "business_profiles", "products"):
        store.db.counters.delete_one({"_id": collection_name})
    return jsonify({"ok": True, "deleted": removed, "preserved_admins": len(admin_ids)})
