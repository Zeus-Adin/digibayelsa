# DigiBayelsa DGBY

DigiBayelsa DGBY is a local marketplace for independent shops, market stalls,
and businesses. MongoDB is the only application database for local and hosted
runs. Markets, streets, business profiles, products, image BLOBs, locations, and
sessions are stored in MongoDB.

## Run locally

Requires Python 3.12 and MongoDB Atlas or another reachable MongoDB deployment.
Install dependencies and configure the connection in PowerShell:

```powershell
python -m pip install -r requirements.txt
$env:MONGODB_URI = "your MongoDB connection string"
$env:MONGODB_DATABASE = "digibayelsa"
$env:DIGIBAYELSA_ADMIN_INITIAL_PASSWORD = "use a unique password of at least 12 characters"
python server.py
```

Open <http://127.0.0.1:8000>. `python app.py` is an equivalent startup command.
Keep connection strings and initial passwords in environment variables or a
local secrets manager; do not commit them. The MongoDB network access list must
allow the machine running this app.

On the first run, DigiBayelsa creates an `admin` user and seeds Swali, Kpansia,
and Tombia markets. The admin must change the initial password after the first
sign-in. For local development only, if `DIGIBAYELSA_ADMIN_INITIAL_PASSWORD`
is omitted, a one-time generated password is printed by the server. Set the
variable before the first production deployment.

## Business profiles and product photos

New shops start on Basic with 5 MB of photo storage. Admins can upgrade shops to
Professional (20 MB) or Business/Premium (100 MB), suspend or deactivate
accounts, assign shops to markets and streets, and update selected shop plans
in bulk.

Each product accepts 1–3 PNG, JPEG, or WebP photos. Photos are resized
proportionally and compressed in the browser toward 100 KB each before upload.
Each image is saved as a separate MongoDB BLOB document, and saved bytes count
toward the shop's plan quota. Public listings include the town name when a shop
has pinned a location; exact coordinates are not public.

Shop owners can request their browser's current GPS location. The app asks for
explicit consent before sending coordinates to OpenStreetMap Nominatim to
resolve the town. The public listing displays the town, not exact coordinates.
Browser geolocation requires HTTPS, except on localhost.

## Migrate the existing SQLite database

SQLite is retained only as a read-only source for the one-time importer; the
application does not fall back to SQLite at runtime. First inspect the source
counts without connecting to or changing MongoDB:

```powershell
python migrate_sqlite_to_mongo.py --dry-run
```

The default source is `digibioth.sqlite3`; use `--sqlite PATH` for another
database file. Set `MONGODB_URI` and, if needed, `MONGODB_DATABASE` to a **fresh,
empty MongoDB database** before importing:

```powershell
python migrate_sqlite_to_mongo.py
```

The importer reads the SQLite source in read-only mode, copies records and
image BLOBs, and records the imported ID counters. It refuses to overwrite a
non-empty or initialized MongoDB database. Back up both databases before
migration; the SQLite source is not modified. Do not start the app against the
destination database before importing it.

## Admin exports and reset

The admin control panel can download marketplace data as JSON, a ZIP of CSV
files, or PostgreSQL-compatible SQL containing JSONB records. Exports omit
password hashes, salts, and session tokens. Large exports may exceed a hosting
provider's serverless response-size or execution-time limits; for larger
production backups, use MongoDB Atlas backups or `mongodump` as well.

The admin can reset marketplace data by typing `RESET DIGIBAYELSA`. This
permanently deletes business accounts, products and photos, markets, streets,
and cached location lookups. Admin accounts and admin sessions are preserved.

## Deploy to Vercel

Import the project into Vercel with the Python runtime and configure these
environment variables in the project's settings:

- `MONGODB_URI` — MongoDB connection string for the deployment.
- `MONGODB_DATABASE` — optional database name if the URI has no database name.
- `DIGIBAYELSA_ADMIN_INITIAL_PASSWORD` — unique password of at least 12
  characters, set before first initialization.
- `GEOCODER_USER_AGENT` — optional contact-bearing User-Agent for location
  lookups.

Allow the Vercel deployment to connect in the MongoDB network access list.
`vercel.json` routes requests through the Flask app in `app.py`; product images
and sessions persist in MongoDB rather than the serverless filesystem.
`GET /api/health` reports whether the MongoDB connection is available.

## Tests

Install the development dependency and run the focused Flask/MongoDB test
suite. Tests use `mongomock` and do not require a live MongoDB instance:

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

The SQLite importer tests use temporary source databases and do not import or
modify the application's real local database.
