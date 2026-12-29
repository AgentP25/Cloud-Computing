# PriceCatcher Price Checker (CSC3074 Cloud Computing group project)

A website that shows the cheapest and most expensive shop for grocery items across Malaysia,
and how the price changed over the months, using OpenDOSM PriceCatcher data (https://open.dosm.gov.my/data-catalogue/pricecatcher).

**Putting it on AWS?** Read [HANDOVER.md](backend/deploy/HANDOVER.md).

| Folder or file | What it does |
|---|---|
| `backend/app.py` | Flask: serves the website and the API |
| `backend/admin.py` | the admin login and the data behind the status page |
| `backend/make_admin_password.py` | makes the admin password hash |
| `backend/check_connectivity.py` | checks the database, S3, OpenDOSM and the server |
| `backend/database.py` | the database tables; SQLite or PostgreSQL |
| `backend/cloud.py` | reads the EC2 instance ID (`local` on a PC) |
| `backend/wsgi.py` | entry point for the production server, gunicorn |
| `backend/collector/` | downloads the raw price files |
| `backend/processing/` | `pipeline.py` cleans, loads and tidies up (`process.py`, `load.py`, `storage.py`) |
| `backend/deploy/` | systemd units, EC2 user-data scripts, IAM policy, handover guide |
| `frontend/` | the website: plain HTML, CSS and JavaScript |
| `tests/` | offline tests (pytest); `tests/load/` is the load test (Locust) |
| `requirements-dev.txt` | what the tests and the load test need |

## Data source

The price data is from **OpenDOSM PriceCatcher**:
https://open.dosm.gov.my/data-catalogue/pricecatcher

TODO: confirm the licence wording on data.gov.my

## Run it on Windows

You need Python 3.11 or newer. In PowerShell, from the project folder:

```powershell
# 1. First time only: set up Python and the settings file
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -r backend/processing/requirements.txt
Copy-Item .env.example .env    # skip if you already have .env

# 2. Download the price files
.\.venv\Scripts\python.exe backend\collector\pricecatcher_collector.py

# 3. Clean them, load the database, delete the raw price files
.\.venv\Scripts\python.exe backend\processing\pipeline.py

# 4. Start the website (leave this window open)
.\.venv\Scripts\python.exe backend\app.py
```

Open http://localhost:5000. Press `Ctrl+C` to stop.

The admin page (the "Admin" link at the bottom of each page) needs a login first: see
[Admin login](#admin-login).

For newer prices, repeat steps 2 and 3. The website can stay running meanwhile, and nothing gets
duplicated.

## Admin login

The status page (`/admin.html`) shows each month's state, the database row counts, and the last
collector and pipeline runs. To switch the login on:

```powershell
.\.venv\Scripts\python.exe backend\make_admin_password.py                        # asks twice, prints the hash
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"     # a SECRET_KEY
```

Put them in `.env` as `ADMIN_PASSWORD_HASH=...` and `SECRET_KEY=...`, then restart the website. The user
name is `ADMIN_USERNAME` (default `admin`). The password itself is never stored; give the test
credentials to your marker separately, not in this repository.

## Checking the connections

```powershell
.\.venv\Scripts\python.exe backend\check_connectivity.py
```

It checks the database, S3 (skipped when `PC_STORAGE=local`), OpenDOSM and the instance ID, prints
`PASS`, `FAIL` or `SKIP` for each, and exits with code 1 if anything failed. Run it first on a new server.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt    # first time only
.\.venv\Scripts\python.exe -m pytest
```

The tests run offline: no AWS and no network, with temporary folders and a temporary SQLite database.

## Load testing

For the auto scaling demo. `tests/load/locustfile.py` acts like visitors: the front page, the item list,
popular items with their trend (sometimes for one state), and now and then `/health`. It never calls the
admin endpoints or OpenDOSM.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt    # first time only
.\.venv\Scripts\locust.exe -f tests/load/locustfile.py --host http://<load-balancer-address> --users 200 --spawn-rate 20 --run-time 10m --headless --csv results/load
```

**Warning: only point it at our own load balancer, and stop it after the test (`Ctrl+C` if needed),
because it uses AWS credits.** The numbers are saved in `results/`.

## The pipeline and raw files

`pipeline.py` runs `process.py` (clean), then `load.py` (load), then deletes raw files. A month's
`pricecatcher_YYYY-MM.parquet` is deleted only if its cleaned file was stored, the load finished and
the database holds the same number of rows for that month. If anything fails, nothing is deleted.

- The two lookup files and `_manifest.json` are always kept.
- The cleaned files (`data/processed/`, or `processed/` in S3) are then the only copy the database is
  built from. Keep them.
- The collector does not download a deleted month again. The exception is a partial month that has
  ended, which it fetches once more to get the complete month.
- To keep raw files, set `DELETE_RAW_AFTER_PROCESSING=false`.
- To download a month again (for example after changing the cleaning rules), delete its entry under
  `"months"` in `_manifest.json`, then run the collector and the pipeline.

`process.py` and `load.py` can still be run on their own.

Cleaning removes invalid rows (zero or empty prices, unknown items or shops, test shops) and outliers:
a price above the item's median for that month times `OUTLIER_FACTOR`, or below the median divided by
it. Items with fewer than 5 prices in the month are left alone. Months cleaned before this rule keep
their outliers until downloaded again (see above).

While loading, rows go into new tables (`items_new`, `shops_new`, `prices_new`) that are swapped in by
renaming at the end, so the website keeps working.

## Database

`DATABASE_URL` chooses the database. Nothing else changes.

| Database | `DATABASE_URL` |
|---|---|
| SQLite (default, a file) | `sqlite:///data/pricetracker.db` |
| PostgreSQL | `postgresql://user:password@localhost:5432/pricetracker` |
| Amazon RDS | `postgresql://user:password@<rds-endpoint>:5432/pricetracker?sslmode=require` |

For PostgreSQL, create an empty database first, then run the pipeline to fill it. Write characters
such as `@ : / # ?` in the password URL-encoded (`%40 %3A %2F %23 %3F`).

## API

| Address | Returns |
|---|---|
| `GET /health` | `{"status": "ok", "instance": "..."}`, or 503 if the database is unreachable |
| `GET /api/info` | date of the newest price and the months held |
| `GET /api/states` | state names |
| `GET /api/items?state=` | items with prices, optionally only those in a state |
| `GET /api/items/<code>?state=` | cheapest and most expensive shop, by state or district |
| `GET /api/items/<code>/trend?state=` | for each month: average, lowest and highest price, and the number of shops. The average counts each shop once |
| `POST /api/login` | JSON `{"username", "password"}`; 401 if wrong, 503 if the login is not set up |
| `POST /api/logout` | ends the login |
| `GET /api/me` | `{"logged_in": true or false}` |
| `GET /api/admin/status` | data status, for the admin page; 401 without login |

## Settings

Set in `.env` (see `.env.example`). Keep comments on their own lines.

| Setting | Default | Meaning |
|---|---|---|
| `PC_STORAGE` | `local` in `.env.example` | `local` or `s3`. Without any setting, the collector assumes `s3` and the rest `local` |
| `PC_LOCAL_DIR` | `./data` | folder for local files |
| `PC_PREFIX` | `raw/pricecatcher` | folder of the raw files, locally and in the bucket |
| `S3_BUCKET` | (none) | bucket name, for `s3` mode |
| `AWS_REGION` | `ap-south-1` | AWS region (Mumbai) |
| `DATABASE_URL` | `sqlite:///data/pricetracker.db` | the database |
| `PORT` | `5000` | port of the website |
| `OUTLIER_FACTOR` | `5` | cleaning drops prices further than this factor from the median |
| `ADMIN_USERNAME` | `admin` | the admin's user name |
| `ADMIN_PASSWORD_HASH` | (none) | from `make_admin_password.py`; empty switches the login off |
| `SECRET_KEY` | (none) | signs the login cookie, the same on every web server; empty switches the login off |
| `SESSION_COOKIE_SECURE` | `false` | `true` once the site uses HTTPS |
| `DELETE_RAW_AFTER_PROCESSING` | `true` | delete raw price files after a successful load |
| `PC_MONTHS_BACK` | `3` | completed months the collector keeps collected |
| `PC_CHECK_START_DAY` | `24` | day of the month to start checking for the current month |
| `PC_FINAL_GRACE_DAYS` | `7` | days after month end before a partial month counts as final |
| `PC_CW_NAMESPACE` | (empty) | CloudWatch namespace for collector metrics; empty turns them off |
| `PC_BASE_URL` | OpenDOSM storage | where the collector downloads from |
| `PC_HTTP_TIMEOUT` | `60` | download timeout in seconds |

## How the collector works

It runs once a day on the worker (12:30 Kuala Lumpur time, after OpenDOSM's 12:00 update).

1. **Backfill:** makes sure the last 3 completed months are collected.
2. **Current month:** from the 24th, checks for this month's file each day until it gets it.
3. **Finalising:** a month downloaded before it ended is `partial`. After it ends it is downloaded again,
   and marked `final` once its data reaches the last day, or 7 days after the month ends.
4. **Lookups:** the item and shop lists are downloaded again only when they change.

It compares ETags first, so a run with nothing new downloads nothing. `_manifest.json` records each
month's status, row count, date range and times. It exits with code 1 if anything failed, and can
send `CollectorFilesDownloaded`, `CollectorFailures` and `CollectorNotAvailable` to CloudWatch
(suggested alarm: `CollectorFailures >= 1`).

Options: `--today 2026-12-24` pretends it is another day; `-v` shows more detail.

## Moving to AWS

The steps are in [HANDOVER.md](backend/deploy/HANDOVER.md). Every place that needs filling in:

| Mark | File | What to put there |
|---|---|---|
| `TODO(DB)` | `backend/database.py` | the RDS address, as `DATABASE_URL` (on EC2, from SSM `/pricetracker/DATABASE_URL`) |
| `TODO(AWS)` | `backend/processing/storage.py` (`bucket_name`) | set `S3_BUCKET` to the bucket name |
| `TODO(AWS)` | `backend/processing/storage.py` (`s3_client`) | give the instance role the permissions in `iam-policy.json` |
| `TODO(AWS)` | `backend/deploy/web-user-data.sh` | repository URL and bucket name; create the SSM parameters first |
| `TODO(AWS)` | `backend/deploy/web-user-data.sh` (`ADMIN_USERNAME`) | the admin's user name |
| `TODO(AWS)` | `backend/deploy/web-user-data.sh` and `backend/admin.py` (`SESSION_COOKIE_SECURE`) | `true` once the site uses HTTPS |
| `TODO(AWS)` | SSM Parameter Store | `/pricetracker/DATABASE_URL`, `/pricetracker/SECRET_KEY`, `/pricetracker/ADMIN_PASSWORD_HASH` (all SecureString) |
| `TODO(AWS)` | `backend/deploy/worker-user-data.sh` | repository URL and bucket name; create the SSM parameter first |

Also replace `YOUR-BUCKET` in `backend/deploy/iam-policy.json` (JSON cannot hold a comment).

Then run `backend/check_connectivity.py` on each new server.

`backend/cloud.py` needs no changes: it reads the instance ID by itself on EC2.
