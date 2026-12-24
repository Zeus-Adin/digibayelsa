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
import smtplib
import zipfile
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from mongo_store import MongoStore, classify_database_error, mongodb_uri_configured


ROOT = Path(__file__).resolve().parent
MEGABYTE = 1024 * 1024
MAX_IMAGE_SIZE = 8 * MEGABYTE
MAX_PRODUCT_IMAGES = 3
MAX_REQUEST_SIZE = MAX_IMAGE_SIZE * MAX_PRODUCT_IMAGES + 64 * 1024
SESSION_HOURS = 12
PASSWORD_ITERATIONS = 310_000
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
DIRECTORY_TYPES = ("shop", "hotel", "fast_food", "school")
DIRECTORY_LABELS = {
    "shop": "Shop",
    "hotel": "Hotel",
    "fast_food": "Fast food",
    "school": "School",
}
DIRECTORY_CATEGORIES = {
    "shop": {"Fresh food", "Home & living", "Fashion", "Food & drink", "Services"},
    "hotel": {"Rooms", "Dining", "Events", "Services"},
    "fast_food": {"Meals", "Drinks", "Combos", "Sides"},
    "school": {"Programmes", "Facilities", "Activities", "Admissions"},
}
ALLOWED_CATEGORIES = set().union(*DIRECTORY_CATEGORIES.values())
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_PATTERN = re.compile(r"^(?:\+?234|0)[789][01]\d{8}$")
CONFIRMATION_HOURS = 48
PLAN_STORAGE_LIMITS = {
    "Basic": 5 * MEGABYTE,
    "Pro": 20 * MEGABYTE,
    "Business": 100 * MEGABYTE,
}
ADVERT_BILLING_PERIODS = {"daily", "weekly"}
MAX_ADVERT_DAILY_UNITS = 31
MAX_ADVERT_WEEKLY_UNITS = 12
DEFAULT_MARKETS = ("Swali Markets", "Kpansia Market", "Tombia Market")
STATIC_FILES = {
    "admin-accounts.html",
    "admin-accounts.js",
    "admin.css",
    "admin.html",
    "admin.js",
    "app.js",
    "dashboard.css",
    "dashboard.html",
    "dashboard.js",
    "index.html",
    "styles.css",
}
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
MAIL_SENDER = None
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
    if _initialized and _store is not None:
        return None
    if _store is None:
        _store = MongoStore()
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
            "directory": profile_doc.get("directory", "shop"),
            "phone": profile_doc.get("phone") or user.get("phone"),
            "email": profile_doc.get("email") or user.get("email"),
            "email_verified": bool(user.get("email_verified", False)),
            "verified": bool(profile_doc.get("verified", False) or user.get("email_verified", False)),
            "approved": _account_approved(user),
        }
    return {
        "id": user["_id"],
        "username": user["username"],
        "role": user["role"],
        "must_change_password": bool(user.get("must_change_password", False)),
        "active": bool(user.get("is_active", True)),
        "email": user.get("email"),
        "phone": user.get("phone"),
        "email_verified": bool(user.get("email_verified", False)),
        "approved": _account_approved(user),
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


def _normalize_phone(value):
    if not isinstance(value, str):
        return None
    digits = re.sub(r"[^\d+]", "", value.strip())
    if digits.startswith("234") and not digits.startswith("+"):
        digits = f"+{digits}"
    if PHONE_PATTERN.fullmatch(digits):
        if digits.startswith("0"):
            return f"+234{digits[1:]}"
        if digits.startswith("234"):
            return f"+{digits}"
        return digits
    return None


def _normalize_email(value):
    if not isinstance(value, str):
        return None
    email = value.strip().casefold()
    if not EMAIL_PATTERN.fullmatch(email) or len(email) > 120:
        return None
    return email


def _directory_type(value):
    if value in (None, ""):
        return "shop"
    if isinstance(value, str) and value in DIRECTORY_TYPES:
        return value
    raise ValueError("Choose shop, hotel, fast food, or school.")


def _public_base_url():
    configured = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    return request.host_url.rstrip("/")


def _issue_email_confirmation(store, user_id):
    token = secrets.token_urlsafe(32)
    store.db.users.update_one(
        {"_id": user_id},
        {"$set": {
            "email_confirm_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "email_confirm_expires": datetime.now(timezone.utc) + timedelta(hours=CONFIRMATION_HOURS),
        }},
    )
    return token


def _send_confirmation_email(email, business_name, confirm_url):
    subject = "Confirm your DigiBayelsa profile"
    body = (
        f"Hello {business_name},\n\n"
        "Confirm this email address to finish setting up your DigiBayelsa profile.\n"
        f"{confirm_url}\n\n"
        "If the phone number or email is incorrect, the profile can be suspended "
        "after an administrator review.\n"
    )
    if MAIL_SENDER is not None:
        MAIL_SENDER(email, subject, body)
        return True
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    from_email = os.environ.get("MAIL_FROM", "DigiBayelsa <noreply@digibayelsa.local>").strip()
    if api_key:
        payload = json.dumps({
            "from": from_email,
            "to": [email],
            "subject": subject,
            "text": body,
        }).encode("utf-8")
        http_request = Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(http_request, timeout=10) as response:
            response.read()
        return True
    host = os.environ.get("SMTP_HOST", "").strip()
    if host:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = from_email
        message["To"] = email
        message.set_content(body)
        port = int(os.environ.get("SMTP_PORT", "587"))
        username = os.environ.get("SMTP_USERNAME", "")
        password = os.environ.get("SMTP_PASSWORD", "")
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.starttls()
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
        return True
    app.logger.info("Confirmation email queued for %s: %s", email, confirm_url)
    return False


def _insert_user(store, username, password, role, must_change_password=False, extra=None):
    salt, password_hash = hash_password(password)
    user_id = store.next_id("users")
    document = {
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
    if extra:
        document.update(extra)
    store.db.users.insert_one(document)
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


def _product_view(store, product, public=True):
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
        (public and not _public_account_visible(profile, user))
        or (
            not public
            and (
                user is None
                or not profile.get("is_active", True)
                or profile.get("suspended", False)
                or not user.get("is_active", True)
            )
        )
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
        "directory": profile.get("directory", "shop") if profile else "shop",
        "profile_id": profile["_id"] if profile else None,
        "phone": (profile.get("phone") if profile else None) or "",
        "verified": bool(profile.get("verified", False)) if profile else False,
    }


def _account_approved(user):
    if user is None:
        return False
    if user.get("role") == "admin":
        return True
    if "approved" not in user:
        return True
    return bool(user.get("approved"))


def _public_account_visible(profile, user):
    return (
        profile is not None
        and user is not None
        and profile.get("is_active", True)
        and not profile.get("suspended", False)
        and user.get("is_active", True)
        and _account_approved(user)
    )


def _profile_directory(profile):
    return profile.get("directory", "shop") if profile else "shop"


def _directory_profile_view(store, profile):
    user = store.db.users.find_one({"_id": profile["user_id"]})
    if not _public_account_visible(profile, user):
        return None
    products = []
    for product in store.db.products.find({"profile_id": profile["_id"]}).sort("_id", -1):
        item = _product_view(store, product)
        if item is not None:
            products.append(item)
    location = profile.get("location") or {}
    cover = products[0]["image"] if products else None
    return {
        "id": profile["_id"],
        "business_name": profile["business_name"],
        "directory": _profile_directory(profile),
        "phone": profile.get("phone") or user.get("phone") or "",
        "town": location.get("town", ""),
        "verified": bool(profile.get("verified", False) or user.get("email_verified", False)),
        "product_count": len(products),
        "cover": cover,
        "products": products,
    }


def _parse_image_uploads(allowed_categories=None, allow_zero_price=False, require_images=True):
    fields = request.form
    name = fields.get("productName", "").strip()
    category = fields.get("productCategory", "")
    allowed_categories = allowed_categories or ALLOWED_CATEGORIES
    try:
        price = int(fields.get("productPrice", ""))
    except ValueError:
        return None, (jsonify({"error": "Enter a valid whole-number price."}), 400)
    min_price = 0 if allow_zero_price else 1
    if (
        not name
        or len(name) > 120
        or category not in allowed_categories
        or not min_price <= price <= 1_000_000_000_000
    ):
        return None, (
            jsonify({"error": "Enter a product name, supported category, and positive whole-number price."}),
            400,
        )
    images = [
        uploaded
        for uploaded in request.files.getlist("productImage")
        if uploaded is not None and uploaded.filename
    ]
    if require_images and not 1 <= len(images) <= MAX_PRODUCT_IMAGES:
        return None, (jsonify({"error": "Choose between 1 and 3 product photos."}), 400)
    if not require_images and len(images) > MAX_PRODUCT_IMAGES:
        return None, (jsonify({"error": "Choose between 1 and 3 product photos."}), 400)
    if not images:
        return (name, category, price, None), None
    parsed_images = []
    for uploaded in images:
        image_bytes = uploaded.read(MAX_IMAGE_SIZE + 1)
        image_mime = uploaded.mimetype
        if image_mime not in ALLOWED_IMAGE_TYPES:
            return None, (jsonify({"error": "Choose PNG, JPEG, or WebP product photos."}), 415)
        if not image_bytes or len(image_bytes) > MAX_IMAGE_SIZE:
            return None, (jsonify({"error": "Product photos must be 8 MB or smaller each."}), 413)
        valid_signature = _valid_image_signature(image_bytes, image_mime)
        if not valid_signature:
            return None, (jsonify({"error": "A selected file does not match its image format."}), 415)
        parsed_images.append((image_bytes, image_mime))
    return (name, category, price, parsed_images), None


def _business_profile_or_error():
    user, error = _authenticated_user("business")
    if error:
        return None, None, error
    store = get_store()
    profile = store.db.business_profiles.find_one({"user_id": user["id"]})
    if profile is None:
        return None, None, (jsonify({"error": "No business profile is connected to this account."}), 403)
    if not profile.get("is_active", True) or profile.get("suspended", False):
        return None, None, (jsonify({"error": "This business profile is inactive or suspended."}), 403)
    return user, profile, None


def _owned_product(store, profile, product_id):
    product = store.db.products.find_one({"_id": product_id, "profile_id": profile["_id"]})
    if product is None:
        return None, (jsonify({"error": "That listing is not on your profile."}), 404)
    return product, None


def _product_image_bytes(store, product_id):
    total = 0
    for image in store.db.product_images.find({"product_id": product_id}):
        blob = image.get("image_blob") or b""
        total += len(bytes(blob))
    return total


def _storage_limit_response(profile, requested_bytes):
    used_bytes = profile.get("storage_used_bytes", 0)
    limit_bytes = profile.get("storage_limit_bytes", PLAN_STORAGE_LIMITS["Basic"])
    return jsonify({
        "error": "Your photo storage is full. Ask the administrator to upgrade your plan.",
        "code": "storage_limit_reached",
        "used_bytes": used_bytes,
        "limit_bytes": limit_bytes,
        "requested_bytes": requested_bytes,
    }), 403


def _replace_product_images(store, product_id, images):
    store.db.product_images.delete_many({"product_id": product_id})
    if not images:
        return
    store.db.product_images.insert_many([
        {
            "_id": f"{product_id}:{image_order}",
            "product_id": product_id,
            "image_order": image_order,
            "image_blob": image_bytes,
            "image_mime": image_mime,
        }
        for image_order, (image_bytes, image_mime) in enumerate(images)
    ])


def _valid_image_signature(image_bytes, image_mime):
    return (
        image_mime == "image/png" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        or image_mime == "image/jpeg" and image_bytes.startswith(b"\xff\xd8\xff")
        or image_mime == "image/webp"
        and image_bytes.startswith(b"RIFF")
        and image_bytes[8:12] == b"WEBP"
    )


def _parse_advert_image():
    uploaded = request.files.get("bannerImage")
    if uploaded is None:
        return None, (jsonify({"error": "Choose a banner image for this advert."}), 400)
    image_bytes = uploaded.read(MAX_IMAGE_SIZE + 1)
    image_mime = uploaded.mimetype
    if image_mime not in ALLOWED_IMAGE_TYPES:
        return None, (jsonify({"error": "Choose a PNG, JPEG, or WebP banner image."}), 415)
    if not image_bytes or len(image_bytes) > MAX_IMAGE_SIZE:
        return None, (jsonify({"error": "Banner images must be 8 MB or smaller."}), 413)
    if not _valid_image_signature(image_bytes, image_mime):
        return None, (jsonify({"error": "The banner file does not match its image format."}), 415)
    return (image_bytes, image_mime), None


def _parse_advert_datetime(value, fallback):
    if value in (None, ""):
        return fallback, None
    if not isinstance(value, str):
        return None, "Enter a valid advert start time."
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, "Enter a valid advert start time."
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc), None


def _advert_status(advert, now=None):
    now = now or datetime.now(timezone.utc)
    starts_at = datetime.fromisoformat(advert["starts_at"])
    ends_at = datetime.fromisoformat(advert["ends_at"])
    if not advert.get("is_active", True):
        return "paused"
    if now < starts_at:
        return "scheduled"
    if now >= ends_at:
        return "expired"
    return "live"


def _advert_view(advert, admin=False):
    view = {
        "id": advert["_id"],
        "business_name": advert["business_name"],
        "caption": advert["caption"],
        "image": f"/api/adverts/{advert['_id']}/image",
        "starts_at": advert["starts_at"],
        "ends_at": advert["ends_at"],
    }
    if admin:
        view.update({
            "billing_period": advert["billing_period"],
            "duration_units": advert["duration_units"],
            "amount_paid": advert.get("amount_paid"),
            "is_active": bool(advert.get("is_active", True)),
            "status": _advert_status(advert),
            "created_at": advert.get("created_at"),
        })
    return view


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


def _database_unavailable_response(error):
    app.logger.exception("MongoDB is unavailable")
    reason = classify_database_error(error)
    if not mongodb_uri_configured() and _store is None:
        reason = "missing_uri"
    return jsonify({
        "error": "The marketplace database is unavailable. Please try again shortly.",
        "code": "database_unavailable",
        "reason": reason,
    }), 503


@app.before_request
def ensure_database_for_api():
    if not request.path.startswith("/api/") or request.path == "/api/health":
        return None
    if request.path == "/api/auth/me" and not request.cookies.get("digibioth_session"):
        return None
    try:
        get_store()
    except (PyMongoError, RuntimeError) as error:
        return _database_unavailable_response(error)
    return None


@app.errorhandler(PyMongoError)
def handle_database_error(error):
    return _database_unavailable_response(error)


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
    payload = {
        "status": "unavailable",
        "database": "mongodb",
        "mongodb_uri_configured": mongodb_uri_configured() or _store is not None,
    }
    try:
        get_store().ping()
    except (PyMongoError, RuntimeError) as error:
        app.logger.exception("MongoDB health check failed")
        payload["reason"] = classify_database_error(error)
        if not mongodb_uri_configured() and _store is None:
            payload["reason"] = "missing_uri"
        return jsonify(payload), 503
    payload["status"] = "ok"
    return jsonify(payload)


@app.get("/api/markets")
def public_markets():
    markets = get_store().db.markets.find({"is_active": True}).sort("name_key", 1)
    return jsonify([{"id": item["_id"], "name": item["name"]} for item in markets])


@app.get("/api/adverts")
def public_adverts():
    now = datetime.now(timezone.utc).isoformat()
    adverts = get_store().db.adverts.find({
        "is_active": True,
        "starts_at": {"$lte": now},
        "ends_at": {"$gt": now},
    }).sort("starts_at", 1)
    return jsonify([_advert_view(advert) for advert in adverts])


@app.get("/api/adverts/<int:advert_id>/image")
def advert_image(advert_id):
    advert = get_store().db.adverts.find_one({"_id": advert_id})
    if advert is None or not advert.get("image_blob"):
        return jsonify({"error": "Advert image not found."}), 404
    response = Response(advert["image_blob"], mimetype=advert["image_mime"])
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/api/products")
def public_products():
    store = get_store()
    products = []
    for product in store.db.products.find().sort("_id", -1):
        item = _product_view(store, product)
        if item is not None and item.get("directory", "shop") == "shop":
            products.append(item)
    return jsonify(products)


@app.get("/api/directory/<directory>")
def public_directory(directory):
    if directory not in {"hotel", "fast_food", "school"}:
        return jsonify({"error": "Choose hotels, fast food, or schools."}), 404
    store = get_store()
    listings = []
    query = {"directory": directory}
    for profile in store.db.business_profiles.find(query).sort("_id", -1):
        item = _directory_profile_view(store, profile)
        if item is not None:
            listings.append(item)
    return jsonify(listings)


@app.get("/api/directory/<directory>/<int:profile_id>")
def public_directory_profile(directory, profile_id):
    if directory not in {"hotel", "fast_food", "school"}:
        return jsonify({"error": "Choose hotels, fast food, or schools."}), 404
    store = get_store()
    profile = store.db.business_profiles.find_one({"_id": profile_id, "directory": directory})
    if profile is None:
        return jsonify({"error": "That listing is not available."}), 404
    item = _directory_profile_view(store, profile)
    if item is None:
        return jsonify({"error": "That listing is not available."}), 404
    return jsonify(item)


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
        return jsonify({"error": "Enter a name between 2 and 80 characters."}), 400
    email = _normalize_email(data.get("email"))
    phone = _normalize_phone(data.get("phone"))
    if email is None:
        return jsonify({"error": "Enter a working email address for confirmation."}), 400
    if phone is None:
        return jsonify({"error": "Enter a working Nigerian phone number, such as 08062761608."}), 400
    store = get_store()
    try:
        directory = _directory_type(data.get("directory"))
        market_id = _market_id(store, data.get("market_id")) if directory == "shop" else None
        if store.db.users.find_one({"email_key": email}):
            return jsonify({"error": "That email is already in use."}), 409
        if store.db.users.find_one({"phone_key": phone}):
            return jsonify({"error": "That phone number is already in use."}), 409
        user_id = _insert_user(
            store,
            username,
            password,
            "business",
            extra={
                "email": email,
                "email_key": email,
                "phone": phone,
                "phone_key": phone,
                "email_verified": False,
                "approved": False,
            },
        )
        profile_id = store.next_id("business_profiles")
        store.db.business_profiles.insert_one({
            "_id": profile_id,
            "user_id": user_id,
            "business_name": business_name.strip(),
            "directory": directory,
            "email": email,
            "phone": phone,
            "market_id": market_id,
            "street_id": None,
            "plan": "Basic",
            "upload_limit": 20,
            "storage_limit_bytes": PLAN_STORAGE_LIMITS["Basic"],
            "storage_used_bytes": 0,
            "product_count": 0,
            "is_active": True,
            "suspended": False,
            "verified": False,
            "location": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except DuplicateKeyError:
        return jsonify({"error": "That username, email, or phone number is already in use."}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except PyMongoError:
        app.logger.exception("Unable to create business profile")
        return jsonify({"error": "The profile could not be created."}), 500
    confirm_token = _issue_email_confirmation(store, user_id)
    confirm_url = f"{_public_base_url()}/?confirm={confirm_token}"
    email_sent = False
    try:
        email_sent = _send_confirmation_email(email, business_name.strip(), confirm_url)
    except Exception:
        app.logger.exception("Unable to send confirmation email")
    token, view = _issue_session(user_id)
    payload = {
        "user": view,
        "confirmation_email_sent": email_sent,
        "message": (
            "Your account is waiting for admin approval. Check your email to confirm this profile. Incorrect phone numbers or emails can lead to suspension after admin review."
        ),
    }
    if not email_sent and not os.environ.get("VERCEL"):
        payload["confirm_url"] = confirm_url
    response = jsonify(payload)
    response.status_code = 201
    return _set_session_cookie(response, token, SESSION_HOURS * 3600)


@app.post("/api/auth/confirm")
def confirm_email():
    data = request.get_json(silent=True) or {}
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token.strip():
        return jsonify({"error": "Open the confirmation link from your email."}), 400
    store = get_store()
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    user = store.db.users.find_one({"email_confirm_hash": token_hash})
    expires = user.get("email_confirm_expires") if user else None
    if isinstance(expires, datetime) and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if user is None or expires is None or expires < datetime.now(timezone.utc):
        return jsonify({"error": "That confirmation link is invalid or has expired."}), 400
    store.db.users.update_one(
        {"_id": user["_id"]},
        {
            "$set": {"email_verified": True},
            "$unset": {"email_confirm_hash": "", "email_confirm_expires": ""},
        },
    )
    store.db.business_profiles.update_one(
        {"user_id": user["_id"]},
        {"$set": {"verified": True, "verified_at": datetime.now(timezone.utc).isoformat()}},
    )
    return jsonify({"ok": True, "user": _user_view(store, user["_id"])})


@app.post("/api/auth/resend-confirmation")
def resend_confirmation():
    user, error = _authenticated_user("business")
    if error:
        return error
    store = get_store()
    account = store.db.users.find_one({"_id": user["id"]})
    if account.get("email_verified"):
        return jsonify({"ok": True, "already_verified": True})
    email = account.get("email")
    if not email:
        return jsonify({"error": "This account has no email address to confirm."}), 400
    profile = store.db.business_profiles.find_one({"user_id": user["id"]})
    confirm_token = _issue_email_confirmation(store, user["id"])
    confirm_url = f"{_public_base_url()}/?confirm={confirm_token}"
    try:
        email_sent = _send_confirmation_email(
            email,
            profile["business_name"] if profile else account["username"],
            confirm_url,
        )
    except Exception:
        app.logger.exception("Unable to resend confirmation email")
        return jsonify({"error": "The confirmation email could not be sent. Try again shortly."}), 503
    payload = {"ok": True, "confirmation_email_sent": email_sent}
    if not email_sent and not os.environ.get("VERCEL"):
        payload["confirm_url"] = confirm_url
    return jsonify(payload)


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
        "pending": store.db.users.count_documents({
            "role": "business",
            "approved": False,
        }),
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
            "directory": profile.get("directory", "shop"),
            "email": profile.get("email") or (account.get("email") if account else None),
            "phone": profile.get("phone") or (account.get("phone") if account else None),
            "email_verified": bool(account and account.get("email_verified", False)),
            "verified": bool(profile.get("verified", False) or (account and account.get("email_verified", False))),
            "approved": _account_approved(account),
        })
    return jsonify(result)


def _account_status(user, profile):
    if user.get("role") == "admin":
        return "admin"
    if not user.get("is_active", True) or (profile and not profile.get("is_active", True)):
        return "inactive"
    if profile and profile.get("suspended", False):
        return "suspended"
    if not _account_approved(user):
        return "pending"
    return "approved"


def _admin_account_view(store, user):
    profile = store.db.business_profiles.find_one({"user_id": user["_id"]})
    market = (
        store.db.markets.find_one({"_id": profile.get("market_id")})
        if profile and profile.get("market_id") is not None
        else None
    )
    return {
        "id": user["_id"],
        "username": user["username"],
        "role": user["role"],
        "email": (profile.get("email") if profile else None) or user.get("email") or "",
        "phone": (profile.get("phone") if profile else None) or user.get("phone") or "",
        "email_verified": bool(user.get("email_verified", False)),
        "approved": _account_approved(user),
        "account_active": bool(user.get("is_active", True)),
        "created_at": user.get("created_at"),
        "status": _account_status(user, profile),
        "profile_id": profile["_id"] if profile else None,
        "business_name": profile["business_name"] if profile else "",
        "directory": profile.get("directory", "shop") if profile else "",
        "plan": profile.get("plan", "Basic") if profile else "",
        "profile_active": bool(profile.get("is_active", True)) if profile else True,
        "suspended": bool(profile.get("suspended", False)) if profile else False,
        "verified": bool(
            (profile and profile.get("verified", False)) or user.get("email_verified", False)
        ),
        "market_id": profile.get("market_id") if profile else None,
        "market_name": market["name"] if market else None,
        "product_count": profile.get("product_count", 0) if profile else 0,
        "storage_used_bytes": profile.get("storage_used_bytes", 0) if profile else 0,
        "storage_limit_bytes": (
            profile.get("storage_limit_bytes", PLAN_STORAGE_LIMITS["Basic"]) if profile else 0
        ),
    }


@app.get("/api/admin/accounts")
def admin_accounts():
    user, error = _admin_user()
    if error:
        return error
    store = get_store()
    accounts = [
        _admin_account_view(store, account)
        for account in store.db.users.find().sort("_id", -1)
    ]
    return jsonify(accounts)


@app.get("/api/admin/accounts/<int:user_id>")
def admin_account(user_id):
    user, error = _admin_user()
    if error:
        return error
    store = get_store()
    account = store.db.users.find_one({"_id": user_id})
    if account is None:
        return jsonify({"error": "User account not found."}), 404
    return jsonify(_admin_account_view(store, account))


@app.post("/api/admin/accounts/<int:user_id>")
def update_admin_account(user_id):
    admin, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the request as a JSON object."}), 400
    store = get_store()
    account = store.db.users.find_one({"_id": user_id})
    if account is None:
        return jsonify({"error": "User account not found."}), 404
    profile = store.db.business_profiles.find_one({"user_id": user_id})

    username = data.get("username", account["username"])
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username.strip()):
        return jsonify({
            "error": "Username must be 3–32 characters: letters, numbers, dots, dashes, or underscores."
        }), 400
    username = username.strip()
    existing_username = store.db.users.find_one({"username_key": username.casefold()})
    if existing_username and existing_username["_id"] != user_id:
        return jsonify({"error": "That username is already in use."}), 409

    user_updates = {"username": username, "username_key": username.casefold()}
    profile_updates = {}

    if account.get("role") == "business":
        email = _normalize_email(data.get("email", account.get("email")))
        phone = _normalize_phone(data.get("phone", account.get("phone")))
        if email is None:
            return jsonify({"error": "Enter a working email address."}), 400
        if phone is None:
            return jsonify({"error": "Enter a working Nigerian phone number, such as 08062761608."}), 400
        existing_email = store.db.users.find_one({"email_key": email})
        if existing_email and existing_email["_id"] != user_id:
            return jsonify({"error": "That email is already in use."}), 409
        existing_phone = store.db.users.find_one({"phone_key": phone})
        if existing_phone and existing_phone["_id"] != user_id:
            return jsonify({"error": "That phone number is already in use."}), 409
        business_name = data.get("business_name", profile["business_name"] if profile else "")
        if not isinstance(business_name, str) or not 2 <= len(business_name.strip()) <= 80:
            return jsonify({"error": "Enter a name between 2 and 80 characters."}), 400
        user_updates.update({
            "email": email,
            "email_key": email,
            "phone": phone,
            "phone_key": phone,
        })
        if profile:
            profile_updates.update({
                "business_name": business_name.strip(),
                "email": email,
                "phone": phone,
            })
            store.db.products.update_many(
                {"profile_id": profile["_id"]},
                {"$set": {"shop_name": business_name.strip()}},
            )

        for field, key in (
            ("approved", "approved"),
            ("account_active", "is_active"),
            ("email_verified", "email_verified"),
        ):
            if field in data:
                if not isinstance(data[field], bool):
                    return jsonify({"error": f"Set {field.replace('_', ' ')} as true or false."}), 400
                user_updates[key] = data[field]
        if profile:
            for field, key in (
                ("profile_active", "is_active"),
                ("suspended", "suspended"),
                ("verified", "verified"),
            ):
                if field in data:
                    if not isinstance(data[field], bool):
                        return jsonify({"error": f"Set {field.replace('_', ' ')} as true or false."}), 400
                    profile_updates[key] = data[field]
            if "plan" in data:
                plan = data.get("plan")
                if not isinstance(plan, str) or plan not in PLAN_STORAGE_LIMITS:
                    return jsonify({"error": "Choose Basic, Pro, or Business."}), 400
                profile_updates["plan"] = plan
                profile_updates["storage_limit_bytes"] = PLAN_STORAGE_LIMITS[plan]
            if data.get("approved") is True:
                user_updates["approved"] = True
                profile_updates["verified"] = True
                profile_updates["verified_at"] = datetime.now(timezone.utc).isoformat()
    elif "account_active" in data:
        if user_id == admin["id"] and data["account_active"] is False:
            return jsonify({"error": "You cannot deactivate the admin account you are using."}), 400
        if not isinstance(data["account_active"], bool):
            return jsonify({"error": "Set account active as true or false."}), 400
        user_updates["is_active"] = data["account_active"]

    new_password = data.get("new_password")
    if new_password not in (None, ""):
        if not isinstance(new_password, str) or not 12 <= len(new_password) <= 256:
            return jsonify({"error": "Choose a password with 12 to 256 characters."}), 400
        salt, password_hash = hash_password(new_password)
        user_updates["password_salt"] = salt
        user_updates["password_hash"] = password_hash
        user_updates["must_change_password"] = account.get("role") == "admin"

    try:
        store.db.users.update_one({"_id": user_id}, {"$set": user_updates})
        if profile and profile_updates:
            store.db.business_profiles.update_one({"_id": profile["_id"]}, {"$set": profile_updates})
        if new_password not in (None, ""):
            store.db.sessions.delete_many({"user_id": user_id})
    except DuplicateKeyError:
        return jsonify({"error": "That username, email, or phone number is already in use."}), 409

    updated = store.db.users.find_one({"_id": user_id})
    return jsonify(_admin_account_view(store, updated))


@app.post("/api/admin/accounts/<int:user_id>/approve")
def approve_admin_account(user_id):
    admin, error = _admin_user()
    if error:
        return error
    store = get_store()
    account = store.db.users.find_one({"_id": user_id, "role": "business"})
    if account is None:
        return jsonify({"error": "Business account not found."}), 404
    store.db.users.update_one(
        {"_id": user_id},
        {"$set": {"approved": True, "approved_at": datetime.now(timezone.utc).isoformat()}},
    )
    store.db.business_profiles.update_one(
        {"user_id": user_id},
        {"$set": {
            "verified": True,
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "suspended": False,
        }},
    )
    updated = store.db.users.find_one({"_id": user_id})
    return jsonify(_admin_account_view(store, updated))


@app.get("/api/admin/adverts")
def admin_adverts():
    user, error = _admin_user()
    if error:
        return error
    adverts = get_store().db.adverts.find().sort("_id", -1)
    return jsonify([_advert_view(advert, admin=True) for advert in adverts])


@app.post("/api/admin/adverts")
def create_advert():
    user, error = _admin_user()
    if error:
        return error
    fields = request.form
    business_name = fields.get("business_name", "").strip()
    caption = fields.get("caption", "").strip()
    billing_period = fields.get("billing_period", "").strip().lower()
    try:
        duration_units = int(fields.get("duration_units", ""))
    except ValueError:
        return jsonify({"error": "Enter how many days or weeks this advert should run."}), 400
    amount_raw = fields.get("amount_paid", "").strip()
    amount_paid = None
    if amount_raw:
        try:
            amount_paid = int(amount_raw)
        except ValueError:
            return jsonify({"error": "Enter the amount paid as a whole number of naira."}), 400
        if not 0 <= amount_paid <= 1_000_000_000_000:
            return jsonify({"error": "Enter a valid amount paid."}), 400
    if not business_name or len(business_name) > 80:
        return jsonify({"error": "Enter the business name for this advert."}), 400
    if not caption or len(caption) > 180:
        return jsonify({"error": "Enter the advert text that will sit under the banner."}), 400
    if billing_period not in ADVERT_BILLING_PERIODS:
        return jsonify({"error": "Choose daily or weekly billing."}), 400
    max_units = MAX_ADVERT_DAILY_UNITS if billing_period == "daily" else MAX_ADVERT_WEEKLY_UNITS
    if not 1 <= duration_units <= max_units:
        unit_label = "days" if billing_period == "daily" else "weeks"
        return jsonify({
            "error": f"Choose between 1 and {max_units} {unit_label} for this advert."
        }), 400
    starts_at, date_error = _parse_advert_datetime(
        fields.get("starts_at"), datetime.now(timezone.utc)
    )
    if date_error:
        return jsonify({"error": date_error}), 400
    image, image_error = _parse_advert_image()
    if image_error:
        return image_error
    image_bytes, image_mime = image
    duration = (
        timedelta(days=duration_units)
        if billing_period == "daily"
        else timedelta(weeks=duration_units)
    )
    ends_at = starts_at + duration
    store = get_store()
    advert_id = store.next_id("adverts")
    advert = {
        "_id": advert_id,
        "business_name": business_name,
        "caption": caption,
        "billing_period": billing_period,
        "duration_units": duration_units,
        "amount_paid": amount_paid,
        "starts_at": starts_at.isoformat(),
        "ends_at": ends_at.isoformat(),
        "is_active": True,
        "image_blob": image_bytes,
        "image_mime": image_mime,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    store.db.adverts.insert_one(advert)
    return jsonify(_advert_view(advert, admin=True)), 201


@app.post("/api/admin/adverts/<int:advert_id>")
def update_advert(advert_id):
    user, error = _admin_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "is_active" not in data:
        return jsonify({"error": "Send whether this advert should stay active."}), 400
    store = get_store()
    advert = store.db.adverts.find_one_and_update(
        {"_id": advert_id},
        {"$set": {"is_active": bool(data["is_active"])}},
        return_document=ReturnDocument.AFTER,
    )
    if advert is None:
        return jsonify({"error": "Advert not found."}), 404
    return jsonify(_advert_view(advert, admin=True))


@app.delete("/api/admin/adverts/<int:advert_id>")
def delete_advert(advert_id):
    user, error = _admin_user()
    if error:
        return error
    result = get_store().db.adverts.delete_one({"_id": advert_id})
    if result.deleted_count == 0:
        return jsonify({"error": "Advert not found."}), 404
    return jsonify({"ok": True})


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
    store = get_store()
    profile = store.db.business_profiles.find_one({"user_id": user["id"]})
    if profile is None:
        return jsonify({"error": "No business profile is connected to this account."}), 403
    if not profile.get("is_active", True) or profile.get("suspended", False):
        return jsonify({"error": "This business profile is inactive or suspended."}), 403
    directory = profile.get("directory", "shop")
    fields, error = _parse_image_uploads(
        DIRECTORY_CATEGORIES.get(directory, DIRECTORY_CATEGORIES["shop"]),
        allow_zero_price=directory == "school",
    )
    if error:
        return error
    name, category, price, images = fields
    requested_bytes = sum(len(image_bytes) for image_bytes, _ in images)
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
    result = _product_view(store, product, public=False)
    result["storage_used_bytes"] = profile_before.get("storage_used_bytes", 0) + requested_bytes
    return jsonify(result), 201


@app.get("/api/owner/dashboard")
def owner_dashboard():
    user, profile, error = _business_profile_or_error()
    if error:
        return error
    store = get_store()
    products = []
    for product in store.db.products.find({"profile_id": profile["_id"]}).sort("_id", -1):
        item = _product_view(store, product, public=False)
        if item is not None:
            products.append(item)
    directory = profile.get("directory", "shop")
    return jsonify({
        "user": _user_view(store, user["id"]),
        "products": products,
        "categories": sorted(DIRECTORY_CATEGORIES.get(directory, DIRECTORY_CATEGORIES["shop"])),
        "directory": directory,
    })


@app.post("/api/products/<int:product_id>")
def update_product(product_id):
    user, profile, error = _business_profile_or_error()
    if error:
        return error
    store = get_store()
    product, error = _owned_product(store, profile, product_id)
    if error:
        return error
    directory = profile.get("directory", "shop")
    fields, error = _parse_image_uploads(
        DIRECTORY_CATEGORIES.get(directory, DIRECTORY_CATEGORIES["shop"]),
        allow_zero_price=directory == "school",
        require_images=False,
    )
    if error:
        return error
    name, category, price, images = fields
    updates = {
        "name": name,
        "category": category,
        "price": price,
        "shop_name": profile["business_name"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if images is None:
        store.db.products.update_one({"_id": product_id}, {"$set": updates})
        product.update(updates)
        result = _product_view(store, product, public=False)
        result["storage_used_bytes"] = profile.get("storage_used_bytes", 0)
        return jsonify(result)

    old_bytes = _product_image_bytes(store, product_id)
    new_bytes = sum(len(image_bytes) for image_bytes, _ in images)
    delta = new_bytes - old_bytes
    if delta > 0:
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
                                delta,
                            ]
                        },
                        "$storage_limit_bytes",
                    ]
                },
            },
            {"$inc": {"storage_used_bytes": delta}},
            return_document=ReturnDocument.BEFORE,
        )
        if profile_before is None:
            profile = store.db.business_profiles.find_one({"_id": profile["_id"]})
            return _storage_limit_response(profile, delta)
    elif delta < 0:
        store.db.business_profiles.update_one(
            {"_id": profile["_id"]},
            {"$inc": {"storage_used_bytes": delta}},
        )

    try:
        store.db.products.update_one({"_id": product_id}, {"$set": updates})
        _replace_product_images(store, product_id, images)
    except PyMongoError:
        if delta:
            store.db.business_profiles.update_one(
                {"_id": profile["_id"]},
                {"$inc": {"storage_used_bytes": -delta}},
            )
        app.logger.exception("Database error while updating a product")
        return jsonify({"error": "The listing could not be updated."}), 500

    product.update(updates)
    result = _product_view(store, product, public=False)
    refreshed = store.db.business_profiles.find_one({"_id": profile["_id"]})
    result["storage_used_bytes"] = refreshed.get("storage_used_bytes", 0)
    return jsonify(result)


@app.delete("/api/products/<int:product_id>")
def delete_product(product_id):
    user, profile, error = _business_profile_or_error()
    if error:
        return error
    store = get_store()
    product, error = _owned_product(store, profile, product_id)
    if error:
        return error
    image_bytes = _product_image_bytes(store, product_id)
    try:
        store.db.product_images.delete_many({"product_id": product_id})
        store.db.products.delete_one({"_id": product_id})
        store.db.business_profiles.update_one(
            {"_id": profile["_id"]},
            {"$inc": {"storage_used_bytes": -image_bytes, "product_count": -1}},
        )
    except PyMongoError:
        app.logger.exception("Database error while deleting a product")
        return jsonify({"error": "The listing could not be deleted."}), 500
    refreshed = store.db.business_profiles.find_one({"_id": profile["_id"]})
    used_bytes = max(0, refreshed.get("storage_used_bytes", 0))
    product_count = max(0, refreshed.get("product_count", 0))
    if used_bytes != refreshed.get("storage_used_bytes", 0) or product_count != refreshed.get("product_count", 0):
        store.db.business_profiles.update_one(
            {"_id": profile["_id"]},
            {"$set": {"storage_used_bytes": used_bytes, "product_count": product_count}},
        )
    return jsonify({
        "ok": True,
        "id": product_id,
        "storage_used_bytes": used_bytes,
        "product_count": product_count,
    })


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
    if "verified" in data and not isinstance(data.get("verified"), bool):
        return jsonify({"error": "Set verification as true or false."}), 400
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
            **({"verified": data["verified"]} if "verified" in data else {}),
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
    "adverts",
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
    for key, value in list(result.items()):
        if isinstance(value, datetime):
            result[key] = value.isoformat()
    result.pop("email_confirm_hash", None)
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
        "adverts": store.db.adverts.count_documents({}),
    }
    store.db.product_images.delete_many({})
    store.db.products.delete_many({})
    store.db.business_profiles.delete_many({})
    store.db.streets.delete_many({})
    store.db.markets.delete_many({})
    store.db.adverts.delete_many({})
    store.db.users.delete_many({"role": "business"})
    store.db.sessions.delete_many({"user_id": {"$nin": admin_ids}})
    store.db.geocode_cache.delete_many({})
    if admin_ids:
        store.db.counters.update_one(
            {"_id": "users"},
            {"$set": {"value": max(admin_ids)}},
            upsert=True,
        )
    for collection_name in ("markets", "streets", "business_profiles", "products", "adverts"):
        store.db.counters.delete_one({"_id": collection_name})
    return jsonify({"ok": True, "deleted": removed, "preserved_admins": len(admin_ids)})
