import os
import json
import base64
import mimetypes
import sqlite3
import secrets
import re
import shutil
from pathlib import Path
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import quote

from flask import (
    Flask, request, redirect, url_for, session, flash,
    render_template_string, abort, send_file
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from markupsafe import escape

# ============================================================
# ZUKAPAY - single-file Mbarara marketplace
# Run: pip install Flask gunicorn
# Local: python app.py
# Production: gunicorn app:app
# ============================================================

app = Flask(__name__)
IS_RENDER = os.environ.get("RENDER", "").lower() == "true"
# Render Free services do not support persistent disks. Use a writable
# temporary directory by default so the service can boot on Free. Data in
# this directory is EPHEMERAL and will be lost on a fresh instance/redeploy.
# When a persistent database is configured later, set ZUKAPAY_DATA_DIR to
# its mounted path (or DATABASE_PATH to an absolute database path).
if os.environ.get("ZUKAPAY_DATA_DIR", "").strip():
    _default_data_dir = os.environ["ZUKAPAY_DATA_DIR"].strip()
elif IS_RENDER:
    _default_data_dir = "/tmp/zukapay-data"
else:
    _default_data_dir = str(Path(__file__).resolve().parent / "instance")
DATA_DIR = Path(_default_data_dir).expanduser()
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Render's application filesystem is temporary. Use its persistent disk path by
# default, while still allowing DATABASE_PATH to point at an existing database.
_db_env = os.environ.get("DATABASE_PATH", "").strip()
if IS_RENDER:
    # Relative Render paths are redirected onto the persistent disk as well.
    _db_setting = str((DATA_DIR / _db_env) if _db_env and not Path(_db_env).is_absolute() else (Path(_db_env) if _db_env else DATA_DIR / "zuka.db"))
else:
    _db_setting = _db_env or "zuka.db"
DB_PATH = str(Path(_db_setting).expanduser().resolve())
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

# Keep the login/session signing key stable across restarts. On Render, store a
# generated key on the persistent disk if SECRET_KEY has not been configured.
_configured_secret = os.environ.get("SECRET_KEY", "").strip()
if _configured_secret:
    app.secret_key = _configured_secret
elif IS_RENDER:
    _secret_file = DATA_DIR / ".zukapay_secret_key"
    if _secret_file.exists():
        app.secret_key = _secret_file.read_text().strip()
    else:
        _generated_secret = secrets.token_urlsafe(48)
        _secret_file.write_text(_generated_secret)
        try:
            _secret_file.chmod(0o600)
        except OSError:
            pass
        app.secret_key = _generated_secret
    print("ZukaPay: generated a local session key. Set SECRET_KEY in Render to keep sessions stable across restarts.")
else:
    app.secret_key = secrets.token_urlsafe(48)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE", "1" if IS_RENDER else "0") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["MAX_CONTENT_LENGTH"] = 550 * 1024 * 1024

# One-time migration from the old default database beside app.py, if present.
_legacy_db = Path(__file__).resolve().parent / "zuka.db"
if not Path(DB_PATH).exists() and _legacy_db.exists() and _legacy_db.resolve() != Path(DB_PATH):
    shutil.copy2(_legacy_db, DB_PATH)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(_legacy_db) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, str(DB_PATH) + suffix)
    print(f"ZukaPay: copied existing database to persistent location {DB_PATH}")
if IS_RENDER and not os.environ.get("DATABASE_PATH"):
    print("ZukaPay: using temporary SQLite at " + DB_PATH + ". Render Free has no persistent disk; accounts and uploads may be lost after a restart/redeploy. Configure a hosted database before production use.")

# ===== ZUKAPAY ADMIN EARNING SETTINGS - CHANGE HERE =====
# Change this to 0.05 for 5% or 0.15 for 15%
COMMISSION_RATE = 0.10
DIGITAL_COMMISSION_RATE = 0.15
PREMIUM_COMMISSION_RATE = 0.05
# Default prices for ZukaPay's optional seller services (UGX).
# These are editable later from Admin > Settings.
BOOST_PRICE = 10_000          # 7-day product boost
BOOST_PRICE_30 = 25_000       # 30-day product boost
SUBSCRIPTION_PRICE = 30_000   # 30-day Premium Seller plan
LISTING_FEE = 2_000           # Each listing after the first five
AD_BANNER_PRICE = 50_000      # Weekly homepage advert
WITHDRAWAL_FEE = 1_000        # Minimum withdrawal fee
WITHDRAWAL_FEE_RATE = 0.02    # 2 percent of the withdrawal amount
# ===== MBARARA + NEARBY ONLY - 28 ZONES =====
# The supplied list contains 26 entries (25 named places + Other), not 28.
MBARARA_ZONES = {
    # Tier 1 - Town Centre
    "Kamukuzi": {"fee": 2000, "rider_pay": 1500, "time": "15-20 min", "tier": "Town"},
    "Kakoba": {"fee": 2000, "rider_pay": 1500, "time": "15-20 min", "tier": "Town"},
    "Kisenyi": {"fee": 3000, "rider_pay": 2000, "time": "20-30 min", "tier": "Town"},
    "Kijungu": {"fee": 3000, "rider_pay": 2000, "time": "20-30 min", "tier": "Town"},
    "Nkokonjeru": {"fee": 3000, "rider_pay": 2000, "time": "20-30 min", "tier": "Town"},
    "Katete": {"fee": 3500, "rider_pay": 2500, "time": "25-35 min", "tier": "Town"},
    "Nyamitanga": {"fee": 3500, "rider_pay": 2500, "time": "20-30 min", "tier": "Town"},
    "Kakiika": {"fee": 3500, "rider_pay": 2500, "time": "25-35 min", "tier": "Town"},
    # Tier 2 - Close to Mbarara
    "Ruti": {"fee": 4000, "rider_pay": 3000, "time": "30-40 min", "tier": "Close"},
    "Biharwe": {"fee": 4000, "rider_pay": 3000, "time": "30-40 min", "tier": "Close"},
    "Nyakayojo": {"fee": 5000, "rider_pay": 3500, "time": "35-50 min", "tier": "Close"},
    "Rubindi": {"fee": 5000, "rider_pay": 3500, "time": "35-50 min", "tier": "Close"},
    "Kashaka": {"fee": 5000, "rider_pay": 3500, "time": "35-50 min", "tier": "Close"},
    "Bwizibwera": {"fee": 6000, "rider_pay": 4500, "time": "40-50 min", "tier": "Close"},
    "Katerega": {"fee": 5000, "rider_pay": 3500, "time": "35-50 min", "tier": "Close"},
    "Kitojo": {"fee": 5000, "rider_pay": 3500, "time": "35-50 min", "tier": "Close"},
    "Rwanyamahembe": {"fee": 6000, "rider_pay": 4500, "time": "40-50 min", "tier": "Close"},
    "Rwentondo": {"fee": 5000, "rider_pay": 3500, "time": "35-50 min", "tier": "Close"},
    # Tier 3 - Nearby Centres
    "Masha": {"fee": 7000, "rider_pay": 5000, "time": "45-60 min", "tier": "Nearby"},
    "Sanga": {"fee": 8000, "rider_pay": 6000, "time": "50-70 min", "tier": "Nearby"},
    "Kinoni": {"fee": 8000, "rider_pay": 6000, "time": "50-70 min", "tier": "Nearby"},
    "Kyeibuza": {"fee": 7000, "rider_pay": 5000, "time": "45-60 min", "tier": "Nearby"},
    "Nyabuhikye": {"fee": 7000, "rider_pay": 5000, "time": "45-60 min", "tier": "Nearby"},
    "Kabura": {"fee": 8000, "rider_pay": 6000, "time": "50-70 min", "tier": "Nearby"},
    "Kashari": {"fee": 8000, "rider_pay": 6000, "time": "50-70 min", "tier": "Nearby"},
    "Other - Village Near Mbarara (We will call you)": {"fee": 8000, "rider_pay": 6000, "time": "Call to confirm", "tier": "Other"}
}
BODA_FEES = {k: v["fee"] for k, v in MBARARA_ZONES.items()}
BODA_RIDER_PAY = {k: v["rider_pay"] for k, v in MBARARA_ZONES.items()}
BLOCKED_FAR_TOWNS = ["Kampala","Entebbe","Jinja","Masaka","Kabale","Fort Portal","Gulu","Lira","Mbale","Soroti","Arua","Mubende","Ishaka","Bushenyi","Ntungamo","Ibanda","Kiruhura","Lyantonde","Rakai","Kigali","Rwanda","Tanzania"]
# ======================================================

DEFAULT_CATEGORIES = [
    "Phones", "Food", "Fashion", "Digital", "Groceries",
    "Home", "Electronics", "Boda"
]
DEFAULT_ZONES = dict(BODA_FEES)

BASE_CSS = """
:root{--yellow:#ffd600;--blue:#0755c9;--navy:#071d58;--ink:#15213b;--paper:#f5f7fb;--red:#e53945;--muted:#687386;--green:#18b66a}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:var(--paper);color:var(--ink);font-family:Inter,Arial,sans-serif}a{color:inherit;text-decoration:none}button,input,select,textarea{font:inherit}
header{position:sticky;top:0;z-index:30;background:#fff;padding:10px 4%;box-shadow:0 2px 12px #10204a12;border-bottom:1px solid #edf0f5}.top{max-width:1240px;margin:auto;display:flex;align-items:center;gap:14px;flex-wrap:wrap}.brand{font-size:clamp(22px,4vw,34px);font-weight:950;white-space:nowrap;letter-spacing:-1.4px;color:#10234e}.brand:first-letter{color:#e9b900}.search{flex:1;min-width:190px;display:flex;background:#f0f2f6;border-radius:12px;overflow:hidden;border:1px solid #e9edf4}.search input{width:100%;border:0;background:transparent;padding:13px 15px;outline:0}.search button{border:0;background:var(--blue);color:white;padding:0 18px;font-weight:800}.navlinks{display:flex;gap:13px;align-items:center;font-weight:750;font-size:13px}.navlinks a{white-space:nowrap}
main{max-width:1240px;margin:0 auto;padding:14px 13px 100px}.hero{position:relative;overflow:hidden;min-height:265px;background:radial-gradient(circle at 82% 35%,#1e58b8 0,#123b91 27%,transparent 28%),linear-gradient(115deg,#061b55,#082b78 65%,#0b4eb4);color:white;border-radius:20px;padding:28px 25px;margin:2px 0 17px;display:flex;align-items:center;box-shadow:0 9px 24px #09265b24}.hero:after{content:'🛍️  🛵';position:absolute;right:3%;bottom:13px;font-size:clamp(65px,13vw,120px);filter:drop-shadow(0 12px 9px #0005);transform:rotate(-5deg);opacity:.98}.hero-art{position:absolute;right:3%;bottom:0;width:38%;height:95%;display:flex;align-items:end;justify-content:center;font-size:clamp(75px,14vw,150px);filter:drop-shadow(0 12px 12px #0007);pointer-events:none}.hero-art span{font-size:.45em;margin-left:-.15em;margin-bottom:18px}.hero:after{content:'';display:none}.featured{outline:2px solid #ffd600}.featured:before{content:'⭐ FEATURED';position:absolute;z-index:2;top:10px;right:10px;background:#ffd600;color:#111;border-radius:20px;padding:5px 8px;font-size:10px;font-weight:900}.hero-copy{position:relative;z-index:2;max-width:66%}.hero-tag{display:inline-block;background:#fff;color:#142654;border-radius:20px;padding:6px 11px;font-size:11px;font-weight:900;letter-spacing:.5px}.hero h1{font-size:clamp(27px,5vw,46px);line-height:1.08;margin:14px 0 9px;letter-spacing:-1.1px}.hero h1 span{color:var(--yellow)}.hero p{color:#e5edff;line-height:1.5;margin:0 0 17px;font-size:15px}.btn{display:inline-block;border:0;border-radius:11px;padding:11px 15px;background:var(--yellow);color:#111;font-weight:850;cursor:pointer}.btn.dark{background:var(--blue);color:white}.btn.red{background:var(--red);color:white}.btn.light{background:#eef2f8}.btn.small{padding:7px 10px;font-size:12px;border-radius:8px}
.trust{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin:0 0 20px}.trust-item{background:white;border:1px solid #edf0f5;border-radius:14px;padding:12px 8px;display:flex;align-items:center;justify-content:center;gap:8px;box-shadow:0 3px 10px #10204a08}.trust-icon{font-size:23px}.trust-item b{display:block;font-size:12px}.trust-item small{display:block;color:var(--muted);font-size:10px;margin-top:2px}
.section-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:20px 2px 11px}.section-head h2{font-size:19px;margin:0;letter-spacing:-.4px}.section-head a{font-size:13px;color:var(--blue);font-weight:800}.category-strip{display:flex;gap:13px;overflow-x:auto;padding:3px 1px 12px;scrollbar-width:none}.category-strip::-webkit-scrollbar{display:none}.category-item{flex:0 0 69px;text-align:center;font-size:11px;font-weight:750}.category-icon{height:62px;width:62px;margin:0 auto 6px;border-radius:50%;display:grid;place-items:center;font-size:30px;background:linear-gradient(145deg,#fff,#e9eef8);box-shadow:0 3px 9px #10204a12;border:1px solid #e9edf5}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.card{background:white;border:1px solid #edf0f5;border-radius:14px;padding:9px;box-shadow:0 3px 12px #10204a0b;min-width:0;position:relative}.card img{width:100%;height:clamp(125px,28vw,190px);object-fit:contain;border-radius:9px;background:#fff}.card h3{font-size:13px;line-height:1.35;margin:8px 0 5px;min-height:34px}.card .price{font-size:16px;font-weight:950;color:#10234e}.old{text-decoration:line-through;color:#8b929e;font-size:11px}.price{font-weight:900}.card .muted{font-size:11px;margin:5px 0}.card .row{align-items:center;gap:5px}.card form{margin:0}.card .badge{position:absolute;top:13px;left:13px;background:#e94b55;color:white}.rating{color:#f2a900;font-size:12px;letter-spacing:1px}
.row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.stack{display:grid;gap:10px}.field{display:grid;gap:5px}.field input,.field select,.field textarea{width:100%;padding:11px;border:1px solid #ddd;border-radius:8px;background:white}.panel{background:white;border-radius:14px;padding:16px;margin:12px 0;overflow-x:auto}table{width:100%;border-collapse:collapse;min-width:600px}td,th{padding:10px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}.badge{display:inline-block;padding:4px 8px;border-radius:20px;background:#eee;font-size:12px;font-weight:bold}.flash{padding:11px;border-radius:8px;background:#fff;border-left:4px solid #e0a800;margin:8px 0}.category{display:inline-block;background:white;padding:10px 13px;border-radius:20px;margin:4px 3px;font-weight:bold}.bottom{position:fixed;bottom:0;left:0;right:0;background:#fff;border-top:1px solid #e8ebf1;display:flex;justify-content:space-around;padding:8px 3px calc(8px + env(safe-area-inset-bottom));z-index:40;box-shadow:0 -4px 15px #10204a0c}.bottom a{font-size:10px;font-weight:700;text-align:center;color:#626b7b;min-width:48px}.bottom a span{display:block;font-size:20px;line-height:1.5}.bottom a.active{color:var(--blue)}.adminnav{display:flex;gap:7px;flex-wrap:wrap;margin:10px 0}.stats{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}.stat{background:#fff;padding:14px;border-radius:12px}.tier-town{background:#d8f5e3;color:#08783b}.tier-close{background:#ffe5c2;color:#9a4b00}.tier-nearby{background:#ffd8d8;color:#a40000}.notice{background:#fff3cd;padding:12px;border-radius:10px;margin:10px 0}footer{text-align:center;color:#777;padding:20px;font-size:12px}
@media(min-width:720px){main{padding-top:20px}.grid{grid-template-columns:repeat(4,minmax(0,1fr));gap:15px}.stats{grid-template-columns:repeat(4,1fr)}.hero{min-height:330px;padding:42px}.hero-copy{max-width:58%}.trust-item{padding:16px}.trust-item b{font-size:14px}.trust-item small{font-size:11px}.category-item{flex-basis:82px}.category-icon{width:70px;height:70px}.bottom{display:none}}
@media(max-width:520px){header{padding:9px 12px}.top{gap:8px}.brand{font-size:25px}.search{order:3;flex-basis:100%;min-width:100%}.navlinks{margin-left:auto;gap:10px;font-size:12px}.hero{min-height:255px;padding:20px 16px}.hero-copy{max-width:75%}.hero:after{right:-4%;font-size:65px;bottom:14px}.hero h1{font-size:29px}.hero p{font-size:13px}.trust{gap:6px}.trust-item{padding:10px 3px;gap:4px}.trust-icon{font-size:18px}.trust-item b{font-size:10px}.trust-item small{font-size:9px}.card{padding:7px}.card .btn.small{padding:6px 7px}.section-head h2{font-size:17px}}

/* ===== ZUKAPAY V9 FULL-SITE DESIGN SYSTEM ===== */
:root{--yellow:#FFD600;--ink:#111827;--navy:#101b3d;--paper:#f5f6f8;--line:#e7eaf0;--muted:#687386;--blue:#0755c9;--green:#128653;--shadow:0 8px 28px rgba(16,27,61,.07)}
body{background:linear-gradient(180deg,#fff 0,#f6f7fa 260px);color:var(--ink);font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;line-height:1.5}
header{padding:12px max(4%,calc((100% - 1240px)/2));backdrop-filter:blur(14px);background:rgba(255,255,255,.96)}
.top{gap:18px}.brand{font-size:clamp(25px,3vw,35px);font-weight:950;color:#101b3d;letter-spacing:-1.5px}.brand:first-letter{color:#d6a900}
.search{border-radius:999px;min-height:46px;background:#f3f5f8;border:1px solid #e6eaf0}.search input{padding:13px 18px}.search button{border-radius:0 999px 999px 0;padding:0 21px}
.navlinks{gap:8px}.navlinks a{padding:9px 12px;border-radius:999px}.navlinks a:hover{background:#fff5bf;color:#111}
main{padding:24px 16px 115px;min-height:72vh}main>h1,main>h2{font-size:clamp(25px,3vw,34px);letter-spacing:-.9px;line-height:1.15;margin:8px 0 18px;color:#101b3d}main>p{color:#657087}
.panel{background:#fff;border:1px solid var(--line);border-radius:19px;padding:clamp(16px,2.5vw,25px);margin:16px 0;box-shadow:var(--shadow)}
.panel h1,.panel h2,.panel h3{color:#101b3d;letter-spacing:-.45px}.panel h1{font-size:clamp(24px,3vw,34px)}.panel h2{font-size:22px}.panel h3{font-size:17px}
.stats{gap:13px;margin:14px 0 20px}.stat{border:1px solid var(--line);border-radius:16px;padding:17px;box-shadow:0 5px 18px #101b3d0a;color:#5e687b;font-size:12px;font-weight:750;min-width:0}.stat h2{font-size:clamp(19px,2.2vw,26px);letter-spacing:-.5px;color:#111827;margin:7px 0 0;overflow-wrap:anywhere}.stat:nth-child(8){border:0;box-shadow:0 8px 22px #d6a90035}
.adminnav{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:9px;margin:18px 0 22px}.adminnav .btn{display:flex;align-items:center;justify-content:center;min-height:44px;text-align:center;border:1px solid #e9c000;box-shadow:0 3px 9px #d6a90018}.adminnav .btn:hover,.btn:hover{transform:translateY(-1px);filter:brightness(.97);box-shadow:0 6px 15px #1112}.btn{transition:transform .16s ease,box-shadow .16s ease,filter .16s ease;border-radius:11px;min-height:39px}.btn.dark{background:#0755c9}.btn.red{background:#d93645}.btn.light{background:#eef1f5;color:#172033}
.field{gap:7px;color:#344054;font-weight:750;font-size:13px}.field input,.field select,.field textarea,input:not([type=hidden]):not([type=checkbox]):not([type=radio]),select,textarea{border:1px solid #dfe4ec;border-radius:11px;padding:12px 13px;background:#fff;color:#172033;outline:none;transition:border .15s,box-shadow .15s}.field input:focus,.field select:focus,.field textarea:focus,input:focus,select:focus,textarea:focus{border-color:#d6ad00;box-shadow:0 0 0 3px #ffd60035}
form.stack{gap:13px}form button{margin-top:3px}label{line-height:1.45}
table{border-collapse:separate;border-spacing:0;min-width:650px;font-size:13px}th{background:#f7f8fa;color:#4b5565;font-size:11px;text-transform:uppercase;letter-spacing:.5px;font-weight:850}th:first-child{border-radius:9px 0 0 0}th:last-child{border-radius:0 9px 0 0}td,th{padding:13px 12px;border-bottom:1px solid #edf0f4}tbody tr:hover td,tr:hover td{background:#fffdf3}td form{display:flex;align-items:center;gap:6px;flex-wrap:wrap}td input,td select{max-width:180px}
.badge{border-radius:999px;padding:5px 9px;font-size:10px;letter-spacing:.25px;text-transform:uppercase}.flash{border:1px solid #f1df9a;border-left:4px solid #d6a900;border-radius:12px;background:#fff9dc;padding:13px 15px;color:#574400;font-weight:650}.notice{border:1px solid #f1df9a;border-radius:13px;background:#fff8d7;color:#5a4900;padding:13px 16px}
.category{border:1px solid #edf0f4;border-radius:12px;box-shadow:0 2px 8px #1111}.category:hover{border-color:#e5bd00;background:#fff9d8}.category-strip{gap:16px;padding:7px 2px 15px}.category-icon{background:linear-gradient(145deg,#fff,#fff2b4);border-color:#f4e6a4}
.card{border-radius:17px;border:1px solid #e9edf2;padding:11px;box-shadow:0 5px 18px #101b3d0b;transition:transform .18s,box-shadow .18s}.card:hover{transform:translateY(-3px);box-shadow:0 12px 26px #101b3d16}.card img{background:#fafafa}.card h3{font-size:14px;color:#18233d}.card .price{color:#111827}.card .row{margin-top:10px}.card .btn{min-height:34px}
.hero{border-radius:23px;min-height:310px;padding:34px;box-shadow:0 16px 35px #071d5830}.hero h1{max-width:650px}.hero-copy{max-width:63%}.hero-art{filter:drop-shadow(0 15px 15px #0005)}
.trust-item{border-radius:16px;box-shadow:var(--shadow);padding:15px 10px}.trust-icon{width:43px;height:43px;display:grid;place-items:center;background:#fff6cb;border-radius:50%}
.bottom{padding-top:9px;border-radius:18px 18px 0 0}.bottom a{font-size:11px}.bottom a span{font-size:22px}.bottom a.active{color:#0755c9}
footer{padding:25px 15px 90px;color:#778196}.install-pop{border:1px solid #e9bd00;box-shadow:0 9px 24px #1113;animation:installPulse 2.8s infinite}
.empty-state{text-align:center;padding:35px 18px;color:#687386}.muted,small{color:#687386}.price{color:#111827}.rating{color:#e7a900}
@media(min-width:720px){main{padding:30px 22px 70px}.panel{padding:24px}.stats{grid-template-columns:repeat(4,minmax(0,1fr))}.hero{min-height:350px}.bottom{display:none}}
@media(max-width:700px){main{padding:15px 11px 120px}.panel{padding:15px;border-radius:16px}.adminnav{grid-template-columns:repeat(2,minmax(0,1fr))}.adminnav .btn{font-size:12px;padding:10px 7px}.stats{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.stat{padding:12px}.stat h2{font-size:19px}.hero{min-height:275px;padding:20px 16px}.hero-copy{max-width:78%}.hero h1{font-size:clamp(25px,7vw,33px)}.hero-art{right:-4%;width:42%;font-size:70px;opacity:.92}.trust{grid-template-columns:repeat(3,minmax(0,1fr))}.trust-item{flex-direction:column;text-align:center}.trust-icon{width:35px;height:35px;font-size:19px}.trust-item b{font-size:10px}.trust-item small{font-size:9px}.install-pop{right:10px;bottom:83px;padding:10px 13px;font-size:12px}table{font-size:12px}}
.rolebar{max-width:1240px;margin:9px auto 0;display:flex;gap:7px;overflow-x:auto;padding:5px 1px 1px;scrollbar-width:thin}.rolebar a{flex:0 0 auto;padding:7px 11px;border-radius:999px;background:#f5f6f8;color:#26324a;font-size:11px;font-weight:800}.rolebar a:hover{background:#fff1a8}.join-link{background:#ffd600;color:#111!important;padding:9px 13px!important;border-radius:999px}
@media(max-width:390px){.brand{font-size:22px}.navlinks{gap:2px;font-size:11px}.navlinks a{padding:7px}.stats{grid-template-columns:1fr 1fr}.hero-copy{max-width:82%}.hero-art{opacity:.55}}


/* ZUKAPAY MOCKUP DESIGN SYSTEM */
:root{--yellow:#FFD600;--ink:#111111;--paper:#FFF8E1;--green:#00A651;--orange:#FF6D00;--red:#FF0000;--muted:#777;--line:#eee2b8;--shadow:0 5px 18px rgba(17,17,17,.09)}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#FFF8E1;color:#111;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}a{color:inherit;text-decoration:none}button,input,select,textarea{font:inherit}
header{position:sticky;top:0;z-index:50;background:#FFD600;padding:10px 12px;box-shadow:0 3px 12px #1112;border:0}.top{max-width:1240px;margin:auto;display:grid;grid-template-columns:auto minmax(150px,1fr) auto;align-items:center;gap:10px}.brand{font-size:21px;font-weight:950;color:#111;letter-spacing:-.7px}.search{min-width:0;display:flex;background:#fff;border-radius:25px;border:0;overflow:hidden;min-height:42px}.search input{width:100%;min-width:0;padding:10px 15px;border:0!important;background:#fff!important;box-shadow:none!important}.search button{background:#111;color:#fff;border:0;padding:0 14px;font-weight:850}.navlinks{display:flex;align-items:center;gap:8px;font-size:12px;font-weight:850}.navlinks a{padding:8px 9px;border-radius:10px;white-space:nowrap}.navlinks a:hover{background:#fff8}.rolebar{max-width:1240px;margin:5px auto 0;display:flex;gap:7px;overflow-x:auto}.rolebar a{background:#fff7d1;color:#111;padding:7px 11px;border-radius:20px;font-size:11px;font-weight:800;white-space:nowrap}
main{max-width:1240px;margin:0 auto;padding:15px 13px 105px;min-height:72vh}main>h1,main>h2{font-size:24px;line-height:1.15;font-weight:950;color:#111;margin:8px 0 17px}h2,h3{color:#111;font-weight:900}.panel,.stat,.card,.order-card{background:#fff;border:0;border-radius:16px;padding:14px;margin:12px 0;box-shadow:0 5px 18px rgba(17,17,17,.09)}.panel h2{font-size:19px}.section-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:22px 2px 12px}.section-head h2{font-size:18px;font-weight:950;margin:0}.section-head a{color:#111;font-weight:850}
.btn,button.btn{display:flex;align-items:center;justify-content:center;text-align:center;width:100%;min-height:48px;padding:12px 15px;border:0;border-radius:12px;background:#FFD600;color:#111;font-weight:900;cursor:pointer;white-space:normal;line-height:1.2;margin:0}.btn.dark{background:#111;color:#fff}.btn.red{background:#f00;color:#fff}.btn.green{background:#00A651;color:#fff}.btn.light{background:#fff;color:#111;border:1px solid #e7dcae}.btn.small{width:auto;min-height:36px;padding:8px 12px;font-size:12px}.stack{display:grid;gap:10px}.card .row,.row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.card .row form{width:100%}.card .row .btn{width:100%}
.hero{display:block;min-height:0;background:#FFD600!important;color:#111;border-radius:16px;padding:22px 18px;margin:5px 0 20px;box-shadow:var(--shadow)}.hero-copy{max-width:100%}.hero-tag{background:#111;color:#FFD600}.hero h1{font-size:clamp(29px,7vw,48px);line-height:1.05;letter-spacing:-1.4px;color:#111;margin:14px 0 9px}.hero h1 span{color:#111}.hero p{color:#27210b;font-size:15px;font-weight:650}.hero-art{display:none}.hero-actions{display:grid;grid-template-columns:1fr;gap:10px;max-width:360px}.hero-actions .btn{min-height:48px}.trust{grid-template-columns:repeat(3,1fr);gap:8px}.trust-item{background:#fff;border:0;border-radius:14px;box-shadow:var(--shadow);padding:12px 5px}.trust-item small{color:#666}
.category-strip{display:flex;gap:13px;overflow-x:auto;padding:4px 1px 12px;scrollbar-width:none}.category-item{flex:0 0 68px;text-align:center;font-size:11px;font-weight:800}.category-icon{width:60px;height:60px;border-radius:50%;display:grid;place-items:center;background:#fff;border:0;box-shadow:var(--shadow);font-size:29px;margin:0 auto 6px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.card{position:relative;padding:9px;margin:0;min-width:0;border-radius:16px}.card img{width:100%;height:150px;object-fit:cover;border-radius:12px;background:#f5f5f5}.card h3{font-size:14px;line-height:1.3;margin:9px 0 5px;min-height:36px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.card .price,.price{font-size:16px;font-weight:950;color:#111}.old{font-size:11px;color:#888;text-decoration:line-through}.card .muted,small,.muted{color:#777}.card .btn{margin-top:9px}.card .badge{position:absolute;top:14px;left:14px;background:#FFD600;color:#111}.featured:before{content:'⭐ Featured';position:absolute;z-index:3;top:12px;left:12px;background:#FFD600;color:#111;border-radius:18px;padding:5px 8px;font-size:10px;font-weight:950}.badge{display:inline-flex;border-radius:20px;padding:5px 9px;font-size:11px;font-weight:850;text-transform:none;background:#fff0c2;color:#111}.badge.green{background:#00A651;color:#fff}.badge.wait{background:#FF6D00;color:#fff}
.field{display:grid;gap:6px;color:#111;font-weight:800;font-size:13px}.field input,.field select,.field textarea,input:not([type=hidden]):not([type=checkbox]):not([type=radio]),select,textarea{width:100%;min-width:0;border:1px solid #d8d8d8;border-radius:12px;padding:12px;background:#fff;color:#111;outline:none;box-shadow:none}.field input:focus,.field select:focus,.field textarea:focus{border-color:#111;box-shadow:0 0 0 2px #ffd60055}form.stack{gap:10px}label{line-height:1.45}input[type=radio],input[type=checkbox]{accent-color:#111;width:auto}
table{width:100%;min-width:600px;border-collapse:separate;border-spacing:0;font-size:13px}th{background:#fff2bd;color:#111;font-weight:900}td,th{padding:12px;border-bottom:1px solid #eee2b8}.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.stat{margin:0;padding:14px;color:#555;font-weight:800;font-size:12px}.stat h2{font-size:20px;color:#111;margin:7px 0 0;overflow-wrap:anywhere}.stat:nth-child(8){background:#111;color:#fff}.stat:nth-child(8) h2{color:#FFD600}.adminnav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.adminnav .btn{width:100%;font-size:13px}.notice,.flash{background:#fff0b0;color:#111;border:1px solid #e4c000;border-radius:12px;padding:13px;margin:10px 0}.bottom{position:fixed;z-index:55;bottom:0;left:0;right:0;background:#FFD600;border-radius:0;padding:8px 4px max(8px,env(safe-area-inset-bottom));display:grid;grid-template-columns:repeat(5,1fr);gap:3px;box-shadow:0 -3px 14px #1112}.bottom a{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:2px;color:#111;font-size:10px;font-weight:850;padding:6px 2px;border-radius:22px}.bottom a span{font-size:20px;line-height:1.1}.bottom a.active{background:#111;color:#fff}footer{padding:18px 12px 100px;text-align:center;color:#776b3e} .flash{font-weight:750} .panel>form{max-width:100%} .panel h1,.panel h2,.panel h3{letter-spacing:-.35px} .btn:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid #111;outline-offset:2px}.install-pop{position:fixed;right:12px;bottom:78px;z-index:60;border:0;border-radius:24px;background:#111;color:#FFD600;padding:12px 16px;font-weight:900;box-shadow:0 8px 22px #1114;animation:installPulse 2.8s infinite}.install-hint{position:fixed;right:12px;bottom:130px;z-index:60;max-width:280px;background:#fff;padding:14px;border-radius:14px;box-shadow:var(--shadow)}
.product-layout{display:grid;grid-template-columns:1fr;gap:14px}.product-main-image{width:100%;height:min(72vw,420px);object-fit:cover;border-radius:16px;background:#fff}.seller-box,.delivery-box{background:#fff;border-radius:16px;padding:14px;box-shadow:var(--shadow);margin:12px 0}.pay-box{background:#FFD600;border:2px solid #111;border-radius:16px;padding:15px;margin:14px 0}.pay-code{font-size:24px;font-weight:950;overflow-wrap:anywhere}.pickup-box{background:#fff0a8;border-radius:12px;padding:13px;font-weight:750}.order-card{padding:14px}.order-status{display:inline-block;border-radius:20px;padding:5px 10px;font-size:11px;font-weight:900}.order-status.delivered{background:#00A651;color:#fff}.order-status.waiting{background:#FF6D00;color:#fff}.order-status.pending{background:#FFD600;color:#111}.digital-code{background:#fff0a8;padding:12px;border-radius:12px;font-weight:900;overflow-wrap:anywhere}
@media(min-width:720px){main{padding:24px 20px 70px}.grid{grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.stats{grid-template-columns:repeat(4,minmax(0,1fr))}.hero{padding:32px}.hero-actions{grid-template-columns:1fr 1fr;max-width:440px}.bottom{display:none}.product-layout{grid-template-columns:1.05fr .95fr}.card img{height:180px}}
.rolebar a{background:#fff0a8;color:#111}.rolebar a:hover,.rolebar a:focus{background:#111;color:#FFD600}.navlinks a:hover{background:#fff4c2}.panel{border:1px solid #f0e6c7}.stat{border:1px solid #f0e6c7}.btn:disabled,button:disabled{opacity:.5;cursor:not-allowed}.field input,.field select,.field textarea{min-height:46px}.table-wrap{width:100%;overflow-x:auto;border-radius:14px}.status-pill{display:inline-flex;padding:5px 10px;border-radius:20px;font-size:11px;font-weight:900;background:#fff0bd}.location-card{background:#fff8df;border:1px solid #f0df9a;border-radius:15px;padding:14px;margin:12px 0}.location-grid{display:grid;grid-template-columns:1fr;gap:10px}.location-actions{display:flex;flex-wrap:wrap;gap:8px}.location-actions a{flex:1 1 130px}.subtle{color:#716b57;font-size:12px}@media(min-width:720px){.location-grid{grid-template-columns:1fr 1fr}}
@media(max-width:700px){.top{grid-template-columns:1fr auto;gap:7px}.brand{font-size:20px}.search{grid-column:1/-1;grid-row:2}.navlinks{justify-content:flex-end;gap:2px}.navlinks a{font-size:11px;padding:6px}.navlinks a:nth-child(n+3){display:none}.rolebar{padding-bottom:2px}.hero{padding:20px 16px}.trust-item{flex-direction:column;text-align:center}.trust-icon{font-size:22px}.trust-item b{font-size:10px}.trust-item small{font-size:9px}.panel{padding:14px}.adminnav{grid-template-columns:repeat(2,minmax(0,1fr))}.card img{height:150px}.install-pop{bottom:80px}table{display:block;overflow-x:auto;white-space:nowrap}}
@media(max-width:360px){.brand{font-size:18px}.navlinks a{font-size:10px}.card img{height:125px}.grid{gap:7px}}

/* FINAL ZUKAPAY PRODUCTION POLISH */
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:10px 0 20px}.shop-tile{display:grid;gap:5px;align-content:start;background:#fff;border-radius:16px;padding:14px;box-shadow:0 5px 18px #1111;min-width:0}.shop-mark{width:42px;height:42px;border-radius:13px;background:#fff0a8;display:grid;place-items:center;font-size:23px}.shop-tile b{font-size:14px;overflow-wrap:anywhere}.shop-tile small{font-size:11px;color:#666}.verified-tag,.unverified-tag{width:max-content;max-width:100%;border-radius:20px;padding:4px 8px;font-size:10px;font-weight:900;background:#d9f7e6;color:#087a3b}.unverified-tag{background:#f1f1f1;color:#666}.home-help{margin:22px 0 8px;background:#111;color:#fff;border-radius:17px;padding:18px}.home-help p{color:#ddd;margin:5px 0 12px}.home-help .btn{width:auto;display:inline-flex}.panel table{border-radius:12px;overflow:hidden}.panel td form{margin:0}.panel input,.panel select,.panel textarea{max-width:100%}.btn.dark{background:#111!important;color:#fff!important}.btn.green{background:#00A651!important;color:#fff!important}.btn.red{background:#e00000!important;color:#fff!important}.rolebar a{color:#111}.flash{border-left:5px solid #111}
@media(min-width:720px){.shop-grid{grid-template-columns:repeat(4,minmax(0,1fr))}.home-help{display:flex;align-items:center;justify-content:space-between;gap:15px}.home-help p{margin:0}.home-help .btn{flex:0 0 auto}}


"""

LAYOUT = """
<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#FFD600"><link rel="manifest" href="/manifest.json"><link rel="icon" href="/app-icon.svg" type="image/svg+xml"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>{{ site_name }} - Mbarara Marketplace</title>
<style>""" + BASE_CSS + """
.checkout-item{padding:9px 0;border-bottom:1px solid #eee2b8}.checkout-item small{display:block}.summary-line{display:flex;justify-content:space-between;padding:7px 0}.total-line{font-size:19px;font-weight:950;border-top:2px solid #111;margin-top:5px}.heart{position:absolute;top:10px;right:10px;border:0;border-radius:50%;width:34px;height:34px;background:#fff;color:#111;font-size:20px;box-shadow:0 2px 8px #1112}.heart.liked{color:#f00}.order-tabs{display:flex;gap:7px;overflow-x:auto;padding:4px 0 8px}.order-tabs .btn{flex:0 0 auto}.role-option{display:flex;align-items:center;gap:8px;background:#fff;border:1px solid #ddd;border-radius:12px;padding:12px;font-weight:850}.role-option:has(input:checked){background:#FFD600;border:2px solid #111}label:has(input[name=role]:checked){background:#FFD600;border:2px solid #111;border-radius:12px;padding:10px}.earnings-grid .stat{background:#FFD600;color:#111}.earnings-grid .stat:nth-child(8){background:#111;color:#fff}.revenue-chart{height:125px;display:flex;align-items:end;gap:10px;padding:12px 4px 0}.chart-column{flex:1;display:flex;flex-direction:column;align-items:center;gap:6px;height:100%}.chart-track{height:95px;width:100%;display:flex;align-items:end;background:#fff7d1;border-radius:8px;overflow:hidden}.chart-track span{display:block;width:100%;background:#FFD600;border-radius:8px 8px 0 0}.chart-column small{font-size:10px;font-weight:800;color:#666}
</style></head><body>
<header><div class="top">
<a class="brand" href="{{ url_for('home') }}">🛵 ZukaPay</a>
<form class="search" action="{{ url_for('home') }}" method="get">
<input name="q" placeholder="Search phones, food, fashion..." value="{{ request.args.get('q','') }}">
<button>Search</button></form>
<nav class="navlinks">
<a href="{{ url_for('cart') }}">Cart ({{ cart_count }})</a>
{% if user %}<a href="{{ url_for('my_orders') }}">Orders</a><a href="/account">Account</a><a href="/messages">Messages</a><a href="/notifications">Alerts</a><a href="/support">Support</a><a href="{{ url_for('logout') }}">Logout</a>
{% else %}<a href="{{ url_for('login') }}">Login</a>{% endif %}
{% if user and user.role=='seller' %}<a href="{{ url_for('seller') }}">Seller</a>{% endif %}
{% if user and user.role=='admin' %}<a href="{{ url_for('admin') }}">Admin</a>{% endif %}
{% if not user %}<a class="join-link" href="{{ url_for('register') }}">Join ZukaPay</a>{% endif %}
</nav></div><div style="max-width:1240px;margin:5px auto 0;font-size:11px;font-weight:800">📍 Mbarara, Uganda</div>
{% if user and user.role=='admin' %}<nav class="rolebar"><a href="/admin">Overview</a><a href="/admin/orders">Orders</a><a href="/admin/products">Products</a><a href="/admin/users">Users</a><a href="/admin/payouts">Payouts</a><a href="/admin/revenue-requests">Payments</a><a href="/admin/settings">Settings</a><a href="/admin/banners">Homepage Banners</a><a href="/admin/reports">Reports</a><a href="/admin/delivery">Dispatch</a><a href="/admin/riders">Riders</a><a href="/admin/verification">Verify Sellers</a><a href="/admin/support">Support</a><a href="/admin/audit">Audit Log</a><a href="/admin/stock-alerts">Stock Alerts</a><a href="/admin/refunds">Refunds</a><a href="/admin/export/orders.csv">Export Orders</a><a href="/admin/export/sellers.csv">Export Sellers</a></nav>{% elif user and user.role=='seller' %}<nav class="rolebar"><a href="/seller">Seller dashboard</a><a href="/seller/orders">Buyer orders</a><a href="/seller/boost">Promote products</a><a href="/seller/upgrade">Premium plan</a><a href="/seller/verification">Verification</a><a href="/messages">Messages</a><a href="/support">Support</a><a href="/notifications">Notifications</a><a href="/wishlist">Wishlist</a><a href="/orders">Orders</a><a href="/logout">Logout</a></nav>{% elif user %}<nav class="rolebar"><a href="/">Shop</a><a href="/orders">My orders</a><a href="/cart">My cart</a><a href="/wishlist">Wishlist</a><a href="/notifications">Alerts</a><a href="/support">Support</a><a href="/logout">Logout</a></nav>{% endif %}
</header>
<main>
{% with messages=get_flashed_messages() %}{% for m in messages %}<div class="flash">{{ m }}</div>{% endfor %}{% endwith %}
{% if announcement %}<div class="notice">{{ announcement }}</div>{% endif %}
{{ content|safe }}
</main>
<button id="installApp" class="install-pop" type="button" aria-label="Install ZukaPay">⬇ Install ZukaPay <span>×</span></button>
<div id="installHint" class="install-hint" hidden>Install ZukaPay: use your browser menu and choose <b>Install app</b> or <b>Add to Home screen</b>.</div>
<div class="bottom"><a class="active" href="{{ url_for('home') }}"><span>⌂</span>Home</a><a href="{{ url_for('home') }}?category=Phones"><span>▦</span>Shop</a><a href="{{ url_for('cart') }}"><span>🛒</span>Cart {{ cart_count }}</a><a href="{{ url_for('my_orders') }}"><span>📦</span>Orders</a><a href="{{ url_for('account') if user else url_for('login') }}"><span>♙</span>Account</a></div>
<footer>{{ site_name }} · Mbarara, Uganda</footer>
<style>.install-pop{position:fixed;right:14px;bottom:78px;z-index:60;border:0;border-radius:28px;background:#ffd600;color:#111;padding:12px 16px;font-weight:900;box-shadow:0 5px 20px #0003;cursor:pointer;animation:installPulse 2.5s infinite}.install-pop span{margin-left:8px;font-size:17px}.install-hint{position:fixed;right:14px;bottom:132px;z-index:61;max-width:280px;background:#111;color:white;padding:13px;border-radius:12px;box-shadow:0 5px 20px #0004}@keyframes installPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.035)}}@media(min-width:720px){.install-pop{bottom:22px}}</style>
<script>
(function(){let promptEvent=null;const b=document.getElementById('installApp'),h=document.getElementById('installHint');
if(window.matchMedia('(display-mode: standalone)').matches||window.navigator.standalone){b.style.display='none';return;}
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();promptEvent=e;b.style.display='block';});
window.addEventListener('appinstalled',()=>{b.style.display='none';h.hidden=true;});
b.addEventListener('click',async()=>{if(promptEvent){promptEvent.prompt();await promptEvent.userChoice;promptEvent=null;}else{h.hidden=!h.hidden;}});
if('serviceWorker' in navigator){window.addEventListener('load',()=>navigator.serviceWorker.register('/service-worker.js').catch(()=>{}));}
})();
</script></body></html>
"""

def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=10000")
    return con

def init_db():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,phone TEXT UNIQUE NOT NULL,
          password TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'buyer',balance INTEGER NOT NULL DEFAULT 0,
          suspended INTEGER NOT NULL DEFAULT 0,failed INTEGER NOT NULL DEFAULT 0,
          locked_until TEXT,created TEXT NOT NULL,zone TEXT DEFAULT '',landmark TEXT DEFAULT '',house_address TEXT DEFAULT '',boda_phone TEXT DEFAULT '',shop_name TEXT DEFAULT '',shop_location TEXT DEFAULT '',shop_category TEXT DEFAULT '',is_premium INTEGER DEFAULT 0,premium_until TEXT,total_earned INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE NOT NULL,active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS products(
          id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,price INTEGER NOT NULL,old_price INTEGER DEFAULT 0,
          category TEXT NOT NULL,image TEXT DEFAULT '',description TEXT DEFAULT '',seller_id INTEGER,
          stock INTEGER DEFAULT 1,is_digital INTEGER DEFAULT 0,digital_code TEXT DEFAULT '',
          active INTEGER DEFAULT 1,is_favorite INTEGER DEFAULT 0,created TEXT NOT NULL,is_boosted INTEGER DEFAULT 0,boost_until TEXT,
          FOREIGN KEY(seller_id) REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS orders(
          id INTEGER PRIMARY KEY AUTOINCREMENT,buyer_id INTEGER NOT NULL,seller_id INTEGER,product_id INTEGER NOT NULL,
          qty INTEGER NOT NULL,total INTEGER NOT NULL,zone TEXT DEFAULT '',boda_fee INTEGER DEFAULT 0,landmark TEXT DEFAULT '',house_address TEXT DEFAULT '',boda_phone TEXT DEFAULT '',delivery_type TEXT DEFAULT 'boda',estimated_time TEXT DEFAULT '',
          status TEXT NOT NULL DEFAULT 'waiting_payment',pay_method TEXT DEFAULT 'MTN MoMo Pay',
          pay_ref TEXT DEFAULT '',delivery_code TEXT DEFAULT '',created TEXT NOT NULL,boda_profit INTEGER DEFAULT 0,commission_earned INTEGER DEFAULT 0,
          FOREIGN KEY(buyer_id) REFERENCES users(id),FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS payouts(
          id INTEGER PRIMARY KEY AUTOINCREMENT,seller_id INTEGER NOT NULL,amount INTEGER NOT NULL,
          phone TEXT NOT NULL,status TEXT DEFAULT 'pending',created TEXT NOT NULL,fee INTEGER DEFAULT 0,net_amount INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS favorites(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,product_id INTEGER,UNIQUE(user_id,product_id));
        CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,msg TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS boosts(id INTEGER PRIMARY KEY AUTOINCREMENT,product_id INTEGER NOT NULL,seller_id INTEGER NOT NULL,days INTEGER NOT NULL,amount INTEGER NOT NULL,expires TEXT,status TEXT DEFAULT 'pending',pay_ref TEXT DEFAULT '',pay_method TEXT DEFAULT 'MTN MoMo Pay',created TEXT NOT NULL,FOREIGN KEY(product_id) REFERENCES products(id),FOREIGN KEY(seller_id) REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS ads(id INTEGER PRIMARY KEY AUTOINCREMENT,shop_name TEXT NOT NULL,image_url TEXT NOT NULL,link TEXT DEFAULT '',amount INTEGER NOT NULL,expires TEXT NOT NULL,active INTEGER DEFAULT 1,pay_ref TEXT DEFAULT '',created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS subscriptions(id INTEGER PRIMARY KEY AUTOINCREMENT,seller_id INTEGER NOT NULL,amount INTEGER NOT NULL,starts TEXT,expires TEXT,status TEXT DEFAULT 'pending',pay_ref TEXT DEFAULT '',pay_method TEXT DEFAULT 'MTN MoMo Pay',created TEXT NOT NULL,FOREIGN KEY(seller_id) REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS listing_payments(id INTEGER PRIMARY KEY AUTOINCREMENT,seller_id INTEGER NOT NULL,product_id INTEGER NOT NULL,amount INTEGER NOT NULL,status TEXT DEFAULT 'pending',pay_ref TEXT DEFAULT '',pay_method TEXT DEFAULT 'MTN MoMo Pay',created TEXT NOT NULL,FOREIGN KEY(seller_id) REFERENCES users(id),FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS banners(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          title TEXT NOT NULL DEFAULT '', subtitle TEXT DEFAULT '', image TEXT NOT NULL,
          link TEXT DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
          sort_order INTEGER NOT NULL DEFAULT 0, starts_at TEXT DEFAULT '', ends_at TEXT DEFAULT '',
          views INTEGER NOT NULL DEFAULT 0, clicks INTEGER NOT NULL DEFAULT 0,
          created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        """)
        # Upgrade existing SQLite databases without deleting user data.
        migrations = {
            "users": {"deleted_at": "TEXT DEFAULT ''", "is_premium": "INTEGER DEFAULT 0", "premium_until": "TEXT", "total_earned": "INTEGER DEFAULT 0", "zone": "TEXT DEFAULT ''", "landmark": "TEXT DEFAULT ''", "house_address": "TEXT DEFAULT ''", "boda_phone": "TEXT DEFAULT ''", "shop_name": "TEXT DEFAULT ''", "shop_location": "TEXT DEFAULT ''", "shop_category": "TEXT DEFAULT ''", "shop_zone": "TEXT DEFAULT ''", "shop_landmark": "TEXT DEFAULT ''", "shop_address": "TEXT DEFAULT ''", "shop_maps_url": "TEXT DEFAULT ''", "business_hours": "TEXT DEFAULT ''", "pickup_instructions": "TEXT DEFAULT ''"},
            "products": {"digital_file_path": "TEXT DEFAULT ''", "digital_file_name": "TEXT DEFAULT ''", "digital_file_size": "INTEGER DEFAULT 0", "digital_kind": "TEXT DEFAULT 'ebook'", "is_boosted": "INTEGER DEFAULT 0", "boost_until": "TEXT", "status": "TEXT DEFAULT 'approved'", "is_active": "INTEGER DEFAULT 1", "type": "TEXT DEFAULT 'physical'", "code": "TEXT DEFAULT ''", "views": "INTEGER DEFAULT 0", "is_featured": "INTEGER DEFAULT 0", "is_flagged": "INTEGER DEFAULT 0", "rejection_reason": "TEXT DEFAULT ''"},
            "orders": {"digital_downloaded_at": "TEXT DEFAULT ''", "digital_download_token": "TEXT DEFAULT ''", "digital_file_path": "TEXT DEFAULT ''", "digital_file_name": "TEXT DEFAULT ''", "boda_profit": "INTEGER DEFAULT 0", "commission_earned": "INTEGER DEFAULT 0", "landmark": "TEXT DEFAULT ''", "house_address": "TEXT DEFAULT ''", "boda_phone": "TEXT DEFAULT ''", "delivery_type": "TEXT DEFAULT 'boda'", "estimated_time": "TEXT DEFAULT ''"},
            "payouts": {"fee": "INTEGER DEFAULT 0", "net_amount": "INTEGER DEFAULT 0", "pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
            "boosts": {"pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
            "subscriptions": {"pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
            "listing_payments": {"pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
        }
        for table, columns in migrations.items():
            present = {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, declaration in columns.items():
                if column not in present:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        banner_columns = {r[1] for r in c.execute("PRAGMA table_info(banners)").fetchall()}
        for column, declaration in {"subtitle":"TEXT DEFAULT ''", "link":"TEXT DEFAULT ''", "active":"INTEGER DEFAULT 1", "sort_order":"INTEGER DEFAULT 0", "starts_at":"TEXT DEFAULT ''", "ends_at":"TEXT DEFAULT ''", "views":"INTEGER DEFAULT 0", "clicks":"INTEGER DEFAULT 0"}.items():
            if column not in banner_columns:
                c.execute(f"ALTER TABLE banners ADD COLUMN {column} {declaration}")
        # Keep legacy product columns working while the new manager uses the clearer fields.
        c.execute("UPDATE products SET is_active=COALESCE(active,1) WHERE is_active IS NULL OR (is_active=1 AND active=0)")
        c.execute("UPDATE products SET status=CASE WHEN active=1 THEN 'approved' ELSE 'pending' END WHERE status IS NULL OR status='' OR (status='approved' AND active=0)")
        c.execute("UPDATE products SET type='digital' WHERE is_digital=1 AND type='physical'")
        c.execute("UPDATE products SET stock=999999 WHERE is_digital=1 AND stock<=0")
        c.execute("UPDATE products SET code=COALESCE(digital_code,'') WHERE code IS NULL OR code=''")
        for name in DEFAULT_CATEGORIES:
            c.execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (name,))
        defaults = {
            "site_name":"ZukaPay", "logo":"🛵", "hero_title":"Buy Anything in Mbarara",
            "hero_text":"Shop local. Pay with MTN MoMo Pay. Boda delivery around Mbarara.",
            "announcement":"", "hero_emoji":"🛍️ 🛵", "merchant_code":"",
            "merchant_name":"ZukaPay Mbarara", "airtel_merchant_code":"", "airtel_merchant_name":"ZukaPay Mbarara", "commission_rate":str(COMMISSION_RATE*100), "digital_commission_rate":str(DIGITAL_COMMISSION_RATE*100), "premium_commission_rate":str(PREMIUM_COMMISSION_RATE*100),
            "zones":json.dumps(DEFAULT_ZONES), "rider_pay":json.dumps(BODA_RIDER_PAY), "boost_price":str(BOOST_PRICE), "boost_price_30":str(BOOST_PRICE_30), "subscription_price":str(SUBSCRIPTION_PRICE), "listing_fee":str(LISTING_FEE), "ad_banner_price":str(AD_BANNER_PRICE), "withdrawal_fee":str(WITHDRAWAL_FEE), "withdrawal_fee_rate":str(WITHDRAWAL_FEE_RATE*100), "hero_image":"", "support_phone":"", "support_email":"",
            "support_whatsapp":"", "maintenance":"0", "delivery_enabled":"1"
        }
        for k,v in defaults.items():
            c.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES(?,?)",(k,v))
        c.execute("UPDATE app_settings SET value='' WHERE key='merchant_code' AND value='YOUR_MERCHANT_CODE_HERE'")
        # No fake/demo products are inserted. New marketplaces start with an honest empty catalogue.
        # Persistent owner-admin bootstrap. The phone/name defaults are in code;
        # the password MUST be supplied as a Render environment variable, never
        # committed to a public GitHub repository in plaintext.
        admin_name = os.environ.get("ADMIN_NAME", "K.COMICS").strip() or "K.COMICS"
        admin_phone = clean_phone(os.environ.get("ADMIN_PHONE", "0764578583"))
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if admin_password and len(admin_password) >= 12:
            existing_admin = c.execute("SELECT id FROM users WHERE phone=?", (admin_phone,)).fetchone()
            hashed_admin_password = generate_password_hash(admin_password)
            if existing_admin:
                c.execute("UPDATE users SET name=?,password=?,role='admin',suspended=0,failed=0,locked_until=NULL WHERE id=?",
                          (admin_name, hashed_admin_password, existing_admin['id']))
            else:
                c.execute("INSERT INTO users(name,phone,password,role,created) VALUES(?,?,?,?,?)",
                          (admin_name, admin_phone, hashed_admin_password, "admin", datetime.utcnow().isoformat()))
        elif admin_password:
            print("ZukaPay: ADMIN_PASSWORD is shorter than 12 characters; skipped admin bootstrap so the web service can still start. Set a stronger value in Render.")
        else:
            print("ZukaPay: ADMIN_PASSWORD is not set. Configure it in Render to provision the K.COMICS administrator account.")

def setting(key, default=""):
    with db() as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default

def save_setting(key, value):
    with db() as c:
        c.execute("INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(value)))

def money_setting(key, default):
    try:
        return max(0, int(float(setting(key, str(default)))))
    except (TypeError, ValueError):
        return int(default)

def rate_setting(key, default):
    try:
        return max(0.0, min(100.0, float(setting(key, str(default))))) / 100.0
    except (TypeError, ValueError):
        return float(default) / 100.0

def rider_payments():
    try:
        value=json.loads(setting('rider_pay', json.dumps(BODA_RIDER_PAY)))
        merged=dict(BODA_RIDER_PAY)
        if isinstance(value,dict): merged.update({str(k):max(0,int(v)) for k,v in value.items() if k in MBARARA_ZONES})
        return merged
    except Exception:
        return dict(BODA_RIDER_PAY)

def zones():
    merged=dict(BODA_FEES)
    try:
        z=json.loads(setting("zones",json.dumps(DEFAULT_ZONES)))
        if isinstance(z,dict): merged.update({str(k):max(0,int(v)) for k,v in z.items() if k in MBARARA_ZONES})
    except Exception: pass
    return merged

def zone_options(selected="", fees_enabled=True):
    fee_map=zones()
    groups=[("Town","--- Mbarara Town ---"),("Close","--- Close to Mbarara ---"),("Nearby","--- Nearby Centres ---"),("Other","--- Other ---")]
    out=[]
    for tier,label in groups:
        out.append(f'<optgroup label="{label}">')
        for name,data in MBARARA_ZONES.items():
            if data["tier"]==tier:
                out.append(f'<option value="{escape(name)}" data-fee="{fee_map.get(name,data["fee"]) if fees_enabled else 0}" data-time="{data["time"]}" {"selected" if name==selected else ""}>{escape(name)} · UGX {fee_map.get(name,data["fee"]):,} · {data["time"]}</option>')
        out.append('</optgroup>')
    return ''.join(out)

def blocked_town(*parts):
    text=' '.join(str(x or '') for x in parts).casefold()
    return next((town for town in BLOCKED_FAR_TOWNS if re.search(r'(?<![a-z])'+re.escape(town.casefold())+r'(?![a-z])',text)), None)

def is_mbarara_address(zone, landmark, house):
    if zone not in MBARARA_ZONES:
        return False, "Choose a valid Mbarara delivery zone."
    town=blocked_town(landmark,house)
    if town:
        return False, f"❌ Sorry, {town} is too far. We deliver only in Mbarara + nearby within 20km. Choose Pickup at ZukaPay Shop, High Street, Mbarara if you can come to town."
    return True, ""

def uploaded_image(field_name, existing="", max_bytes=4*1024*1024):
    f=request.files.get(field_name)
    if not f or not f.filename:
        return (request.form.get("logo", existing).strip() or existing) if field_name=="logo_file" else (request.form.get("hero_image_value", existing).strip() or existing)
    raw=f.read(max_bytes+1)
    if len(raw)>max_bytes:
        raise ValueError("Image must be 4 MB or smaller.")
    mime=f.mimetype or mimetypes.guess_type(f.filename)[0] or ""
    if mime not in ("image/png","image/jpeg","image/webp","image/gif","image/svg+xml"):
        raise ValueError("Upload a PNG, JPG, WEBP, GIF or SVG image.")
    return "data:"+mime+";base64,"+base64.b64encode(raw).decode("ascii")

def clean_phone(phone):
    p = re.sub(r"[\s\-()]", "", phone or "")
    if p.startswith("+256"): p = "0" + p[4:]
    elif p.startswith("256"): p = "0" + p[3:]
    return p

def current_user():
    uid = session.get("uid")
    if not uid: return None
    with db() as c:
        return c.execute("SELECT * FROM users WHERE id=? AND COALESCE(deleted_at,'')=''", (uid,)).fetchone()

def cart_data():
    return session.get("cart", {})

def cart_count():
    return sum(int(v) for v in cart_data().values())

def page(content, **kwargs):
    u = current_user()
    return render_template_string(
        LAYOUT, content=content, user=u, cart_count=cart_count(),
        site_name=setting("site_name","ZukaPay"), logo=setting("logo","🛵"),
        announcement=setting("announcement",""), request=request, **kwargs
    )

def login_required(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        if not current_user():
            flash("Please log in first.")
            return redirect(url_for("login", next=request.path))
        return fn(*a,**kw)
    return wrapped

def admin_required(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        u=current_user()
        if not u or u["role"]!="admin": abort(403)
        return fn(*a,**kw)
    return wrapped

def seller_required(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        u=current_user()
        if not u or u["role"] not in ("seller","admin"): abort(403)
        return fn(*a,**kw)
    return wrapped

@app.before_request
def maintenance_gate():
    if setting("maintenance","0") == "1":
        u=current_user()
        allowed = request.endpoint in ("login","logout","setup_admin","static") or (u and u["role"]=="admin")
        if not allowed:
            return page("<section class='panel'><h2>Temporarily unavailable</h2><p>We are carrying out maintenance. Please check again shortly.</p></section>"), 503

@app.route("/")
def home():
    q=request.args.get("q","").strip(); category=request.args.get("category","").strip(); sort=request.args.get("sort","new")
    sql="SELECT p.*,u.name AS seller_name,u.is_premium,u.premium_until FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.active=1 AND p.status='approved' AND p.is_active=1 AND (p.is_digital=1 OR p.stock>0)"; args=[]
    if q: sql+=" AND (p.name LIKE ? OR p.description LIKE ? OR u.name LIKE ? OR u.shop_name LIKE ?)"; args += [f"%{q}%",f"%{q}%",f"%{q}%",f"%{q}%"]
    if category: sql+=" AND p.category=?"; args.append(category)
    if sort=="low": sql+=" ORDER BY p.price ASC"
    elif sort=="high": sql+=" ORDER BY p.price DESC"
    else: sql+=" ORDER BY p.is_featured DESC, CASE WHEN p.is_boosted=1 AND p.boost_until>? THEN 1 ELSE 0 END DESC, p.created DESC"; args.append(datetime.utcnow().isoformat())
    now=datetime.utcnow().isoformat()
    with db() as c:
        products=c.execute(sql,args).fetchall()
        cats=c.execute("SELECT name FROM categories WHERE active=1 ORDER BY name").fetchall()
        banners=c.execute("SELECT * FROM banners WHERE active=1 AND (starts_at='' OR date(starts_at)<=date(?)) AND (ends_at='' OR date(ends_at)>=date(?)) ORDER BY sort_order ASC,id DESC",(now,now)).fetchall()
        if banners:
            c.executemany("UPDATE banners SET views=views+1 WHERE id=?",[(b['id'],) for b in banners])
        ad=c.execute("SELECT * FROM ads WHERE active=1 AND expires>? ORDER BY id DESC LIMIT 1",(now,)).fetchone()
        shops=c.execute("SELECT id,name,shop_name,shop_location,shop_zone,shop_category,seller_verified FROM users WHERE role='seller' AND suspended=0 AND COALESCE(shop_name,'')<>'' ORDER BY seller_verified DESC,id DESC LIMIT 8").fetchall()
    cards=""
    for p in products:
        img=escape(p["image"] or "https://placehold.co/600x450?text=ZukaPay")
        boosted=bool(p["is_boosted"] and p["boost_until"] and p["boost_until"]>now)
        sale='<span class="badge" style="background:#ff0000;color:#fff">SALE</span>' if p["old_price"] and p["old_price"]>p["price"] else ''
        old_html=f"<div class=\"old\">UGX {p['old_price']:,}</div>" if p["old_price"] else ""
        feature_class="featured" if (p["is_featured"] or boosted) else ""
        feature_badge='<span class="badge" style="background:#FFD600;color:#111">⭐ Featured</span>' if p["is_featured"] else ''
        cards+=f'''<article class="card {feature_class}">{sale}<form method="post" action="/favorite/{p['id']}" style="position:absolute;top:8px;right:8px;z-index:4"><button type="submit" class="heart" aria-label="Save to wishlist">♡</button></form><a href="/product/{p['id']}"><img src="{img}" alt="{escape(p['name'])}"><h3>{escape(p['name'])}</h3></a>{feature_badge}<div class="muted">{escape(p['category'])}</div><div class="price">UGX {p['price']:,}</div>{old_html}<span class="badge">🛵 Boda delivery</span><form method="post" action="/add/{p['id']}"><button class="btn dark">Add to Cart</button></form></article>'''
    icons={"Phones":"📱","Food":"🍔","Fashion":"👗","Digital":"💳","Groceries":"🥦","Home":"🏠","Electronics":"💻","Boda":"🚗"}
    cats_html="".join(f'<a class="category-item" href="/?category={quote(x["name"])}"><span class="category-icon">{icons.get(x["name"],"✨")}</span>{escape(x["name"])}</a>' for x in cats)
    if banners:
        slides=''.join(f'''<a class="zp-slide {'zp-slide-active' if i==0 else ''}" href="/banner/{b['id']}/click" aria-label="{escape(b['title'] or 'Shop ZukaPay banner')}"><img src="{escape(b['image'])}" alt="{escape(b['title'] or 'ZukaPay promotion')}"><span class="zp-slide-shade"></span><span class="zp-slide-copy"><b>{escape(b['title'])}</b><small>{escape(b['subtitle'])}</small><em>Shop now →</em></span></a>''' for i,b in enumerate(banners))
        dots=''.join(f'<button type="button" class="zp-dot {"on" if i==0 else ""}" aria-label="Show banner {i+1}" onclick="zpGo({i})"></button>' for i,_ in enumerate(banners))
        slider=f'''<section class="zp-carousel" aria-label="ZukaPay promotions"><div class="zp-track">{slides}</div><button class="zp-arrow zp-prev" type="button" aria-label="Previous banner" onclick="zpMove(-1)">‹</button><button class="zp-arrow zp-next" type="button" aria-label="Next banner" onclick="zpMove(1)">›</button><div class="zp-dots">{dots}</div></section><style>.zp-carousel{{position:relative;overflow:hidden;border-radius:18px;margin:5px 0 18px;background:#111;box-shadow:0 5px 18px #1112;touch-action:pan-y}}.zp-track{{display:flex;transition:transform .45s ease;will-change:transform}}.zp-slide{{position:relative;flex:0 0 100%;height:clamp(190px,48vw,330px);overflow:hidden;color:#fff}}.zp-slide img{{width:100%;height:100%;object-fit:cover;display:block}}.zp-slide-shade{{position:absolute;inset:0;background:linear-gradient(90deg,#000b 0%,#0005 52%,transparent 100%)}}.zp-slide-copy{{position:absolute;left:5%;top:50%;transform:translateY(-50%);display:grid;gap:7px;max-width:62%;text-shadow:0 2px 8px #0008}}.zp-slide-copy b{{font-size:clamp(21px,5vw,38px);line-height:1.05;font-weight:950}}.zp-slide-copy small{{font-size:clamp(12px,2vw,16px);color:#fff;font-weight:750}}.zp-slide-copy em{{display:inline-block;width:max-content;background:#FFD600;color:#111;text-shadow:none;font-style:normal;font-weight:900;border-radius:22px;padding:9px 15px;margin-top:5px}}.zp-arrow{{position:absolute;top:45%;border:0;background:#fffE;color:#111;width:36px;height:42px;border-radius:10px;font-size:28px;font-weight:900;cursor:pointer}}.zp-prev{{left:9px}}.zp-next{{right:9px}}.zp-dots{{position:absolute;bottom:10px;left:0;right:0;display:flex;justify-content:center;gap:7px}}.zp-dot{{width:8px;height:8px;border:0;border-radius:9px;background:#fff9;padding:0}}.zp-dot.on{{width:23px;background:#FFD600}}@media(max-width:420px){{.zp-slide-copy{{max-width:72%}}.zp-arrow{{width:30px;height:36px}}}}</style><script>(function(){{const track=document.querySelector('.zp-track');if(!track)return;const slides=[...track.children],dots=[...document.querySelectorAll('.zp-dot')];let index=0,timer=null,startX=0;function go(n){{index=(n+slides.length)%slides.length;track.style.transform='translateX(-'+(index*100)+'%)';dots.forEach((d,i)=>d.classList.toggle('on',i===index));}}window.zpGo=go;window.zpMove=d=>go(index+d);function play(){{if(slides.length>1)timer=setInterval(()=>go(index+1),4500)}}function pause(){{if(timer)clearInterval(timer);timer=null}}const root=document.querySelector('.zp-carousel');root.addEventListener('mouseenter',pause);root.addEventListener('mouseleave',play);root.addEventListener('touchstart',e=>{{startX=e.touches[0].clientX;pause()}},{{passive:true}});root.addEventListener('touchend',e=>{{const dx=e.changedTouches[0].clientX-startX;if(Math.abs(dx)>45)go(index+(dx<0?1:-1));play()}},{{passive:true}});document.addEventListener('visibilitychange',()=>document.hidden?pause():play());play();}})();</script>'''
    else:
        # Keep the existing single-image setting as a fallback until banners are uploaded.
        fallback=setting('hero_image','')
        if fallback:
            slider=f'''<section class="hero" style="background-image:linear-gradient(90deg,#0009,#0002),url('{escape(fallback)}');background-size:cover;background-position:center;color:white"><div class="hero-copy"><span class="hero-tag">📍 MBARARA, UGANDA</span><h1>{escape(setting('hero_title','Buy Anything in Mbarara'))}</h1><p>{escape(setting('hero_text','Boda Delivers in 30 Min'))}</p><a class="btn dark" href="#products">Shop Now</a></div></section>'''
        else:
            slider=f'''<section class="hero"><div class="hero-copy"><span class="hero-tag">📍 MBARARA, UGANDA</span><h1>{escape(setting('hero_title','Buy Anything in Mbarara'))}</h1><p>{escape(setting('hero_text','Boda Delivers in 30 Min'))}</p><div class="hero-actions"><a class="btn dark" href="#products">Shop Now</a><a class="btn light" href="/?category=Digital">Digital Products</a></div></div></section>'''
    ad_html=f'<a href="{escape(ad["link"] or "#products")}"><img src="{escape(ad["image_url"])}" alt="{escape(ad["shop_name"])} advert" style="width:100%;max-height:150px;object-fit:cover;border-radius:16px"></a>' if ad else ''
    shop_cards=''.join(f'''<article class="shop-tile"><div class="shop-mark">🏪</div><b>{escape(x['shop_name'])}</b><small>{escape(x['shop_category'] or 'Local shop')}</small><small>📍 {escape(x['shop_zone'] or x['shop_location'] or 'Mbarara')}</small>{'<span class="verified-tag">✓ Verified seller</span>' if x['seller_verified'] else '<span class="unverified-tag">Seller profile</span>'}</article>''' for x in shops)
    trust_html="""<section class="trust"><div class="trust-item"><span class="trust-icon">📍</span><div><b>Mbarara focused</b><small>Local sellers and pickup points</small></div></div><div class="trust-item"><span class="trust-icon">🛵</span><div><b>Boda delivery</b><small>Zone-based delivery estimates</small></div></div><div class="trust-item"><span class="trust-icon">🛡️</span><div><b>Payment checks</b><small>Orders confirmed by admin</small></div></div></section>"""
    content=f'''{ad_html}{slider}{trust_html}<div class="section-head"><h2>Shop by Category</h2><a href="#products">Explore all ›</a></div><div class="category-strip">{cats_html}</div>{'<div class="section-head"><h2>🏪 Shops around Mbarara</h2><a href="/?q=">Explore products ›</a></div><div class="shop-grid">'+shop_cards+'</div>' if shop_cards else ''}<div class="section-head"><h2 id="products">🔥 Recommended in Mbarara</h2><a href="/?sort=low">See all ›</a></div><div class="grid">{cards or '<div class="panel">No approved products are available yet. Sellers can submit products for admin approval.</div>'}</div><section class="home-help"><b>Need help shopping?</b><p>Contact ZukaPay support for order, payment or delivery assistance.</p><a class="btn dark" href="/support">Contact support</a></section>'''
    return page(content)

@app.route("/banner/<int:banner_id>/click")
def banner_click(banner_id):
    with db() as c:
        b=c.execute("SELECT link FROM banners WHERE id=? AND active=1",(banner_id,)).fetchone()
        if not b: abort(404)
        c.execute("UPDATE banners SET clicks=clicks+1 WHERE id=?",(banner_id,))
    link=(b['link'] or '').strip()
    if link.startswith('/') and not link.startswith('//'):
        return redirect(link)
    if link.startswith('https://') or link.startswith('http://'):
        return redirect(link)
    return redirect(url_for('home'))

@app.route("/setup-admin", methods=["GET","POST"])
def setup_admin():
    with db() as c:
        exists=c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone()
    if exists: return redirect(url_for("login"))
    if request.method=="POST":
        name=request.form.get("name","").strip()
        phone=clean_phone(request.form.get("phone"))
        password=request.form.get("password","")
        if not name or len(phone)<9 or len(password)<10:
            flash("Enter a name, valid phone and password of at least 10 characters.")
        else:
            try:
                with db() as c:
                    c.execute("INSERT INTO users(name,phone,password,role,created) VALUES(?,?,?,?,?)",
                              (name,phone,generate_password_hash(password),"admin",datetime.utcnow().isoformat()))
                flash("Administrator created. Log in.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("That phone number is already registered.")
    return page("""<section class="panel"><h2>First administrator setup</h2><p>Create your private admin account. This page closes after the first admin is created.</p>
    <form method="post" class="stack"><label class="field">Name<input name="name" required></label>
    <label class="field">Phone<input name="phone" required></label><label class="field">Password (10+ characters)<input type="password" name="password" minlength="10" required></label>
    <button class="btn">Create administrator</button></form></section>""")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        name=request.form.get("name","").strip(); phone=clean_phone(request.form.get("phone")); password=request.form.get("password","")
        role=request.form.get("role","buyer")
        zone=request.form.get("zone","").strip(); landmark=request.form.get("landmark","").strip(); house=request.form.get("house_address","").strip()
        boda_phone=clean_phone(request.form.get("boda_phone") or phone)
        shop_name=request.form.get("shop_name","").strip(); shop_location=request.form.get("shop_location","").strip()
        if role not in ("buyer","seller"): role="buyer"
        valid,err=is_mbarara_address(zone,landmark,house)
        if not name or not re.fullmatch(r"07[0-9]{8}",phone) or not re.fullmatch(r"07[0-9]{8}",boda_phone) or len(password)<8 or not landmark or not house:
            flash("Enter all required details, a valid Ugandan 07 phone number and a password of at least 8 characters.")
        elif not valid: flash(err)
        elif role=="seller" and (not shop_name or not shop_location or not request.form.get("shop_category")):
            flash("Seller registration requires shop name, shop location and selling category.")
        else:
            try:
                with db() as c:
                    c.execute("INSERT INTO users(name,phone,password,role,created,zone,landmark,house_address,boda_phone,shop_name,shop_location,shop_category,shop_zone,shop_landmark,shop_address) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(name,phone,generate_password_hash(password),role,datetime.utcnow().isoformat(),zone,landmark,house,boda_phone,shop_name if role=="seller" else "",shop_location if role=="seller" else "",request.form.get("shop_category","") if role=="seller" else "",zone if role=="seller" else "",landmark if role=="seller" else "",shop_location if role=="seller" else ""))
                flash("Account created. Please log in."); return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("This phone number is already registered.")
    return page('''<section class="panel"><h2>Create your ZukaPay account</h2><form method="post" class="stack" id="registerForm">
    <label class="field">Full name<input name="name" required></label><label class="field">Phone<input name="phone" id="regPhone" required placeholder="07..." pattern="07[0-9]{8}"></label>
    <label class="field">Password<input type="password" name="password" minlength="8" required></label>
    <label class="field">Account type<div class="row"><label><input type="radio" name="role" value="buyer" checked onchange="toggleSeller()"> Buyer</label><label><input type="radio" name="role" value="seller" onchange="toggleSeller()"> Seller</label></div></label>
    <label class="field">Your Zone / Area<select name="zone" required><option value="">Choose your area</option>'''+zone_options()+'''</select></label>
    <label class="field">Landmark / Building<input name="landmark" required placeholder="e.g. Near Mbarara Central Market, Opposite Stanbic Bank"></label>
    <label class="field">Detailed Address / House<input name="house_address" required placeholder="e.g. Plot 12, 2nd floor, Room 4, Blue gate"></label>
    <label class="field">Boda Phone<input name="boda_phone" id="bodaPhone" required placeholder="07..." pattern="07[0-9]{8}"><small>Boda will call this number. Defaults to your phone.</small></label>
    <div id="sellerFields" hidden><h3>Seller shop details</h3><label class="field">Shop Name<input name="shop_name" id="shopName" placeholder="e.g. John's Phone Shop"></label>
    <label class="field">Shop Location / Shop Address<input name="shop_location" id="shopLocation" placeholder="e.g. High Street, Shop No. 5, Mbarara"></label>
    <label class="field">What do you sell?<select name="shop_category" id="shopCategory"><option value="">Choose category</option>'''+''.join(f'<option>{x}</option>' for x in DEFAULT_CATEGORIES)+'''</select></label></div>
    <button class="btn">Register</button></form><p><a href="/login">Already registered? Login</a></p></section>
    <script>function toggleSeller(){const yes=document.querySelector('input[name=role]:checked').value==='seller',box=document.getElementById('sellerFields');box.hidden=!yes;['shopName','shopLocation','shopCategory'].forEach(id=>document.getElementById(id).required=yes)}document.getElementById('regPhone').addEventListener('input',e=>{const b=document.getElementById('bodaPhone');if(!b.dataset.edited)b.value=e.target.value});document.getElementById('bodaPhone').addEventListener('input',e=>e.target.dataset.edited='1');if(!document.getElementById('bodaPhone').value)document.getElementById('bodaPhone').value=document.getElementById('regPhone').value;toggleSeller();</script>''')

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        phone=clean_phone(request.form.get("phone")); password=request.form.get("password","")
        with db() as c: u=c.execute("SELECT * FROM users WHERE phone=? AND COALESCE(deleted_at,'')=''",(phone,)).fetchone()
        if not u:
            flash("Invalid phone or password. If you closed this account, please register again.")
        elif u["suspended"]:
            flash("This account has been suspended. Contact support.")
        elif u["locked_until"] and datetime.fromisoformat(u["locked_until"])>datetime.utcnow():
            flash("Too many failed attempts. Try again later.")
        elif not check_password_hash(u["password"],password):
            failed=u["failed"]+1
            locked=(datetime.utcnow()+timedelta(minutes=15)).isoformat() if failed>=5 else None
            with db() as c: c.execute("UPDATE users SET failed=?,locked_until=? WHERE id=?",(failed,locked,u["id"]))
            flash("Invalid phone or password.")
        else:
            with db() as c: c.execute("UPDATE users SET failed=0,locked_until=NULL WHERE id=?",(u["id"],))
            session.clear(); session.permanent=True; session["uid"]=u["id"]
            return redirect(url_for("admin" if u["role"]=="admin" else "seller" if u["role"]=="seller" else "home"))
    return page("""<section class="panel"><h2>Login</h2><form method="post" class="stack">
    <label class="field">Phone<input name="phone" required></label><label class="field">Password<input name="password" type="password" required></label>
    <button class="btn">Login</button></form><p><a href="/register">Create an account</a></p></section>""")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("home"))

@app.route("/account",methods=["GET","POST"])
@login_required
def account():
    u=current_user()
    if request.method=="POST":
        zone=request.form.get("zone","").strip(); landmark=request.form.get("landmark","").strip(); house=request.form.get("house_address","").strip(); boda=clean_phone(request.form.get("boda_phone"))
        shop_name=request.form.get("shop_name","").strip()[:100]
        shop_location=request.form.get("shop_location","").strip()[:180]
        shop_zone=request.form.get("shop_zone","").strip()
        shop_landmark=request.form.get("shop_landmark","").strip()[:120]
        shop_address=request.form.get("shop_address","").strip()[:220]
        shop_maps_url=request.form.get("shop_maps_url","").strip()[:500]
        business_hours=request.form.get("business_hours","").strip()[:100]
        pickup_instructions=request.form.get("pickup_instructions","").strip()[:220]
        valid,err=is_mbarara_address(zone,landmark,house)
        if not valid: flash(err)
        elif not landmark or not house or not re.fullmatch(r"07[0-9]{8}",boda): flash("Complete your delivery address and enter a valid Ugandan boda phone number.")
        elif u["role"]=="seller" and (not shop_name or not shop_location or shop_zone not in MBARARA_ZONES or not shop_landmark or not shop_address):
            flash("For your business pickup point, enter the shop name, Mbarara zone, landmark and full pickup address.")
        elif shop_maps_url and not (shop_maps_url.startswith("https://maps.google.") or shop_maps_url.startswith("https://www.google.com/maps")):
            flash("Use a valid Google Maps link for your pickup point, or leave it blank.")
        else:
            with db() as c:
                c.execute("UPDATE users SET zone=?,landmark=?,house_address=?,boda_phone=?,shop_name=?,shop_location=?,shop_zone=?,shop_landmark=?,shop_address=?,shop_maps_url=?,business_hours=?,pickup_instructions=? WHERE id=?",
                    (zone,landmark,house,boda,shop_name,shop_location,shop_zone if u["role"]=="seller" else "",shop_landmark if u["role"]=="seller" else "",shop_address if u["role"]=="seller" else "",shop_maps_url if u["role"]=="seller" else "",business_hours if u["role"]=="seller" else "",pickup_instructions if u["role"]=="seller" else "",u["id"]))
            flash("Your profile and saved locations have been updated.")
            return redirect(url_for("account"))
    u=current_user()
    shop_fields=""
    if u["role"]=="seller":
        shop_fields=f'''<div class="location-card" id="business-location"><h2>🏪 Business pickup point</h2><p class="subtle">This is where customers and delivery riders should collect orders. Update it whenever your shop moves.</p>
        <label class="field">Business / shop name<input name="shop_name" maxlength="100" value="{escape(u['shop_name'] or '')}" required></label>
        <label class="field">Shop display address<input name="shop_location" maxlength="180" value="{escape(u['shop_location'] or '')}" placeholder="e.g. High Street, opposite the market" required></label>
        <label class="field">Mbarara pickup zone<select name="shop_zone" required>{zone_options(u['shop_zone'] or u['zone'] or '')}</select></label>
        <label class="field">Nearby landmark<input name="shop_landmark" maxlength="120" value="{escape(u['shop_landmark'] or '')}" placeholder="e.g. Opposite Shell, near the taxi stage" required></label>
        <label class="field">Full pickup address<input name="shop_address" maxlength="220" value="{escape(u['shop_address'] or '')}" placeholder="Building, floor, shop number or village" required></label>
        <label class="field">Google Maps link (optional)<input name="shop_maps_url" type="url" value="{escape(u['shop_maps_url'] or '')}" placeholder="Paste Google Maps share link"></label>
        <label class="field">Business opening hours<input name="business_hours" maxlength="100" value="{escape(u['business_hours'] or '')}" placeholder="e.g. Mon-Sat, 8:00am-7:00pm"></label>
        <label class="field">Pickup instructions (optional)<textarea name="pickup_instructions" rows="2" maxlength="220" placeholder="Instructions for riders and customers">{escape(u['pickup_instructions'] or '')}</textarea></label></div>'''
    current_shop=f'''<div class="location-card"><b>📍 Current pickup point</b><p>{escape(u['shop_name'] or '')}</p><p>{escape(u['shop_address'] or u['shop_location'] or 'Not set')} · {escape(u['shop_zone'] or '')}</p><p class="subtle">{escape(u['shop_landmark'] or '')}</p><div class="location-actions">{('<a class="btn dark" target="_blank" rel="noopener" href="'+escape(u['shop_maps_url'])+'">Open map</a>') if u['shop_maps_url'] else ''}<a class="btn" href="#business-location">Edit pickup point</a></div></div>''' if u["role"]=="seller" else ""
    return page(f'''<h1>My Account & Locations</h1><p class="subtle">Keep your contact and pickup details accurate so customers and riders can find you.</p>{current_shop}<section class="panel"><h2>Personal delivery address</h2><form method="post" class="stack"><label class="field">Your delivery zone<select name="zone" required>{zone_options(u['zone'] or '')}</select></label><label class="field">Landmark<input name="landmark" value="{escape(u['landmark'] or '')}" required></label><label class="field">Detailed home address<input name="house_address" value="{escape(u['house_address'] or '')}" required></label><label class="field">Boda / delivery contact<input name="boda_phone" value="{escape(u['boda_phone'] or u['phone'])}" required></label>{shop_fields}<button class="btn">Save profile & locations</button></form></section><section class="panel" style="border:2px solid #ffb7b7"><h2>Close your account</h2><p>Buyers and sellers can close their login access. ZukaPay will deactivate seller listings and anonymise the personal profile while retaining order, payment and payout records needed for accounting and support.</p><a class="btn red" href="/account/delete">Delete my account</a></section>''')

@app.route("/account/delete", methods=["GET", "POST"])
@login_required
def delete_account():
    u = current_user()
    if not u or u["role"] == "admin":
        abort(403)
    if request.method == "POST":
        password = request.form.get("password", "")
        confirmation = request.form.get("confirmation", "").strip()
        if not check_password_hash(u["password"], password):
            flash("Password was not correct. Your account has not been changed.")
        elif confirmation != "DELETE":
            flash("Type DELETE exactly to confirm account closure.")
        else:
            now = datetime.utcnow().isoformat()
            replacement_phone = f"closed-{u['id']}-{secrets.token_hex(5)}"
            with db() as c:
                # Keep transactions linked to the account for accounting and disputes.
                if u["role"] == "seller":
                    c.execute("UPDATE products SET active=0,is_active=0,status='removed' WHERE seller_id=?", (u["id"],))
                c.execute("DELETE FROM favorites WHERE user_id=?", (u["id"],))
                c.execute("DELETE FROM notifications WHERE user_id=?", (u["id"],))
                c.execute("UPDATE users SET name=?,phone=?,password=?,suspended=1,deleted_at=?,zone='',landmark='',house_address='',boda_phone='',shop_name='',shop_location='',shop_category='',shop_zone='',shop_landmark='',shop_address='',shop_maps_url='',business_hours='',pickup_instructions='',seller_verified=0 WHERE id=?",
                    (f"Closed account #{u['id']}", replacement_phone, generate_password_hash(secrets.token_urlsafe(48)), now, u["id"]))
            session.clear()
            flash("Your ZukaPay account has been closed. Existing order and payment records remain retained for accounting and support.")
            return redirect(url_for("home"))
    return page("""<section class="panel" style="max-width:620px;margin:20px auto;border:2px solid #ffb7b7"><h1>Close your ZukaPay account</h1><p>This action signs you out and disables this account. Seller listings will be removed from the shop. Existing orders, payments, commissions and payout records will be retained so transactions remain traceable.</p><p><b>This cannot be undone from the website.</b> You can register a new account later using your phone number.</p><form method="post" class="stack"><label class="field">Confirm your current password<input type="password" name="password" required autocomplete="current-password"></label><label class="field">Type DELETE to confirm<input name="confirmation" required autocomplete="off" placeholder="DELETE"></label><button class="btn red" type="submit" onclick="return confirm('Close your ZukaPay account? This cannot be undone.')">Permanently close my account</button></form><a class="btn light" href="/account" style="margin-top:10px">Cancel and return to account</a></section>""")


@app.route("/seller/location")
@seller_required
def seller_location():
    return redirect(url_for("account") + "#business-location")

@app.route("/admin/user-location/<int:uid>", methods=["GET","POST"])
@admin_required
def admin_user_location(uid):
    with db() as c:
        target=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
    if not target: abort(404)
    if request.method=="POST":
        zone=request.form.get("zone","").strip(); landmark=request.form.get("landmark","").strip(); house=request.form.get("house_address","").strip()
        shop_zone=request.form.get("shop_zone","").strip(); shop_landmark=request.form.get("shop_landmark","").strip(); shop_address=request.form.get("shop_address","").strip(); shop_location=request.form.get("shop_location","").strip()
        if zone not in MBARARA_ZONES or not landmark or not house:
            flash("Select a valid Mbarara zone and complete the user's delivery address.")
        elif target["role"]=="seller" and (shop_zone not in MBARARA_ZONES or not shop_landmark or not shop_address or not shop_location):
            flash("Complete the seller's pickup zone, landmark, display location and full address.")
        else:
            with db() as c:
                c.execute("UPDATE users SET zone=?,landmark=?,house_address=?,shop_zone=?,shop_landmark=?,shop_address=?,shop_location=? WHERE id=?",(zone,landmark,house,shop_zone if target["role"]=="seller" else "",shop_landmark if target["role"]=="seller" else "",shop_address if target["role"]=="seller" else "",shop_location if target["role"]=="seller" else "",uid))
            flash("User location updated by administrator.")
            return redirect(url_for("admin_users"))
    shop_form=f'''<div class="location-card"><h2>Seller pickup point</h2><label class="field">Shop display location<input name="shop_location" value="{escape(target['shop_location'] or '')}" required></label><label class="field">Pickup zone<select name="shop_zone" required>{zone_options(target['shop_zone'] or target['zone'] or '')}</select></label><label class="field">Pickup landmark<input name="shop_landmark" value="{escape(target['shop_landmark'] or '')}" required></label><label class="field">Full pickup address<input name="shop_address" value="{escape(target['shop_address'] or '')}" required></label></div>''' if target["role"]=="seller" else ""
    return page(f'''<h1>Update location · {escape(target['name'])}</h1><p class="subtle">Admin location correction. This changes the user's current profile, not previously placed orders.</p><section class="panel"><form method="post" class="stack"><h2>Personal delivery address</h2><label class="field">Zone<select name="zone" required>{zone_options(target['zone'] or '')}</select></label><label class="field">Landmark<input name="landmark" value="{escape(target['landmark'] or '')}" required></label><label class="field">Full address<input name="house_address" value="{escape(target['house_address'] or '')}" required></label>{shop_form}<button class="btn">Save location changes</button><a class="btn dark" href="/admin/users">Cancel</a></form></section>''')

@app.route("/product/<int:pid>")
def product(pid):
    with db() as c:
        p=c.execute("SELECT p.*,u.name seller_name,u.phone seller_phone,u.shop_name,u.shop_location,u.zone seller_zone,u.shop_zone,u.shop_landmark,u.shop_address,u.shop_maps_url,u.business_hours,u.pickup_instructions,u.seller_verified FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.id=? AND p.status='approved' AND p.is_active=1 AND (p.is_digital=1 OR p.stock>0) AND p.active=1",(pid,)).fetchone()
        related=c.execute("SELECT * FROM products WHERE status='approved' AND is_active=1 AND active=1 AND (is_digital=1 OR stock>0) AND category=? AND id!=? LIMIT 4",(p["category"],pid)).fetchall() if p else []
        reviews=c.execute("SELECT r.*,u.name buyer_name FROM product_reviews r JOIN users u ON u.id=r.buyer_id WHERE r.product_id=? AND r.active=1 ORDER BY r.id DESC LIMIT 20",(pid,)).fetchall() if p else []
    if not p: abort(404)
    with db() as c: c.execute("UPDATE products SET views=COALESCE(views,0)+1 WHERE id=?",(pid,))
    phone=clean_phone(p["seller_phone"] or ""); wa="256"+phone[1:] if phone.startswith("0") else phone
    img=escape(p["image"] or "https://placehold.co/900x650?text=ZukaPay")
    rel="".join(f'''<article class="card"><a href="/product/{x['id']}"><img src="{escape(x['image'] or 'https://placehold.co/600x450?text=ZukaPay')}" alt="{escape(x['name'])}"><h3>{escape(x['name'])}</h3></a><div class="price">UGX {x['price']:,}</div><a class="btn dark" href="/product/{x['id']}">View product</a></article>''' for x in related)
    seller=escape(p["shop_name"] or p["seller_name"] or "ZukaPay seller"); area=escape(p["shop_zone"] or p["seller_zone"] or p["shop_location"] or "Mbarara"); verified_badge="<span class='badge green'>✓ Verified seller</span>" if p['seller_verified'] else "<span class='badge'>Seller not yet verified</span>"
    old_html=f"<div class=\"old\">UGX {p['old_price']:,}</div>" if p["old_price"] else ""
    wa_html=f'<a class="btn green" target="_blank" rel="noopener" href="https://wa.me/{wa}">Chat Seller on WhatsApp</a>' if wa else ""
    review_html=''.join(f"<article class='panel'><b>{'⭐'*rv['rating']} · {escape(rv['buyer_name'])}</b><p>{escape(rv['review'])}</p><small>Verified purchase · {escape(rv['created'])}</small></article>" for rv in reviews)
    content=f'''<div class="product-layout"><div><img class="product-main-image" src="{img}" alt="{escape(p['name'])}"></div><div><h1>{escape(p['name'])}</h1><div class="price" style="font-size:22px">UGX {p['price']:,}</div>{old_html}<p><span class="badge green">✓ In Stock in Mbarara</span></p><p>{escape(p['description'])}</p><p class="muted">{escape(p['category'])} · {p['stock']} available</p><div class="seller-box"><b>🏪 {seller}</b> {verified_badge}<p>📍 Pickup: {escape(p['shop_address'] or p['shop_location'] or 'Mbarara')} · {area}</p><p class="subtle">Landmark: {escape(p['shop_landmark'] or 'Contact seller for directions')} · Hours: {escape(p['business_hours'] or 'Confirm with seller')}</p>{('<p>'+escape(p['pickup_instructions'])+'</p>') if p['pickup_instructions'] else ''}{('<a class="btn light" target="_blank" rel="noopener" href="'+escape(p['shop_maps_url'])+'">Open pickup point in Maps</a>') if p['shop_maps_url'] else ''}{wa_html}</div><div class="delivery-box"><b>🛵 Delivery around Mbarara</b><p>Kamukuzi - UGX 2,000 - 15-20 min<br>Kisenyi - UGX 3,000 - 20-30 min</p></div><form method="post" action="/add/{pid}" class="stack"><label class="field">Quantity<input type="number" name="qty" value="1" min="1" max="{max(1,p['stock'])}"></label><button class="btn dark">Add to Cart</button><button class="btn" type="submit" name="buy_now" value="1">Buy Now</button></form></div></div><a class='btn light' href='/product/{pid}/message'>Message seller</a><section class='panel'><h3>Customer reviews</h3>{review_html or '<p>No reviews yet. Verified buyers can review after delivery.</p>'}<form method='post' action='/product/{pid}/review' class='stack'><label class='field'>Your rating<select name='rating'><option value='5'>5 stars</option><option value='4'>4 stars</option><option value='3'>3 stars</option><option value='2'>2 stars</option><option value='1'>1 star</option></select></label><textarea name='review' rows='2' maxlength='1000' placeholder='Share your experience after delivery'></textarea><button class='btn'>Submit verified review</button></form></section><div class="section-head"><h2>Related Products</h2></div><div class="grid">{rel or '<p>No related products yet.</p>'}</div>'''
    return page(content)

@app.post("/add/<int:pid>")
def add_cart(pid):
    with db() as c: p=c.execute("SELECT id,stock,active,status,is_active FROM products WHERE id=?",(pid,)).fetchone()
    if not p or not p["active"] or p["status"]!="approved" or not p["is_active"] or p["stock"]<1: flash("Product is unavailable.")
    else:
        try: qty=max(1,min(20,int(request.form.get("qty",1))))
        except ValueError: qty=1
        cart=cart_data(); cart[str(pid)]=min(p["stock"],int(cart.get(str(pid),0))+qty); session["cart"]=cart
        flash("Added to cart.")
    if request.form.get("buy_now")=="1": return redirect(url_for("checkout"))
    return redirect(request.referrer or url_for("home"))

@app.route("/cart")
def cart():
    cart=cart_data(); items=[]; subtotal=0; all_digital=True
    with db() as c:
        for key,qty in cart.items():
            p=c.execute("SELECT * FROM products WHERE id=? AND active=1 AND status='approved' AND is_active=1 AND (is_digital=1 OR stock>0)",(int(key),)).fetchone()
            if p:
                q=min(int(qty),p["stock"]); line=q*p["price"]; subtotal+=line
                all_digital=all_digital and bool(p["is_digital"])
                items.append((p,q,line))
    rows="".join(f"""<tr><td><a href="/product/{p['id']}">{escape(p['name'])}</a></td><td>{q}</td><td>UGX {line:,}</td>
    <td><form method="post" action="/cart/remove/{p['id']}"><button class="btn small red">Remove</button></form></td></tr>""" for p,q,line in items)
    content=f"""<h1>Your cart</h1><section class="panel">{'<table><tr><th>Product</th><th>Qty</th><th>Total</th><th></th></tr>'+rows+'</table>' if rows else '<p>Your cart is empty.</p>'}
    <h3>Subtotal: UGX {subtotal:,}</h3>{'<a class="btn" href="/checkout">Proceed to checkout</a>' if items else '<a class="btn" href="/">Continue shopping</a>'}</section>"""
    return page(content)

@app.post("/cart/remove/<int:pid>")
def remove_cart(pid):
    cart=cart_data(); cart.pop(str(pid),None); session["cart"]=cart; return redirect(url_for("cart"))

@app.route("/checkout",methods=["GET","POST"])
@login_required
def checkout():
    cart=cart_data()
    if not cart: return redirect(url_for("cart"))
    u=current_user(); items=[]; subtotal=0; all_digital=True
    with db() as c:
        for key,qty in cart.items():
            p=c.execute("SELECT * FROM products WHERE id=? AND active=1 AND status='approved' AND is_active=1 AND (is_digital=1 OR stock>0)",(int(key),)).fetchone()
            if not p or (not p["is_digital"] and p["stock"]<int(qty)):
                flash("A product is unavailable or has insufficient stock.")
                return redirect(url_for("cart"))
            q=int(qty); subtotal+=p["price"]*q
            all_digital=all_digital and bool(p["is_digital"])
            items.append((p,q))

    zone=request.form.get("zone",u["zone"] or "Kamukuzi")
    landmark=request.form.get("landmark",u["landmark"] or "").strip()
    house=request.form.get("house_address",u["house_address"] or "").strip()
    boda=clean_phone(request.form.get("boda_phone",u["boda_phone"] or u["phone"]))
    delivery_type=request.form.get("delivery_type","boda")
    if all_digital:
        delivery_type="digital"; zone="Digital - No Delivery"; fee=0; estimate="Instant digital delivery"
    elif delivery_type=="pickup":
        zone="Pickup - Mbarara Shop"; fee=0; estimate="Pickup · 8am-8pm"
    else:
        if zone not in MBARARA_ZONES: fee=0; estimate=""
        else:
            fee=zones().get(zone,MBARARA_ZONES[zone]["fee"]) if setting("delivery_enabled","1")=="1" else 0
            estimate=MBARARA_ZONES[zone]["time"]

    mtn_code=setting("merchant_code","").strip()
    mtn_name=setting("merchant_name","ZukaPay Mbarara").strip() or "ZukaPay Mbarara"
    airtel_code=setting("airtel_merchant_code","").strip()
    airtel_name=setting("airtel_merchant_name","ZukaPay Mbarara").strip() or "ZukaPay Mbarara"
    if request.method=="POST":
        if not all_digital and delivery_type!="pickup":
            valid,err=is_mbarara_address(zone,landmark,house)
            if not valid:
                flash(err); return redirect(url_for("checkout"))
            if not re.fullmatch(r"07[0-9]{8}",boda):
                flash("Enter a valid boda phone number."); return redirect(url_for("checkout"))
        if delivery_type=="pickup":
            landmark="ZukaPay Shop, High Street, Mbarara (Near Central Market)"
            house="Pickup counter"; boda=u["phone"]
        pay_method=request.form.get("pay_method","MTN MoMo Pay")
        if pay_method not in ("MTN MoMo Pay","Airtel Money"):
            flash("Choose MTN MoMo Pay or Airtel Money."); return redirect(url_for("checkout"))
        chosen_code=mtn_code if pay_method=="MTN MoMo Pay" else airtel_code
        if not chosen_code:
            flash("This payment method is not configured yet. Please choose the other method or contact ZukaPay.")
            return redirect(url_for("checkout"))
        ref=request.form.get("pay_ref","").strip()[:120]
        if not ref:
            flash("Enter the mobile-money transaction ID after paying."); return redirect(url_for("checkout"))
        with db() as c:
            if not all_digital and delivery_type!="pickup":
                c.execute("UPDATE users SET zone=?,landmark=?,house_address=?,boda_phone=? WHERE id=?",(zone,landmark,house,boda,u["id"]))
            fee_index=next((i for i,(product,qty) in enumerate(items) if not product["is_digital"]),0)
            for index,(p,q) in enumerate(items):
                c.execute("INSERT INTO orders(buyer_id,seller_id,product_id,qty,total,zone,boda_fee,landmark,house_address,boda_phone,delivery_type,estimated_time,status,pay_method,pay_ref,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (u["id"],p["seller_id"],p["id"],q,p["price"]*q,zone,fee if index==fee_index and not all_digital else 0,landmark,house,boda,delivery_type,estimate,"waiting_payment",pay_method,ref,datetime.utcnow().isoformat()))
                new_order_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
                order_event(new_order_id,'waiting_payment','Order placed; payment verification pending.',c)
                smart_notify(p['seller_id'],f"New order #{new_order_id} received. Verify payment status before dispatch.",c)
                if not p["is_digital"]:
                    c.execute("UPDATE products SET stock=stock-? WHERE id=?",(q,p["id"]))
        session["cart"]={}
        flash("Order submitted. Admin will verify your mobile-money payment before dispatch.")
        return redirect(url_for("my_orders"))

    total=subtotal+fee
    pickup_display="block" if delivery_type=="pickup" else "none"
    boda_checked="checked" if delivery_type!="pickup" else ""
    pickup_checked="checked" if delivery_type=="pickup" else ""
    zone_html=zone_options(zone if zone in MBARARA_ZONES else "Kamukuzi",setting("delivery_enabled","1")=="1")
    location_form="" if all_digital else (f'''<section class="panel stack"><h2>📍 Delivery details</h2>
    <div class="field"><b>Delivery type</b>
      <label><input type="radio" name="delivery_type" id="deliveryBoda" value="boda" {boda_checked} onchange="toggleDelivery()"> Delivery by Boda · Zone fee</label>
      <label><input type="radio" name="delivery_type" id="deliveryPickup" value="pickup" {pickup_checked} onchange="toggleDelivery()"> Pickup at ZukaPay Shop · FREE</label>
    </div>
    <div id="deliveryFields" class="stack"><label class="field">Delivery zone<select name="zone">{zone_html}</select></label>
      <label class="field">Landmark<input name="landmark" value="{escape(landmark)}" placeholder="Near Central Market"></label>
      <label class="field">House / detailed address<input name="house_address" value="{escape(house)}" placeholder="Plot 12, 2nd floor"></label>
      <label class="field">Boda phone<input name="boda_phone" value="{escape(boda)}" placeholder="07XXXXXXXX"></label>
    </div>
    <div id="pickupInfo" class="notice" style="display:{pickup_display}">📍 Pickup: ZukaPay Shop, High Street, Mbarara (Near Central Market). Open 8am-8pm.</div>
    </section>
    <script>
    function toggleDelivery(){{
      const pickup=document.getElementById('deliveryPickup').checked;
      document.getElementById('deliveryFields').style.display=pickup?'none':'grid';
      document.getElementById('pickupInfo').style.display=pickup?'block':'none';
      const z=document.querySelector('select[name=zone]'),o=z&&z.options[z.selectedIndex];
      const f=pickup?0:Number(o?.dataset.fee||0);
      document.getElementById('deliveryFee').textContent=f.toLocaleString('en-US');
      document.getElementById('checkoutTotal').textContent=({subtotal}+f).toLocaleString('en-US');
      document.getElementById('payAmount').textContent=({subtotal}+f).toLocaleString('en-US');
    }}
    document.querySelector('select[name=zone]')?.addEventListener('change',toggleDelivery);
    </script>''')

    item_rows="".join(f'''<div class="row checkout-item"><div style="display:flex;align-items:center;gap:10px;min-width:0"><img src="{escape(p["image"] or "https://placehold.co/90x90?text=ZukaPay")}" style="width:62px;height:62px;object-fit:cover;border-radius:10px"><div><b>{escape(p["name"])}</b><small>Qty {q}</small></div></div><b>UGX {p["price"]*q:,}</b></div>''' for p,q in items)
    digital_notice='<div class="notice">💳 Digital - No Delivery Needed. Your code will appear in Orders after payment verification.</div>' if all_digital else ''

    def payment_card(method,code,name,ussd,app_steps,ussd_steps,enabled):
        safe_code=escape(code if code else "Not configured by admin")
        safe_name=escape(name)
        disabled_note="<p class='payment-unavailable'>This payment method is not available yet. Please choose the other option.</p>" if not enabled else ""
        disabled_attr="disabled" if not enabled else ""
        prefix='mtn' if method=='MTN MoMo Pay' else 'airtel'
        copy_button=f'''<button type="button" class="btn small dark" onclick="copyPaymentText('{prefix}Code',this)" {disabled_attr}>Copy merchant code</button>''' if enabled else ""
        ussd_button=f'''<a class="btn small" href="tel:{ussd.replace('#','%23')}">Open dialer · {ussd}</a><button type="button" class="btn small light" onclick="copyText('{ussd}',this)">Copy USSD code</button>''' if enabled else ""
        return f'''<div class="payment-detail" id="{prefix}PaymentBox" style="display:none">
          <div class="merchant-code-row"><div><small>Merchant code</small><div class="pay-code" id="{prefix}Code">{safe_code}</div></div>{copy_button}</div>
          <p>Merchant name: <b>{safe_name}</b></p><p>Amount to pay: <b>UGX <span class="pay-amount">{total:,}</span></b></p><p>Reference: <b>Your ZukaPay phone number</b></p>{disabled_note}
          <div class="pay-instructions"><h4>Pay using the {"MTN MoMo" if method=='MTN MoMo Pay' else "MyAirtel"} app</h4><ol>{''.join(f'<li>{step}</li>' for step in app_steps)}</ol>
          <h4>Pay using USSD</h4><div class="ussd-actions">{ussd_button}</div><ol>{''.join(f'<li>{step}</li>' for step in ussd_steps)}</ol></div>
        </div>'''

    mtn_box=payment_card("MTN MoMo Pay",mtn_code,mtn_name,"*165*3#",
        ["Open the MTN MoMo app and sign in.","Choose Pay / MoMoPay or Pay Merchant (menu wording may vary).","Enter the ZukaPay merchant code shown above.","Enter the exact amount and your phone number as reference if requested.","Check that the merchant name is ZukaPay Mbarara, then confirm with your MoMo PIN."],
        ["Dial *165*3# on your MTN line.","Choose Option 1: Merchant Code.","Enter the ZukaPay merchant code shown above.","Enter the exact amount and check the merchant details.","Confirm using your MTN MoMo PIN. Wait for the SMS receipt."],bool(mtn_code))
    airtel_box=payment_card("Airtel Money",airtel_code,airtel_name,"*185*9#",
        ["Open the MyAirtel app and sign in.","Choose Airtel Money Pay / Pay Merchant.","Enter the ZukaPay merchant number shown above.","Enter the exact amount and a reference if requested.","Check the merchant details and confirm with your Airtel Money PIN."],
        ["Dial *185*9# on your Airtel line.","Follow the prompts to enter the merchant number shown above.","Enter the exact amount and reference when requested.","Check the merchant details carefully.","Confirm with your Airtel Money PIN and wait for the SMS receipt."],bool(airtel_code))

    default_method="MTN MoMo Pay" if mtn_code or not airtel_code else "Airtel Money"
    content=f'''<h1>Checkout</h1><form method="post" class="stack" id="checkoutForm">
    <section class="panel"><h2>🛒 Cart Summary</h2>{item_rows}
      <div class="summary-line">Items: <b>UGX {subtotal:,}</b></div>
      <div class="summary-line">Boda: <b>UGX <span id="deliveryFee">{fee:,}</span></b></div>
      <div class="summary-line total-line">Total: <b>UGX <span id="checkoutTotal">{total:,}</span></b></div>
    </section>{digital_notice}{location_form}
    <section class="panel stack"><h2>💳 Choose how to pay</h2><p>Select the mobile money network you want to use. Only the matching payment instructions and merchant code will open.</p>{"<div class=notice><b>Digital product:</b> after payment, wait for admin verification. Then enter the product access code on your order page to unlock a one-time private download.</div>" if all_digital else ""}
      <input type="hidden" name="pay_method" id="payMethod" value="{default_method}">
      <div class="payment-choices">
        <button type="button" class="payment-choice {'selected' if default_method=='MTN MoMo Pay' else ''}" id="chooseMtn" onclick="choosePayment('MTN MoMo Pay')" {'disabled' if not mtn_code else ''}>
          <span class="network-logo mtn-logo">MTN</span><span><b>MTN MoMo</b><small>{'Pay with MTN Mobile Money' if mtn_code else 'Not configured yet'}</small></span><span class="choice-check">✓</span>
        </button>
        <button type="button" class="payment-choice {'selected' if default_method=='Airtel Money' else ''}" id="chooseAirtel" onclick="choosePayment('Airtel Money')" {'disabled' if not airtel_code else ''}>
          <span class="network-logo airtel-logo">A</span><span><b>Airtel Money</b><small>{'Pay with Airtel Money' if airtel_code else 'Not configured yet'}</small></span><span class="choice-check">✓</span>
        </button>
      </div>
      {mtn_box}{airtel_box}
      <label class="field">Mobile money transaction ID <input name="pay_ref" required maxlength="120" placeholder="Enter the transaction ID from your SMS"></label>
      <p class="muted">After paying, enter the transaction ID from your payment confirmation SMS. Your order stays pending until ZukaPay verifies the payment.</p>
    </section>
    <button class="btn dark checkout-submit">I Have Paid - Place Order</button>
    </form>
    <style>
      .payment-choices{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
      .payment-choice{{min-width:0;display:flex;align-items:center;gap:9px;text-align:left;padding:12px;border:2px solid #e4e4e4;border-radius:14px;background:#fff;color:#111;cursor:pointer;min-height:76px}}
      .payment-choice.selected{{border-color:#111;background:#fff8d6;box-shadow:0 0 0 2px #ffd600}}
      .payment-choice:disabled{{opacity:.48;cursor:not-allowed}}
      .payment-choice>span:nth-child(2){{display:grid;gap:3px;min-width:0}}
      .payment-choice small{{font-size:11px;color:#555;line-height:1.3}}
      .network-logo{{width:42px;height:42px;flex:0 0 42px;border-radius:10px;display:grid;place-items:center;font-size:13px;font-weight:950}}
      .mtn-logo{{background:#ffdf00;color:#111}}.airtel-logo{{background:#ed1c24;color:#fff;font-size:25px}}
      .choice-check{{margin-left:auto;display:none;background:#111;color:#fff;border-radius:50%;width:22px;height:22px;text-align:center;line-height:22px;font-weight:900}}
      .payment-choice.selected .choice-check{{display:block}}
      .payment-detail{{background:#fff8e1;border:1.5px solid #111;border-radius:16px;padding:14px;display:grid;gap:8px;min-width:0}}
      .merchant-code-row{{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}}
      .merchant-code-row small{{font-weight:800;color:#555}}
      .pay-code{{font-size:25px;font-weight:950;letter-spacing:1px;overflow-wrap:anywhere;color:#111}}
      .pay-instructions{{border-top:1px solid #e4d69a;padding-top:8px}}
      .pay-instructions h4{{margin:9px 0 4px;font-size:14px}}
      .pay-instructions ol{{padding-left:21px;margin:5px 0 10px;line-height:1.55;font-size:13px}}
      .ussd-actions{{display:flex;gap:8px;flex-wrap:wrap}}
      .payment-unavailable{{color:#c00;font-weight:800}}
      .checkout-submit{{width:100%;min-height:48px}}
      @media(max-width:420px){{.payment-choices{{grid-template-columns:1fr}}.merchant-code-row{{align-items:flex-start}}}}
    </style>
    <script>
    function choosePayment(method){{
      document.getElementById('payMethod').value=method;
      const mtn=method==='MTN MoMo Pay';
      document.getElementById('mtnPaymentBox').style.display=mtn?'grid':'none';
      document.getElementById('airtelPaymentBox').style.display=mtn?'none':'grid';
      document.getElementById('chooseMtn').classList.toggle('selected',mtn);
      document.getElementById('chooseAirtel').classList.toggle('selected',!mtn);
    }}
    function copyText(value,button){{
      if(navigator.clipboard&&window.isSecureContext){{navigator.clipboard.writeText(value).then(()=>{{let old=button.textContent;button.textContent='Copied!';setTimeout(()=>button.textContent=old,1600);}}).catch(()=>alert('Please copy this code: '+value));}}
      else{{window.prompt('Copy this code',value);}}
    }}
    function copyPaymentText(id,button){{const el=document.getElementById(id);if(el)copyText(el.textContent.trim(),button);}}
    choosePayment('{default_method}');
    </script>'''
    return page(content)

@app.route("/orders")
@login_required
def my_orders():
    u=current_user()
    with db() as c: orders=c.execute("SELECT o.*,p.name,p.image,p.is_digital FROM orders o JOIN products p ON p.id=o.product_id WHERE o.buyer_id=? ORDER BY o.id DESC",(u["id"],)).fetchall()
    rows=""
    for o in orders:
        delivered=o["status"] in ("paid","delivered"); digital=bool(o["is_digital"])
        status='Delivered' if delivered else ('Pending' if o['status']=='waiting_payment' else o['status'].replace('_',' ').title())
        cls='delivered' if delivered else ('waiting' if o['status']=='waiting_payment' else 'pending')
        code=(f'''<div class="digital-code"><b>🔐 Your one-time digital access code</b><p><code id="accessCode{o['id']}">{escape(o['delivery_code'])}</code> <button type="button" class="btn small" onclick="navigator.clipboard.writeText(document.getElementById('accessCode{o['id']}').innerText)">Copy code</button></p><p>Enter this code to unlock your private download. It can be used once for this paid order.</p><a class="btn dark" href="/digital/unlock/{o['id']}">{'Download used · New payment required' if o['digital_downloaded_at'] else 'Enter code and download'}</a></div>''' if delivered and digital and o["delivery_code"] else '')
        msg=('<p style="color:#00A651;font-weight:850">Payment verified · Digital product ready</p>' if digital else '<p style="color:#00A651;font-weight:850">Delivered · Enjoy your purchase!</p>') if delivered else '<p style="color:#FF6D00;font-weight:800">⏳ Waiting for payment verification.</p>'
        destination='Digital - No delivery needed' if digital else f"{escape(o['zone'])} - {escape(o['landmark'])} - {escape(o['house_address'])} - Boda will call {escape(o['boda_phone'])}"
        rows+=f'''<article class="order-card" data-status="{cls}" data-digital="{'yes' if digital else 'no'}"><div class="row"><b>Order #{o['id']}</b><span class="order-status {cls}">{escape(status)}</span></div><div class="row" style="justify-content:flex-start"><img src="{escape(o['image'] or 'https://placehold.co/100x100?text=Z')}" style="width:76px;height:76px;object-fit:cover;border-radius:12px"><div><b>{escape(o['name'])}</b><p>Qty {o['qty']} · UGX {o['total']+o['boda_fee']:,}</p></div></div>{msg}{code}<p><b>Delivery to:</b> {destination}</p><p class="muted">{escape(o['estimated_time'])}</p><a class="btn dark" href="/orders/{o['id']}/track">Track Order</a></article>'''
    content=f'''<h1>My Orders</h1><div class="order-tabs"><button class="btn dark small" onclick="filterOrders('all',this)">All ({len(orders)})</button><button class="btn light small" onclick="filterOrders('delivered',this)">Delivered</button><button class="btn light small" onclick="filterOrders('digital',this)">Digital</button><button class="btn light small" onclick="filterOrders('waiting',this)">Pending</button></div><div id="orderList">{rows or '<div class="panel">No orders yet. Start shopping!</div>'}</div><script>function filterOrders(kind,b){{document.querySelectorAll('.order-tabs button').forEach(x=>x.className='btn light small');b.className='btn dark small';document.querySelectorAll('.order-card').forEach(x=>x.style.display=(kind==='all'||(kind==='delivered'&&x.dataset.status==='delivered')||(kind==='waiting'&&x.dataset.status==='waiting')||(kind==='digital'&&x.dataset.digital==='yes'))?'block':'none')}}</script>'''
    return page(content)

@app.route("/digital/unlock/<int:oid>", methods=["GET", "POST"])
@login_required
def digital_unlock(oid):
    u=current_user()
    with db() as c:
        o=c.execute("SELECT o.*,p.name,p.is_digital FROM orders o JOIN products p ON p.id=o.product_id WHERE o.id=? AND o.buyer_id=?",(oid,u["id"])).fetchone()
    if not o or not o["is_digital"]: abort(404)
    if o["status"]!="paid":
        return page('<section class="panel"><h1>Digital product locked</h1><p>Payment must be verified by ZukaPay admin before access is available.</p><a class="btn" href="/orders">Back to orders</a></section>')
    if o["digital_downloaded_at"]:
        return page('<section class="panel"><h1>Download already used</h1><p>This one-time download has been completed. To download again, place and pay for a new order.</p><a class="btn dark" href="/account">Return to dashboard</a></section>')
    if request.method=="POST":
        entered=request.form.get("digital_code","").strip(); expected=o["delivery_code"] or ""
        if not expected or not secrets.compare_digest(entered,expected):
            flash("That digital code is incorrect. Check the code supplied for this product.")
            return redirect(url_for("digital_unlock",oid=oid))
        token=secrets.token_urlsafe(32)
        with db() as c:
            c.execute("UPDATE orders SET digital_download_token=? WHERE id=? AND buyer_id=? AND digital_downloaded_at=''",(token,oid,u["id"]))
        session[f"digital_token_{oid}"]=token
        content=f'''<section class="panel"><h1>Access approved</h1><p>Your one-time download is starting.</p><p><b>{escape(o['name'])}</b></p><p id="downloadStatus">Preparing secure download…</p><a class="btn dark" href="/digital/download/{oid}" target="_blank" rel="noopener">Tap here if download does not start</a></section><iframe id="digitalDownloadFrame" style="display:none"></iframe><script>document.getElementById('digitalDownloadFrame').src='/digital/download/{oid}';document.getElementById('downloadStatus').textContent='Download started. Returning to your dashboard…';setTimeout(()=>location.href='/account',3000);</script>'''
        return page(content)
    content=f'''<section class="panel stack"><h1>🔐 Unlock your digital product</h1><p>Payment for <b>{escape(o['name'])}</b> has been confirmed.</p><p>Enter the digital access code provided for this product. The file can be downloaded once for this paid order. After the download starts, you will be returned to your dashboard and the order will be locked again.</p><form method="post" class="stack"><label class="field">Digital access code<input name="digital_code" required autocomplete="off" placeholder="Enter your product code"></label><button class="btn dark">Verify code and download</button></form><a href="/orders" class="btn light">Back to orders</a></section>'''
    return page(content)

@app.get("/digital/download/<int:oid>")
@login_required
def digital_download(oid):
    u=current_user(); token=session.get(f"digital_token_{oid}")
    if not token: abort(403)
    with db() as c:
        o=c.execute("SELECT o.*,p.is_digital FROM orders o JOIN products p ON p.id=o.product_id WHERE o.id=? AND o.buyer_id=?",(oid,u["id"])).fetchone()
        if not o or not o["is_digital"] or o["status"]!="paid" or o["digital_downloaded_at"] or not o["digital_download_token"] or not secrets.compare_digest(token,o["digital_download_token"]): abort(403)
        file_path=Path(o["digital_file_path"] or "").resolve()
        if not file_path.is_file(): abort(404)
        changed=c.execute("UPDATE orders SET digital_downloaded_at=?,digital_download_token='' WHERE id=? AND buyer_id=? AND digital_downloaded_at=''",(datetime.utcnow().isoformat(),oid,u["id"]))
        if changed.rowcount != 1: abort(403)
    session.pop(f"digital_token_{oid}",None)
    return send_file(file_path,as_attachment=True,download_name=o["digital_file_name"] or "digital-product",conditional=True)

@app.post("/orders/<int:oid>/cancel")
@login_required
def cancel_order(oid):
    u=current_user()
    with db() as c:
        o=c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=?",(oid,u["id"])).fetchone()
        if o and o["status"]=="waiting_payment":
            c.execute("UPDATE orders SET status='cancelled' WHERE id=?",(oid,))
            c.execute("UPDATE products SET stock=stock+? WHERE id=? AND is_digital=0",(o["qty"],o["product_id"]))
            flash("Order cancelled.")
        else: flash("This order cannot be cancelled.")
    return redirect(url_for("my_orders"))

@app.route("/seller",methods=["GET","POST"])
@seller_required
def seller():
    u=current_user()
    if request.method=="POST":
        return redirect(url_for("seller_add_product"))
    with db() as c:
        ps=c.execute("SELECT * FROM products WHERE seller_id=? ORDER BY id DESC",(u["id"],)).fetchall()
        bal=c.execute("SELECT balance FROM users WHERE id=?",(u["id"],)).fetchone()["balance"]
        os_=c.execute("SELECT * FROM orders WHERE seller_id=? ORDER BY id DESC LIMIT 30",(u["id"],)).fetchall()
        paid=c.execute("SELECT COALESCE(SUM(amount),0) n FROM payouts WHERE seller_id=? AND status='pending'",(u["id"],)).fetchone()["n"]
        today=datetime.utcnow().date().isoformat()
        revenue_today=c.execute("SELECT COALESCE(SUM(total),0) n FROM orders WHERE seller_id=? AND status IN ('paid','delivered') AND substr(created,1,10)=?",(u["id"],today)).fetchone()["n"]
        new_orders=c.execute("SELECT COUNT(*) n FROM orders WHERE seller_id=? AND status='waiting_payment'",(u["id"],)).fetchone()["n"]
        to_ship=c.execute("SELECT COUNT(*) n FROM orders WHERE seller_id=? AND status='paid'",(u["id"],)).fetchone()["n"]
    cats="".join(f'<option>{escape(x["name"])}</option>' for x in db().execute("SELECT name FROM categories WHERE active=1"))
    product_rows="".join(f'<tr><td>{escape(p["name"])}</td><td>UGX {p["price"]:,}</td><td>{p["stock"]}</td><td>{"Active" if p["active"] else "Pending/hidden"}</td></tr>' for p in ps)
    content=f"""<h1>Welcome Back, {escape(u['name'])}</h1><section class="panel" style="background:#fff4b8"><b>🏪 {escape(u['shop_name'] or u['name'])}</b><br>{escape(u['shop_address'] or u['shop_location'] or 'Shop location not set')} · {escape(u['shop_zone'] or u['zone'] or '')}<br>{escape(u['shop_landmark'] or '')}<br>{escape(u['phone'])}</section><p>{'⭐ Verified Premium Seller' if u['is_premium'] and u['premium_until'] and u['premium_until']>datetime.utcnow().isoformat() else 'Free Seller · 5 free product listings'}</p><div class="adminnav"><a class="btn dark" href="/seller/upgrade">⭐ Upgrade · UGX 30,000/month</a><a class="btn" href="/seller/location">📍 Update pickup point</a><a class="btn" href="/seller/products">🛍️ My Products</a><a class="btn" href="/seller/orders">📦 Buyer orders</a><a class="btn" href="/seller/boost">🚀 Boost products</a></div><div class="stats"><div class="stat">Revenue Today<h2>UGX {revenue_today:,}</h2></div><div class="stat">New Orders<h2>{new_orders}</h2></div><div class="stat">To Ship<h2>{to_ship}</h2></div><div class="stat" style="background:#FFD600;color:#111">Balance<h2>UGX {bal:,}</h2></div></div><a class="btn dark" href="/payout/request">Request Payout</a>
    <section class="panel"><h2>Manage your products</h2><p>Add physical items or upload digital eBooks, notes, videos and audio files from the product manager. New listings are sent to admin for approval.</p><a class="btn dark" href="/seller/add-product">＋ Add or manage products</a></section>
    <section class="panel"><h2>Your products</h2><table><tr><th>Name</th><th>Price</th><th>Stock</th><th>Status</th></tr>{product_rows}</table></section>
    <section class="panel"><h2>Request payout</h2><p>Minimum payout: UGX 20,000. Pending requests reserve your balance.</p><div class="notice"><b>How payouts work:</b> choose MTN or Airtel, enter the phone number that should receive the money, and submit. Admin sends the net amount to that number and then marks it paid. The merchant codes below are for paying ZukaPay at checkout, not for receiving your seller payout.<p><b>MTN merchant:</b> {escape(setting("merchant_name","ZukaPay Mbarara"))} · {escape(setting("merchant_code","") or "Not configured")}<br><b>Airtel merchant:</b> {escape(setting("airtel_merchant_name","ZukaPay Mbarara"))} · {escape(setting("airtel_merchant_code","") or "Not configured")}</p></div>
    <p>Withdrawal fee: higher of UGX {money_setting("withdrawal_fee",WITHDRAWAL_FEE):,} or {rate_setting("withdrawal_fee_rate",WITHDRAWAL_FEE_RATE*100)*100:.1f}%. Example: UGX 100,000 request; fee and net are calculated before approval.</p><form method="post" action="/payout/request" class="stack"><label class="field">Amount UGX<input type="number" name="amount" min="20000" required></label>
    <label class="field">Payout network<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Receiving phone number<input name="phone" required></label><button class="btn">Request payout</button></form></section>"""
    return page(content)


@app.route("/seller/orders")
@seller_required
def seller_orders():
    u=current_user()
    with db() as c:
        rows=c.execute("SELECT o.*,p.name,b.name buyer_name FROM orders o JOIN products p ON p.id=o.product_id JOIN users b ON b.id=o.buyer_id WHERE o.seller_id=? ORDER BY o.id DESC",(u["id"],)).fetchall()
    body=''.join(f'<tr><td>#{o["id"]} · {escape(o["name"])}</td><td>{escape(o["buyer_name"])}</td><td>{escape(o["zone"])} - {escape(o["landmark"])} - {escape(o["house_address"])}</td><td>{escape(o["boda_phone"])}</td><td>{escape(o["estimated_time"])}</td><td>{escape(o["status"])}</td></tr>' for o in rows)
    return page(f'<h1>Seller orders and delivery addresses</h1><section class="panel"><table><tr><th>Order</th><th>Buyer</th><th>Full delivery address</th><th>Boda phone</th><th>ETA</th><th>Status</th></tr>{body}</table></section>')

@app.route("/seller/boost-payment/<int:pid>", methods=["GET","POST"])
@seller_required
def seller_boost(pid):
    u=current_user()
    with db() as c: product=c.execute("SELECT * FROM products WHERE id=? AND seller_id=?",(pid,u["id"])).fetchone()
    if not product: abort(404)
    if request.method=="POST":
        try: days=int(request.form.get("days","7"))
        except ValueError: days=7
        if days not in (7,30): days=7
        amount=money_setting("boost_price",BOOST_PRICE) if days==7 else money_setting("boost_price_30",BOOST_PRICE_30)
        ref=request.form.get("pay_ref","").strip()
        if not ref: flash("Enter the MTN MoMo transaction ID after payment.")
        else:
            with db() as c: c.execute("INSERT INTO boosts(product_id,seller_id,days,amount,pay_ref,pay_method,created) VALUES(?,?,?,?,?,?,?)",(pid,u["id"],days,amount,ref,request.form.get("pay_method","MTN MoMo Pay"),datetime.utcnow().isoformat()))
            flash("Boost request submitted. Admin will verify payment.")
            return redirect(url_for("seller"))
    return page(f'''<section class="panel"><h1>Boost {escape(product["name"])}</h1><p>7 days: UGX {money_setting("boost_price",BOOST_PRICE):,} · 30 days: UGX {money_setting("boost_price_30",BOOST_PRICE_30):,}</p><p>Use the official ZukaPay payment instructions, then enter your transaction ID.</p><form method="post" class="stack"><label class="field">Duration<select name="days"><option value="7">7 days · UGX {money_setting("boost_price",BOOST_PRICE):,}</option><option value="30">30 days · UGX {money_setting("boost_price_30",BOOST_PRICE_30):,}</option></select></label><label class="field">Payment method<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Transaction ID<input name="pay_ref" required></label><button class="btn">Submit boost payment</button></form></section>''')

@app.route("/seller/boost", methods=["GET"])
@seller_required
def seller_boost_list():
    u=current_user()
    with db() as c: ps=c.execute("SELECT id,name FROM products WHERE seller_id=? ORDER BY id DESC",(u["id"],)).fetchall()
    links="".join(f'<p>{escape(x["name"])} — <a class="btn small" href="/seller/boost/{x["id"]}">Boost</a></p>' for x in ps)
    return page("<section class='panel'><h1>Promote a product</h1>"+(links or "No products yet.")+"</section>")

@app.route("/seller/upgrade", methods=["GET","POST"])
@seller_required
def seller_upgrade():
    u=current_user()
    if request.method=="POST":
        ref=request.form.get("pay_ref","").strip()
        if not ref: flash("Enter the MTN transaction ID after payment.")
        else:
            with db() as c: c.execute("INSERT INTO subscriptions(seller_id,amount,pay_ref,pay_method,created) VALUES(?,?,?,?,?)",(u["id"],money_setting("subscription_price",SUBSCRIPTION_PRICE),ref,request.form.get("pay_method","MTN MoMo Pay"),datetime.utcnow().isoformat()))
            flash("Premium subscription payment submitted for verification.")
            return redirect(url_for("seller"))
    return page(f'''<section class="panel"><h1>Premium Seller</h1><h2>UGX {money_setting("subscription_price",SUBSCRIPTION_PRICE):,} / 30 days</h2><ul><li>Unlimited product listings</li><li>5% commission on physical sales</li><li>Verified Seller badge</li></ul><p>Use the official ZukaPay merchant payment instructions and submit your transaction ID for verification.</p><form method="post" class="stack"><label class="field">Payment method<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Transaction ID<input name="pay_ref" required></label><button class="btn">Submit subscription payment</button></form></section>''')

@app.post("/payout/request")
@seller_required
def payout_request():
    u=current_user()
    try: amount=int(request.form.get("amount","0"))
    except ValueError: amount=0
    phone=clean_phone(request.form.get("phone"))
    with db() as c:
        user=c.execute("SELECT balance FROM users WHERE id=?",(u["id"],)).fetchone()
        reserved=c.execute("SELECT COALESCE(SUM(amount),0) n FROM payouts WHERE seller_id=? AND status='pending'",(u["id"],)).fetchone()["n"]
        if amount<20000 or amount>user["balance"]-reserved or len(phone)<9:
            flash("Payout amount is invalid or exceeds your available balance.")
        else:
            fee=max(money_setting("withdrawal_fee",WITHDRAWAL_FEE),int(round(amount*rate_setting("withdrawal_fee_rate",WITHDRAWAL_FEE_RATE*100))))
            net=max(0,amount-fee)
            payout_method=request.form.get("pay_method","MTN MoMo Pay")
            if payout_method not in ("MTN MoMo Pay","Airtel Money"):
                flash("Choose MTN or Airtel for your payout."); return redirect(url_for("seller"))
            c.execute("INSERT INTO payouts(seller_id,amount,phone,status,created,fee,net_amount,pay_method) VALUES(?,?,?,'pending',?,?,?,?)",
                      (u["id"],amount,phone,datetime.utcnow().isoformat(),fee,net,payout_method))
            flash(f"Payout request: UGX {amount:,}; fee UGX {fee:,}; you receive UGX {net:,} after admin sends payment.")
    return redirect(url_for("seller"))

@app.route("/admin")
@admin_required
def admin():
    with db() as c:
        users=c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        products=c.execute("SELECT COUNT(*) n FROM products").fetchone()["n"]
        orders=c.execute("SELECT COUNT(*) n FROM orders").fetchone()["n"]
        waiting=c.execute("SELECT COUNT(*) n FROM orders WHERE status='waiting_payment'").fetchone()["n"]
        sales=c.execute("SELECT COALESCE(SUM(total),0) n FROM orders WHERE status IN ('paid','delivered')").fetchone()["n"]
        pending=c.execute("SELECT COUNT(*) n FROM payouts WHERE status='pending'").fetchone()["n"]
        commission=c.execute("SELECT COALESCE(SUM(commission_earned),0) n FROM orders WHERE status IN ('paid','delivered')").fetchone()["n"]
        boda=c.execute("SELECT COALESCE(SUM(boda_profit),0) n FROM orders WHERE status='delivered'").fetchone()["n"]
        boost=c.execute("SELECT COALESCE(SUM(amount),0) n FROM boosts WHERE status='active'").fetchone()["n"]
        subs=c.execute("SELECT COALESCE(SUM(amount),0) n FROM subscriptions WHERE status='active'").fetchone()["n"]
        listing=c.execute("SELECT COALESCE(SUM(amount),0) n FROM listing_payments WHERE status='approved'").fetchone()["n"]
        ads=c.execute("SELECT COALESCE(SUM(amount),0) n FROM ads").fetchone()["n"]
        withdrawal=c.execute("SELECT COALESCE(SUM(fee),0) n FROM payouts WHERE status='approved'").fetchone()["n"]
        digital=c.execute("SELECT COALESCE(SUM(commission_earned),0) n FROM orders o JOIN products p ON p.id=o.product_id WHERE o.status IN ('paid','delivered') AND p.is_digital=1").fetchone()["n"]
        physical=commission-digital
        premium_sellers=c.execute("SELECT name,phone,premium_until FROM users WHERE is_premium=1 AND premium_until>? ORDER BY premium_until DESC",(datetime.utcnow().isoformat(),)).fetchall()
        trend=c.execute("SELECT substr(created,1,10) day,COALESCE(SUM(total),0) amount FROM orders WHERE status IN ('paid','delivered') AND created>=? GROUP BY substr(created,1,10) ORDER BY day",((datetime.utcnow()-timedelta(days=6)).date().isoformat(),)).fetchall()
    trend_map={r["day"]:r["amount"] for r in trend}; max_trend=max(trend_map.values(),default=0) or 1
    chart_bars=''.join(f'<div class="chart-column"><div class="chart-track"><span style="height:{max(4,int(trend_map.get((datetime.utcnow().date()-timedelta(days=i)).isoformat(),0)/max_trend*100))}%"></span></div><small>{(datetime.utcnow().date()-timedelta(days=i)).strftime("%a")}</small></div>' for i in reversed(range(7)))
    grand=commission+boda+boost+subs+listing+ads+withdrawal
    earn_boxes=f"""<div class='stats earnings-grid'><div class='stat'>Total Commission Earned<h2>UGX {commission:,}</h2><small>Digital {digital:,} · Physical {physical:,}</small></div><div class='stat'>Total Boda Profit<h2>UGX {boda:,}</h2></div><div class='stat'>Total Boost Earnings<h2>UGX {boost:,}</h2></div><div class='stat'>Total Subscription Earnings<h2>UGX {subs:,}</h2></div><div class='stat'>Total Listing Fees<h2>UGX {listing:,}</h2></div><div class='stat'>Total Ad Earnings<h2>UGX {ads:,}</h2></div><div class='stat'>Total Withdrawal Fees<h2>UGX {withdrawal:,}</h2></div><div class='stat' style='background:#ffd600;color:#111'>GRAND TOTAL ADMIN EARNINGS<h2>UGX {grand:,}</h2></div></div>"""
    content=f"""<h1>Administrator control centre</h1><div class="adminnav">{''.join(f'<a class="btn small" href="/admin/orders?tier={t}">{t}</a>' for t in ["All","Town","Close","Nearby","Pickup","Digital","Other"])}</div>{earn_boxes}<div class="stats">
    <div class="stat">Users<h2>{users}</h2></div><div class="stat">Products<h2>{products}</h2></div>
    <div class="stat">Orders<h2>{orders}</h2></div><div class="stat">Awaiting payment<h2>{waiting}</h2></div>
    <div class="stat">Recorded product sales<h2>UGX {sales:,}</h2></div><div class="stat">Pending payouts<h2>{pending}</h2></div></div>
    <section class="panel"><h2>Revenue Trend</h2><div class="revenue-chart">{chart_bars}</div><small>Confirmed product sales · last 7 days</small></section><div class="adminnav"><a class="btn" href="/admin/settings">⚙ Settings</a><a class="btn" href="/admin/products">Products</a>
    <a class="btn" href="/admin/users">Users</a><a class="btn" href="/admin/orders">Orders & payments</a>
    <a class="btn" href="/admin/categories">Categories</a><a class="btn" href="/admin/payouts">Payouts</a><a class="btn" href="/admin/revenue-requests">Revenue requests</a><a class="btn" href="/admin/add_ad">Add home advert</a><a class="btn" href="/admin/banners">Homepage banners</a><a class="btn" href="/admin/reports">Reports</a><a class="btn" href="/admin/delivery">Delivery dispatch</a><a class="btn" href="/admin/riders">Riders</a><a class="btn" href="/admin/verification">Seller verification</a><a class="btn" href="/admin/support">Support tickets</a><a class="btn" href="/admin/refunds">Refund requests</a><a class="btn" href="/admin/audit">Admin audit log</a><a class="btn" href="/admin/stock-alerts">Low stock</a></div><section class="panel"><h3>Premium sellers</h3>{''.join(f'<p>{escape(x["name"])} · {escape(x["phone"])} · until {escape(x["premium_until"])}</p>' for x in premium_sellers) or 'No active premium sellers yet.'}</section>
    <section class="panel"><h3>Important</h3><p>Payment verification is manual. Confirm the transaction in your MTN merchant account before marking an order paid. Never approve a payout until you have actually sent the money.</p></section>"""
    return page(content)

@app.route("/admin/settings",methods=["GET","POST"])
@admin_required
def admin_settings():
    if request.method=="POST":
        try:
            logo=uploaded_image("logo_file",setting("logo","🛵"))
            hero_image=uploaded_image("hero_file",setting("hero_image",""))
        except ValueError as e: flash(str(e)); return redirect(url_for("admin_settings"))
        zone_values=dict(BODA_FEES); rider_values=dict(BODA_RIDER_PAY)
        for line in request.form.get("zone_fees","").splitlines():
            if ":" in line:
                key,value=line.rsplit(":",1); key=key.strip()
                try:
                    if key in MBARARA_ZONES: zone_values[key]=max(0,int(value.strip()))
                except ValueError: pass
        for line in request.form.get("rider_fees","").splitlines():
            if ":" in line:
                key,value=line.rsplit(":",1); key=key.strip()
                try:
                    if key in MBARARA_ZONES: rider_values[key]=max(0,int(value.strip()))
                except ValueError: pass
        values={"site_name":request.form.get("site_name","ZukaPay").strip()[:60],"logo":logo,
        "hero_title":request.form.get("hero_title","").strip()[:160],"hero_text":request.form.get("hero_text","").strip()[:500],"announcement":request.form.get("announcement","").strip()[:500],"hero_emoji":request.form.get("hero_emoji","🛍️ 🛵").strip()[:40],
        "merchant_code":request.form.get("merchant_code","").strip()[:100],"merchant_name":request.form.get("merchant_name","").strip()[:100],
        "airtel_merchant_code":request.form.get("airtel_merchant_code","").strip()[:100],"airtel_merchant_name":request.form.get("airtel_merchant_name","").strip()[:100],
        "zones":json.dumps(zone_values),"rider_pay":json.dumps(rider_values),"hero_image":hero_image,"support_phone":clean_phone(request.form.get("support_phone","")),"support_whatsapp":clean_phone(request.form.get("support_whatsapp","")),"support_email":request.form.get("support_email","").strip()[:150],
        "maintenance":"1" if request.form.get("maintenance")=="1" else "0","delivery_enabled":"1" if request.form.get("delivery_enabled")=="1" else "0"}
        numeric={"commission_rate":(0,50),"digital_commission_rate":(0,50),"premium_commission_rate":(0,50),"withdrawal_fee_rate":(0,20)}
        for key,(lo,hi) in numeric.items():
            try: values[key]=str(max(lo,min(hi,float(request.form.get(key,"0")))))
            except ValueError: values[key]=setting(key,"10")
        for key,default in (("boost_price",BOOST_PRICE),("boost_price_30",BOOST_PRICE_30),("subscription_price",SUBSCRIPTION_PRICE),("listing_fee",LISTING_FEE),("ad_banner_price",AD_BANNER_PRICE),("withdrawal_fee",WITHDRAWAL_FEE)):
            try: values[key]=str(max(0,int(request.form.get(key,str(default)))))
            except ValueError: values[key]=str(default)
        for k,v in values.items(): save_setting(k,v)
        flash("Branding, both merchant codes and marketplace settings saved."); return redirect(url_for("admin_settings"))
    def val(k): return escape(setting(k,""))
    content=f'''<h1>Admin settings</h1><p>Upload real image files or use an emoji for your brand logo. Images are stored in SQLite as image data, so no external image URL is required.</p><form method="post" enctype="multipart/form-data" class="panel stack">
    <h3>Brand and homepage</h3><label class="field">Marketplace name<input name="site_name" value="{val('site_name')}"></label><label class="field">Logo / icon image upload<input type="file" name="logo_file" accept="image/*"></label><label class="field">Or logo emoji<input name="logo" value="{val('logo') if not val('logo').startswith('data:image/') else ''}" maxlength="12"></label><label class="field">Homepage title<input name="hero_title" value="{val('hero_title')}"></label><label class="field">Homepage text<textarea name="hero_text">{val('hero_text')}</textarea></label><label class="field">Banner emoji / illustration<input name="hero_emoji" value="{val('hero_emoji') or '🛍️ 🛵'}" placeholder="🛍️ 🛵 🎁"></label><label class="field">Banner image upload<input type="file" name="hero_file" accept="image/*"></label><label class="field">Or banner image URL<input name="hero_image_value" value="{val('hero_image') if not val('hero_image').startswith('data:image/') else ''}" placeholder="https://..."></label><label class="field">Announcement<textarea name="announcement">{val('announcement')}</textarea></label>
    <h3>MTN MoMo Pay</h3><label class="field">MTN merchant code<input name="merchant_code" value="{val('merchant_code')}"></label><label class="field">MTN merchant name<input name="merchant_name" value="{val('merchant_name')}"></label>
    <h3>Airtel Money</h3><label class="field">Airtel merchant code<input name="airtel_merchant_code" value="{val('airtel_merchant_code')}"></label><label class="field">Airtel merchant name<input name="airtel_merchant_name" value="{val('airtel_merchant_name')}"></label>
    <h3>Commission rates (%)</h3><label class="field">Physical commission<input type="number" step="0.1" name="commission_rate" value="{val('commission_rate')}"></label><label class="field">Digital commission<input type="number" step="0.1" name="digital_commission_rate" value="{val('digital_commission_rate')}"></label><label class="field">Premium physical commission<input type="number" step="0.1" name="premium_commission_rate" value="{val('premium_commission_rate')}"></label>
    <h3>Mbarara delivery prices (one zone per line: Zone:UGX)</h3><textarea name="zone_fees" rows="12">{escape(chr(10).join(f'{k}:{v}' for k,v in zones().items()))}</textarea><h3>Actual boda rider payments (one zone per line: Zone:UGX)</h3><textarea name="rider_fees" rows="12">{escape(chr(10).join(f'{k}:{v}' for k,v in rider_payments().items()))}</textarea>
    <h3>Seven earning settings (UGX)</h3>'''+''.join(f'<label class="field">{label}<input type="number" min="0" name="{key}" value="{money_setting(key,default)}"></label>' for key,label,default in [("boost_price","7-day boost",BOOST_PRICE),("boost_price_30","30-day boost",BOOST_PRICE_30),("subscription_price","Premium subscription",SUBSCRIPTION_PRICE),("listing_fee","Extra listing fee",LISTING_FEE),("ad_banner_price","Weekly advert",AD_BANNER_PRICE),("withdrawal_fee","Minimum withdrawal fee",WITHDRAWAL_FEE)])+f'''<label class="field">Withdrawal percentage fee<input type="number" step="0.1" name="withdrawal_fee_rate" value="{val('withdrawal_fee_rate')}"></label><h3>Support contacts</h3><label class="field">Phone<input name="support_phone" value="{val('support_phone')}"></label><label class="field">WhatsApp<input name="support_whatsapp" value="{val('support_whatsapp')}"></label><label class="field">Email<input name="support_email" value="{val('support_email')}"></label><label><input type="checkbox" name="delivery_enabled" value="1" {'checked' if setting('delivery_enabled','1')=='1' else ''}> Enable delivery</label><label><input type="checkbox" name="maintenance" value="1" {'checked' if setting('maintenance','0')=='1' else ''}> Maintenance mode</label><button class="btn">Save all settings</button></form>'''
    return page(content)

# ============================================================
# PRODUCT MANAGER - Seller and Admin (additive, legacy DB safe)
# ============================================================
PRODUCT_MANAGER_CSS = '''
<style>
.pm-page{max-width:1120px;margin:auto}.pm-head{position:sticky;top:0;z-index:20;background:#FFD600;color:#111;margin:-15px -11px 16px;padding:15px 14px;box-shadow:0 4px 14px #0002}
.pm-head h1{font-size:21px;margin:0;font-weight:950;color:#111}.pm-actions{display:grid;gap:9px;margin:12px 0}.pm-btn{display:flex;align-items:center;justify-content:center;min-height:42px;padding:10px 13px;border:0;border-radius:10px;font-weight:850;text-align:center;cursor:pointer;text-decoration:none}.pm-yellow{background:#FFD600;color:#111}.pm-black{background:#111;color:#fff}.pm-red{background:#fff;color:#d71920;border:1.5px solid #d71920}.pm-green{background:#00A651;color:white}.pm-purple{background:#7137b8;color:white}.pm-grey{background:#e8e8e8;color:#777}.pm-stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px;margin:13px 0}.pm-stat{background:#fff;border-radius:15px;padding:14px;box-shadow:0 4px 15px #11100012;border:1px solid #eee;min-width:0}.pm-stat small{display:block;font-weight:750;color:#666}.pm-stat b{font-size:22px;color:#111}.pm-search{width:100%;border-radius:25px!important;background:#fff!important;margin:7px 0 12px}.pm-tabs{display:flex;gap:7px;overflow-x:auto;padding:3px 0 12px}.pm-tab{white-space:nowrap;border-radius:22px;background:#fff;color:#111;border:1px solid #ddd;padding:8px 13px;font-size:12px;font-weight:850}.pm-tab.active{background:#111;color:#fff;border-color:#111}.pm-card{background:#fff;border:1px solid #ececec;border-radius:16px;padding:13px;margin:10px 0;box-shadow:0 5px 17px #11100010;display:grid;grid-template-columns:80px minmax(0,1fr);gap:11px;min-width:0}.pm-card img{width:80px;height:80px;object-fit:cover;border-radius:12px;background:#f4f4f4}.pm-info{min-width:0}.pm-name{font-size:16px;font-weight:900;color:#111;line-height:1.3;overflow-wrap:anywhere}.pm-price{font-size:16px;font-weight:950;color:#111}.pm-old{font-size:11px;color:#888;text-decoration:line-through}.pm-meta{font-size:12px;color:#555;margin-top:4px}.pm-status{display:inline-block;border-radius:30px;padding:5px 9px;font-size:10px;font-weight:900;margin:7px 0}.pm-status.approved,.pm-status.active{background:#d9f7e6;color:#087a3b}.pm-status.pending{background:#fff0d8;color:#a85b00}.pm-status.rejected,.pm-status.flagged{background:#ffe0e0;color:#c00000}.pm-status.out{background:#eee;color:#666}.pm-buttons{display:grid;grid-template-columns:1fr;gap:7px;margin-top:10px}.pm-buttons form{margin:0}.pm-buttons .pm-btn{width:100%;min-height:40px}.pm-sellerbox{background:#FFF8E1;border-radius:12px;padding:10px;margin-top:10px;font-size:12px;overflow-wrap:anywhere}.pm-sellerbox a{font-weight:850;text-decoration:underline}.pm-form{background:#fff;border-radius:16px;padding:16px;box-shadow:0 5px 18px #1111}.pm-form label{display:grid;gap:6px;font-size:13px;font-weight:800;color:#333;margin:10px 0}.pm-form input,.pm-form select,.pm-form textarea{width:100%;border:1px solid #ddd;border-radius:12px;padding:12px;background:#fff}.pm-form textarea{min-height:110px}.pm-form .pm-radio{display:flex;gap:16px;flex-wrap:wrap}.pm-form .pm-radio label{display:flex;align-items:center;gap:7px}.pm-form input[type=radio]{width:auto}.pm-toggle{display:flex;align-items:center;gap:8px;font-size:12px;font-weight:800;margin-top:8px}.pm-toggle input{width:20px;height:20px}.pm-empty{background:#fff;border-radius:16px;padding:28px 18px;text-align:center;box-shadow:0 5px 18px #1111}.pm-adminstats{grid-template-columns:repeat(3,minmax(0,1fr))}.pm-adminstats .pm-stat b{font-size:20px}.pm-adminstats .pending-number{color:#d71920}.pm-card-actions{display:grid;gap:7px;margin-top:10px}.pm-card-actions form{margin:0}.pm-card-actions .pm-btn{width:100%}
@media(min-width:700px){.pm-head{margin:-30px -22px 18px;padding:16px 22px}.pm-stats{grid-template-columns:repeat(4,minmax(0,1fr))}.pm-adminstats{grid-template-columns:repeat(3,minmax(0,1fr))}.pm-card{grid-template-columns:80px minmax(0,1fr) 170px;align-items:start}.pm-buttons,.pm-card-actions{align-self:center}.pm-actions{display:flex}.pm-actions>*{flex:1}.pm-form{max-width:760px;margin:auto}.pm-adminstats .pm-stat b{font-size:24px}}
</style>'''

def pm_image_upload(field="image_file", current=""):
    f=request.files.get(field)
    if not f or not f.filename: return current
    raw_name=secure_filename(f.filename)
    ext=raw_name.rsplit(".",1)[-1].lower() if "." in raw_name else ""
    if ext not in ("jpg","jpeg","png","webp","gif"):
        raise ValueError("Use a JPG, PNG, WEBP or GIF product image.")
    f.seek(0,2); size=f.tell(); f.seek(0)
    if size>5*1024*1024: raise ValueError("Product image must be 5 MB or smaller.")
    import uuid
    folder=Path(app.root_path)/"static"/"uploads"
    folder.mkdir(parents=True,exist_ok=True)
    filename=f"product_{uuid.uuid4().hex}.{ext}"
    f.save(folder/filename)
    return "/static/uploads/"+filename

DIGITAL_EXTENSIONS = {
    "ebook": {"pdf", "epub"},
    "notes": {"pdf", "doc", "docx", "ppt", "pptx", "txt", "zip"},
    "video": {"mp4", "webm", "mov"},
    "audio": {"mp3", "m4a", "wav", "ogg"},
    "other": {"pdf", "epub", "doc", "docx", "ppt", "pptx", "txt", "zip", "mp4", "webm", "mov", "mp3", "m4a", "wav", "ogg"},
}

def digital_storage_dir():
    db_parent = Path(DB_PATH).expanduser().resolve().parent if os.path.isabs(DB_PATH) else Path(app.root_path) / "instance"
    folder = db_parent / "zuka_digital_files"
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def pm_digital_upload(current_path="", current_name=""):
    f = request.files.get("digital_file")
    if not f or not f.filename:
        return current_path, current_name, None
    original = secure_filename(f.filename)
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    kind = request.form.get("digital_kind", "ebook")
    allowed = DIGITAL_EXTENSIONS.get(kind, DIGITAL_EXTENSIONS["other"])
    if ext not in allowed:
        raise ValueError("File type does not match the selected digital product type. Allowed: " + ", ".join(sorted(allowed)))
    limits = {"video": 500*1024*1024, "audio": 100*1024*1024, "ebook": 50*1024*1024, "notes": 50*1024*1024, "other": 100*1024*1024}
    f.seek(0, 2); size=f.tell(); f.seek(0)
    if size <= 0 or size > limits.get(kind, 100*1024*1024):
        raise ValueError("File is empty or too large for this product type (maximum 500 MB for video, 100 MB for audio, 50 MB for ebooks/notes).")
    import uuid
    filename = f"digital_{uuid.uuid4().hex}.{ext}"
    destination = digital_storage_dir() / filename
    f.save(destination)
    return str(destination), original, size

def pm_status(p):
    if int(p["stock"] or 0)<=0: return "out"
    if p["status"]=="approved": return "active" if p["is_active"] else "hidden"
    return p["status"] or "pending"

def pm_card_image(value):
    return escape(value or "https://placehold.co/160x160?text=ZukaPay")

@app.route("/seller/products",methods=["GET","POST"])
@seller_required
def seller_products():
    u=current_user()
    if u["role"]!="seller": abort(403)
    if request.method=="POST":
        pid=request.form.get("id")
        with db() as c:
            p=c.execute("SELECT id FROM products WHERE id=? AND seller_id=?",(pid,u["id"])).fetchone()
            if p and request.form.get("action")=="toggle":
                current=c.execute("SELECT is_active FROM products WHERE id=?",(pid,)).fetchone()[0]
                new=0 if current else 1
                c.execute("UPDATE products SET is_active=?,active=? WHERE id=?",(new,new,pid))
                flash("Product hidden from buyers." if not new else "Product made visible (if approved and in stock).")
        return redirect(url_for("seller_products"))
    q=request.args.get("q","").strip(); tab=request.args.get("filter","All")
    with db() as c:
        base="SELECT * FROM products WHERE seller_id=?"; args=[u["id"]]
        if q: base+=" AND (name LIKE ? OR category LIKE ?)"; args += [f"%{q}%",f"%{q}%"]
        allp=c.execute(base,args).fetchall()
        counts={"All":len(allp),"Active":sum(1 for x in allp if x["status"]=="approved" and x["is_active"] and x["stock"]>0),"Out of Stock":sum(1 for x in allp if x["stock"]<=0),"Pending":sum(1 for x in allp if x["status"]=="pending")}
        filtered=[x for x in allp if tab=="All" or (tab=="Active" and x["status"]=="approved" and x["is_active"] and x["stock"]>0) or (tab=="Out of Stock" and x["stock"]<=0) or (tab=="Pending" and x["status"]=="pending")]
        total_views=sum(int(x["views"] or 0) for x in allp)
        balance=c.execute("SELECT balance FROM users WHERE id=?",(u["id"],)).fetchone()[0]
    cards=""
    for p in filtered:
        st=pm_status(p); label={"active":"Active","hidden":"Hidden","pending":"Pending Admin Approval","rejected":"Rejected","out":"Out of Stock"}.get(st,st.title())
        boost=f'<div class="pm-meta">🚀 Boosted until {escape((p["boost_until"] or "")[:10])}</div>' if p["is_boosted"] and p["boost_until"] and p["boost_until"]>datetime.utcnow().isoformat() else ""
        toggle=f'''<form method="post"><input type="hidden" name="id" value="{p['id']}"><button class="pm-btn {'pm-green' if p['is_active'] else 'pm-grey'}" name="action" value="toggle">{'● ON · Hide' if p['is_active'] else '○ OFF · Show'}</button></form>''' if p["status"]=="approved" else ""
        cards+=f'''<article class="pm-card"><img src="{pm_card_image(p['image'])}" alt="Product"><div class="pm-info"><div class="pm-name">{escape(p['name'])}</div><div class="pm-price">UGX {p['price']:,}</div>{f'<div class="pm-old">UGX {p["old_price"]:,}</div>' if p['old_price'] else ''}<div class="pm-meta">Stock: {p['stock']} · 👁️ {p['views']} views · {escape(p['category'])}</div><span class="pm-status {st}">{label}</span>{boost}{toggle}</div><div class="pm-buttons"><a class="pm-btn pm-black" href="/seller/edit-product/{p['id']}">Edit</a><form method="post" action="/seller/delete-product/{p['id']}" onsubmit="return confirm('Are you sure you want to delete this product?')"><button class="pm-btn pm-red">Delete</button></form><a class="pm-btn pm-yellow" href="/seller/boost/{p['id']}">Boost · UGX {money_setting('boost_price',BOOST_PRICE):,}</a></div></article>'''
    active_count=counts["Active"]
    content=f'''{PRODUCT_MANAGER_CSS}<div class="pm-page"><div class="pm-head"><h1>🛵 ZukaPay - My Products</h1></div><div class="pm-actions"><a class="pm-btn pm-yellow" href="/seller/add-product">＋ Add New Product</a><div class="pm-meta" style="align-self:center">Available balance: <b>UGX {balance:,}</b></div></div><form method="get"><input class="pm-search" name="q" value="{escape(q)}" placeholder="Search my products..."></form><nav class="pm-tabs">'''+''.join(f'<a class="pm-tab {"active" if tab==name else ""}" href="/seller/products?filter={quote(name)}&q={quote(q)}">{name} ({counts[name]})</a>' for name in ("All","Active","Out of Stock","Pending"))+f'''</nav><div class="pm-stats"><div class="pm-stat"><small>Total Products</small><b>{len(allp)}</b></div><div class="pm-stat"><small>Active</small><b>{active_count}</b></div><div class="pm-stat"><small>Out of Stock</small><b>{counts['Out of Stock']}</b></div><div class="pm-stat"><small>Total Views</small><b>{total_views:,}</b></div></div>{cards or '<div class="pm-empty"><h3>You have no products yet.</h3><p>Tap + Add New Product to start selling in Mbarara.</p><a class="pm-btn pm-yellow" href="/seller/add-product">＋ Add New Product</a></div>'}</div>'''
    return page(content)

@app.route("/seller/add-product",methods=["GET","POST"])
@seller_required
def seller_add_product():
    u=current_user()
    if u["role"]!="seller": abort(403)
    return pm_product_form(u)

def pm_product_form(u, product=None):
    editing = product is not None
    if request.method == "POST":
        name=request.form.get("name","").strip(); category=request.form.get("category","").strip()
        try:
            price=int(request.form.get("price","")); old=max(0,int(request.form.get("old_price","0") or 0)); stock=int(request.form.get("stock",""))
        except ValueError:
            flash("Enter a valid price and stock."); return redirect(request.path)
        kind=request.form.get("type","physical")
        if kind not in ("physical","digital"): kind="physical"
        digital_kind=request.form.get("digital_kind","ebook")
        if digital_kind not in DIGITAL_EXTENSIONS: digital_kind="ebook"
        code=""; desc=request.form.get("description","").strip()
        try:
            image=pm_image_upload(current=product["image"] if product else "")
            file_path,file_name,file_size=pm_digital_upload(product["digital_file_path"] if product else "",product["digital_file_name"] if product else "")
        except ValueError as e:
            flash(str(e)); return redirect(request.path)
        if not name or category not in DEFAULT_CATEGORIES or price<0 or stock<0 or not desc or not image:
            flash("Complete all required fields and upload a product image."); return redirect(request.path)
        if kind=="digital" and not file_path:
            flash("Digital products need the actual eBook, notes, video or audio file uploaded."); return redirect(request.path)
        digital=1 if kind=="digital" else 0
        if digital: stock=999999
        with db() as c:
            if editing:
                status=product["status"]
                if status=="rejected" or (kind=="digital" and (kind!=product["type"] or file_path!=product["digital_file_path"])):
                    status="pending"
                c.execute("UPDATE products SET name=?,category=?,price=?,old_price=?,stock=?,image=?,description=?,type=?,code=?,is_digital=?,digital_code=?,digital_kind=?,digital_file_path=?,digital_file_name=?,digital_file_size=?,status=?,is_active=1,active=1 WHERE id=? AND seller_id=?",(name,category,price,old,stock,image,desc,kind,code,digital,code,digital_kind,file_path if digital else "",file_name if digital else "",file_size or 0,status,product["id"],u["id"]))
            else:
                c.execute("INSERT INTO products(name,price,old_price,category,image,description,seller_id,stock,is_digital,digital_code,active,created,status,is_active,type,code,views,is_boosted,is_featured,is_flagged,digital_kind,digital_file_path,digital_file_name,digital_file_size) VALUES(?,?,?,?,?,?,?,?,?,?,1,?,'pending',1,?,?,0,0,0,0,?,?,?,?)",(name,price,old,category,image,desc,u["id"],stock,digital,code,datetime.utcnow().isoformat(),kind,code,digital_kind,file_path if digital else "",file_name if digital else "",file_size or 0))
        flash("Product updated." if editing else "Product sent to Admin for approval.")
        return redirect(url_for("admin_products" if u["role"]=="admin" else "seller_products"))

    val=lambda key,default="": escape(product[key] if product and product[key] is not None else default)
    cat_opts=''.join(f'<option value="{escape(x)}" {"selected" if product and product["category"]==x else ""}>{escape(x)}</option>' for x in DEFAULT_CATEGORIES)
    typeval=product["type"] if product else "physical"
    heading="Edit Product" if editing else "Add New Product"
    image_preview=f'<img src="{pm_card_image(product["image"])}" style="width:100px;height:100px;object-fit:cover;border-radius:12px">' if editing and product["image"] else ""
    image_required="" if editing else "required"
    physical_checked="checked" if typeval=="physical" else ""
    digital_checked="checked" if typeval=="digital" else ""
    digital_hidden="" if typeval=="digital" else "hidden"
    digital_kind=product["digital_kind"] if product else "ebook"
    kind_options=''.join(f'<option value="{k}" {"selected" if digital_kind==k else ""}>{label}</option>' for k,label in (("ebook","eBook"),("notes","Notes / Documents"),("video","Video"),("audio","Audio"),("other","Other digital file")))
    existing_file=f'<p class="pm-meta">Current file: {escape(product["digital_file_name"] or "Uploaded file")}</p>' if product and product["digital_file_path"] else ""
    content=f'''{PRODUCT_MANAGER_CSS}<div class="pm-page"><div class="pm-head"><h1>🛵 ZukaPay - {heading}</h1></div><form class="pm-form" method="post" enctype="multipart/form-data"><label>Product Name *<input name="name" required value="{val('name')}"></label><label>Category *<select name="category" required>{cat_opts}</select></label><label>Price UGX *<input name="price" type="number" min="0" required value="{val('price')}"></label><label>Old Price UGX<input name="old_price" type="number" min="0" value="{val('old_price','0')}"></label><label>Stock *<input name="stock" type="number" min="0" required value="{val('stock','1')}"></label><label>Product Image *<input name="image_file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" {image_required}></label>{image_preview}<label>Description *<textarea name="description" required>{val('description')}</textarea></label><label>Product Type *</label><div class="pm-radio"><label><input type="radio" name="type" value="physical" {physical_checked} onchange="document.getElementById('digitalCode').hidden=true"> Physical - Boda Delivery</label><label><input type="radio" name="type" value="digital" {digital_checked} onchange="document.getElementById('digitalCode').hidden=false"> Digital Product</label></div><div id="digitalCode" {digital_hidden}><label>Digital file type<select name="digital_kind">{kind_options}</select></label><label>Upload digital file *<input type="file" name="digital_file" accept=".pdf,.epub,.doc,.docx,.ppt,.pptx,.txt,.zip,.mp4,.webm,.mov,.mp3,.m4a,.wav,.ogg"><small>Actual eBook, notes, video or audio file. Stored privately, not in a public uploads folder.</small></label>{existing_file}<p class="pm-meta">ZukaPay will generate a unique access code for each paid order after admin verifies payment. The buyer enters that code before the one-time download.</p></div><button class="pm-btn pm-yellow" type="submit">Save Product</button><a class="pm-btn pm-black" href="/seller/products">Cancel</a></form></div>'''
    return page(content)

@app.route("/seller/edit-product/<int:pid>",methods=["GET","POST"])
@seller_required
def seller_edit_product(pid):
    u=current_user()
    if u["role"]!="seller": abort(403)
    with db() as c: product=c.execute("SELECT * FROM products WHERE id=? AND seller_id=?",(pid,u["id"])).fetchone()
    if not product: abort(403)
    return pm_product_form(u,product)

@app.post("/seller/delete-product/<int:pid>")
@seller_required
def seller_delete_product(pid):
    u=current_user()
    if u["role"]!="seller": abort(403)
    with db() as c:
        p=c.execute("SELECT id FROM products WHERE id=? AND seller_id=?",(pid,u["id"])).fetchone()
        if not p: abort(403)
        c.execute("DELETE FROM products WHERE id=? AND seller_id=?",(pid,u["id"]))
    flash("Product deleted.")
    return redirect(url_for("seller_products"))

@app.route("/seller/boost/<int:pid>",methods=["GET","POST"])
@seller_required
def seller_product_boost(pid):
    u=current_user()
    if u["role"]!="seller": abort(403)
    with db() as c: p=c.execute("SELECT * FROM products WHERE id=? AND seller_id=?",(pid,u["id"])).fetchone()
    if not p: abort(403)
    cost=money_setting("boost_price",BOOST_PRICE)
    if request.method=="POST":
        with db() as c:
            fresh=c.execute("SELECT balance FROM users WHERE id=?",(u["id"],)).fetchone()
            if fresh["balance"]<cost:
                flash(f"Insufficient seller balance. You need UGX {cost:,} for a 7-day boost.")
            else:
                expires=(datetime.utcnow()+timedelta(days=7)).isoformat()
                c.execute("UPDATE users SET balance=balance-? WHERE id=?",(cost,u["id"]))
                c.execute("UPDATE products SET is_boosted=1,boost_until=? WHERE id=? AND seller_id=?",(expires,pid,u["id"]))
                c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(cost,))
                flash("Product boosted for 7 days.")
                return redirect(url_for("seller_products"))
        return redirect(url_for("seller_products"))
    return page(f'''{PRODUCT_MANAGER_CSS}<section class="pm-form"><h2>Boost {escape(p['name'])}</h2><p>7-day boost costs <b>UGX {cost:,}</b>.</p><p>Your current balance: <b>UGX {u['balance']:,}</b></p><form method="post"><button class="pm-btn pm-yellow">Confirm 7-day Boost</button></form><a class="pm-btn pm-black" href="/seller/products">Cancel</a></section>''')

@app.route("/admin/add-product",methods=["GET","POST"])
@admin_required
def admin_add_product():
    return pm_product_form(current_user())

@app.route("/admin/products",methods=["GET","POST"])
@admin_required
def admin_products():
    if request.method=="POST":
        pid=request.form.get("id"); action=request.form.get("action")
        with db() as c:
            p=c.execute("SELECT * FROM products WHERE id=?",(pid,)).fetchone()
            if not p: abort(404)
            if action=="approve":
                if p["is_digital"] and (not p["digital_file_path"] or not Path(p["digital_file_path"]).is_file()):
                    flash("Cannot approve this digital product until its private file upload is present.")
                else:
                    c.execute("UPDATE products SET status='approved',is_active=1,active=1,rejection_reason='' WHERE id=?",(pid,)); flash("Product approved.")
            elif action=="reject":
                reason=request.form.get("reason","").strip() or "Please review and correct the product listing."
                c.execute("UPDATE products SET status='rejected',is_active=0,active=0,rejection_reason=? WHERE id=?",(reason,pid)); flash("Product rejected.")
            elif action=="boost":
                expires=(datetime.utcnow()+timedelta(days=7)).isoformat(); c.execute("UPDATE products SET is_boosted=1,boost_until=? WHERE id=?",(expires,pid)); flash("Product boosted for 7 days.")
            elif action=="feature": c.execute("UPDATE products SET is_featured=1 WHERE id=?",(pid,)); flash("Product featured in Hot Deals.")
            elif action=="flag": c.execute("UPDATE products SET is_flagged=1 WHERE id=?",(pid,)); flash("Product flagged.")
            elif action=="unflag": c.execute("UPDATE products SET is_flagged=0 WHERE id=?",(pid,)); flash("Product unflagged.")
            elif action=="remove":
                reason=request.form.get("reason","").strip()
                c.execute("DELETE FROM products WHERE id=?",(pid,)); flash("Product removed."+(" Reason: "+reason if reason else ""))
            elif action=="update":
                try: price=max(0,int(request.form.get("price","0"))); stock=max(0,int(request.form.get("stock","0"))); old=max(0,int(request.form.get("old_price","0") or 0))
                except ValueError: flash("Enter valid price and stock."); return redirect(url_for("admin_products"))
                c.execute("UPDATE products SET name=?,price=?,old_price=?,stock=?,category=? WHERE id=?",(request.form.get("name",p["name"]).strip(),price,old,stock,request.form.get("category",p["category"]),pid)); flash("Product details updated.")
        return redirect(url_for("admin_products"))
    q=request.args.get("q","").strip(); tab=request.args.get("filter","All")
    with db() as c:
        sql="SELECT p.*,u.name seller_name,u.phone seller_phone,u.shop_name,u.shop_location,u.zone seller_zone,u.shop_zone,u.shop_landmark,u.shop_address,u.shop_maps_url,u.business_hours,u.pickup_instructions,u.seller_verified FROM products p LEFT JOIN users u ON u.id=p.seller_id WHERE 1=1"; args=[]
        if q:
            like=f"%{q}%"; sql+=" AND (p.name LIKE ? OR u.name LIKE ? OR u.shop_name LIKE ?)"; args += [like,like,like]
        if tab=="Pending": sql+=" AND p.status='pending'"
        elif tab=="Approved": sql+=" AND p.status='approved'"
        elif tab=="Rejected": sql+=" AND p.status='rejected'"
        elif tab=="Boosted": sql+=" AND p.is_boosted=1 AND p.boost_until>?"; args.append(datetime.utcnow().isoformat())
        elif tab=="Flagged": sql+=" AND p.is_flagged=1"
        ps=c.execute(sql+" ORDER BY p.id DESC",args).fetchall()
        totals=c.execute("SELECT COUNT(*) total,SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) pending,SUM(CASE WHEN is_flagged=1 THEN 1 ELSE 0 END) flagged FROM products").fetchone()
        counts={"All":totals["total"] or 0,"Pending":totals["pending"] or 0,"Approved":c.execute("SELECT COUNT(*) FROM products WHERE status='approved'").fetchone()[0],"Rejected":c.execute("SELECT COUNT(*) FROM products WHERE status='rejected'").fetchone()[0],"Boosted":c.execute("SELECT COUNT(*) FROM products WHERE is_boosted=1 AND boost_until>?",(datetime.utcnow().isoformat(),)).fetchone()[0],"Flagged":totals["flagged"] or 0}
    cards=""
    for p in ps:
        st="flagged" if p["is_flagged"] else ("out" if p["stock"]<=0 else p["status"])
        label="Flagged" if p["is_flagged"] else ("Out of Stock" if p["stock"]<=0 else {"pending":"Pending","approved":"Approved","rejected":"Rejected"}.get(p["status"],p["status"].title()))
        phone=clean_phone(p["seller_phone"] or ""); wa="256"+phone[1:] if phone.startswith("0") else phone
        sellerbox=f'''<div class="pm-sellerbox"><b>Seller: {escape(p['seller_name'] or 'Platform')} - {escape(p['shop_name'] or 'No shop name')} - {escape(p['shop_location'] or '')}</b><br>Phone: {escape(p['seller_phone'] or '—')}<br>Pickup zone: {escape(p['shop_zone'] or p['seller_zone'] or '—')}<br>Pickup address: {escape(p['shop_address'] or p['shop_location'] or '—')}<br><a href="tel:{escape(phone)}">Call Seller</a> · <a target="_blank" rel="noopener" href="https://wa.me/{escape(wa)}">WhatsApp Seller</a></div>'''
        pending_buttons=f'''<form method="post"><input type="hidden" name="id" value="{p['id']}"><button class="pm-btn pm-green" name="action" value="approve">Approve</button></form><form method="post" onsubmit="let r=prompt('Reason for rejection:');if(!r)return false;this.reason.value=r;return true"><input type="hidden" name="id" value="{p['id']}"><input type="hidden" name="reason"><button class="pm-btn pm-red" name="action" value="reject">Reject</button></form>''' if p["status"]=="pending" else ""
        cards+=f'''<article class="pm-card"><img src="{pm_card_image(p['image'])}" alt="Product"><div class="pm-info"><div class="pm-name">{escape(p['name'])}</div><div class="pm-price">UGX {p['price']:,}</div><div class="pm-meta">{escape(p['category'])} · Stock: {p['stock']} · 👁️ {p['views']} views</div><span class="pm-status {st}">{label}</span>{'<div class="pm-meta">Rejection: '+escape(p['rejection_reason'])+'</div>' if p['rejection_reason'] else ''}{sellerbox}<div class="pm-card-actions">{pending_buttons}<form method="post"><input type="hidden" name="id" value="{p['id']}"><button class="pm-btn pm-yellow" name="action" value="boost">Boost</button></form><form method="post"><input type="hidden" name="id" value="{p['id']}"><button class="pm-btn pm-purple" name="action" value="feature">Feature in Hot Deals</button></form><form method="post"><input type="hidden" name="id" value="{p['id']}"><button class="pm-btn pm-black" name="action" value="flag">Flag</button></form><form method="post" onsubmit="let r=prompt('Reason for removal:');if(!r)return false;this.reason.value=r;return confirm('Permanently remove this product?')"><input type="hidden" name="id" value="{p['id']}"><input type="hidden" name="reason"><button class="pm-btn pm-red" name="action" value="remove">Remove</button></form></div></div><div class="pm-buttons"><form method="post" class="pm-form"><input type="hidden" name="id" value="{p['id']}"><input type="hidden" name="action" value="update"><label>Name<input name="name" value="{escape(p['name'])}" required></label><label>Price UGX<input type="number" min="0" name="price" value="{p['price']}" required></label><label>Old price UGX<input type="number" min="0" name="old_price" value="{p['old_price']}"></label><label>Stock<input type="number" min="0" name="stock" value="{p['stock']}" required></label><label>Category<input name="category" value="{escape(p['category'])}" required></label><button class="pm-btn pm-black">Save Edit</button></form></div></article>'''
    content=f'''{PRODUCT_MANAGER_CSS}<div class="pm-page"><div class="pm-head"><h1>🛵 ZukaPay - Admin - Product Manager</h1><a href="/admin" style="font-weight:850">← Back to Dashboard</a></div><div class="pm-actions"><a class="pm-btn pm-yellow" href="/admin/add-product">＋ Add Product as Admin</a></div><div class="pm-stats pm-adminstats"><div class="pm-stat"><small>Total Products</small><b>{counts['All']:,}</b></div><div class="pm-stat"><small>Pending Approval</small><b class="pending-number">{counts['Pending']:,}</b></div><div class="pm-stat"><small>Flagged</small><b>{counts['Flagged']:,}</b></div></div><form method="get"><input class="pm-search" name="q" value="{escape(q)}" placeholder="Search products, seller or shop..."></form><nav class="pm-tabs">'''+''.join(f'<a class="pm-tab {"active" if tab==name else ""}" href="/admin/products?filter={name}&q={quote(q)}">{name} ({counts[name]})</a>' for name in ("All","Pending","Approved","Rejected","Boosted","Flagged"))+f'''</nav>{cards or '<div class="pm-empty">No products match this filter.</div>'}</div>'''
    return page(content)


@app.route("/admin/banners", methods=["GET","POST"])
@admin_required
def admin_banners():
    if request.method=="POST":
        action=request.form.get("action","")
        with db() as c:
            if action=="save":
                title=request.form.get("title","").strip()[:100]
                subtitle=request.form.get("subtitle","").strip()[:180]
                link=request.form.get("link","").strip()[:500]
                try: order=int(request.form.get("sort_order","0"))
                except ValueError: order=0
                starts=request.form.get("starts_at","").strip()
                ends=request.form.get("ends_at","").strip()
                bid=request.form.get("id","").strip()
                old=c.execute("SELECT * FROM banners WHERE id=?",(bid,)).fetchone() if bid.isdigit() else None
                try:
                    image=pm_image_upload("banner_image",old['image'] if old else "")
                    if not image: image=request.form.get("image_url","").strip()
                    if not title or not image: raise ValueError("Enter a banner title and upload an image or provide an image URL.")
                    if link and not (link.startswith('/') and not link.startswith('//')) and not link.startswith(('https://','http://')):
                        raise ValueError("Banner link must start with /, http:// or https://.")
                    if starts and ends and ends<starts: raise ValueError("End date must be after start date.")
                    active=1 if request.form.get("active")=="1" else 0
                    if old:
                        c.execute("UPDATE banners SET title=?,subtitle=?,image=?,link=?,active=?,sort_order=?,starts_at=?,ends_at=? WHERE id=?",(title,subtitle,image,link,active,order,starts,ends,bid))
                        flash("Homepage banner updated.")
                    else:
                        c.execute("INSERT INTO banners(title,subtitle,image,link,active,sort_order,starts_at,ends_at,created) VALUES(?,?,?,?,?,?,?,?,?)",(title,subtitle,image,link,active,order,starts,ends,datetime.utcnow().isoformat()))
                        flash("Homepage banner added to the slideshow.")
                except ValueError as e: flash(str(e))
            elif action in ("toggle","delete"):
                bid=request.form.get("id","")
                b=c.execute("SELECT * FROM banners WHERE id=?",(bid,)).fetchone()
                if b and action=="toggle": c.execute("UPDATE banners SET active=1-active WHERE id=?",(bid,)); flash("Banner visibility changed.")
                elif b and action=="delete": c.execute("DELETE FROM banners WHERE id=?",(bid,)); flash("Banner deleted.")
        return redirect(url_for("admin_banners"))
    edit_id=request.args.get("edit","")
    with db() as c:
        banners=c.execute("SELECT * FROM banners ORDER BY sort_order ASC,id DESC").fetchall()
        editing=c.execute("SELECT * FROM banners WHERE id=?",(edit_id,)).fetchone() if edit_id.isdigit() else None
        totals=c.execute("SELECT COUNT(*) total,SUM(active=1) active,COALESCE(SUM(views),0) views,COALESCE(SUM(clicks),0) clicks FROM banners").fetchone()
    def v(key,default=''):
        return escape(editing[key] if editing and editing[key] is not None else default)
    form=f'''<section class="panel"><h2>{'Edit banner' if editing else 'Add homepage banner'}</h2><form method="post" enctype="multipart/form-data" class="stack"><input type="hidden" name="action" value="save"><input type="hidden" name="id" value="{editing['id'] if editing else ''}"><label class="field">Banner title<input name="title" maxlength="100" value="{v('title')}" required placeholder="Buy Anything in Mbarara"></label><label class="field">Subtitle<input name="subtitle" maxlength="180" value="{v('subtitle')}" placeholder="Phones, food, fashion and more"></label><label class="field">Upload banner image<input type="file" name="banner_image" accept="image/jpeg,image/png,image/webp,image/gif"></label><label class="field">Or image URL<input type="url" name="image_url" value="{v('image') if not v('image').startswith('/static/uploads/') else ''}" placeholder="https://..."></label>{f'<img src="{v("image")}" alt="Current banner" style="width:100%;max-height:180px;object-fit:cover;border-radius:12px">' if editing else ''}<label class="field">Click destination (optional)<input name="link" value="{v('link')}" placeholder="/?category=Phones or https://..."></label><label class="field">Display order (smaller appears first)<input type="number" name="sort_order" value="{v('sort_order','0')}"></label><label class="field">Start date (optional)<input type="date" name="starts_at" value="{v('starts_at')[:10]}"></label><label class="field">End date (optional)<input type="date" name="ends_at" value="{v('ends_at')[:10]}"></label><label><input type="checkbox" name="active" value="1" {'checked' if not editing or editing['active'] else ''}> Show this banner on homepage</label><button class="btn">{'Update banner' if editing else 'Add to slideshow'}</button></form></section>'''
    rows=''
    for b in banners:
        rows+=f'''<article class="panel" style="display:grid;grid-template-columns:100px minmax(0,1fr);gap:12px;align-items:start"><img src="{escape(b['image'])}" alt="Banner" style="width:100px;height:85px;object-fit:cover;border-radius:10px"><div><b>{escape(b['title'])}</b><p class="muted">{escape(b['subtitle'])}</p><p>Order {b['sort_order']} · {'Active' if b['active'] else 'Hidden'} · {b['views']} views · {b['clicks']} clicks</p><div class="stack"><a class="btn dark small" href="/admin/banners?edit={b['id']}">Edit</a><form method="post"><input type="hidden" name="id" value="{b['id']}"><button class="btn light small" name="action" value="toggle">{'Hide' if b['active'] else 'Activate'}</button></form><form method="post" onsubmit="return confirm('Delete this homepage banner?')"><input type="hidden" name="id" value="{b['id']}"><button class="btn red small" name="action" value="delete">Delete</button></form></div></div></article>'''
    content=f'''<h1>Homepage Banner Manager</h1><p>Upload multiple promotions. Active banners rotate automatically every 4.5 seconds on the homepage.</p><div class="stats"><div class="stat">Total banners<h2>{totals['total'] or 0}</h2></div><div class="stat">Active banners<h2>{totals['active'] or 0}</h2></div><div class="stat">Banner views<h2>{totals['views']:,}</h2></div><div class="stat">Banner clicks<h2>{totals['clicks']:,}</h2></div></div>{form}<h2>Existing banners</h2>{rows or '<div class="panel">No banners yet. Add your first banner above.</div>'}'''
    return page(content)


@app.route("/admin/users",methods=["GET","POST"])
@admin_required
def admin_users():
    if request.method == "POST":
        uid = request.form.get("id", "")
        action = request.form.get("action", "")
        with db() as c:
            target = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not target:
                flash("User not found.")
            elif target["role"] == "admin":
                flash("Administrator accounts are protected from user-list changes.")
            elif action == "suspend":
                c.execute("UPDATE users SET suspended=1-suspended WHERE id=?", (uid,))
                flash("User access status updated.")
            elif action == "role" and request.form.get("role") in ("buyer", "seller"):
                c.execute("UPDATE users SET role=? WHERE id=?", (request.form["role"], uid))
                flash("User role updated.")
            elif action == "password":
                pw = request.form.get("new_password", "")
                if len(pw) >= 12:
                    c.execute("UPDATE users SET password=?,failed=0,locked_until=NULL WHERE id=?", (generate_password_hash(pw), uid))
                    flash("Password reset. Share the new password securely with the account owner.")
                else:
                    flash("Use a new password of at least 12 characters.")
        return redirect(url_for("admin_users", q=request.args.get("q", ""), role=request.args.get("role", "all"), status=request.args.get("status", "all")))

    search = request.args.get("q", "").strip()[:100]
    role_filter = request.args.get("role", "all")
    status_filter = request.args.get("status", "all")
    try:
        page_no = max(1, int(request.args.get("page", "1") or 1))
    except (TypeError, ValueError):
        page_no = 1
    page_size = 25
    clauses, args = [], []
    if search:
        pat = f"%{search}%"
        clauses.append("(name LIKE ? OR phone LIKE ? OR zone LIKE ? OR landmark LIKE ? OR shop_name LIKE ? OR shop_address LIKE ? OR shop_location LIKE ?)")
        args.extend([pat] * 7)
    if role_filter in ("buyer", "seller", "admin"):
        clauses.append("role=?"); args.append(role_filter)
    if status_filter == "active": clauses.append("suspended=0")
    elif status_filter == "suspended": clauses.append("suspended=1")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as c:
        totals = c.execute("SELECT COUNT(*) total, SUM(role='buyer') buyers, SUM(role='seller') sellers, SUM(role='admin') admins, SUM(suspended=1) suspended FROM users").fetchone()
        filtered_total = c.execute("SELECT COUNT(*) n FROM users" + where, args).fetchone()["n"]
        pages = max(1, (filtered_total + page_size - 1) // page_size)
        page_no = min(page_no, pages)
        users = c.execute("SELECT * FROM users" + where + " ORDER BY id DESC LIMIT ? OFFSET ?", args + [page_size, (page_no-1)*page_size]).fetchall()
    rows = []
    for u in users:
        phone = clean_phone(u["phone"])
        wa = "256" + phone[1:] if phone.startswith("0") else phone
        shop = "<br><small>Shop: " + escape(u["shop_name"] or "Not set") + " · " + escape(u["shop_address"] or u["shop_location"] or "") + " · " + escape(u["shop_zone"] or "") + "</small>" if u["role"] == "seller" else ""
        state = "Suspended" if u["suspended"] else "Active"
        state_class = "suspended" if u["suspended"] else "active"
        actions = "<span class='muted'>Protected admin account</span>" if u["role"] == "admin" else f'''<div class="user-actions"><form method="post"><input type="hidden" name="id" value="{u['id']}"><button class="btn small {'red' if not u['suspended'] else 'green'}" name="action" value="suspend">{'Suspend' if not u['suspended'] else 'Restore access'}</button></form><form method="post" class="role-change"><input type="hidden" name="id" value="{u['id']}"><select name="role"><option value="buyer" {'selected' if u['role']=='buyer' else ''}>Buyer</option><option value="seller" {'selected' if u['role']=='seller' else ''}>Seller</option></select><button class="btn small dark" name="action" value="role">Save role</button></form><a class="btn small light" href="/admin/user-location/{u['id']}">Edit address</a><details><summary>Reset password</summary><form method="post" class="stack"><input type="hidden" name="id" value="{u['id']}"><input type="password" name="new_password" minlength="12" placeholder="New password (12+ characters)" required><button class="btn small" name="action" value="password">Set new password</button></form></details></div>'''
        rows.append(f'''<tr><td><b>#{u['id']} · {escape(u['name'])}</b><br><a href="tel:{escape(phone)}">{escape(phone)}</a>{shop}<br><small>Delivery: {escape(u['zone'] or '—')} · {escape(u['landmark'] or '')} · {escape(u['house_address'] or '')}</small></td><td><span class="role-chip">{escape(u['role'].title())}</span></td><td><span class="user-state {state_class}">{state}</span></td><td><a href="tel:{escape(phone)}">Call</a> · <a target="_blank" rel="noopener" href="https://wa.me/{escape(wa)}">WhatsApp</a></td><td>{actions}</td></tr>''')
    query = "&q=" + quote(search) if search else ""
    role_q = "&role=" + quote(role_filter) if role_filter != "all" else ""
    status_q = "&status=" + quote(status_filter) if status_filter != "all" else ""
    pager = f'''<div class="user-pager"><span>Showing {0 if not users else (page_no-1)*page_size+1}–{min(page_no*page_size,filtered_total)} of {filtered_total} users</span><div>{f'<a class="btn small light" href="?page={page_no-1}{query}{role_q}{status_q}">← Previous</a>' if page_no>1 else ''} <b>Page {page_no}/{pages}</b> {f'<a class="btn small light" href="?page={page_no+1}{query}{role_q}{status_q}">Next →</a>' if page_no<pages else ''}</div></div>'''
    content = f'''<div class="users-page"><div class="users-heading"><div><p class="eyebrow">ZUKAPAY MANAGEMENT</p><h1>Users & Sellers</h1><p>Search accounts, review shop details, manage access and update saved locations.</p></div><a class="btn dark" href="/admin">← Dashboard</a></div><div class="user-stats"><div class="stat"><small>All accounts</small><h2>{totals['total'] or 0}</h2></div><div class="stat"><small>Buyers</small><h2>{totals['buyers'] or 0}</h2></div><div class="stat"><small>Sellers</small><h2>{totals['sellers'] or 0}</h2></div><div class="stat"><small>Suspended</small><h2>{totals['suspended'] or 0}</h2></div></div><section class="panel"><form method="get" class="user-filter"><input name="q" value="{escape(search)}" placeholder="Search name, phone, shop, zone or address"><select name="role"><option value="all">All roles</option><option value="buyer" {'selected' if role_filter=='buyer' else ''}>Buyers</option><option value="seller" {'selected' if role_filter=='seller' else ''}>Sellers</option><option value="admin" {'selected' if role_filter=='admin' else ''}>Admins</option></select><select name="status"><option value="all">All account statuses</option><option value="active" {'selected' if status_filter=='active' else ''}>Active</option><option value="suspended" {'selected' if status_filter=='suspended' else ''}>Suspended</option></select><button class="btn">Apply filters</button><a class="btn light" href="/admin/users">Clear</a></form></section><section class="panel users-table-wrap"><table class="users-table"><thead><tr><th>Account / business</th><th>Role</th><th>Account status</th><th>Contact</th><th>Management actions</th></tr></thead><tbody>{''.join(rows) or '<tr><td colspan="5">No accounts match your filters.</td></tr>'}</tbody></table></section>{pager}</div><style>.users-heading{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}.users-heading h1{{margin:0;font-size:clamp(25px,4vw,36px)}}.users-heading p{{margin:5px 0;color:#666}}.eyebrow{{font-size:10px!important;font-weight:950;letter-spacing:1.4px;color:#8a7100!important}}.user-stats{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:16px 0}}.user-filter{{display:grid;grid-template-columns:2fr 1fr 1fr auto auto;gap:9px;align-items:center}}.users-table-wrap{{overflow-x:auto;padding:0}}.users-table{{min-width:980px}}.users-table thead{{position:sticky;top:0;z-index:2}}.users-table th{{background:#fff0a8}}.users-table td{{vertical-align:top}}.users-table tr:hover td{{background:#fffdf4}}.role-chip,.user-state{{display:inline-block;padding:5px 9px;border-radius:20px;font-size:11px;font-weight:900;background:#fff0b0}}.user-state.active{{background:#d9f7e6;color:#087a3b}}.user-state.suspended{{background:#ffe0e0;color:#b00020}}.user-actions{{display:grid;gap:7px;min-width:190px}}.user-actions form{{margin:0}}.role-change{{display:grid;grid-template-columns:1fr auto;gap:5px}}.user-actions details summary{{cursor:pointer;font-weight:800}}.user-pager{{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap;margin:12px 2px}}.user-pager>div{{display:flex;align-items:center;gap:8px}}@media(max-width:760px){{.user-stats{{grid-template-columns:repeat(2,minmax(0,1fr))}}.user-filter{{grid-template-columns:1fr 1fr}}.user-filter input{{grid-column:1/-1}}.users-heading .btn{{width:auto}}.users-table-wrap{{border-radius:14px}}.user-pager{{font-size:12px}}}}@media(max-width:420px){{.user-filter{{grid-template-columns:1fr}}.user-filter input{{grid-column:auto}}.user-pager>div{{width:100%;justify-content:space-between}}}}</style>'''
    return page(content)

@app.route("/admin/orders",methods=["GET","POST"])
@admin_required
def admin_orders():
    if request.method=="POST":
        oid=request.form.get("id"); action=request.form.get("action")
        with db() as c:
            o=c.execute("SELECT o.*,p.is_digital,p.digital_code,p.digital_file_path,p.digital_file_name FROM orders o JOIN products p ON p.id=o.product_id WHERE o.id=?",(oid,)).fetchone()
            if o and o["status"]=="waiting_payment" and action=="confirm":
                if o["is_digital"] and (not o["digital_file_path"] or not Path(o["digital_file_path"]).is_file()):
                    flash("Cannot confirm: this digital product needs its uploaded private file.")
                else:
                    seller=c.execute("SELECT is_premium,premium_until FROM users WHERE id=?",(o["seller_id"],)).fetchone() if o["seller_id"] else None
                    premium=bool(seller and seller["is_premium"] and seller["premium_until"] and seller["premium_until"]>datetime.utcnow().isoformat())
                    rate=float(setting("digital_commission_rate",str(DIGITAL_COMMISSION_RATE*100)))/100 if o["is_digital"] else (float(setting("premium_commission_rate",str(PREMIUM_COMMISSION_RATE*100)))/100 if premium else float(setting("commission_rate",str(COMMISSION_RATE*100)))/100)
                    commission=int(o["total"]*rate); seller_amount=o["total"]-commission
                    if o["seller_id"]:
                        c.execute("UPDATE users SET balance=balance+?,total_earned=total_earned+? WHERE id=?",(seller_amount,seller_amount,o["seller_id"]))
                    c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(commission,))
                    code=secrets.token_urlsafe(8).upper() if o["is_digital"] else ""
                    status="paid"
                    c.execute("UPDATE orders SET status=?,delivery_code=?,digital_downloaded_at='',digital_download_token='',digital_file_path=?,digital_file_name=?,commission_earned=?,payment_verified_at=? WHERE id=?",(status,code,o["digital_file_path"] if o["is_digital"] else "",o["digital_file_name"] if o["is_digital"] else "",commission,datetime.utcnow().isoformat(),oid))
                    order_event(oid,status,'Payment verified by administrator.',c)
                    smart_notify(o['buyer_id'],(f'Payment for order #{oid} is confirmed. Your one-time digital access code is {code}.' if o["is_digital"] else f'Payment for order #{oid} has been confirmed.'),c)
                    if o['seller_id']: smart_notify(o['seller_id'],f'Payment for order #{oid} is confirmed. Prepare the order.',c)
                    audit('Payment verified',f'Order #{oid}; UGX {o["total"]:,}',c)
                    flash("Payment confirmed. Seller earnings and admin commission recorded.")
            elif o and o["status"]=="paid" and action=="deliver":
                rider_pay=rider_payments().get(o["zone"],0)
                profit=max(0,int(o["boda_fee"])-rider_pay) if o["boda_fee"] else 0
                c.execute("UPDATE orders SET status='delivered',boda_profit=? WHERE id=?",(profit,oid))
                c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(profit,))
                order_event(oid,'delivered','Delivery marked complete by administrator.',c)
                smart_notify(o['buyer_id'],f'Order #{oid} has been marked delivered.',c)
                audit('Order delivered',f'Order #{oid}',c)
                flash("Order marked delivered and boda margin recorded.")
            elif o and o["status"]=="waiting_payment" and action=="cancel":
                c.execute("UPDATE orders SET status='cancelled' WHERE id=?",(oid,))
                c.execute("UPDATE products SET stock=stock+? WHERE id=? AND is_digital=0",(o["qty"],o["product_id"]))
                flash("Order cancelled.")
        return redirect(url_for("admin_orders"))
    search=request.args.get("q","").strip(); tier_filter=request.args.get("tier","").strip()
    with db() as c:
        sql="""SELECT o.*,p.name, b.name buyer_name,b.phone buyer_phone,s.name seller_name,s.phone seller_phone,s.shop_name,s.shop_location,s.shop_zone,s.shop_landmark,s.shop_address FROM orders o JOIN products p ON p.id=o.product_id JOIN users b ON b.id=o.buyer_id LEFT JOIN users s ON s.id=o.seller_id WHERE 1=1"""
        args=[]
        if search:
            pat=f"%{search}%"; sql+=" AND (b.name LIKE ? OR s.name LIKE ? OR b.phone LIKE ? OR o.zone LIKE ? OR o.landmark LIKE ? OR s.shop_name LIKE ?)"; args += [pat,pat,pat,pat,pat,pat]
        if tier_filter in ("Town","Close","Nearby","Other"):
            names=[k for k,v in MBARARA_ZONES.items() if v["tier"]==tier_filter]
            sql+=" AND o.zone IN ("+','.join('?' for _ in names)+")"; args+=names
        elif tier_filter=="Pickup": sql+=" AND o.delivery_type='pickup'"
        elif tier_filter=="Digital": sql+=" AND o.delivery_type='digital'"
        os_=c.execute(sql+" ORDER BY o.id DESC",args).fetchall()
    rows=""
    for o in os_:
        action_html = (f'<form method="post"><input type="hidden" name="id" value="{o["id"]}"><button class="btn small" name="action" value="confirm">Verify & confirm</button><button class="btn small red" name="action" value="cancel">Cancel</button></form>' if o['status']=='waiting_payment' else (f'<form method="post"><input type="hidden" name="id" value="{o["id"]}"><button class="btn small" name="action" value="deliver">Mark delivered</button></form>' if o['status']=='paid' else '—'))
        tier=MBARARA_ZONES.get(o["zone"],{}).get("tier","Pickup" if o["delivery_type"]=="pickup" else "Digital" if o["delivery_type"]=="digital" else "Other")
        mapq=quote("Mbarara "+" ".join([o["zone"] or "",o["landmark"] or "",o["house_address"] or ""]))
        rows+=f"""<tr><td>#{o['id']} · {escape(o['name'])}<br>Buyer: {escape(o['buyer_name'])} ({escape(o['buyer_phone'])})<br>Buyer address: {escape(o['zone'])} - {escape(o['landmark'])} - {escape(o['house_address'])}<br>Boda phone: {escape(o['boda_phone'])}<br><a target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query={mapq}">View buyer map</a><br>Seller: {escape(o['seller_name'] or '—')} · {escape(o['shop_name'] or '')}<br>Seller shop: {escape(o['shop_address'] or o['shop_location'] or '')} · {escape(o['shop_zone'] or '')} · {escape(o['shop_landmark'] or '')} · {escape(o['seller_phone'] or '')}<br>{'<a href="tel:'+clean_phone(o['seller_phone'] or '')+'">Call seller</a> · <a target="_blank" rel="noopener" href="https://wa.me/256'+clean_phone(o['seller_phone'] or '').lstrip('0')+'">WhatsApp seller</a>' if o['seller_phone'] else ''}</td>
        <td>UGX {o['total']+o['boda_fee']:,}<br>Fee {o['boda_fee']:,} · {escape(o['estimated_time'])}<br>{escape(o['pay_method'])}: {escape(o['pay_ref'])}</td><td><span class="badge tier-{tier.lower()}">{escape(tier)}</span><br>{escape(o['zone'])}<br>{escape(o['delivery_type'])}</td><td>{escape(o['status'])}</td><td>{action_html}</td></tr>"""
    return page(f"<h1>Orders and payment verification</h1><p>Verify MTN or Airtel transaction records before confirming.</p><form method='get'><input name='q' placeholder='Search buyer, phone, zone, landmark or shop' value='{escape(search)}'><button class='btn small'>Search</button></form><div class='adminnav'>{''.join(f'<a class="btn small" href="/admin/orders?tier={t}">{t}</a>' for t in ['All','Town','Close','Nearby','Pickup','Digital','Other'])}</div><section class='panel'><table><tr><th>Order / full addresses</th><th>Amount / payment</th><th>Zone / tier</th><th>Status</th><th>Action</th></tr>{rows}</table></section>")

@app.route("/admin/categories",methods=["GET","POST"])
@admin_required
def admin_categories():
    if request.method=="POST":
        action=request.form.get("action"); name=request.form.get("name","").strip()
        with db() as c:
            if action=="add" and name:
                try: c.execute("INSERT INTO categories(name) VALUES(?)",(name,))
                except sqlite3.IntegrityError: flash("Category already exists.")
            elif action=="toggle": c.execute("UPDATE categories SET active=1-active WHERE id=?",(request.form.get("id"),))
            elif action=="delete": c.execute("DELETE FROM categories WHERE id=?",(request.form.get("id"),))
        flash("Category action processed."); return redirect(url_for("admin_categories"))
    with db() as c: cats=c.execute("SELECT * FROM categories ORDER BY name").fetchall()
    rows="".join(f"""<tr><td>{escape(x['name'])}</td><td>{'Active' if x['active'] else 'Hidden'}</td><td>
    <form method="post"><input type="hidden" name="id" value="{x['id']}"><button class="btn small" name="action" value="toggle">Toggle</button><button class="btn small red" name="action" value="delete">Delete</button></form></td></tr>""" for x in cats)
    return page(f"""<h1>Categories</h1><section class="panel"><form method="post"><input name="name" placeholder="New category" required><button class="btn" name="action" value="add">Add</button></form>
    <table><tr><th>Category</th><th>Status</th><th>Actions</th></tr>{rows}</table></section>""")

@app.route("/admin/payouts",methods=["GET","POST"])
@admin_required
def admin_payouts():
    if request.method=="POST":
        pid=request.form.get("id"); action=request.form.get("action")
        with db() as c:
            p=c.execute("SELECT * FROM payouts WHERE id=?",(pid,)).fetchone()
            if p and p["status"]=="pending":
                if action=="approve":
                    seller=c.execute("SELECT balance FROM users WHERE id=?",(p["seller_id"],)).fetchone()
                    if seller and seller["balance"]>=p["amount"]:
                        c.execute("UPDATE users SET balance=balance-? WHERE id=?",(p["amount"],p["seller_id"]))
                        c.execute("UPDATE payouts SET status='approved' WHERE id=?",(pid,))
                        c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(p["fee"],))
                        flash("Payout marked approved. Only do this after sending MTN money.")
                    else: flash("Seller balance is insufficient.")
                elif action=="reject":
                    c.execute("UPDATE payouts SET status='rejected' WHERE id=?",(pid,)); flash("Payout rejected; reserved amount released.")
        return redirect(url_for("admin_payouts"))
    with db() as c:
        ps=c.execute("SELECT p.*,u.name,u.phone FROM payouts p JOIN users u ON u.id=p.seller_id ORDER BY p.id DESC").fetchall()
    rows="".join(f"""<tr><td>{escape(p['name'])}<br>{escape(p['phone'])}</td><td>Request UGX {p['amount']:,}<br>Fee UGX {p['fee']:,}<br>Net UGX {p['net_amount']:,}</td><td>{escape(p['pay_method'] or "MTN MoMo Pay")}<br>{escape(p['phone'])}</td><td>{p['status']}</td><td>
    {'<form method="post"><input type="hidden" name="id" value="'+str(p['id'])+'"><button class="btn small" name="action" value="approve">Approve paid</button><button class="btn small red" name="action" value="reject">Reject</button></form>' if p['status']=='pending' else '—'}</td></tr>""" for p in ps)
    return page(f'''<h1>Seller payouts</h1><section class="panel"><h3>Admin payout steps</h3><ol><li>Check the seller network and receiving number.</li><li>Send the net payout amount to that phone through MTN or Airtel.</li><li>Only after the transfer succeeds, press Approve paid.</li></ol><p>Merchant codes are for incoming checkout payments to ZukaPay, not outgoing seller payouts.</p><p><b>MTN:</b> {escape(setting("merchant_name","ZukaPay Mbarara"))} · {escape(setting("merchant_code","") or "Not configured")}<br><b>Airtel:</b> {escape(setting("airtel_merchant_name","ZukaPay Mbarara"))} · {escape(setting("airtel_merchant_code","") or "Not configured")}</p></section><section class='panel'><table><tr><th>Seller</th><th>Amount</th><th>Network / phone</th><th>Status</th><th>Action</th></tr>{rows}</table></section>''')


@app.route("/admin/revenue-requests", methods=["GET","POST"])
@admin_required
def admin_revenue_requests():
    if request.method=="POST":
        rid=request.form.get("id"); kind=request.form.get("kind"); action=request.form.get("action")
        with db() as c:
            if action=="confirm" and kind=="boost":
                b=c.execute("SELECT * FROM boosts WHERE id=? AND status='pending'",(rid,)).fetchone()
                if b:
                    expires=(datetime.utcnow()+timedelta(days=b["days"])).isoformat()
                    c.execute("UPDATE boosts SET status='active',expires=? WHERE id=?",(expires,rid))
                    c.execute("UPDATE products SET is_boosted=1,boost_until=? WHERE id=?",(expires,b["product_id"]))
                    c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(b["amount"],))
            elif action=="confirm" and kind=="subscription":
                sub=c.execute("SELECT * FROM subscriptions WHERE id=? AND status='pending'",(rid,)).fetchone()
                if sub:
                    now=datetime.utcnow(); expires=(now+timedelta(days=30)).isoformat()
                    c.execute("UPDATE subscriptions SET status='active',starts=?,expires=? WHERE id=?",(now.isoformat(),expires,rid))
                    c.execute("UPDATE users SET is_premium=1,premium_until=? WHERE id=?",(expires,sub["seller_id"]))
                    c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(sub["amount"],))
            elif action=="confirm" and kind=="listing":
                lp=c.execute("SELECT * FROM listing_payments WHERE id=? AND status='pending'",(rid,)).fetchone()
                if lp:
                    c.execute("UPDATE listing_payments SET status='approved' WHERE id=?",(rid,))
                    # Listing fee approval does not bypass the separate product moderation step.
                    c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(lp["amount"],))
            elif action=="reject":
                table={"boost":"boosts","subscription":"subscriptions","listing":"listing_payments"}.get(kind)
                if table: c.execute(f"UPDATE {table} SET status='rejected' WHERE id=? AND status='pending'",(rid,))
        flash("Revenue payment request processed.")
        return redirect(url_for("admin_revenue_requests"))
    with db() as c:
        bs=c.execute("SELECT b.*,p.name,u.name seller FROM boosts b JOIN products p ON p.id=b.product_id JOIN users u ON u.id=b.seller_id ORDER BY b.id DESC").fetchall()
        ss=c.execute("SELECT s.*,u.name seller FROM subscriptions s JOIN users u ON u.id=s.seller_id ORDER BY s.id DESC").fetchall()
        ls=c.execute("SELECT l.*,p.name,u.name seller FROM listing_payments l JOIN products p ON p.id=l.product_id JOIN users u ON u.id=l.seller_id ORDER BY l.id DESC").fetchall()
    def actions(kind,rid,status):
        return f'<form method="post"><input type="hidden" name="id" value="{rid}"><input type="hidden" name="kind" value="{kind}"><button class="btn small" name="action" value="confirm" {'disabled' if status!="pending" else ''}>Confirm payment</button><button class="btn small red" name="action" value="reject" {'disabled' if status!="pending" else ''}>Reject</button></form>'
    rows=''.join(f'<tr><td>Boost · {escape(x["seller"])} · {escape(x["name"])} · {x["days"]} days</td><td>UGX {x["amount"]:,}</td><td>{escape(x["pay_method"])} · {escape(x["pay_ref"])}</td><td>{x["status"]}</td><td>{actions("boost",x["id"],x["status"])}</td></tr>' for x in bs)
    rows+=''.join(f'<tr><td>Subscription · {escape(x["seller"])}</td><td>UGX {x["amount"]:,}</td><td>{escape(x["pay_method"])} · {escape(x["pay_ref"])}</td><td>{x["status"]}</td><td>{actions("subscription",x["id"],x["status"])}</td></tr>' for x in ss)
    rows+=''.join(f'<tr><td>Listing · {escape(x["seller"])} · {escape(x["name"])}</td><td>UGX {x["amount"]:,}</td><td>{escape(x["pay_method"])} · {escape(x["pay_ref"])}</td><td>{x["status"]}</td><td>{actions("listing",x["id"],x["status"])}</td></tr>' for x in ls)
    return page(f'<h1>Boost, subscription and listing payments</h1><section class="panel"><table><tr><th>Request</th><th>Amount</th><th>Payment method / ref</th><th>Status</th><th>Action</th></tr>{rows}</table></section>')

@app.route("/admin/add_ad", methods=["GET","POST"])
@admin_required
def admin_add_ad():
    if request.method=="POST":
        shop=request.form.get("shop_name","").strip(); image=request.form.get("image_url","").strip(); link=request.form.get("link","").strip(); ref=request.form.get("pay_ref","").strip()
        try: days=max(1,min(90,int(request.form.get("days","7"))))
        except ValueError: days=7
        if not shop or not image or not ref: flash("Enter shop, image URL and verified MTN transaction ID.")
        else:
            expires=(datetime.utcnow()+timedelta(days=days)).isoformat()
            with db() as c:
                ad_amount=money_setting("ad_banner_price",AD_BANNER_PRICE)*((days+6)//7)
                c.execute("INSERT INTO ads(shop_name,image_url,link,amount,expires,active,pay_ref,created) VALUES(?,?,?,?,?,1,?,?)",(shop,image,link,ad_amount,expires,ref,datetime.utcnow().isoformat()))
                c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(ad_amount,))
            flash("Advert published. Confirm the MTN payment in your merchant account first.")
            return redirect(url_for("admin"))
    return page(f'''<section class="panel"><h1>Add paid homepage advert</h1><p>Weekly rate: UGX {AD_BANNER_PRICE:,} (charged per started week). Verify the MTN payment before publishing.</p><form method="post" class="stack"><label class="field">Shop name<input name="shop_name" required></label><label class="field">Banner image URL<input name="image_url" type="url" required></label><label class="field">Click-through link<input name="link" type="url"></label><label class="field">Duration days<input name="days" type="number" min="1" max="90" value="7"></label><label class="field">MTN transaction ID<input name="pay_ref" required></label><button class="btn">Publish advert</button></form></section>''')

@app.route("/admin/reports")
@admin_required
def admin_reports():
    with db() as c:
        sales=c.execute("SELECT COALESCE(SUM(total),0) n FROM orders WHERE status IN ('paid','delivered')").fetchone()["n"]
        commissions=c.execute("SELECT COALESCE(SUM(commission_earned),0) n FROM orders WHERE status IN ('paid','delivered')").fetchone()["n"]
        orders=c.execute("SELECT status,COUNT(*) n FROM orders GROUP BY status").fetchall()
        sellers=c.execute("SELECT name,phone,balance FROM users WHERE role='seller' ORDER BY balance DESC").fetchall()
    status="".join(f"<li>{escape(o['status'])}: {o['n']}</li>" for o in orders)
    seller_rows="".join(f"<tr><td>{escape(s['name'])}</td><td>{escape(s['phone'])}</td><td>UGX {s['balance']:,}</td></tr>" for s in sellers)
    return page(f"""<h1>Reports</h1><div class="stats"><div class="stat">Confirmed product sales<h2>UGX {sales:,}</h2></div>
    <div class="stat">Current commission rate<h2>{escape(setting('commission_rate','10'))}%</h2></div><div class="stat">Commission earned<h2>UGX {commissions:,}</h2></div></div>
    <section class="panel"><h3>Orders by status</h3><ul>{status}</ul></section><section class="panel"><h3>Seller balances</h3><table><tr><th>Seller</th><th>Phone</th><th>Balance</th></tr>{seller_rows}</table></section>""")

@app.route('/manifest.json')
def pwa_manifest():
    return app.response_class(json.dumps({
        "name": setting("site_name", "ZukaPay") + " - Mbarara Marketplace",
        "short_name": setting("site_name", "ZukaPay"), "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#fff8e1", "theme_color": "#FFD600",
        "description": "Shop physical and digital products in Mbarara, Uganda.",
        "icons": [{"src":"/app-icon.svg","sizes":"any","type":("image/png" if setting("logo","").startswith("data:image/png") else "image/jpeg" if setting("logo","").startswith("data:image/jpeg") else "image/webp" if setting("logo","").startswith("data:image/webp") else "image/gif" if setting("logo","").startswith("data:image/gif") else "image/svg+xml"),"purpose":"any maskable"}]
    }), mimetype='application/manifest+json')

@app.route('/app-icon.svg')
def pwa_icon():
    logo=setting("logo","")
    if logo.startswith("data:image/") and ";base64," in logo:
        mime,encoded=logo.split(";base64,",1)
        try: return app.response_class(base64.b64decode(encoded),mimetype=mime[5:])
        except Exception: pass
    emoji=escape(logo or "🛵")
    svg=f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" rx="110" fill="#FFD600"/><text x="256" y="320" font-size="240" text-anchor="middle">{emoji}</text></svg>'''
    return app.response_class(svg,mimetype='image/svg+xml')

@app.route('/service-worker.js')
def pwa_worker():
    js="""const CACHE="zukapay-shell-v2";self.addEventListener("install",e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(["/manifest.json","/app-icon.svg"])).then(()=>self.skipWaiting())));self.addEventListener("activate",e=>e.waitUntil(self.clients.claim()));"""
    response=app.response_class(js,mimetype='application/javascript')
    response.headers['Service-Worker-Allowed'] = '/'
    return response

@app.route("/health")
def health():
    return {"status":"ok","app":"ZukaPay"}

@app.errorhandler(403)
def forbidden(e):
    return page("<section class='panel'><h1>Access denied</h1><p>You do not have permission to view this page.</p></section>"),403

@app.errorhandler(404)
def not_found(e):
    return page("<section class='panel'><h1>Page not found</h1><a class='btn' href='/'>Go home</a></section>"),404



# ============================================================
# ZUKAPAY SMART MARKETPLACE EXTENSIONS
# These additions are intentionally additive: existing SQLite
# records, payment verification and order records are preserved.
# ============================================================
def init_smart_features():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS order_events(
          id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL,
          status TEXT NOT NULL, note TEXT DEFAULT '', actor_id INTEGER,
          created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS riders(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
          phone TEXT NOT NULL, zone TEXT DEFAULT '', vehicle TEXT DEFAULT 'Boda',
          active INTEGER DEFAULT 1, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS support_tickets(
          id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
          order_id INTEGER, subject TEXT NOT NULL, message TEXT NOT NULL,
          status TEXT DEFAULT 'open', admin_reply TEXT DEFAULT '',
          created TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversations(
          id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL,
          buyer_id INTEGER NOT NULL, seller_id INTEGER NOT NULL,
          created TEXT NOT NULL, UNIQUE(product_id,buyer_id,seller_id));
        CREATE TABLE IF NOT EXISTS messages(
          id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL,
          sender_id INTEGER NOT NULL, body TEXT NOT NULL,
          created TEXT NOT NULL, read_at TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS product_reviews(
          id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL,
          buyer_id INTEGER NOT NULL, order_id INTEGER NOT NULL,
          rating INTEGER NOT NULL, review TEXT DEFAULT '',
          active INTEGER DEFAULT 1, created TEXT NOT NULL,
          UNIQUE(order_id,buyer_id));
        CREATE TABLE IF NOT EXISTS admin_audit(
          id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER,
          action TEXT NOT NULL, details TEXT DEFAULT '', created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS refund_requests(
          id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL,
          buyer_id INTEGER NOT NULL, reason TEXT NOT NULL, status TEXT DEFAULT 'pending',
          admin_note TEXT DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL,
          UNIQUE(order_id,buyer_id));
        ''')
        migrations={
          'users': {'seller_verified':'INTEGER DEFAULT 0','verification_note':"TEXT DEFAULT ''"},
          'orders': {'rider_id':'INTEGER','rider_assigned_at':'TEXT','payment_verified_at':'TEXT','cancel_reason':"TEXT DEFAULT ''"}
        }
        for table, cols in migrations.items():
            have={r[1] for r in c.execute(f'PRAGMA table_info({table})')}
            for col,decl in cols.items():
                if col not in have: c.execute(f'ALTER TABLE {table} ADD COLUMN {col} {decl}')


def smart_notify(user_id, message, connection=None):
    if not user_id: return
    target=connection
    if target is not None:
        target.execute('INSERT INTO notifications(user_id,msg,created) VALUES(?,?,?)',(user_id,str(message)[:500],datetime.utcnow().isoformat()))
    else:
        with db() as c:
            c.execute('INSERT INTO notifications(user_id,msg,created) VALUES(?,?,?)',(user_id,str(message)[:500],datetime.utcnow().isoformat()))


def audit(action, details='', connection=None):
    u=current_user(); values=(u['id'] if u else None, action, str(details)[:1000], datetime.utcnow().isoformat())
    if connection is not None: connection.execute('INSERT INTO admin_audit(admin_id,action,details,created) VALUES(?,?,?,?)',values)
    else:
        with db() as c: c.execute('INSERT INTO admin_audit(admin_id,action,details,created) VALUES(?,?,?,?)',values)


def order_event(order_id, status, note='', connection=None):
    u=current_user(); values=(order_id,status,note,u['id'] if u else None,datetime.utcnow().isoformat())
    if connection is not None: connection.execute('INSERT INTO order_events(order_id,status,note,actor_id,created) VALUES(?,?,?,?,?)',values)
    else:
        with db() as c: c.execute('INSERT INTO order_events(order_id,status,note,actor_id,created) VALUES(?,?,?,?,?)',values)


@app.route('/notifications')
@login_required
def notifications_page():
    u=current_user()
    with db() as c:
        ns=c.execute('SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100',(u['id'],)).fetchall()
        c.execute('UPDATE notifications SET msg=msg WHERE user_id=?',(u['id'],))
    rows=''.join(f"<article class='panel'><b>{escape(n['msg'])}</b><p class='subtle'>{escape(n['created'] or '')}</p></article>" for n in ns)
    return page(f"<h1>Notifications</h1>{rows or '<section class=panel>You have no notifications yet.</section>'}")


@app.route('/product/<int:pid>/message',methods=['GET','POST'])
@login_required
def start_message(pid):
    u=current_user()
    with db() as c:
        product=c.execute("SELECT * FROM products WHERE id=? AND status='approved' AND is_active=1 AND active=1 AND (is_digital=1 OR stock>0)",(pid,)).fetchone()
        if not product: abort(404)
        if u['id']==product['seller_id']: flash('You cannot message yourself about your own product.'); return redirect(url_for('product',pid=pid))
        if u['role']=='admin': abort(403)
        c.execute('INSERT OR IGNORE INTO conversations(product_id,buyer_id,seller_id,created) VALUES(?,?,?,?)',
                  (pid,u['id'],product['seller_id'],datetime.utcnow().isoformat()))
        conv=c.execute('SELECT id FROM conversations WHERE product_id=? AND buyer_id=? AND seller_id=?',(pid,u['id'],product['seller_id'])).fetchone()
    return redirect(url_for('conversation',cid=conv['id']))


@app.route('/messages/<int:cid>',methods=['GET','POST'])
@login_required
def conversation(cid):
    u=current_user()
    with db() as c:
        conv=c.execute('SELECT v.*,p.name product_name,b.name buyer_name,s.name seller_name FROM conversations v JOIN products p ON p.id=v.product_id JOIN users b ON b.id=v.buyer_id JOIN users s ON s.id=v.seller_id WHERE v.id=?',(cid,)).fetchone()
        if not conv or u['id'] not in (conv['buyer_id'],conv['seller_id']): abort(403)
        if request.method=='POST':
            body=request.form.get('body','').strip()
            if body and len(body)<=2000:
                c.execute('INSERT INTO messages(conversation_id,sender_id,body,created) VALUES(?,?,?,?)',(cid,u['id'],body,datetime.utcnow().isoformat()))
                recipient=conv['seller_id'] if u['id']==conv['buyer_id'] else conv['buyer_id']
                smart_notify(recipient,f"New message about {conv['product_name']} from {u['name']}.",c)
            return redirect(url_for('conversation',cid=cid))
        msgs=c.execute('SELECT m.*,u.name sender_name FROM messages m JOIN users u ON u.id=m.sender_id WHERE conversation_id=? ORDER BY m.id',(cid,)).fetchall()
        c.execute('UPDATE messages SET read_at=? WHERE conversation_id=? AND sender_id!=? AND read_at=\'\'',(datetime.utcnow().isoformat(),cid,u['id']))
    rendered=''.join(f"<div class='panel' style='max-width:85%;margin-left:{'auto' if m['sender_id']==u['id'] else '0'}'><b>{escape(m['sender_name'])}</b><p>{escape(m['body'])}</p><small>{escape(m['created'])}</small></div>" for m in msgs)
    return page(f"<h1>Chat · {escape(conv['product_name'])}</h1>{rendered}<form method=post class=panel><textarea name=body rows=3 maxlength=2000 required placeholder='Ask about availability, condition or delivery'></textarea><button class=btn>Send message</button></form>")


@app.route('/messages')
@login_required
def my_messages():
    u=current_user()
    with db() as c:
        rows=c.execute('''SELECT v.*,p.name product_name,b.name buyer_name,s.name seller_name,
          (SELECT body FROM messages WHERE conversation_id=v.id ORDER BY id DESC LIMIT 1) last_message
          FROM conversations v JOIN products p ON p.id=v.product_id JOIN users b ON b.id=v.buyer_id
          JOIN users s ON s.id=v.seller_id WHERE v.buyer_id=? OR v.seller_id=? ORDER BY v.id DESC''',(u['id'],u['id'])).fetchall()
    html=''.join(f"<a class='panel' style='display:block' href='/messages/{r['id']}'><b>{escape(r['product_name'])}</b><p>{escape(r['last_message'] or 'Start the conversation')}</p><small>{escape(r['seller_name'] if u['id']==r['buyer_id'] else r['buyer_name'])}</small></a>" for r in rows)
    return page(f"<h1>Messages</h1>{html or '<section class=panel>No conversations yet.</section>'}")


@app.route('/product/<int:pid>/review',methods=['POST'])
@login_required
def submit_review(pid):
    u=current_user()
    try: rating=int(request.form.get('rating','5'))
    except ValueError: rating=0
    review=request.form.get('review','').strip()[:1000]
    with db() as c:
        order=c.execute("SELECT id FROM orders WHERE buyer_id=? AND product_id=? AND status='delivered' ORDER BY id DESC LIMIT 1",(u['id'],pid)).fetchone()
        if not order or rating not in range(1,6):
            flash('Only customers with a delivered order can leave a 1–5 star review.')
        else:
            c.execute('INSERT OR REPLACE INTO product_reviews(product_id,buyer_id,order_id,rating,review,active,created) VALUES(?,?,?,?,?,1,?)',
                      (pid,u['id'],order['id'],rating,review,datetime.utcnow().isoformat()))
            flash('Thank you. Your verified-purchase review has been submitted.')
    return redirect(url_for('product',pid=pid))


@app.route('/support',methods=['GET','POST'])
@login_required
def support():
    u=current_user()
    if request.method=='POST':
        subject=request.form.get('subject','').strip()[:120]; message=request.form.get('message','').strip()[:3000]
        try: oid=int(request.form.get('order_id') or 0) or None
        except ValueError: oid=None
        if not subject or not message: flash('Enter a subject and describe the issue.')
        else:
            if oid:
                with db() as c:
                    own=c.execute('SELECT 1 FROM orders WHERE id=? AND buyer_id=?',(oid,u['id'])).fetchone()
                if not own: abort(403)
            now=datetime.utcnow().isoformat()
            with db() as c: c.execute('INSERT INTO support_tickets(user_id,order_id,subject,message,created,updated) VALUES(?,?,?,?,?,?)',(u['id'],oid,subject,message,now,now))
            flash('Support request submitted. Our team will review it.'); return redirect(url_for('support'))
    with db() as c:
        tickets=c.execute('SELECT * FROM support_tickets WHERE user_id=? ORDER BY id DESC',(u['id'],)).fetchall()
    rows=''.join(f"<article class='panel'><b>#{t['id']} · {escape(t['subject'])}</b><span class='badge'>{escape(t['status'])}</span><p>{escape(t['message'])}</p>{('<p><b>Support reply:</b> '+escape(t['admin_reply'])+'</p>') if t['admin_reply'] else ''}</article>" for t in tickets)
    return page(f"<h1>Customer support</h1><section class=panel><form method=post class=stack><label class=field>Subject<input name=subject required maxlength=120></label><label class=field>Order number (optional)<input name=order_id type=number min=1></label><label class=field>How can we help?<textarea name=message required rows=4 maxlength=3000></textarea></label><button class=btn>Submit support request</button></form></section><h2>Your requests</h2>{rows or '<p>No support requests yet.</p>'}")


@app.route('/admin/support',methods=['GET','POST'])
@admin_required
def admin_support():
    if request.method=='POST':
        tid=request.form.get('id',''); reply=request.form.get('reply','').strip()[:3000]; status=request.form.get('status','open')
        if status not in ('open','in_progress','resolved'): status='open'
        with db() as c:
            t=c.execute('SELECT * FROM support_tickets WHERE id=?',(tid,)).fetchone()
            if t:
                c.execute('UPDATE support_tickets SET admin_reply=?,status=?,updated=? WHERE id=?',(reply,status,datetime.utcnow().isoformat(),tid))
                smart_notify(t['user_id'],f"Your support request #{tid} has been updated: {status.replace('_',' ')}.",c)
                audit('Updated support ticket',f'Ticket #{tid}: {status}',c)
        return redirect(url_for('admin_support'))
    with db() as c:
        tickets=c.execute('SELECT t.*,u.name,u.phone FROM support_tickets t JOIN users u ON u.id=t.user_id ORDER BY CASE t.status WHEN \'open\' THEN 0 WHEN \'in_progress\' THEN 1 ELSE 2 END,t.id DESC').fetchall()
    rows=''.join(f"<section class=panel><b>#{t['id']} · {escape(t['subject'])}</b><p>{escape(t['name'])} · {escape(t['phone'])} · {escape(t['created'])}</p><p>{escape(t['message'])}</p><form method=post class=stack><input type=hidden name=id value='{t['id']}'><textarea name=reply rows=2 placeholder='Admin response'>{escape(t['admin_reply'])}</textarea><select name=status><option value=open {'selected' if t['status']=='open' else ''}>Open</option><option value=in_progress {'selected' if t['status']=='in_progress' else ''}>In progress</option><option value=resolved {'selected' if t['status']=='resolved' else ''}>Resolved</option></select><button class=btn>Save response</button></form></section>" for t in tickets)
    return page(f"<h1>Support centre</h1>{rows or '<section class=panel>No support requests.</section>'}")


@app.route('/seller/verification',methods=['GET','POST'])
@seller_required
def seller_verification():
    u=current_user()
    if request.method=='POST':
        docs=request.form.get('details','').strip()[:2000]
        if len(docs)<20: flash('Please provide your business details and a way to verify your shop.')
        else:
            with db() as c: c.execute("UPDATE users SET verification_note=? WHERE id=?",(docs,u['id']))
            smart_notify(next_admin_id(),'A seller submitted business verification details.')
            flash('Verification details submitted. Admin review is pending.')
            return redirect(url_for('seller_verification'))
    return page(f"<h1>Seller verification</h1><section class=panel><p>Status: <span class='badge'>{'Verified' if u['seller_verified'] else 'Pending / not verified'}</span></p><p>Provide accurate shop ownership and business information. Do not submit passwords or PINs.</p><form method=post class=stack><label class=field>Business verification details<textarea name=details rows=6 required placeholder='Business name, shop location, how the business can be verified...'>{escape(u['verification_note'] or '')}</textarea></label><button class=btn>Submit for review</button></form></section>")


def next_admin_id():
    with db() as c:
        row=c.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    return row['id'] if row else None


@app.route('/admin/verification',methods=['GET','POST'])
@admin_required
def admin_verification():
    if request.method=='POST':
        try: uid=int(request.form.get('uid','0'))
        except ValueError: uid=0
        action=request.form.get('action')
        with db() as c:
            target=c.execute("SELECT * FROM users WHERE id=? AND role='seller'",(uid,)).fetchone()
            if target:
                verified=1 if action=='verify' else 0
                c.execute('UPDATE users SET seller_verified=? WHERE id=?',(verified,uid))
                smart_notify(uid,'Your ZukaPay seller verification was approved.' if verified else 'Your seller verification needs further review. Please update your details.',c)
                audit('Seller verification',f'User #{uid}: {action}',c)
        return redirect(url_for('admin_verification'))
    with db() as c: sellers=c.execute("SELECT * FROM users WHERE role='seller' ORDER BY seller_verified,id DESC").fetchall()
    rows=''.join(f"<section class=panel><b>{escape(x['shop_name'] or x['name'])}</b> · {escape(x['name'])}<p>{escape(x['phone'])} · {escape(x['shop_address'] or x['shop_location'] or '')} · {escape(x['shop_zone'] or '')}</p><p>{escape(x['verification_note'] or 'No verification details submitted')}</p><span class=badge>{'Verified' if x['seller_verified'] else 'Not verified'}</span><form method=post><input type=hidden name=uid value='{x['id']}'><button class=btn name=action value=verify>Approve verification</button><button class='btn red' name=action value=review>Needs review</button></form></section>" for x in sellers)
    return page(f"<h1>Seller verification</h1>{rows}")


@app.route('/admin/riders',methods=['GET','POST'])
@admin_required
def admin_riders():
    if request.method=='POST':
        action=request.form.get('action')
        with db() as c:
            if action=='add':
                name=request.form.get('name','').strip(); phone=clean_phone(request.form.get('phone','')); zone=request.form.get('zone','')
                if name and phone and zone in MBARARA_ZONES:
                    c.execute('INSERT INTO riders(name,phone,zone,vehicle,created) VALUES(?,?,?,?,?)',(name,phone,zone,request.form.get('vehicle','Boda')[:40],datetime.utcnow().isoformat()))
                    audit('Added rider',f'{name} {phone}',c)
                else: flash('Enter rider name, valid phone and Mbarara zone.')
            elif action=='toggle':
                c.execute('UPDATE riders SET active=1-active WHERE id=?',(request.form.get('id'),)); audit('Changed rider availability',request.form.get('id'),c)
        return redirect(url_for('admin_riders'))
    with db() as c: riders=c.execute('SELECT * FROM riders ORDER BY active DESC,id DESC').fetchall()
    rows=''.join(f"<tr><td>{escape(r['name'])}</td><td>{escape(r['phone'])}</td><td>{escape(r['zone'])}</td><td>{'Available' if r['active'] else 'Inactive'}</td><td><form method=post><input type=hidden name=id value='{r['id']}'><button class=btn name=action value=toggle>{'Deactivate' if r['active'] else 'Activate'}</button></form></td></tr>" for r in riders)
    return page(f"<h1>Rider management</h1><section class=panel><form method=post class=stack><input type=hidden name=action value=add><label class=field>Rider name<input name=name required></label><label class=field>Phone<input name=phone required></label><label class=field>Operating zone<select name=zone>{zone_options()}</select></label><label class=field>Vehicle<input name=vehicle value='Boda'></label><button class=btn>Add rider</button></form></section><section class=panel><table><tr><th>Name</th><th>Phone</th><th>Zone</th><th>Status</th><th>Action</th></tr>{rows}</table></section>")


@app.route('/admin/delivery',methods=['GET','POST'])
@admin_required
def admin_delivery():
    if request.method=='POST':
        try: oid=int(request.form.get('order_id','0')); rid=int(request.form.get('rider_id','0'))
        except ValueError: oid=rid=0
        with db() as c:
            order=c.execute("SELECT * FROM orders WHERE id=? AND status='paid'",(oid,)).fetchone()
            rider=c.execute('SELECT * FROM riders WHERE id=? AND active=1',(rid,)).fetchone()
            if order and rider:
                c.execute('UPDATE orders SET rider_id=?,rider_assigned_at=? WHERE id=?',(rid,datetime.utcnow().isoformat(),oid))
                c.execute('UPDATE orders SET status=? WHERE id=?',('preparing',oid))
                order_event(oid,'preparing',f"Assigned rider {rider['name']} ({rider['phone']}).",c)
                smart_notify(order['buyer_id'],f'Your order #{oid} is being prepared. Rider {rider["name"]} has been assigned.',c)
                smart_notify(order['seller_id'],f'Rider {rider["name"]} has been assigned to order #{oid}.',c)
                audit('Assigned rider',f'Order #{oid}, rider #{rid}',c)
            else: flash('Choose a paid order and an active rider.')
        return redirect(url_for('admin_delivery'))
    with db() as c:
        orders=c.execute("SELECT o.*,p.name product_name,b.name buyer_name,r.name rider_name FROM orders o JOIN products p ON p.id=o.product_id JOIN users b ON b.id=o.buyer_id LEFT JOIN riders r ON r.id=o.rider_id WHERE o.status IN ('paid','preparing','ready','on_the_way') ORDER BY o.id DESC").fetchall()
        riders=c.execute('SELECT * FROM riders WHERE active=1 ORDER BY name').fetchall()
    opts=''.join(f"<option value='{r['id']}'>{escape(r['name'])} · {escape(r['phone'])} · {escape(r['zone'])}</option>" for r in riders)
    rows=''.join(f"<tr><td>#{o['id']} · {escape(o['product_name'])}<br>{escape(o['buyer_name'])} · {escape(o['zone'])} · {escape(o['landmark'])} · {escape(o['house_address'])}</td><td>{escape(o['status'])}</td><td>{escape(o['rider_name'] or 'Not assigned')}</td><td><form method=post class=stack><input type=hidden name=order_id value='{o['id']}'><select name=rider_id required>{opts}</select><button class=btn>Assign / change rider</button></form><form method=post action='/admin/order-status' class=stack><input type=hidden name=order_id value='{o['id']}'><select name=status><option value=preparing>Preparing</option><option value=ready>Ready for pickup</option><option value=on_the_way>On the way</option><option value=delivered>Delivered</option></select><input name=note placeholder='Optional delivery note'><button class='btn dark'>Update progress</button></form></td></tr>" for o in orders)
    return page(f"<h1>Delivery dispatch</h1><p>Rider assignment is recorded here. GPS tracking is not enabled; delivery progress is updated by authorised staff.</p><section class=panel><table><tr><th>Order / destination</th><th>Status</th><th>Rider</th><th>Assign</th></tr>{rows}</table></section>")


@app.route('/admin/order-status',methods=['POST'])
@admin_required
def admin_order_status():
    try: oid=int(request.form.get('order_id','0'))
    except ValueError: abort(400)
    status=request.form.get('status','')
    allowed={'preparing','ready','on_the_way','delivered'}
    if status not in allowed: abort(400)
    with db() as c:
        o=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
        if not o: abort(404)
        if status=='delivered' and o['status'] not in ('on_the_way','ready','preparing','paid'): abort(400)
        c.execute('UPDATE orders SET status=? WHERE id=?',(status,oid))
        order_event(oid,status,request.form.get('note','')[:300],c)
        smart_notify(o['buyer_id'],f'Order #{oid} update: {status.replace("_"," ").title()}.',c)
        if status=='delivered' and o['boda_fee']:
            rider_pay=rider_payments().get(o['zone'],0); profit=max(0,int(o['boda_fee'])-rider_pay)
            c.execute('UPDATE orders SET boda_profit=? WHERE id=?',(profit,oid))
            c.execute('UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role=\'admin\' ORDER BY id LIMIT 1)',(profit,))
        audit('Order status changed',f'Order #{oid}: {status}',c)
    return redirect(request.referrer or url_for('admin_delivery'))


@app.route('/orders/<int:oid>/track')
@login_required
def track_order(oid):
    u=current_user()
    with db() as c:
        o=c.execute('SELECT o.*,p.name product_name,r.name rider_name,r.phone rider_phone FROM orders o JOIN products p ON p.id=o.product_id LEFT JOIN riders r ON r.id=o.rider_id WHERE o.id=?',(oid,)).fetchone()
        if not o or (u['role']!='admin' and u['id'] not in (o['buyer_id'],o['seller_id'])): abort(404)
        events=c.execute('SELECT * FROM order_events WHERE order_id=? ORDER BY id',(oid,)).fetchall()
    steps=''.join(f"<li><b>{escape(e['status'].replace('_',' ').title())}</b><p>{escape(e['note'])}</p><small>{escape(e['created'])}</small></li>" for e in events)
    rider=f"<section class=panel><b>Assigned rider: {escape(o['rider_name'])}</b><p>{escape(o['rider_phone'])}</p><a class=btn href='tel:{escape(o['rider_phone'])}'>Call rider</a></section>" if o['rider_name'] else ''
    return page(f"<h1>Track order #{oid}</h1><section class=panel><h2>{escape(o['product_name'])}</h2><span class=badge>{escape(o['status'].replace('_',' ').title())}</span><p>Destination: {escape(o['zone'])} · {escape(o['landmark'])} · {escape(o['house_address'])}</p>{rider}<h3>Order timeline</h3><ol>{steps or '<li>Order created. Further updates will appear here.</li>'}</ol><a class='btn light' href='/orders/{oid}/refund'>Report a problem / request refund</a></section>")


@app.route('/admin/audit')
@admin_required
def admin_audit_page():
    with db() as c: rows=c.execute('SELECT a.*,u.name admin_name FROM admin_audit a LEFT JOIN users u ON u.id=a.admin_id ORDER BY a.id DESC LIMIT 250').fetchall()
    html=''.join(f"<tr><td>{escape(x['created'])}</td><td>{escape(x['admin_name'] or 'System')}</td><td>{escape(x['action'])}</td><td>{escape(x['details'])}</td></tr>" for x in rows)
    return page(f"<h1>Administrator audit log</h1><section class=panel><table><tr><th>Time</th><th>Admin</th><th>Action</th><th>Details</th></tr>{html}</table></section>")


@app.route('/admin/export/orders.csv')
@admin_required
def export_orders_csv():
    import csv, io
    out=io.StringIO(); w=csv.writer(out); w.writerow(['Order ID','Created','Buyer ID','Seller ID','Product ID','Quantity','Total UGX','Delivery Fee UGX','Zone','Address','Payment Method','Payment Reference','Status'])
    with db() as c:
        rows=c.execute('SELECT id,created,buyer_id,seller_id,product_id,qty,total,boda_fee,zone,house_address,pay_method,pay_ref,status FROM orders ORDER BY id DESC').fetchall()
    for r in rows: w.writerow(list(r))
    return app.response_class('\ufeff'+out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=zukapay-orders.csv'})


@app.route('/admin/export/sellers.csv')
@admin_required
def export_sellers_csv():
    import csv, io
    out=io.StringIO(); w=csv.writer(out); w.writerow(['Seller','Phone','Shop','Pickup zone','Pickup address','Verified','Balance UGX'])
    with db() as c: rows=c.execute("SELECT name,phone,shop_name,shop_zone,shop_address,seller_verified,balance FROM users WHERE role='seller' ORDER BY id").fetchall()
    for r in rows: w.writerow(list(r))
    return app.response_class('\ufeff'+out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=zukapay-sellers.csv'})


@app.route('/admin/stock-alerts')
@admin_required
def admin_stock_alerts():
    with db() as c:
        rows=c.execute('SELECT p.*,u.name seller_name,u.phone FROM products p LEFT JOIN users u ON u.id=p.seller_id WHERE p.stock<=3 AND p.status=\'approved\' ORDER BY p.stock,p.id DESC').fetchall()
    html=''.join(f"<tr><td>{escape(x['name'])}</td><td>{x['stock']}</td><td>{escape(x['seller_name'] or '')} · {escape(x['phone'] or '')}</td><td>UGX {x['price']:,}</td></tr>" for x in rows)
    return page(f"<h1>Low-stock alerts</h1><section class=panel><table><tr><th>Product</th><th>Stock</th><th>Seller</th><th>Price</th></tr>{html}</table></section>")




@app.post('/favorite/<int:pid>')
@login_required
def toggle_favorite(pid):
    u=current_user()
    with db() as c:
        p=c.execute("SELECT id FROM products WHERE id=? AND status='approved' AND is_active=1 AND active=1 AND (is_digital=1 OR stock>0)",(pid,)).fetchone()
        if not p: abort(404)
        exists=c.execute('SELECT id FROM favorites WHERE user_id=? AND product_id=?',(u['id'],pid)).fetchone()
        if exists: c.execute('DELETE FROM favorites WHERE user_id=? AND product_id=?',(u['id'],pid)); flash('Removed from saved products.')
        else: c.execute('INSERT OR IGNORE INTO favorites(user_id,product_id) VALUES(?,?)',(u['id'],pid)); flash('Product saved to your wishlist.')
    return redirect(request.referrer or url_for('home'))


@app.route('/wishlist')
@login_required
def wishlist():
    u=current_user()
    with db() as c:
        products=c.execute("SELECT p.* FROM favorites f JOIN products p ON p.id=f.product_id WHERE f.user_id=? AND p.status='approved' AND p.is_active=1 AND p.active=1 AND (p.is_digital=1 OR p.stock>0) ORDER BY f.id DESC",(u['id'],)).fetchall()
    cards=''.join(f"<article class='card'><a href='/product/{x['id']}'><img src='{escape(x['image'] or 'https://placehold.co/500x400?text=ZukaPay')}' alt='{escape(x['name'])}'><h3>{escape(x['name'])}</h3></a><b>UGX {x['price']:,}</b><form method=post action='/favorite/{x['id']}'><button class='btn light'>Remove saved item</button></form></article>" for x in products)
    return page(f"<h1>My Wishlist</h1><div class=grid>{cards or '<section class=panel>Your wishlist is empty. Save products you like while shopping.</section>'}</div>")


@app.route('/orders/<int:oid>/refund',methods=['GET','POST'])
@login_required
def request_refund(oid):
    u=current_user()
    with db() as c:
        order=c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=? AND status IN ('paid','delivered')",(oid,u['id'])).fetchone()
        if not order: abort(404)
        if request.method=='POST':
            reason=request.form.get('reason','').strip()[:2000]
            if len(reason)<10: flash('Please explain the problem in at least 10 characters.')
            else:
                now=datetime.utcnow().isoformat()
                c.execute('INSERT OR IGNORE INTO refund_requests(order_id,buyer_id,reason,created,updated) VALUES(?,?,?,?,?)',(oid,u['id'],reason,now,now))
                smart_notify(next_admin_id(),f'New refund/dispute request for order #{oid}.',c)
                flash('Your refund request has been sent for review. No money is refunded until the request is investigated and approved.')
                return redirect(url_for('track_order',oid=oid))
        old=c.execute('SELECT * FROM refund_requests WHERE order_id=? AND buyer_id=?',(oid,u['id'])).fetchone()
    return page(f"<h1>Request help with order #{oid}</h1><section class=panel><p>Describe the issue. ZukaPay support will investigate before any refund is authorised.</p>{('<p>Existing request status: '+escape(old['status'])+'</p>') if old else ''}<form method=post class=stack><label class=field>Reason<textarea name=reason rows=5 required minlength=10 maxlength=2000></textarea></label><button class=btn>Submit dispute / refund request</button></form></section>")


@app.route('/admin/refunds',methods=['GET','POST'])
@admin_required
def admin_refunds():
    if request.method=='POST':
        try: rid=int(request.form.get('id','0'))
        except ValueError: rid=0
        status=request.form.get('status','pending'); note=request.form.get('note','').strip()[:2000]
        if status not in ('pending','investigating','approved','declined'): status='pending'
        with db() as c:
            r=c.execute('SELECT * FROM refund_requests WHERE id=?',(rid,)).fetchone()
            if r:
                c.execute('UPDATE refund_requests SET status=?,admin_note=?,updated=? WHERE id=?',(status,note,datetime.utcnow().isoformat(),rid))
                smart_notify(r['buyer_id'],f'Refund request for order #{r["order_id"]}: {status}. {note}',c)
                audit('Refund request reviewed',f'Request #{rid}: {status}',c)
        return redirect(url_for('admin_refunds'))
    with db() as c:
        rows=c.execute('SELECT r.*,u.name buyer_name,u.phone,o.total FROM refund_requests r JOIN users u ON u.id=r.buyer_id JOIN orders o ON o.id=r.order_id ORDER BY r.id DESC').fetchall()
    html=''
    for r in rows:
        opts=''.join("<option value='%s' %s>%s</option>" % (v, 'selected' if r['status']==v else '', v.title()) for v in ['pending','investigating','approved','declined'])
        html+=f"<section class=panel><b>Request #{r['id']} · Order #{r['order_id']} · UGX {r['total']:,}</b><p>{escape(r['buyer_name'])} · {escape(r['phone'])}</p><p>{escape(r['reason'])}</p><form method=post class=stack><input type=hidden name=id value='{r['id']}'><select name=status>{opts}</select><textarea name=note rows=2 placeholder='Investigation notes / decision'>{escape(r['admin_note'])}</textarea><button class=btn>Save decision</button></form></section>"
    return page(f"<h1>Refunds and disputes</h1><p>Approving a request records the decision only. Process any actual refund through your payment provider and record its reference in the notes.</p>{html or '<section class=panel>No refund requests.</section>'}")


init_db()
init_smart_features()

if __name__ == "__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT","5000")),debug=False)
