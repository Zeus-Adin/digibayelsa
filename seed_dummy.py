"""Seed 20 dummy shops, hotels, fast-food kitchens, and schools.

Uses a real MongoDB URI when one is available. Otherwise seeds through the
live DigiBayelsa APIs. Dummy login secrets stay in a gitignored local file.
"""

from __future__ import annotations

import io
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

from PIL import Image, ImageDraw, ImageFont

from mongo_store import mongodb_uri


ROOT = Path(__file__).resolve().parent
CREDS_PATH = ROOT / ".env.dummy-seed.json"
DEFAULT_BASE = "https://digibayelsa.vercel.app"
TOWN_COORDS = [
    ("Yenagoa", 4.9267, 6.2676),
    ("Kpansia", 4.9510, 6.3390),
    ("Swali", 4.9050, 6.2700),
    ("Amarata", 4.9440, 6.2850),
    ("Opolo", 4.9800, 6.3400),
    ("Tombia", 4.9800, 6.2500),
    ("Amassoma", 4.9703, 6.1097),
    ("Ogbia", 4.6500, 6.2667),
    ("Sagbama", 5.1500, 6.1833),
    ("Kaiama", 5.1167, 6.3000),
    ("Nembe", 4.5333, 6.4000),
    ("Brass", 4.3167, 6.2333),
    ("Ekeremor", 5.0500, 5.7833),
    ("Yenagoa", 4.9267, 6.2676),
]


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def photo_url(photo_id: str) -> str:
    return (
        f"https://images.unsplash.com/{photo_id}"
        "?auto=format&fit=crop&w=900&q=70"
    )


SHOPS = [
    ("Aunty Rose Produce", "Garden eggs and peppers", "Fresh food", 1800, "photo-1542838132-92c53300491e"),
    ("Weave and Wonder", "Handwoven market basket", "Home & living", 6500, "photo-1590874103328-eac38a941954"),
    ("Mimi Stitch House", "Ankara everyday shirt", "Fashion", 12500, "photo-1529139574466-a303027c1d8b"),
    ("The Garden Pour", "Small-batch ginger drink", "Food & drink", 2200, "photo-1546173159-315724a31696"),
    ("Tomi Leatherworks", "Custom leather sandals", "Fashion", 18000, "photo-1603487742131-4160ec999306"),
    ("Mama T Kitchen Stall", "Coconut buns, pack of six", "Food & drink", 1500, "photo-1509440159596-0249088772ff"),
    ("Creek Fresh Fish", "Smoked catfish, 1 kg", "Fresh food", 8500, "photo-1519708227418-c8fd9a32b7a2"),
    ("Bayelsa Spice Co", "Native pepper mix", "Food & drink", 2500, "photo-1596040033229-a0b13b1d0c0e"),
    ("Ijaw Grain House", "Local rice, 5 kg bag", "Fresh food", 7200, "photo-1586201375761-83865001e31c"),
    ("Kente Corner", "Wax print fabric, 6 yards", "Fashion", 14000, "photo-1523381210434-271e8be1f52b"),
    ("Pearl Lane Beads", "Beaded necklace set", "Fashion", 4500, "photo-1515562141207-7a88fb7ce338"),
    ("Home Hearth Yenagoa", "Wooden serving tray", "Home & living", 7800, "photo-1555041469-a586c61ea9bc"),
    ("Green Basket Farms", "Ripe plantain bunch", "Fresh food", 3500, "photo-1571771894821-ce9b6c11b08e"),
    ("Soft Soap Studio", "Shea butter soap trio", "Home & living", 2800, "photo-1600857544200-b2f666a9a2ec"),
    ("Phone Fix Kpansia", "Screen replacement service", "Services", 15000, "photo-1511707171634-5f897ff02aa9"),
    ("Market Sole", "Canvas school shoes", "Fashion", 9500, "photo-1542291026-7eec264c27ff"),
    ("Sweet Orange Cart", "Sweet oranges, 20 pieces", "Fresh food", 3000, "photo-1547514701-42782101795e"),
    ("Palm Mat Weavers", "Palm-woven table mats", "Home & living", 4200, "photo-1610701596007-11502861dcfa"),
    ("River Yam Traders", "White yam tubers", "Fresh food", 4000, "photo-1518977676601-b53f82aba655"),
    ("Tailor on Duty", "Same-day clothing repair", "Services", 2000, "photo-1556905055-8f358a7a47b2"),
]

HOTELS = [
    ("Creek House Hotel", "Garden suite, one night", "Rooms", 45000, "photo-1566073771259-6a8506099945"),
    ("Oxbow Grand", "Deluxe king room", "Rooms", 38000, "photo-1551882547-ff40c63fe5fa"),
    ("Yenagoa Palms Inn", "Standard twin room", "Rooms", 22000, "photo-1564501049412-61c2a3083791"),
    ("Swali Waterfront Lodge", "River-view room", "Rooms", 32000, "photo-1520250497591-112f2f40a3f4"),
    ("Amarata Suites", "Family suite", "Rooms", 55000, "photo-1578683010236-d716f9a3f461"),
    ("Tombia Rest House", "Quiet courtyard room", "Rooms", 18000, "photo-1445019980597-93fa8acb246c"),
    ("Bayelsa Pearl Hotel", "Executive breakfast stay", "Dining", 12000, "photo-1414235077428-338989a2e8c0"),
    ("Harbour Lights Hotel", "Weekend dining package", "Dining", 15000, "photo-1517248135467-4c7edcad34c4"),
    ("Opolo Garden Hotel", "Conference hall, half day", "Events", 80000, "photo-1511578314322-379afb476865"),
    ("Nembe Heritage Inn", "Wedding reception hall", "Events", 150000, "photo-1464366400600-7168b8af9bc3"),
    ("Kaiama Transit Hotel", "Airport pickup service", "Services", 8000, "photo-1449965408869-eaa3f722e40d"),
    ("Brass Blue Hotel", "Laundry and pressing", "Services", 3500, "photo-1582735689369-4fe89db7114c"),
    ("Sagbama Court Hotel", "Superior double room", "Rooms", 27000, "photo-1590490360182-c33d57733427"),
    ("Ogbia Comfort Inn", "Business traveller room", "Rooms", 24000, "photo-1631049307264-da0ec9d70304"),
    ("Amassoma Campus Hotel", "Student weekend rate", "Rooms", 16000, "photo-1505693416388-ac5ce068fe85"),
    ("Ekeremor River Lodge", "Creekside bungalow", "Rooms", 42000, "photo-1499793983690-e29da59ef1c2"),
    ("Southern Ijaw Retreat", "Private dining for four", "Dining", 28000, "photo-1559339352-11d035aa65de"),
    ("Kpansia City Hotel", "Birthday hall booking", "Events", 60000, "photo-1530103862676-de8c9debad1d"),
    ("Isaac Boro Suites", "Airport shuttle, one way", "Services", 10000, "photo-1544620341-11cb2cd7c626"),
    ("Gloryland Boutique Hotel", "Honeymoon package", "Rooms", 75000, "photo-1571896349842-33c89424de2d"),
]

FAST_FOODS = [
    ("Mama Put Express", "Jollof rice and chicken", "Meals", 3500, "photo-1604329760661-e71dc83f8f26"),
    ("Crispy Basket Yenagoa", "Fried chicken bucket", "Meals", 6500, "photo-1626645738196-c2a7c87a8f58"),
    ("Suya Corner Swali", "Beef suya platter", "Meals", 4000, "photo-1529042410759-befb1204b468"),
    ("Shawarma Lane", "Chicken shawarma wrap", "Meals", 2800, "photo-1529006557810-274b9b2fc783"),
    ("Burger Dock", "Classic beef burger", "Meals", 3200, "photo-1568901346375-23c9450c58cd"),
    ("Pizza Creek", "Pepperoni pizza, medium", "Meals", 5500, "photo-1513104890138-7c749659a591"),
    ("Noodle House Opolo", "Stir-fry noodles", "Meals", 3000, "photo-1569718212165-3a8278d5f624"),
    ("Fish and Chips Bay", "Battered fish and chips", "Meals", 4500, "photo-1579208030886-b937da0925dc"),
    ("Smoothie Bar Amarata", "Mango ginger smoothie", "Drinks", 1800, "photo-1505252585461-04db1eb84625"),
    ("Zobo Fresh", "Chilled zobo, 50 cl", "Drinks", 800, "photo-1544145945-f90425340c7e"),
    ("Chapman Spot", "House chapman", "Drinks", 1500, "photo-1513558161293-cdaf765ed2fd"),
    ("Combo Kitchen", "Rice, chicken, and drink", "Combos", 4800, "photo-1546069901-ba9599a7e63c"),
    ("Family Tray Fast Food", "Family meal for four", "Combos", 12000, "photo-1555939594-58d7cb561ad1"),
    ("Lunch Box Co", "Office lunch combo", "Combos", 4000, "photo-1512621776951-a57141f2eefd"),
    ("Plantain Chips Stand", "Spicy plantain chips", "Sides", 1000, "photo-1528751014936-863e6e7a319c"),
    ("Moi Moi Express", "Moi moi and pap", "Sides", 1200, "photo-1604908176997-125f25cc6f3d"),
    ("Pepper Soup Joint", "Goat meat pepper soup", "Meals", 5000, "photo-1547592166-23ac45744acd"),
    ("Akara Morning", "Akara and bread", "Sides", 900, "photo-1506084868230-bb9d95c24759"),
    ("Ice Cream Creek", "Vanilla and chocolate cup", "Drinks", 1600, "photo-1497034825429-c343d7c6a68f"),
    ("Grill Night Yenagoa", "Mixed grill platter", "Meals", 7500, "photo-1529692236671-f1f6cf9683ba"),
]

SCHOOLS = [
    ("Creekview International School", "Primary admission pack", "Admissions", 25000, "photo-1580582932707-520aed937b7b"),
    ("Bayelsa Model College", "Science laboratory tour", "Facilities", 0, "photo-1562774053-701939374585"),
    ("Amarata Grammar School", "WAEC preparation class", "Programmes", 15000, "photo-1503676260728-1c00da094a0b"),
    ("Swali Nursery and Primary", "Early years classroom", "Facilities", 0, "photo-1509062522246-3755977927d7"),
    ("Tombia Community School", "After-school reading club", "Activities", 5000, "photo-1481627834876-b7833e8f5570"),
    ("Yenagoa STEM Academy", "Robotics club term fee", "Programmes", 20000, "photo-1581092918056-0c4c3acd3789"),
    ("Opolo Girls College", "Boarding house visit", "Facilities", 0, "photo-1523050854058-8df90110c9f1"),
    ("Kpansia Boys High", "Football academy session", "Activities", 8000, "photo-1574629810360-7efbbe195018"),
    ("Amassoma University Prep", "JAMB tutorial, one term", "Programmes", 18000, "photo-1434030216411-0b793f4b4173"),
    ("Ogbia Faith Academy", "New student registration", "Admissions", 12000, "photo-1427504494785-3a9ca7044f45"),
    ("Sagbama Technical School", "Workshop and tools lab", "Facilities", 0, "photo-1581091226825-a6a2a5aee158"),
    ("Kaiama Island School", "Boat-day science outing", "Activities", 7000, "photo-1509062522246-3755977927d7"),
    ("Nembe Heritage School", "Cultural dance troupe", "Activities", 4000, "photo-1514525253161-7a46d19cd819"),
    ("Brass Coastal Academy", "Marine studies module", "Programmes", 16000, "photo-1507525428034-b723cf961d3e"),
    ("Ekeremor Township School", "Library membership", "Facilities", 2000, "photo-1521587760476-6c12a4b040da"),
    ("Southern Ijaw High", "Boarding application", "Admissions", 10000, "photo-1541339907198-e08756dedf3f"),
    ("Gloryland Montessori", "Montessori open day", "Admissions", 0, "photo-1587654780291-39c9404d746b"),
    ("Isaac Boro Memorial School", "ICT lab access", "Facilities", 0, "photo-1516321318423-f06f85e504b3"),
    ("Riverbank Music School", "Piano lessons, monthly", "Programmes", 22000, "photo-1511379938547-c1f69419868d"),
    ("Palm Grove Secondary", "Inter-house sports day", "Activities", 0, "photo-1461896836934-ffe607ba6851"),
]


def compress_jpeg(raw: bytes) -> bytes:
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    image.thumbnail((900, 700))
    buffer = io.BytesIO()
    quality = 78
    while quality >= 50:
        buffer.seek(0)
        buffer.truncate()
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
        if buffer.tell() <= 120_000:
            break
        quality -= 8
    return buffer.getvalue()


def fallback_image(title: str, tone: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (900, 640), tone)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 860, 600), outline=(255, 255, 255), width=4)
    font = ImageFont.load_default()
    draw.text((70, 280), title[:42], fill=(255, 255, 255), font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def fetch_photo(photo_id: str, title: str, tone: tuple[int, int, int]) -> bytes:
    request = Request(photo_url(photo_id), headers={"User-Agent": "DigiBayelsaSeed/1.0"})
    try:
        with urlopen(request, timeout=25) as response:
            raw = response.read()
        if raw:
            return compress_jpeg(raw)
    except (URLError, OSError, ValueError):
        pass
    return fallback_image(title, tone)


def username_for(directory: str, index: int) -> str:
    prefix = {
        "shop": "demo-shop",
        "hotel": "demo-hotel",
        "fast_food": "demo-food",
        "school": "demo-school",
    }[directory]
    return f"{prefix}-{index:02d}"


def phone_for(directory: str, index: int) -> str:
    block = {"shop": "08031", "hotel": "08032", "fast_food": "08033", "school": "08034"}[directory]
    return f"{block}{index:06d}"


def email_for(directory: str, index: int) -> str:
    return f"{username_for(directory, index)}@digibayelsa.example"


def load_creds() -> dict:
    if CREDS_PATH.exists():
        return json.loads(CREDS_PATH.read_text(encoding="utf-8"))
    return {}


def save_creds(creds: dict) -> None:
    CREDS_PATH.write_text(json.dumps(creds, indent=2), encoding="utf-8")


class ApiClient:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(self, method: str, path: str, data=None, headers=None, timeout=45):
        request_headers = {"Origin": self.base, "User-Agent": "DigiBayelsaSeed/1.0"}
        if headers:
            request_headers.update(headers)
        body = data
        request = Request(self.base + path, data=body, headers=request_headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read()
                payload = json.loads(raw.decode()) if raw else {}
                return response.status, payload
        except HTTPError as error:
            raw = error.read().decode(errors="replace")
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                payload = {"error": raw[:300]}
            return error.code, payload

    def json(self, method: str, path: str, payload: dict):
        return self.request(
            method,
            path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )

    def upload_listing(self, name: str, category: str, price: int, image_bytes: bytes):
        boundary = f"----DigiBayelsaSeed{secrets.token_hex(8)}"
        parts = []
        fields = {
            "productName": name,
            "productCategory": category,
            "productPrice": str(price),
        }
        for key, value in fields.items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
            )
        parts.append(
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="productImage"; filename="listing.jpg"\r\n'
                "Content-Type: image/jpeg\r\n\r\n"
            ).encode()
            + image_bytes
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        return self.request(
            "POST",
            "/api/products",
            data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            timeout=60,
        )


def existing_names(client: ApiClient) -> dict[str, set[str]]:
    names = {"shop": set(), "hotel": set(), "fast_food": set(), "school": set()}
    status, products = client.request("GET", "/api/products")
    if status == 200 and isinstance(products, list):
        names["shop"] = {item.get("shop") for item in products}
    for directory in ("hotel", "fast_food", "school"):
        status, listings = client.request("GET", f"/api/directory/{directory}")
        if status == 200 and isinstance(listings, list):
            names[directory] = {item.get("business_name") for item in listings}
    return names


def seed_via_api(base: str) -> int:
    client = ApiClient(base)
    status, markets = client.request("GET", "/api/markets")
    if status != 200 or not isinstance(markets, list) or not markets:
        print("Could not load markets from the live site.")
        return 1
    market_ids = [market["id"] for market in markets]
    creds = load_creds()
    present = existing_names(client)
    created = {"shop": 0, "hotel": 0, "fast_food": 0, "school": 0}
    skipped = {"shop": 0, "hotel": 0, "fast_food": 0, "school": 0}

    groups = (
        ("shop", SHOPS, (46, 92, 74)),
        ("hotel", HOTELS, (62, 78, 112)),
        ("fast_food", FAST_FOODS, (140, 78, 52)),
        ("school", SCHOOLS, (54, 86, 120)),
    )
    for directory, rows, tone in groups:
        for index, (business_name, listing_name, category, price, photo_id) in enumerate(rows, start=1):
            username = username_for(directory, index)
            if business_name in present[directory]:
                skipped[directory] += 1
                print(f"skip {directory} {index:02d}: {business_name}")
                continue
            password = creds.get(username) or f"Dummy{secrets.token_urlsafe(12)}A1"
            creds[username] = password
            save_creds(creds)
            register_body = {
                "username": username,
                "password": password,
                "business_name": business_name,
                "email": email_for(directory, index),
                "phone": phone_for(directory, index),
                "directory": directory,
            }
            if directory == "shop":
                register_body["market_id"] = market_ids[(index - 1) % len(market_ids)]
            status, payload = client.json("POST", "/api/auth/register", register_body)
            if status == 409:
                status, payload = client.json(
                    "POST",
                    "/api/auth/login",
                    {"username": username, "password": password},
                )
            if status not in (200, 201):
                print(f"failed {directory} {index:02d} auth: {payload.get('error', status)}")
                return 1
            town, latitude, longitude = TOWN_COORDS[(index - 1) % len(TOWN_COORDS)]
            client.json(
                "POST",
                "/api/profile/location",
                {"consent": True, "latitude": latitude, "longitude": longitude},
            )
            image_bytes = fetch_photo(photo_id, business_name, tone)
            status, payload = client.upload_listing(listing_name, category, price, image_bytes)
            if status != 201:
                print(f"failed {directory} {index:02d} listing: {payload.get('error', status)}")
                return 1
            created[directory] += 1
            present[directory].add(business_name)
            print(f"created {directory} {index:02d}: {business_name} ({town})")
            time.sleep(0.2)
        client.json("POST", "/api/auth/logout", {})

    print("seed complete")
    for directory in created:
        print(f"{directory}: created {created[directory]}, skipped {skipped[directory]}")
    return 0


def mongo_uri_usable() -> bool:
    uri = mongodb_uri() or ""
    return uri.startswith("mongodb://") or uri.startswith("mongodb+srv://")


def seed_via_mongo() -> int:
    from mongo_app import hash_password
    from mongo_store import MongoStore

    store = MongoStore()
    store.initialize()
    markets = list(store.db.markets.find().sort("_id", 1))
    now = datetime.now(timezone.utc).isoformat()
    totals = {}
    groups = (
        ("shop", SHOPS, (46, 92, 74)),
        ("hotel", HOTELS, (62, 78, 112)),
        ("fast_food", FAST_FOODS, (140, 78, 52)),
        ("school", SCHOOLS, (54, 86, 120)),
    )
    for directory, rows, tone in groups:
        created = 0
        skipped = 0
        for index, (business_name, listing_name, category, price, photo_id) in enumerate(rows, start=1):
            username = username_for(directory, index)
            if store.db.users.find_one({"username_key": username.casefold()}):
                skipped += 1
                continue
            email = email_for(directory, index)
            phone = phone_for(directory, index)
            if phone.startswith("0"):
                phone = f"+234{phone[1:]}"
            salt, password_hash = hash_password(secrets.token_urlsafe(18))
            user_id = store.next_id("users")
            store.db.users.insert_one({
                "_id": user_id,
                "username": username,
                "username_key": username.casefold(),
                "password_salt": salt,
                "password_hash": password_hash,
                "role": "business",
                "must_change_password": False,
                "is_active": True,
                "created_at": now,
                "email": email,
                "email_key": email,
                "phone": phone,
                "phone_key": phone,
                "email_verified": True,
                "approved": True,
            })
            market = markets[(index - 1) % len(markets)] if directory == "shop" and markets else None
            town = TOWN_COORDS[(index - 1) % len(TOWN_COORDS)][0]
            profile_id = store.next_id("business_profiles")
            image_bytes = fetch_photo(photo_id, business_name, tone)
            store.db.business_profiles.insert_one({
                "_id": profile_id,
                "user_id": user_id,
                "business_name": business_name,
                "directory": directory,
                "email": email,
                "phone": phone,
                "market_id": market["_id"] if market else None,
                "street_id": None,
                "plan": "Basic",
                "upload_limit": 20,
                "storage_limit_bytes": 5 * 1024 * 1024,
                "storage_used_bytes": len(image_bytes),
                "product_count": 1,
                "is_active": True,
                "suspended": False,
                "verified": True,
                "location": {"town": town, "display_name": town, "updated_at": now},
                "created_at": now,
            })
            product_id = store.next_id("products")
            store.db.products.insert_one({
                "_id": product_id,
                "name": listing_name,
                "shop_name": business_name,
                "category": category,
                "price": price,
                "market": market["name"] if market else "",
                "profile_id": profile_id,
                "created_at": now,
            })
            store.db.product_images.insert_one({
                "_id": f"{product_id}:0",
                "product_id": product_id,
                "image_order": 0,
                "image_blob": image_bytes,
                "image_mime": "image/jpeg",
            })
            created += 1
            print(f"created {directory} {index:02d}: {business_name}")
        totals[directory] = (created, skipped)
    print("seed complete")
    for directory, (created, skipped) in totals.items():
        count = store.db.business_profiles.count_documents({"directory": directory, "is_active": True})
        print(f"{directory}: created {created}, skipped {skipped}, active profiles {count}")
    return 0


def main() -> int:
    load_env_file(ROOT / ".env.production.local")
    load_env_file(ROOT / ".env.local")
    if mongo_uri_usable():
        return seed_via_mongo()
    base = os.environ.get("DIGIBAYELSA_BASE_URL", DEFAULT_BASE)
    print(f"Seeding dummy listings through {base}")
    return seed_via_api(base)


if __name__ == "__main__":
    sys.exit(main())
