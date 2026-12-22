import os
import json
import base64
import mimetypes
import sqlite3
import secrets
import re
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import quote

from flask import (
    Flask, request, redirect, url_for, session, flash,
    render_template_string, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from markupsafe import escape

# ============================================================
# ZUKAPAY - single-file Mbarara marketplace
# Run: pip install Flask gunicorn
# Local: python app.py
# Production: gunicorn app:app
# ============================================================

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE", "0") == "1"

DB_PATH = os.environ.get("DATABASE_PATH", "zuka.db")
if os.path.dirname(DB_PATH):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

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
:root{--yellow:#FFD600;--blue:#111111;--navy:#111111;--ink:#111111;--paper:#FFF8E1;--red:#FF0000;--muted:#777777;--green:#00A651;--orange:#FF6D00}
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


/* ZUKAPAY MOCKUP DESIGN SYSTEM — global page styling */
body{background:#FFF8E1;color:#111;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;padding-bottom:82px}
header{background:#FFD600;border:0;box-shadow:0 3px 14px #0002;padding:9px 4%;}
.top{gap:9px}.brand{color:#111;font-size:23px;font-weight:950;letter-spacing:-.8px}
.search{background:#fff;border:0;border-radius:25px;min-width:100%;order:3;overflow:hidden;height:43px}
.search input{padding:10px 15px;color:#111}.search button{background:#111;color:#fff;border-radius:0;padding:0 16px}
.navlinks{gap:8px;font-size:12px}.navlinks a{padding:7px 9px;border-radius:20px;background:#fff4b0;color:#111}
.rolebar{margin-top:8px}.rolebar a{background:#111;color:#FFD600;border-radius:20px}
main{max-width:1240px;padding:14px 12px 115px}
.panel,.card,.stat,.trust-item,.category,.seller-box,.delivery-box,.order-card{background:#fff;border:0;border-radius:16px;padding:14px;box-shadow:0 4px 16px #3b2d0012}
.panel{margin:12px 0}.hero{background:#FFD600!important;color:#111;border-radius:16px;min-height:0;padding:24px 18px;box-shadow:0 5px 16px #6c530022}
.hero-copy{max-width:100%}.hero-tag{background:#fff;color:#111}.hero h1{color:#111;font-size:clamp(28px,6vw,46px);max-width:600px}.hero h1 span{color:#111}.hero p{color:#222;font-weight:600}.hero-art{opacity:.23;right:1%;font-size:90px}.hero-actions{display:grid;gap:10px;max-width:240px}.hero .btn{display:block;text-align:center}
.btn,button.btn{display:flex;align-items:center;justify-content:center;width:100%;min-height:48px;padding:12px 15px;border:0;border-radius:12px;background:#FFD600;color:#111;font-weight:850;text-align:center;white-space:normal;line-height:1.25;box-shadow:none}
.btn.dark,.btn.black{background:#111;color:#fff}.btn.green{background:#00A651;color:#fff}.btn.red{background:#FF0000;color:#fff}.btn.small{min-height:38px;width:auto;padding:8px 12px;border-radius:10px}
.stack{display:grid;gap:10px}.stack .btn{width:100%}.role-choice{display:grid;grid-template-columns:1fr 1fr;gap:8px}.role-choice label{border:1px solid #111;background:#fff;border-radius:12px;padding:12px}.role-choice label:has(input:checked){background:#FFD600}.field{display:grid;gap:6px;font-weight:700}.field input,.field select,.field textarea,input,select,textarea{max-width:100%;min-width:0;border:1px solid #d7d1bd;border-radius:12px;background:#fff;color:#111;padding:12px;font:inherit}.field input,.field select,.field textarea{width:100%}
.section-head{margin:22px 2px 12px}.section-head h2{font-size:18px;font-weight:900;color:#111}.section-head a{color:#111}
.category-strip{gap:12px}.category-item{flex:0 0 68px;color:#111;font-weight:750}.category-icon{width:60px;height:60px;background:#fff;border:0;box-shadow:0 3px 12px #0001}
.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:11px}.card{padding:9px;border-radius:16px;overflow:hidden}.card img{height:150px;object-fit:cover;border-radius:12px;background:#fff}.card h3{font-size:14px;color:#111;min-height:38px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.card .price,.price{color:#111;font-size:16px;font-weight:950}.old{color:#888;text-decoration:line-through;font-size:11px}.card .row{display:grid;grid-template-columns:1fr;gap:8px;margin-top:9px}.card .row .btn{width:100%}.delivery-mini{display:inline-block;background:#FFF0A8;color:#111;border-radius:20px;padding:5px 7px;font-size:10px;font-weight:800;margin-top:6px}.card .badge{background:#FFD600;color:#111;left:12px;top:12px}.featured:before{left:10px;right:auto;top:10px;background:#FFD600;color:#111}.badge{display:inline-flex;align-items:center;border-radius:30px;background:#FFD600;color:#111;padding:5px 9px;font-weight:850;font-size:11px}.status-delivered{background:#00A651;color:white}.status-waiting{background:#FF6D00;color:#fff}
.trust{gap:8px}.trust-item{padding:11px 7px}.trust-item b{color:#111}.trust-item small{color:#666}
.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.stat{color:#111;padding:14px}.stat h2{font-size:20px;color:#111;margin:6px 0 0}.adminnav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.adminnav .btn{width:100%}
.bottom{position:fixed;z-index:55;bottom:0;left:0;right:0;background:#FFD600;border:0;box-shadow:0 -4px 16px #0002;display:grid;grid-template-columns:repeat(5,1fr);padding:7px 4px max(7px,env(safe-area-inset-bottom));gap:2px}.bottom a{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:#111;font-size:10px;font-weight:800;padding:6px 2px;border-radius:22px}.bottom a span{font-size:19px;line-height:1.1}.bottom a.active{background:#111;color:#FFD600}
footer{padding:15px;text-align:center;color:#555;font-size:12px}.install-pop{bottom:84px;background:#111;color:#FFD600;border:2px solid #FFD600;box-shadow:0 5px 18px #0003}.install-hint{bottom:140px}
.revenue-bars{height:110px;display:flex;align-items:end;gap:9px;padding:10px 4px}.revenue-bars i{display:block;flex:1;background:#FFD600;border-radius:7px 7px 2px 2px;min-height:8px}.checkout-summary,.payment-box{background:#fff;border-radius:16px;padding:15px;box-shadow:0 4px 16px #3b2d0012;margin:12px 0}.payment-box{background:#FFD600;border:2px solid #111}.payment-box .merchant-code{font-size:24px;font-weight:950}.pickup-box{background:#fff2a8;border:1px solid #e5bd00;border-radius:12px;padding:13px}.seller-box,.delivery-box{margin:12px 0}.product-main-image{width:100%;max-height:420px;object-fit:cover;border-radius:16px;background:#fff}.product-actions{display:grid;gap:10px;margin-top:15px}.order-card{margin:12px 0}.order-card .order-title{font-weight:900;font-size:16px}.digital-code{background:#fff2a8;border-radius:12px;padding:13px;margin-top:10px;overflow-wrap:anywhere}.digital-code code{font-weight:900;font-size:16px}.tabs{display:flex;gap:8px;overflow-x:auto;padding:4px 0 10px}.tabs a{white-space:nowrap;border-radius:24px;padding:9px 14px;background:#fff;font-weight:800}.tabs a.active{background:#111;color:#fff}
input[type=radio]{accent-color:#111}label:has(input[type=radio]){padding:9px;border-radius:12px}.flash{background:#fff2a8;color:#111;border:1px solid #e5bd00;border-radius:12px;padding:12px;margin:10px 0}.notice{background:#fff2a8;color:#111;border-radius:12px;padding:13px;margin:10px 0}
table{width:100%;display:block;overflow-x:auto;border-collapse:collapse;background:#fff;border-radius:12px}th,td{padding:10px;border-bottom:1px solid #eee;text-align:left;white-space:nowrap}
@media(min-width:700px){.search{min-width:250px;order:0}.grid{grid-template-columns:repeat(4,minmax(0,1fr))}.hero{padding:38px}.hero-copy{max-width:62%}.hero-actions{display:flex;max-width:none}.hero-actions .btn{width:auto}.product-actions{grid-template-columns:1fr 1fr}.stats{grid-template-columns:repeat(4,minmax(0,1fr))}.adminnav{grid-template-columns:repeat(4,minmax(0,1fr))}.bottom{max-width:700px;left:50%;right:auto;transform:translateX(-50%);width:100%;border-radius:18px 18px 0 0}}
@media(max-width:420px){.brand{font-size:21px}.hero{padding:20px 15px}.hero-art{font-size:62px;right:-2%}.hero-copy{max-width:100%}.hero h1{font-size:29px;max-width:280px}.card img{height:135px}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.adminnav{grid-template-columns:1fr 1fr}.navlinks{margin-left:auto}.navlinks a{font-size:11px;padding:6px}}

"""

LAYOUT = """
<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#FFD600"><link rel="manifest" href="/manifest.json"><link rel="icon" href="/app-icon.svg" type="image/svg+xml"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>{{ site_name }} - Mbarara Marketplace</title>
<style>""" + BASE_CSS + """</style></head><body>
<header><div class="top">
<a class="brand" href="{{ url_for('home') }}">{% if logo and logo.startswith('data:image/') %}<img src="{{ logo }}" alt="{{ site_name }} logo" style="width:38px;height:38px;object-fit:contain;vertical-align:middle;border-radius:9px">{% else %}{{ logo }}{% endif %} {{ site_name }}</a>
<form class="search" action="{{ url_for('home') }}" method="get">
<input name="q" placeholder="Search phones, food, fashion..." value="{{ request.args.get('q','') }}">
<button>Search</button></form><div class="location-label">📍 Mbarara, Uganda</div>
<nav class="navlinks">
<a href="{{ url_for('cart') }}">Cart ({{ cart_count }})</a>
{% if user %}<a href="{{ url_for('my_orders') }}">Orders</a><a href="/account">Account</a><a href="{{ url_for('logout') }}">Logout</a>
{% else %}<a href="{{ url_for('login') }}">Login</a>{% endif %}
{% if user and user.role=='seller' %}<a href="{{ url_for('seller') }}">Seller</a>{% endif %}
{% if user and user.role=='admin' %}<a href="{{ url_for('admin') }}">Admin</a>{% endif %}
{% if not user %}<a class="join-link" href="{{ url_for('register') }}">Join ZukaPay</a>{% endif %}
</nav></div>
{% if user and user.role=='admin' %}<nav class="rolebar"><a href="/admin">Overview</a><a href="/admin/orders">Orders</a><a href="/admin/products">Products</a><a href="/admin/users">Users</a><a href="/admin/payouts">Payouts</a><a href="/admin/revenue-requests">Payments</a><a href="/admin/settings">Settings</a><a href="/admin/reports">Reports</a></nav>{% elif user and user.role=='seller' %}<nav class="rolebar"><a href="/seller">Seller dashboard</a><a href="/seller/orders">Buyer orders</a><a href="/seller/boost">Promote products</a><a href="/seller/upgrade">Premium plan</a><a href="/orders">Orders</a></nav>{% elif user %}<nav class="rolebar"><a href="/">Shop</a><a href="/orders">My orders</a><a href="/cart">My cart</a></nav>{% endif %}
</header>
<main>
{% with messages=get_flashed_messages() %}{% for m in messages %}<div class="flash">{{ m }}</div>{% endfor %}{% endwith %}
{% if announcement %}<div class="notice">{{ announcement }}</div>{% endif %}
{{ content|safe }}
</main>
<button id="installApp" class="install-pop" type="button" aria-label="Install ZukaPay">⬇ Install ZukaPay <span>×</span></button>
<div id="installHint" class="install-hint" hidden>Install ZukaPay: use your browser menu and choose <b>Install app</b> or <b>Add to Home screen</b>.</div>
<div class="bottom"><a class="{{ 'active' if request.path=='/' else '' }}" href="{{ url_for('home') }}"><span>⌂</span>Home</a><a class="{{ 'active' if request.args.get('category') or request.path.startswith('/product') else '' }}" href="{{ url_for('home') }}?category=Phones"><span>▣</span>Shop</a><a class="{{ 'active' if request.path.startswith('/cart') or request.path=='/checkout' else '' }}" href="{{ url_for('cart') }}"><span>🛒</span>Cart</a><a class="{{ 'active' if request.path=='/orders' else '' }}" href="{{ url_for('my_orders') }}"><span>📦</span>Orders</a><a class="{{ 'active' if request.path=='/account' else '' }}" href="/account"><span>♙</span>Account</a></div>
<footer>{{ site_name }} · Mbarara, Uganda</footer>
<style>.location-label{font-size:11px;font-weight:800;color:#111;white-space:nowrap}.install-pop{position:fixed;right:14px;bottom:78px;z-index:60;border:0;border-radius:28px;background:#ffd600;color:#111;padding:12px 16px;font-weight:900;box-shadow:0 5px 20px #0003;cursor:pointer;animation:installPulse 2.5s infinite}.install-pop span{margin-left:8px;font-size:17px}.install-hint{position:fixed;right:14px;bottom:132px;z-index:61;max-width:280px;background:#111;color:white;padding:13px;border-radius:12px;box-shadow:0 5px 20px #0004}@keyframes installPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.035)}}@media(min-width:720px){.install-pop{bottom:22px}}</style>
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
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def init_db():
    with db() as c:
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
        CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        """)
        # Upgrade existing SQLite databases without deleting user data.
        migrations = {
            "users": {"is_premium": "INTEGER DEFAULT 0", "premium_until": "TEXT", "total_earned": "INTEGER DEFAULT 0", "zone": "TEXT DEFAULT ''", "landmark": "TEXT DEFAULT ''", "house_address": "TEXT DEFAULT ''", "boda_phone": "TEXT DEFAULT ''", "shop_name": "TEXT DEFAULT ''", "shop_location": "TEXT DEFAULT ''", "shop_category": "TEXT DEFAULT ''"},
            "products": {"is_boosted": "INTEGER DEFAULT 0", "boost_until": "TEXT"},
            "orders": {"boda_profit": "INTEGER DEFAULT 0", "commission_earned": "INTEGER DEFAULT 0", "landmark": "TEXT DEFAULT ''", "house_address": "TEXT DEFAULT ''", "boda_phone": "TEXT DEFAULT ''", "delivery_type": "TEXT DEFAULT 'boda'", "estimated_time": "TEXT DEFAULT ''"},
            "payouts": {"fee": "INTEGER DEFAULT 0", "net_amount": "INTEGER DEFAULT 0"},
            "boosts": {"pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
            "subscriptions": {"pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
            "listing_payments": {"pay_method": "TEXT DEFAULT 'MTN MoMo Pay'"},
        }
        for table, columns in migrations.items():
            present = {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, declaration in columns.items():
                if column not in present:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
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
        if c.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            samples = [
                ("Rolex Special",5000,0,"Food","", "Fresh local rolex.",0,0),
                ("Tecno Spark 10",350000,390000,"Phones","", "Smartphone listing sample.",2,0),
                ("Sneakers White",75000,90000,"Fashion","", "White sneakers.",5,0),
                ("MTN Data 5GB",15000,0,"Digital","", "Digital product. Seller must add a real delivery code.",20,1),
                ("Matooke Bundle",12000,0,"Groceries","", "Fresh matooke bundle.",10,0),
                ("Ladies Handbag",45000,55000,"Fashion","", "Ladies handbag.",4,0),
                ("Airtel Airtime 10k",10000,0,"Digital","", "Digital product. Seller must add a real delivery code.",20,1),
                ("Samsung Fridge",850000,0,"Home","", "Home appliance listing.",2,0)
            ]
            for p in samples:
                c.execute("""INSERT INTO products(name,price,old_price,category,image,description,stock,is_digital,created)
                VALUES(?,?,?,?,?,?,?,?,?)""", (*p, datetime.utcnow().isoformat()))
        # Optional initial administrator, configured securely through environment variables.
        admin_phone = os.environ.get("ADMIN_PHONE", "").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if admin_phone and admin_password and not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            c.execute("INSERT OR IGNORE INTO users(name,phone,password,role,created) VALUES(?,?,?,?,?)",
                      ("Administrator", clean_phone(admin_phone), generate_password_hash(admin_password), "admin", datetime.utcnow().isoformat()))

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
        return c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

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
    q=request.args.get("q","").strip()
    category=request.args.get("category","").strip()
    sort=request.args.get("sort","new")
    sql="SELECT p.*,u.name AS seller_name,u.is_premium,u.premium_until FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.active=1"
    args=[]
    if q: sql+=" AND (p.name LIKE ? OR p.description LIKE ?)"; args += [f"%{q}%",f"%{q}%"]
    if category: sql+=" AND p.category=?"; args.append(category)
    sql += " ORDER BY " + ("p.price ASC" if sort=="low" else "p.price DESC" if sort=="high" else "CASE WHEN p.is_boosted=1 AND p.boost_until>? THEN 1 ELSE 0 END DESC, p.created DESC")
    if sort not in ("low", "high"):
        args.append(datetime.utcnow().isoformat())
    with db() as c:
        products=c.execute(sql,args).fetchall()
        cats=c.execute("SELECT name FROM categories WHERE active=1 ORDER BY name").fetchall()
        ad=c.execute("SELECT * FROM ads WHERE active=1 AND expires>? ORDER BY id DESC LIMIT 1",(datetime.utcnow().isoformat(),)).fetchone()
    cards=""
    for p in products:
        img=escape(p["image"] or "https://placehold.co/600x400?text=ZukaPay")
        sale=f'<span class="badge">DEAL</span>' if p["old_price"] and p["old_price"]>p["price"] else ''
        cards += f"""<article class="card {'featured' if p['is_boosted'] and p['boost_until'] and p['boost_until']>datetime.utcnow().isoformat() else ''}">{sale}<a href="/product/{p['id']}"><img src="{img}" alt="{escape(p['name'])}">
        <h3>{escape(p['name'])}</h3></a>{'<span class="badge" style="background:#e5f6ec;color:#08783b">✓ Verified Seller</span>' if p['is_premium'] and p['premium_until'] and p['premium_until']>datetime.utcnow().isoformat() else ''}<div class="rating">★★★★★ <span class="muted">({p['stock']} available)</span></div>
        <div class="price">UGX {p['price']:,}</div>
        {f'<div class="old">UGX {p["old_price"]:,}</div>' if p['old_price'] else ''}<div class="delivery-mini">🛵 Boda from UGX 2,000</div>
        <div class="row"><form method="post" action="/add/{p['id']}"><button class="btn dark">Add to Cart</button></form></div></article>"""
    category_icons={"Phones":"📱","Food":"🍔","Fashion":"👗","Digital":"💳","Groceries":"🥦","Home":"🏠","Electronics":"💻","Boda":"🚗"}
    cats_html="".join(f'<a class="category-item" href="/?category={quote(x["name"])}"><span class="category-icon">{category_icons.get(x["name"],"✨")}</span>{escape(x["name"])}</a>' for x in cats)
    ad_html = f'<a class="hero-ad" href="{escape(ad["link"] or "#products")}"><img src="{escape(ad["image_url"])}" alt="{escape(ad["shop_name"])} advert" style="width:100%;max-height:150px;object-fit:cover;border-radius:14px;margin-bottom:12px"></a>' if ad else ''
    content=f"""{ad_html}<section class="hero" style="{'background-image:linear-gradient(90deg,#061b55ed,#082b78aa),url('+escape(setting('hero_image',''))+');background-size:cover;background-position:center' if setting('hero_image','') else ''}"><div class="hero-copy"><span class="hero-tag">📍 MBARARA · UGANDA</span>
    <h1>Buy Anything in Mbarara</h1><p>Boda Delivers in 30 Min</p><div class="hero-actions"><a class="btn dark" href="#products">Shop Now</a><a class="btn" style="background:#fff" href="/?category=Digital">Digital Products</a></div></div><div class="hero-art">{escape(setting("hero_emoji","🛍️ 🛵"))}</div></section>
    <section class="trust"><div class="trust-item"><span class="trust-icon">🛵</span><div><b>Boda delivery</b><small>Across Mbarara</small></div></div><div class="trust-item"><span class="trust-icon">🛡️</span><div><b>Local sellers</b><small>Seller profiles</small></div></div><div class="trust-item"><span class="trust-icon">🔒</span><div><b>Secure payment</b><small>MTN MoMo</small></div></div></section>
    <div class="section-head"><h2>Categories</h2><a href="#products">Explore all ›</a></div><div class="category-strip">{cats_html}</div>
    <div class="section-head"><h2 id="products">🔥 Hot Deals Today</h2><a href="#products">See all ›</a></div>
    <div class="grid">{cards or '<div class="panel">No products found. Check back soon.</div>'}</div>"""
    return page(content)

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
                    c.execute("INSERT INTO users(name,phone,password,role,created,zone,landmark,house_address,boda_phone,shop_name,shop_location,shop_category) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(name,phone,generate_password_hash(password),role,datetime.utcnow().isoformat(),zone,landmark,house,boda_phone,shop_name if role=="seller" else "",shop_location if role=="seller" else "",request.form.get("shop_category","") if role=="seller" else ""))
                flash("Account created. Please log in."); return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("This phone number is already registered.")
    return page('''<section class="panel"><h2>Create Account</h2><form method="post" class="stack" id="registerForm">
    <label class="field">Full name<input name="name" required></label><label class="field">Phone<input name="phone" id="regPhone" required placeholder="+256 or 07..." pattern="(07|\+256|256)[0-9]{8,9}"></label>
    <label class="field">Password<input type="password" name="password" minlength="8" required></label>
    <label class="field">Account type<div class="role-choice"><label><input type="radio" name="role" value="buyer" checked onchange="toggleSeller()"> Buyer - Shop &amp; order</label><label><input type="radio" name="role" value="seller" onchange="toggleSeller()"> Seller - Sell &amp; earn</label></div></label>
    <label class="field">Your Zone / Area<select name="zone" required><option value="">Choose your area</option>'''+zone_options()+'''</select></label>
    <label class="field">Landmark / Building<input name="landmark" required placeholder="Near Central Market"></label>
    <label class="field">Detailed Address / House<input name="house_address" required placeholder="Plot 12, Kamukuzi Rd, White House, Gate B"></label>
    <label class="field">Boda Phone<input name="boda_phone" id="bodaPhone" required placeholder="07..." pattern="07[0-9]{8}"><small>Boda will call this number. Defaults to your phone.</small></label>
    <div id="sellerFields" hidden><h3>Seller shop details</h3><label class="field">Shop Name<input name="shop_name" id="shopName" placeholder="e.g. John's Phone Shop"></label>
    <label class="field">Shop Location / Shop Address<input name="shop_location" id="shopLocation" placeholder="e.g. High Street, Shop No. 5, Mbarara"></label>
    <label class="field">What do you sell?<select name="shop_category" id="shopCategory"><option value="">Choose category</option>'''+''.join(f'<option>{x}</option>' for x in DEFAULT_CATEGORIES)+'''</select></label></div>
    <button class="btn">Create Account</button></form><p><a href="/login">Already have account? Login</a></p></section>
    <script>function toggleSeller(){const yes=document.querySelector('input[name=role]:checked').value==='seller',box=document.getElementById('sellerFields');box.hidden=!yes;['shopName','shopLocation','shopCategory'].forEach(id=>document.getElementById(id).required=yes)}document.getElementById('regPhone').addEventListener('input',e=>{const b=document.getElementById('bodaPhone');if(!b.dataset.edited)b.value=e.target.value});document.getElementById('bodaPhone').addEventListener('input',e=>e.target.dataset.edited='1');if(!document.getElementById('bodaPhone').value)document.getElementById('bodaPhone').value=document.getElementById('regPhone').value;toggleSeller();</script>''')

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        phone=clean_phone(request.form.get("phone")); password=request.form.get("password","")
        with db() as c: u=c.execute("SELECT * FROM users WHERE phone=?",(phone,)).fetchone()
        if not u:
            flash("Invalid phone or password.")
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
            session.clear(); session["uid"]=u["id"]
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
        valid,err=is_mbarara_address(zone,landmark,house)
        shop_name=request.form.get("shop_name","").strip(); shop_location=request.form.get("shop_location","").strip()
        if not valid: flash(err)
        elif not landmark or not house or not re.fullmatch(r"07[0-9]{8}",boda): flash("Complete the location and a valid boda phone number.")
        elif u["role"]=="seller" and (not shop_name or not shop_location): flash("Enter your shop name and shop location.")
        else:
            with db() as c: c.execute("UPDATE users SET zone=?,landmark=?,house_address=?,boda_phone=?,shop_name=?,shop_location=? WHERE id=?",(zone,landmark,house,boda,shop_name,shop_location,u["id"]))
            flash("Your saved location has been updated."); return redirect(url_for("account"))
    u=current_user()
    shop_fields=f'''<label class="field">Shop name<input name="shop_name" value="{escape(u['shop_name'] or '')}" required></label><label class="field">Shop location<input name="shop_location" value="{escape(u['shop_location'] or '')}" required></label>''' if u["role"]=="seller" else ""
    return page(f'''<h1>My account and delivery location</h1><section class="panel" style="background:#fff4b8"><b>📍 Your Location:</b> {escape(u['zone'] or 'Not set')} - {escape(u['landmark'] or '')} - {escape(u['house_address'] or '')} - {escape(u['boda_phone'] or '')}</section><section class="panel"><h2>Edit saved location</h2><form method="post" class="stack"><label class="field">Zone<select name="zone" required>{zone_options(u['zone'] or '')}</select></label><label class="field">Landmark<input name="landmark" value="{escape(u['landmark'] or '')}" required></label><label class="field">Detailed house address<input name="house_address" value="{escape(u['house_address'] or '')}" required></label><label class="field">Boda phone<input name="boda_phone" value="{escape(u['boda_phone'] or u['phone'])}" required></label>{shop_fields}<button class="btn">Save location</button></form></section>''')

@app.route("/product/<int:pid>")
def product(pid):
    with db() as c:
        p=c.execute("SELECT p.*,u.name seller_name,u.phone seller_phone FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.id=? AND p.active=1",(pid,)).fetchone()
        related=c.execute("SELECT * FROM products WHERE active=1 AND category=? AND id!=? LIMIT 4",(p["category"],pid)).fetchall() if p else []
    if not p: abort(404)
    whatsapp=clean_phone(p["seller_phone"] or "")
    if whatsapp.startswith("0"): whatsapp="256"+whatsapp[1:]
    img=escape(p["image"] or "https://placehold.co/700x450?text=ZukaPay")
    rel="".join(f'<a class="category" href="/product/{x["id"]}">{escape(x["name"])} · UGX {x["price"]:,}</a>' for x in related)
    seller_location = "Kamukuzi"
    with db() as c:
        seller_row=c.execute("SELECT zone,shop_name,shop_location FROM users WHERE id=?",(p["seller_id"],)).fetchone() if p["seller_id"] else None
    if seller_row: seller_location=seller_row["zone"] or seller_row["shop_location"] or seller_location
    rel="".join(f'<article class="card"><a href="/product/{x["id"]}"><img src="{escape(x["image"] or "https://placehold.co/500x350?text=ZukaPay")}"><h3>{escape(x["name"])}</h3></a><div class="price">UGX {x["price"]:,}</div><a class="btn dark" href="/product/{x["id"]}">View product</a></article>' for x in related)
    content=f"""<img class="product-main-image" src="{img}" alt="{escape(p['name'])}"><section class="panel"><h1>{escape(p['name'])}</h1><div class="price" style="font-size:22px">UGX {p['price']:,}</div>{f'<div class="old">UGX {p["old_price"]:,}</div>' if p['old_price'] else ''}<p><span class="badge status-delivered">● In Stock in Mbarara</span></p><p>{escape(p['description'])}</p><p class="muted">{escape(p['category'])} · {p['stock']} available</p><div class="product-actions"><form method="post" action="/add/{pid}" class="stack"><label class="field">Quantity<input type="number" name="qty" value="1" min="1" max="{max(1,p['stock'])}"></label><button class="btn dark">Add to Cart</button></form><form method="post" action="/buy/{pid}"><button class="btn">Buy Now</button></form></div></section><section class="seller-box"><h3>🏪 {escape((seller_row['shop_name'] if seller_row else '') or p['seller_name'] or 'ZukaPay Seller')} - {escape(seller_location)}</h3>{f'<a class="btn green" target="_blank" rel="noopener" href="https://wa.me/{whatsapp}">Chat Seller on WhatsApp</a>' if whatsapp else '<p>Contact seller through ZukaPay.</p>'}</section><section class="delivery-box"><h3>🛵 Delivery in Mbarara</h3><p>Kamukuzi - UGX 2,000 - 15-20 min</p><p>Kisenyi - UGX 3,000 - 20-30 min</p><p>Choose your exact zone at checkout.</p></section><div class="section-head"><h2>Related Products</h2></div><div class="grid">{rel or '<p>No related products yet.</p>'}</div>"""
    return page(content)

@app.post("/add/<int:pid>")
def add_cart(pid):
    with db() as c: p=c.execute("SELECT id,stock,active FROM products WHERE id=?",(pid,)).fetchone()
    if not p or not p["active"] or p["stock"]<1: flash("Product is unavailable.")
    else:
        try: qty=max(1,min(20,int(request.form.get("qty",1))))
        except ValueError: qty=1
        cart=cart_data(); cart[str(pid)]=min(p["stock"],int(cart.get(str(pid),0))+qty); session["cart"]=cart
        flash("Added to cart.")
    return redirect(request.referrer or url_for("home"))


@app.post("/buy/<int:pid>")
def buy_now(pid):
    with db() as c: p=c.execute("SELECT id,stock,active FROM products WHERE id=?",(pid,)).fetchone()
    if not p or not p["active"] or p["stock"]<1:
        flash("Product is unavailable."); return redirect(url_for("home"))
    cart=cart_data(); cart[str(pid)]=1; session["cart"]=cart
    if not current_user(): return redirect(url_for("login", next=url_for("checkout")))
    return redirect(url_for("checkout"))

@app.route("/cart")
def cart():
    cart=cart_data(); items=[]; subtotal=0; all_digital=True
    with db() as c:
        for key,qty in cart.items():
            p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(int(key),)).fetchone()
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
            p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(int(key),)).fetchone()
            if not p or p["stock"]<int(qty): flash("A product is unavailable or has insufficient stock."); return redirect(url_for("cart"))
            q=int(qty); subtotal+=p["price"]*q; all_digital=all_digital and bool(p["is_digital"]); items.append((p,q))
    zone=request.form.get("zone",u["zone"] or "Kamukuzi"); landmark=request.form.get("landmark",u["landmark"] or "").strip(); house=request.form.get("house_address",u["house_address"] or "").strip(); boda=clean_phone(request.form.get("boda_phone",u["boda_phone"] or u["phone"]))
    delivery_type=request.form.get("delivery_type","boda")
    if all_digital: delivery_type="digital"; zone="Digital - No Delivery"; fee=0; estimate="Instant digital delivery"
    elif delivery_type=="pickup": zone="Pickup - Mbarara Shop"; fee=0; estimate="Pickup · 8am-8pm"
    else:
        if zone not in MBARARA_ZONES: fee=0; estimate=""
        else: fee=zones().get(zone,MBARARA_ZONES[zone]["fee"]) if setting("delivery_enabled","1")=="1" else 0; estimate=MBARARA_ZONES[zone]["time"]
    if request.method=="POST":
        if not all_digital and delivery_type!="pickup":
            valid,err=is_mbarara_address(zone,landmark,house)
            if not valid: flash(err); return redirect(url_for("checkout"))
            if not re.fullmatch(r"07[0-9]{8}",boda): flash("Enter a valid boda phone number."); return redirect(url_for("checkout"))
        if delivery_type=="pickup": landmark="ZukaPay Shop, High Street, Mbarara (Near Central Market)"; house="Pickup counter"; boda=u["phone"]
        pay_method=request.form.get("pay_method","MTN MoMo Pay")
        if pay_method not in ("MTN MoMo Pay","Airtel Money"): pay_method="MTN MoMo Pay"
        ref=request.form.get("pay_ref","").strip()
        if not ref: flash("Enter the mobile-money transaction ID after paying."); return redirect(url_for("checkout"))
        with db() as c:
            if not all_digital and delivery_type!="pickup":
                c.execute("UPDATE users SET zone=?,landmark=?,house_address=?,boda_phone=? WHERE id=?",(zone,landmark,house,boda,u["id"]))
            fee_index=next((i for i,(product,qty) in enumerate(items) if not product["is_digital"]),0)
            for index,(p,q) in enumerate(items):
                c.execute("INSERT INTO orders(buyer_id,seller_id,product_id,qty,total,zone,boda_fee,landmark,house_address,boda_phone,delivery_type,estimated_time,status,pay_method,pay_ref,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(u["id"],p["seller_id"],p["id"],q,p["price"]*q,zone,fee if index==fee_index and not all_digital else 0,landmark,house,boda,delivery_type,estimate,"waiting_payment",pay_method,ref,datetime.utcnow().isoformat()))
                c.execute("UPDATE products SET stock=stock-? WHERE id=?",(q,p["id"]))
        session["cart"]={}; flash("Order submitted. Admin will verify your mobile-money payment before dispatch."); return redirect(url_for("my_orders"))
    total=subtotal+fee
    payment_code=setting("merchant_code") if setting("merchant_code") else "Not configured by admin"
    airtel_code=setting("airtel_merchant_code") or "Not configured by admin"
    pickup_display = "block" if delivery_type=="pickup" else "none"
    boda_checked = "checked" if delivery_type!="pickup" else ""
    pickup_checked = "checked" if delivery_type=="pickup" else ""
    zone_html = zone_options(zone if zone in MBARARA_ZONES else "Kamukuzi", setting("delivery_enabled","1")=="1")
    location_form = "" if all_digital else (f'''<div class="field"><b>Delivery type</b><label><input type="radio" name="delivery_type" id="deliveryBoda" value="boda" {boda_checked} onchange="toggleDelivery()"> Delivery by Boda · Fee from zone</label><label><input type="radio" name="delivery_type" id="deliveryPickup" value="pickup" {pickup_checked} onchange="toggleDelivery()"> Pickup at ZukaPay Shop · FREE</label></div><div id="deliveryFields"><label class="field">Zone<select name="zone">{zone_html}</select></label><label class="field">Landmark<input name="landmark" value="{escape(landmark)}" placeholder="Nearby building or landmark"></label><label class="field">Detailed house address<input name="house_address" value="{escape(house)}" placeholder="Plot, floor, room, gate"></label><label class="field">Boda phone<input name="boda_phone" value="{escape(boda)}"></label></div><div id="pickupInfo" class="notice" style="display:{pickup_display}">📍 Pickup: ZukaPay Shop, High Street, Mbarara (Near Central Market). Open 8am-8pm. Bring Order ID + Phone.</div><script>function toggleDelivery(){{let p=document.getElementById('deliveryPickup').checked;document.getElementById('deliveryFields').style.display=p?'none':'grid';document.getElementById('pickupInfo').style.display=p?'block':'none';let z=document.querySelector('select[name=zone]'),o=z&&z.options[z.selectedIndex],f=p?0:Number(o?.dataset.fee||0);document.getElementById('deliveryFee').textContent=f.toLocaleString('en-US');document.getElementById('checkoutTotal').textContent=({subtotal}+f).toLocaleString('en-US')}}document.querySelector('select[name=zone]')?.addEventListener('change',toggleDelivery)</script>''')
    item_rows="".join(f'<div class="row"><span>{escape(p["name"])} × {q}</span><b>UGX {p["price"]*q:,}</b></div>' for p,q in items)
    content=f'''<h1>Checkout</h1><form method="post" class="stack"><section class="checkout-summary"><h2>🛒 Cart Summary</h2>{item_rows}<hr><p>Items: <b>UGX {subtotal:,}</b></p><p>Boda: <b>UGX <span id="deliveryFee">{fee:,}</span></b></p><h2>Total: UGX <span id="checkoutTotal">{total:,}</span></h2></section>{'<section class="pickup-box"><b>Digital - No Delivery Needed.</b><p>Code will appear in Orders after payment is confirmed.</p></section>' if all_digital else '<section class="panel"><h3>📍 Delivery Address</h3>'+location_form+'</section>'}<section class="payment-box"><h2>💛 Pay with MTN MoMo Pay</h2><div class="merchant-code">{escape(payment_code)}</div><p>Name: <b>{escape(setting('merchant_name','ZukaPay Mbarara'))}</b></p><p>Amount: <b>UGX {total:,}</b></p><p>Reference: Your Phone</p><ol><li>Open MTN MoMo</li><li>Select Pay</li><li>Choose MoMo Pay</li><li>Enter merchant code and amount</li><li>Confirm payment and copy transaction ID</li></ol><label class="field">Payment network<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Transaction ID<input name="pay_ref" required placeholder="Enter transaction ID"></label><button class="btn dark">I Have Paid - Place Order</button><p class="muted">Airtel Money is also available from the payment network selector.</p></section></form>'''

    return page(content)

@app.route("/orders")
@login_required
def my_orders():
    u=current_user()
    with db() as c:
        sql="SELECT o.*,p.name,p.image,p.is_digital FROM orders o JOIN products p ON p.id=o.product_id WHERE o.buyer_id=?"
        args=[u["id"]]
        status_filter=request.args.get("status","")
        if status_filter in ("delivered","waiting_payment"):
            sql+=" AND o.status=?"; args.append(status_filter)
        if request.args.get("type")=="digital": sql+=" AND p.is_digital=1"
        sql+=" ORDER BY o.id DESC"
        orders=c.execute(sql,args).fetchall()
    rows=""
    for o in orders:
        delivered=o["status"] in ("delivered","paid")
        code=f'<div class="digital-code"><b>🔑 Your Digital Code:</b><p><code id="code-{o["id"]}">{escape(o["delivery_code"])}</code></p><button type="button" class="btn dark small" onclick="navigator.clipboard.writeText(document.getElementById(\'code-{o["id"]}\').innerText)">Copy</button><small> Copy this code now</small></div>' if o["delivery_code"] and delivered else ""
        waiting='<p style="color:#FF6D00;font-weight:800">⏳ Waiting for payment verification. Code will appear here after we confirm.</p>' if not delivered else '<p style="color:#00A651;font-weight:800">✓ Delivered — enjoy your purchase!</p>'
        cancel=f'<form method="post" action="/orders/{o["id"]}/cancel"><button class="btn small red">Cancel</button></form>' if o["status"]=="waiting_payment" else ""
        rows+=f'<article class="order-card"><div class="order-title">Order #{o["id"]}</div><div class="order-product"><img src="{escape(o['image'] or 'https://placehold.co/120x100?text=ZukaPay')}" alt="" style="width:72px;height:72px;object-fit:cover;border-radius:10px;float:left;margin:0 12px 8px 0"><h3>{escape(o["name"])}</h3></div><p>Qty {o["qty"]} · <b>UGX {o["total"]+o["boda_fee"]:,}</b></p><p><span class="badge {"status-delivered" if delivered else "status-waiting"}">{escape(o["status"].replace("_"," ").title())}</span></p>{waiting}{code}<p><b>Delivery to:</b> {escape(o["zone"])} - {escape(o["landmark"])} - {escape(o["house_address"])} - {escape(o["boda_phone"])} · {escape(o["estimated_time"])}</p>{cancel}</article>'
    return page('<h1>My Orders</h1><nav class="tabs"><a class="active" href="/orders">All</a><a href="/orders?status=delivered">Delivered</a><a href="/orders?type=digital">Digital</a><a href="/orders?status=waiting_payment">Pending</a></nav>'+(rows or "<p>No orders yet.</p>"))

@app.post("/orders/<int:oid>/cancel")
@login_required
def cancel_order(oid):
    u=current_user()
    with db() as c:
        o=c.execute("SELECT * FROM orders WHERE id=? AND buyer_id=?",(oid,u["id"])).fetchone()
        if o and o["status"]=="waiting_payment":
            c.execute("UPDATE orders SET status='cancelled' WHERE id=?",(oid,))
            c.execute("UPDATE products SET stock=stock+? WHERE id=?",(o["qty"],o["product_id"]))
            flash("Order cancelled.")
        else: flash("This order cannot be cancelled.")
    return redirect(url_for("my_orders"))

@app.route("/seller",methods=["GET","POST"])
@seller_required
def seller():
    u=current_user()
    if request.method=="POST":
        name=request.form.get("name","").strip(); category=request.form.get("category","")
        try: price=max(0,int(request.form.get("price","0"))); stock=max(0,int(request.form.get("stock","0")))
        except ValueError: flash("Price and stock must be numbers."); return redirect(url_for("seller"))
        old=request.form.get("old_price","0")
        try: old=max(0,int(old))
        except ValueError: old=0
        digital=1 if request.form.get("is_digital")=="1" else 0
        with db() as c:
            premium = c.execute("SELECT is_premium,premium_until FROM users WHERE id=?",(u["id"],)).fetchone()
            is_premium = bool(premium["is_premium"] and premium["premium_until"] and premium["premium_until"] > datetime.utcnow().isoformat())
            count = c.execute("SELECT COUNT(*) FROM products WHERE seller_id=?",(u["id"],)).fetchone()[0]
            ref = request.form.get("listing_pay_ref","").strip()
            if count >= 5 and not is_premium and not ref:
                flash(f"Free sellers can list 5 products. Pay UGX {money_setting('listing_fee',LISTING_FEE):,} for this additional listing via MTN MoMo Pay or Airtel Money and enter the transaction ID.")
                return redirect(url_for("seller"))
            c.execute("""INSERT INTO products(name,price,old_price,category,image,description,seller_id,stock,is_digital,digital_code,active,created)
            VALUES(?,?,?,?,?,?,?,?,?,?,0,?)""",(name,price,old,category,request.form.get("image","").strip(),request.form.get("description","").strip(),u["id"],stock,digital,request.form.get("digital_code","").strip(),datetime.utcnow().isoformat()))
            pid=c.execute("SELECT last_insert_rowid()").fetchone()[0]
            if count >= 5 and not is_premium:
                c.execute("INSERT INTO listing_payments(seller_id,product_id,amount,pay_ref,pay_method,created) VALUES(?,?,?,?,?,?)",(u["id"],pid,money_setting("listing_fee",LISTING_FEE),ref,request.form.get("pay_method","MTN MoMo Pay"),datetime.utcnow().isoformat()))
        flash("Product submitted. Listing fee payment is pending admin verification." if count>=5 and not is_premium else "Product submitted. It will appear after admin approval.")
        return redirect(url_for("seller"))
    with db() as c:
        ps=c.execute("SELECT * FROM products WHERE seller_id=? ORDER BY id DESC",(u["id"],)).fetchall()
        bal=c.execute("SELECT balance FROM users WHERE id=?",(u["id"],)).fetchone()["balance"]
        os_=c.execute("SELECT * FROM orders WHERE seller_id=? ORDER BY id DESC LIMIT 30",(u["id"],)).fetchall()
        paid=c.execute("SELECT COALESCE(SUM(amount),0) n FROM payouts WHERE seller_id=? AND status='pending'",(u["id"],)).fetchone()["n"]
    cats="".join(f'<option>{escape(x["name"])}</option>' for x in db().execute("SELECT name FROM categories WHERE active=1"))
    product_rows="".join(f'<tr><td>{escape(p["name"])}</td><td>UGX {p["price"]:,}</td><td>{p["stock"]}</td><td>{"Active" if p["active"] else "Pending/hidden"}</td></tr>' for p in ps)
    content=f"""<h1>Welcome Back, {escape(u['name'])}</h1><p class='muted'>Seller Dashboard</p><section class="panel" style="background:#fff4b8"><b>🏪 {escape(u['shop_name'] or u['name'])}</b><br>{escape(u['shop_location'] or 'Shop location not set')} · {escape(u['zone'] or '')}<br>{escape(u['phone'])}</section><p>{'⭐ Verified Premium Seller' if u['is_premium'] and u['premium_until'] and u['premium_until']>datetime.utcnow().isoformat() else 'Free Seller · 5 free product listings'}</p><div class="adminnav"><a class="btn dark" href="/seller/upgrade">⭐ Upgrade · UGX 30,000/month</a><a class="btn" href="/seller/orders">📦 Buyer orders</a><a class="btn" href="/seller/boost">🚀 Boost products</a></div><div class="stats"><div class="stat" style="background:#FFD600">Available balance<h2>UGX {bal:,}</h2></div><div class="stat">Pending payout<h2>UGX {paid:,}</h2></div></div>
    <section class="panel"><h2>Add product</h2><form method="post" class="stack">
    <label class="field">Product name<input name="name" required></label><label class="field">Category<select name="category">{cats}</select></label>
    <label class="field">Price UGX<input name="price" type="number" min="0" required></label><label class="field">Old price UGX<input name="old_price" type="number" min="0"></label>
    <label class="field">Stock<input name="stock" type="number" min="0" value="1"></label><label class="field">Image URL<input name="image" type="url"></label>
    <label class="field">Description<textarea name="description"></textarea></label><label><input type="checkbox" name="is_digital" value="1"> Digital product</label>
    <label class="field">Digital delivery code (keep private)<input name="digital_code"></label><p class="muted">If a listing fee applies: Use the merchant details shown securely at checkout. Contact admin if you need payment instructions.</p><label class="field">Listing payment method<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Listing payment transaction ID (required after 5 free listings)<input name="listing_pay_ref" placeholder="Mobile-money transaction ID if fee applies"></label><button class="btn">Submit product</button></form></section>
    <section class="panel"><h2>Your products</h2><table><tr><th>Name</th><th>Price</th><th>Stock</th><th>Status</th></tr>{product_rows}</table></section>
    <section class="panel"><h2>Request payout</h2><p>Minimum payout: UGX 20,000. Pending requests reserve your balance.</p>
    <p>Withdrawal fee: higher of UGX {money_setting("withdrawal_fee",WITHDRAWAL_FEE):,} or {rate_setting("withdrawal_fee_rate",WITHDRAWAL_FEE_RATE*100)*100:.1f}%. Example: UGX 100,000 request; fee and net are calculated before approval.</p><form method="post" action="/payout/request" class="stack"><label class="field">Amount UGX<input type="number" name="amount" min="20000" required></label>
    <label class="field">MTN phone number<input name="phone" required></label><button class="btn">Request payout</button></form></section>"""
    return page(content)


@app.route("/seller/orders")
@seller_required
def seller_orders():
    u=current_user()
    with db() as c:
        rows=c.execute("SELECT o.*,p.name,b.name buyer_name FROM orders o JOIN products p ON p.id=o.product_id JOIN users b ON b.id=o.buyer_id WHERE o.seller_id=? ORDER BY o.id DESC",(u["id"],)).fetchall()
    body=''.join(f'<tr><td>#{o["id"]} · {escape(o["name"])}</td><td>{escape(o["buyer_name"])}</td><td>{escape(o["zone"])} - {escape(o["landmark"])} - {escape(o["house_address"])}</td><td>{escape(o["boda_phone"])}</td><td>{escape(o["estimated_time"])}</td><td>{escape(o["status"])}</td></tr>' for o in rows)
    return page(f'<h1>Seller orders and delivery addresses</h1><section class="panel"><table><tr><th>Order</th><th>Buyer</th><th>Full delivery address</th><th>Boda phone</th><th>ETA</th><th>Status</th></tr>{body}</table></section>')

@app.route("/seller/boost/<int:pid>", methods=["GET","POST"])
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
    return page(f'''<section class="panel"><h1>Boost {escape(product["name"])}</h1><p>7 days: UGX {money_setting("boost_price",BOOST_PRICE):,} · 30 days: UGX {money_setting("boost_price_30",BOOST_PRICE_30):,}</p><p>Pay using the merchant instructions provided at checkout. Enter the transaction ID after payment.</p><form method="post" class="stack"><label class="field">Duration<select name="days"><option value="7">7 days · UGX {money_setting("boost_price",BOOST_PRICE):,}</option><option value="30">30 days · UGX {money_setting("boost_price_30",BOOST_PRICE_30):,}</option></select></label><label class="field">Payment method<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Transaction ID<input name="pay_ref" required></label><button class="btn">Submit boost payment</button></form></section>''')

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
    return page(f'''<section class="panel"><h1>Premium Seller</h1><h2>UGX {money_setting("subscription_price",SUBSCRIPTION_PRICE):,} / 30 days</h2><ul><li>Unlimited product listings</li><li>5% commission on physical sales</li><li>Verified Seller badge</li></ul><p>Use the payment instructions provided at checkout. Enter your transaction ID after payment.</p><form method="post" class="stack"><label class="field">Payment method<select name="pay_method"><option>MTN MoMo Pay</option><option>Airtel Money</option></select></label><label class="field">Transaction ID<input name="pay_ref" required></label><button class="btn">Submit subscription payment</button></form></section>''')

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
            c.execute("INSERT INTO payouts(seller_id,amount,phone,status,created,fee,net_amount) VALUES(?,?,?,'pending',?,?,?)",
                      (u["id"],amount,phone,datetime.utcnow().isoformat(),fee,net))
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
    grand=commission+boda+boost+subs+listing+ads+withdrawal
    earn_boxes=f"""<div class='stats'><div class='stat' style='background:#FFD600'>Commission<h2>UGX {commission:,}</h2><small>Digital {digital:,} · Physical {physical:,}</small></div><div class='stat' style='background:#FFD600'>Boda Profit<h2>UGX {boda:,}</h2></div><div class='stat' style='background:#FFD600'>Boost<h2>UGX {boost:,}</h2></div><div class='stat' style='background:#FFD600'>Subscription<h2>UGX {subs:,}</h2></div><div class='stat' style='background:#FFD600'>Listing Fees<h2>UGX {listing:,}</h2></div><div class='stat' style='background:#FFD600'>Ad Earnings<h2>UGX {ads:,}</h2></div><div class='stat' style='background:#FFD600'>Withdrawal Fees<h2>UGX {withdrawal:,}</h2></div><div class='stat' style='background:#111;color:#fff'>GRAND TOTAL ADMIN EARNINGS<h2>UGX {grand:,}</h2></div></div>"""
    content=f"""<h1>Welcome Back, Administrator</h1><p class='muted'>ZukaPay Admin Dashboard</p><div class="adminnav">{''.join(f'<a class="btn small" href="/admin/orders?tier={t}">{t}</a>' for t in ["All","Town","Close","Nearby","Pickup","Digital","Other"])}</div>{earn_boxes}<div class="stats">
    <div class="stat">Users<h2>{users}</h2></div><div class="stat">Products<h2>{products}</h2></div>
    <div class="stat">Orders<h2>{orders}</h2></div><div class="stat">Awaiting payment<h2>{waiting}</h2></div>
    <div class="stat">Recorded product sales<h2>UGX {sales:,}</h2></div><div class="stat">Pending payouts<h2>{pending}</h2></div></div>
    <section class="panel"><h3>Revenue Trend</h3><div class="revenue-bars"><i style="height:28%"></i><i style="height:45%"></i><i style="height:38%"></i><i style="height:64%"></i><i style="height:52%"></i><i style="height:82%"></i><i style="height:70%"></i></div><small>Recent activity · visual guide</small></section><div class="adminnav"><a class="btn" href="/admin/settings">⚙ Settings</a><a class="btn" href="/admin/products">Products</a>
    <a class="btn" href="/admin/users">Users</a><a class="btn" href="/admin/orders">Orders & payments</a>
    <a class="btn" href="/admin/categories">Categories</a><a class="btn" href="/admin/payouts">Payouts</a><a class="btn" href="/admin/revenue-requests">Revenue requests</a><a class="btn" href="/admin/add_ad">Add home advert</a><a class="btn" href="/admin/reports">Reports</a></div><section class="panel"><h3>Premium sellers</h3>{''.join(f'<p>{escape(x["name"])} · {escape(x["phone"])} · until {escape(x["premium_until"])}</p>' for x in premium_sellers) or 'No active premium sellers yet.'}</section>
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
        "merchant_code":(request.form.get("merchant_code","").strip()[:100] or setting("merchant_code","")),"merchant_name":request.form.get("merchant_name","").strip()[:100],
        "airtel_merchant_code":(request.form.get("airtel_merchant_code","").strip()[:100] or setting("airtel_merchant_code","")),"airtel_merchant_name":request.form.get("airtel_merchant_name","").strip()[:100],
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
    <h3>MTN MoMo Pay</h3><label class="field">MTN merchant code<input type="password" name="merchant_code" value="" placeholder="Leave blank to keep current code" autocomplete="new-password"></label><label class="field">MTN merchant name<input name="merchant_name" value="{val('merchant_name')}"></label>
    <h3>Airtel Money</h3><label class="field">Airtel merchant code<input type="password" name="airtel_merchant_code" value="" placeholder="Leave blank to keep current code" autocomplete="new-password"></label><label class="field">Airtel merchant name<input name="airtel_merchant_name" value="{val('airtel_merchant_name')}"></label>
    <h3>Commission rates (%)</h3><label class="field">Physical commission<input type="number" step="0.1" name="commission_rate" value="{val('commission_rate')}"></label><label class="field">Digital commission<input type="number" step="0.1" name="digital_commission_rate" value="{val('digital_commission_rate')}"></label><label class="field">Premium physical commission<input type="number" step="0.1" name="premium_commission_rate" value="{val('premium_commission_rate')}"></label>
    <h3>Mbarara delivery prices (one zone per line: Zone:UGX)</h3><textarea name="zone_fees" rows="12">{escape(chr(10).join(f'{k}:{v}' for k,v in zones().items()))}</textarea><h3>Actual boda rider payments (one zone per line: Zone:UGX)</h3><textarea name="rider_fees" rows="12">{escape(chr(10).join(f'{k}:{v}' for k,v in rider_payments().items()))}</textarea>
    <h3>Seven earning settings (UGX)</h3>'''+''.join(f'<label class="field">{label}<input type="number" min="0" name="{key}" value="{money_setting(key,default)}"></label>' for key,label,default in [("boost_price","7-day boost",BOOST_PRICE),("boost_price_30","30-day boost",BOOST_PRICE_30),("subscription_price","Premium subscription",SUBSCRIPTION_PRICE),("listing_fee","Extra listing fee",LISTING_FEE),("ad_banner_price","Weekly advert",AD_BANNER_PRICE),("withdrawal_fee","Minimum withdrawal fee",WITHDRAWAL_FEE)])+f'''<label class="field">Withdrawal percentage fee<input type="number" step="0.1" name="withdrawal_fee_rate" value="{val('withdrawal_fee_rate')}"></label><h3>Support contacts</h3><label class="field">Phone<input name="support_phone" value="{val('support_phone')}"></label><label class="field">WhatsApp<input name="support_whatsapp" value="{val('support_whatsapp')}"></label><label class="field">Email<input name="support_email" value="{val('support_email')}"></label><label><input type="checkbox" name="delivery_enabled" value="1" {'checked' if setting('delivery_enabled','1')=='1' else ''}> Enable delivery</label><label><input type="checkbox" name="maintenance" value="1" {'checked' if setting('maintenance','0')=='1' else ''}> Maintenance mode</label><button class="btn">Save all settings</button></form>'''
    return page(content)

@app.route("/admin/products",methods=["GET","POST"])
@admin_required
def admin_products():
    if request.method=="POST":
        pid=request.form.get("id"); action=request.form.get("action")
        with db() as c:
            p=c.execute("SELECT * FROM products WHERE id=?",(pid,)).fetchone()
            if p:
                if action=="toggle": c.execute("UPDATE products SET active=1-active WHERE id=?",(pid,))
                elif action=="delete": c.execute("DELETE FROM products WHERE id=?",(pid,))
                elif action=="update":
                    try: price=max(0,int(request.form.get("price","0"))); stock=max(0,int(request.form.get("stock","0")))
                    except ValueError: flash("Invalid price or stock."); return redirect(url_for("admin_products"))
                    c.execute("UPDATE products SET price=?,stock=?,category=?,name=?,description=?,image=?,old_price=?,is_digital=?,digital_code=? WHERE id=?",
                    (price,stock,request.form.get("category",""),request.form.get("name",""),request.form.get("description",""),
                     request.form.get("image",""),int(request.form.get("old_price","0") or 0),1 if request.form.get("is_digital") else 0,
                     request.form.get("digital_code",""),pid))
                flash("Product updated.")
        return redirect(url_for("admin_products"))
    with db() as c: ps=c.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    rows=""
    for p in ps:
        rows+=f"""<tr><td>#{p['id']}<br>{escape(p['name'])}</td><td>UGX {p['price']:,}</td><td>{p['stock']}</td><td>{'Active' if p['active'] else 'Hidden'}</td><td>
        <form method="post" class="stack"><input type="hidden" name="id" value="{p['id']}"><input type="hidden" name="action" value="update">
        <input name="name" value="{escape(p['name'])}" placeholder="Name"><input name="price" type="number" value="{p['price']}">
        <input name="old_price" type="number" value="{p['old_price']}"><input name="stock" type="number" value="{p['stock']}">
        <input name="category" value="{escape(p['category'])}"><input name="image" value="{escape(p['image'])}" placeholder="Image URL">
        <textarea name="description">{escape(p['description'])}</textarea><label><input type="checkbox" name="is_digital" value="1" {'checked' if p['is_digital'] else ''}> Digital</label>
        <input name="digital_code" value="{escape(p['digital_code'])}" placeholder="Private digital code"><button class="btn small">Save edit</button></form>
        <form method="post"><input type="hidden" name="id" value="{p['id']}"><button class="btn small light" name="action" value="toggle">Toggle active</button>
        <button class="btn small red" name="action" value="delete" onclick="return confirm('Delete this product?')">Delete</button></form></td></tr>"""
    return page(f"<h1>Manage products</h1><section class='panel'><table><tr><th>Product</th><th>Price</th><th>Stock</th><th>Status</th><th>Edit / actions</th></tr>{rows}</table></section>")

@app.route("/admin/users",methods=["GET","POST"])
@admin_required
def admin_users():
    if request.method=="POST":
        uid=request.form.get("id"); action=request.form.get("action")
        with db() as c:
            u=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
            if u and u["role"]!="admin":
                if action=="suspend": c.execute("UPDATE users SET suspended=1-suspended WHERE id=?",(uid,))
                elif action=="role" and request.form.get("role") in ("buyer","seller"): c.execute("UPDATE users SET role=? WHERE id=?",(request.form["role"],uid))
                elif action=="password":
                    pw=request.form.get("new_password","")
                    if len(pw)>=8: c.execute("UPDATE users SET password=?,failed=0,locked_until=NULL WHERE id=?",(generate_password_hash(pw),uid))
                    else: flash("New password must be at least 8 characters.")
                flash("User action processed.")
        return redirect(url_for("admin_users"))
    search=request.args.get("q","").strip()
    with db() as c:
        if search:
            pat=f"%{search}%"; us=c.execute("SELECT * FROM users WHERE name LIKE ? OR phone LIKE ? OR zone LIKE ? OR landmark LIKE ? OR shop_name LIKE ? ORDER BY id DESC",(pat,pat,pat,pat,pat)).fetchall()
        else: us=c.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
    rows=""
    for u in us:
        mapq=quote("Mbarara "+" ".join([u["zone"] or "",u["landmark"] or "",u["house_address"] or ""]))
        rows+=f"""<tr><td>{u['id']} · {escape(u['name'])}<br>{escape(u['phone'])}<br>Shop: {escape(u['shop_name'] or '—')} · {escape(u['shop_location'] or '')} · {escape(u['shop_category'] or '')}<br>{'<a href="tel:'+clean_phone(u['phone'])+'">Call seller</a> · <a target="_blank" rel="noopener" href="https://wa.me/256'+clean_phone(u['phone']).lstrip('0')+'">WhatsApp seller</a><br>' if u['role']=='seller' else ''}Address: {escape(u['zone'] or '')} - {escape(u['landmark'] or '')} - {escape(u['house_address'] or '')}<br>Boda: {escape(u['boda_phone'] or '—')}<br><a target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query={mapq}">View on map</a></td><td>{u['role']}</td><td>{'Suspended' if u['suspended'] else 'Active'}</td><td>
        <form method="post"><input type="hidden" name="id" value="{u['id']}"><button class="btn small" name="action" value="suspend">{'Unsuspend' if u['suspended'] else 'Suspend'}</button>
        <select name="role"><option value="buyer">Buyer</option><option value="seller">Seller</option></select><button class="btn small" name="action" value="role">Change role</button></form>
        <form method="post"><input type="hidden" name="id" value="{u['id']}"><input type="password" name="new_password" placeholder="New password (8+)" required><button class="btn small" name="action" value="password">Reset password</button></form></td></tr>"""
    return page(f"<h1>Manage users</h1><form method='get'><input name='q' placeholder='Search name, phone, zone, landmark or shop' value='{escape(search)}'><button class='btn small'>Search</button></form><section class='panel'><table><tr><th>User</th><th>Role</th><th>Status</th><th>Actions</th></tr>{rows}</table></section>")

@app.route("/admin/orders",methods=["GET","POST"])
@admin_required
def admin_orders():
    if request.method=="POST":
        oid=request.form.get("id"); action=request.form.get("action")
        with db() as c:
            o=c.execute("SELECT o.*,p.is_digital,p.digital_code FROM orders o JOIN products p ON p.id=o.product_id WHERE o.id=?",(oid,)).fetchone()
            if o and o["status"]=="waiting_payment" and action=="confirm":
                if o["is_digital"] and not o["digital_code"]:
                    flash("Cannot confirm: this digital product has no delivery code.")
                else:
                    seller=c.execute("SELECT is_premium,premium_until FROM users WHERE id=?",(o["seller_id"],)).fetchone() if o["seller_id"] else None
                    premium=bool(seller and seller["is_premium"] and seller["premium_until"] and seller["premium_until"]>datetime.utcnow().isoformat())
                    rate=float(setting("digital_commission_rate",str(DIGITAL_COMMISSION_RATE*100)))/100 if o["is_digital"] else (float(setting("premium_commission_rate",str(PREMIUM_COMMISSION_RATE*100)))/100 if premium else float(setting("commission_rate",str(COMMISSION_RATE*100)))/100)
                    commission=int(o["total"]*rate); seller_amount=o["total"]-commission
                    if o["seller_id"]:
                        c.execute("UPDATE users SET balance=balance+?,total_earned=total_earned+? WHERE id=?",(seller_amount,seller_amount,o["seller_id"]))
                    c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(commission,))
                    code=o["digital_code"] if o["is_digital"] else ""
                    status="delivered" if o["is_digital"] else "paid"
                    c.execute("UPDATE orders SET status=?,delivery_code=?,commission_earned=? WHERE id=?",(status,code,commission,oid))
                    flash("Payment confirmed. Seller earnings and admin commission recorded.")
            elif o and o["status"]=="paid" and action=="deliver":
                rider_pay=rider_payments().get(o["zone"],0)
                profit=max(0,int(o["boda_fee"])-rider_pay) if o["boda_fee"] else 0
                c.execute("UPDATE orders SET status='delivered',boda_profit=? WHERE id=?",(profit,oid))
                c.execute("UPDATE users SET balance=balance+? WHERE id=(SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1)",(profit,))
                flash("Order marked delivered and boda margin recorded.")
            elif o and o["status"]=="waiting_payment" and action=="cancel":
                c.execute("UPDATE orders SET status='cancelled' WHERE id=?",(oid,))
                c.execute("UPDATE products SET stock=stock+? WHERE id=?",(o["qty"],o["product_id"]))
                flash("Order cancelled.")
        return redirect(url_for("admin_orders"))
    search=request.args.get("q","").strip(); tier_filter=request.args.get("tier","").strip()
    with db() as c:
        sql="""SELECT o.*,p.name, b.name buyer_name,b.phone buyer_phone,s.name seller_name,s.phone seller_phone,s.shop_name,s.shop_location FROM orders o JOIN products p ON p.id=o.product_id JOIN users b ON b.id=o.buyer_id LEFT JOIN users s ON s.id=o.seller_id WHERE 1=1"""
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
        rows+=f"""<tr><td>#{o['id']} · {escape(o['name'])}<br>Buyer: {escape(o['buyer_name'])} ({escape(o['buyer_phone'])})<br>Buyer address: {escape(o['zone'])} - {escape(o['landmark'])} - {escape(o['house_address'])}<br>Boda phone: {escape(o['boda_phone'])}<br><a target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query={mapq}">View buyer map</a><br>Seller: {escape(o['seller_name'] or '—')} · {escape(o['shop_name'] or '')}<br>Seller shop: {escape(o['shop_location'] or '')} · {escape(o['seller_phone'] or '')}<br>{'<a href="tel:'+clean_phone(o['seller_phone'] or '')+'">Call seller</a> · <a target="_blank" rel="noopener" href="https://wa.me/256'+clean_phone(o['seller_phone'] or '').lstrip('0')+'">WhatsApp seller</a>' if o['seller_phone'] else ''}</td>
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
    rows="".join(f"""<tr><td>{escape(p['name'])}<br>{escape(p['phone'])}</td><td>Request UGX {p['amount']:,}<br>Fee UGX {p['fee']:,}<br>Net UGX {p['net_amount']:,}</td><td>{escape(p['phone'])}</td><td>{p['status']}</td><td>
    {'<form method="post"><input type="hidden" name="id" value="'+str(p['id'])+'"><button class="btn small" name="action" value="approve">Approve paid</button><button class="btn small red" name="action" value="reject">Reject</button></form>' if p['status']=='pending' else '—'}</td></tr>""" for p in ps)
    return page(f"<h1>Seller payouts</h1><p>Send funds manually via MTN MoMo before pressing Approve paid.</p><section class='panel'><table><tr><th>Seller</th><th>Amount</th><th>Phone</th><th>Status</th><th>Action</th></tr>{rows}</table></section>")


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

init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT","5000")),debug=False)
