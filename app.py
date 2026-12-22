# ZukaPay V9 FINAL - RENDER READY - UGX ONLY - PWA Install - MorzePay Secrets Visible - Earnings Graph
import os, sqlite3, uuid, requests, urllib.parse, hmac, hashlib, datetime, time, re, io, json
from flask import Flask, request, redirect, session, render_template_string, flash, send_from_directory, jsonify, make_response
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from PIL import Image, ImageDraw, ImageFont
app = Flask(__name__)
app.secret_key = "zukapay-PROD-secret-" + uuid.uuid4().hex
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
app.config["PERMANENT_SESSION_LIFETIME"] = datetime.timedelta(hours=2)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
BASE = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE, "uploads")
DIGITAL_FOLDER = os.path.join(BASE, "digital_files")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(DIGITAL_FOLDER, exist_ok=True)
DB = os.path.join(BASE, "zukapay.db")
ADMIN_PHONE = "0764578583"
ADMIN_PASSWORD = "admin123"
ALLOWED_IMAGES = {"png","jpg","jpeg","webp","gif"}
ALLOWED_DIGITAL = {"pdf","mp3","wav","zip","mp4","docx","doc","xlsx","pptx","apk","epub","txt"}
LOGIN_ATTEMPTS = {}
MBARARA_ZONES = ["High Street","Kamukuzi","Kakoba","Kijungu","Nyamitanga","Buremba Road","Mbarara Town Centre","Main Street","Bananuka Drive","Kakoba - Kisenyi","Kakoba - Rwemigina","Kakoba - Kiyanja","Kakoba - Katete","Kamukuzi - Kamukuzi Hill","Kamukuzi - Andrews","Kamukuzi - Mbarara Hospital","Kijungu - Kijungu","Kijungu - Kijungu Hill","Kijungu - Makenke","Kakiika - Kakiika","Kakiika - Kakiika Hill","Kakiika - Koranorya","Katete - Katete","Katete - Katete Central","Katete - Rwentondo","Kizungu - Kizungu","Kizungu - Kizungu Hill","Ruti - Ruti","Ruti - Ruti Trading Centre","Makenke - Makenke","Makenke - Makenke Trading Centre","Makenke - Nsikye","Koranorya - Koranorya","Koranorya - Koranorya Hill","Nkokonjeru - Nkokonjeru","Nkokonjeru - Nkokonjeru Trading Centre","Mile 2 - Mbarara","Mile 3 - Mbarara","Mile 4 - Mbarara","Nyamitanga - Nyamitanga","Nyamitanga - Nyamitanga Hill","Nyamitanga - Katete","Biharwe - Biharwe","Biharwe - Biharwe Trading Centre","Biharwe - Rwentobo","Nyakayojo - Nyakayojo","Nyakayojo - Nyakayojo Trading Centre","Nyakayojo - Kishenyi","Bubaare - Bubaare","Bubaare - Bubaare Trading Centre","Kyarwabuganda - Kyarwabuganda","Kyarwabuganda - Kyarwabuganda Centre","Lugazi - Lugazi","Lugazi - Lugazi Trading Centre","Kicwamba - Kicwamba","Kichwamba - Kichwamba","Ruharo - Ruharo","Ruharo - Ruharo Hill","Nsiikye - Nsiikye","Nsiikye - Nsiikye Hill","Kyamugorani - Kyamugorani","Kasozi - Kasozi","Kanyanya - Kanyanya","Bunutsya - Bunutsya","Kishenyi - Kishenyi","Rwentondo - Rwentondo","Kashenyi - Mbarara City","Katojo - Mbarara City","Katyazo - Mbarara City","Kakyerere - Mbarara City","Rwobuyenje - Mbarara City","Kagorogoro - Mbarara City","Kamukongo - Mbarara City","Kahungye - Mbarara City","Kakoma - Mbarara City","Kyeirumba - Mbarara City","Katembe - Mbarara City","Kyahi - Mbarara City","Rwakishakizi - Mbarara City","Nyarubanga - Mbarara City","Kakyera - Mbarara City","Kikona - Mbarara City","Kisenyi - Mbarara City","Kyarubanga - Mbarara City","MUST - Mbarara University","Mbarara University - MUST","Bishop Stuart University","Mbarara Regional Referral Hospital","Mbarara City Market","Mbarara Central Market"]
TOWN_CENTRE = ["High Street","Kamukuzi","Kakoba","Kijungu","Nyamitanga","Buremba Road","Mbarara Town Centre","Main Street","Bananuka Drive","Mbarara City Market","Mbarara Central Market"]
NEAR_TOWN = ["Katete - Katete","Katete - Katete Central","Kizungu - Kizungu","Ruti - Ruti","Mile 2 - Mbarara","Mile 3 - Mbarara","Ruharo - Ruharo","Nsiikye - Nsiikye","Koranorya - Koranorya","Makenke - Makenke","Nkokonjeru - Nkokonjeru","Kishenyi - Kishenyi","Kyamugorani - Kyamugorani","Kasozi - Kasozi"]
def is_valid_phone(p):
    if not p: return False
    c=re.sub(r"[\s+]", "", p); return bool(re.match(r"^(256|0)[0-9]{9}$", c))
def is_valid_email(e):
    if not e: return True
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", e))
def clean_text(s, max_len=500):
    if not s: return ""
    s=str(s).strip(); s=re.sub(r"<[^>]+>", "", s); return s[:max_len]
def allowed_file(f, allowed): return "." in f and f.rsplit(".",1)[1].lower() in allowed
def check_login_lock(p):
    i=LOGIN_ATTEMPTS.get(p)
    return int(i["locked_until"]-time.time()) if i and i.get("locked_until",0)>time.time() else 0
def record_failed_login(p):
    i=LOGIN_ATTEMPTS.get(p, {"count":0,"locked_until":0}); i["count"]+=1
    if i["count"]>=5: i["locked_until"]=time.time()+900; i["count"]=0
    LOGIN_ATTEMPTS[p]=i
def get_db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def get_setting(k,d=""):
    c=get_db(); r=c.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone(); c.close(); return r["value"] if r else d
def set_setting(k,v):
    c=get_db(); c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k,str(v))); c.commit(); c.close()
def get_commission_rate():
    try: return float(get_setting("commission_rate","10"))
    except: return 10.0
def get_admin_whatsapp(): return get_setting("admin_whatsapp","256764578583")
def get_support_email(): return get_setting("support_email","support@zukapay.ug")
def get_support_phone(): return get_setting("support_phone","0764578583")
def get_site_name(): return get_setting("site_name","ZukaPay")
def get_morze_config(): return {"api_key":get_setting("morzepay_api_key",""),"base_url":get_setting("morzepay_base_url","https://morzepay.com/v1"),"wallet_id":get_setting("morzepay_wallet_id",""),"mode":get_setting("morzepay_mode","test"),"webhook_secret":get_setting("morzepay_webhook_secret",""),"success_url":get_setting("morzepay_success_url","https://zukapay.onrender.com/morze/success"),"cancel_url":get_setting("morzepay_cancel_url","https://zukapay.onrender.com/cart"),"publishable_key":get_setting("morzepay_publishable_key",""),"merchant_id":get_setting("morzepay_merchant_id",""),"callback_url":get_setting("morzepay_callback_url","https://zukapay.onrender.com/morze/webhook")}
def get_zone_for_address(a):
    if not a: return None,0
    ad=a.lower().strip()
    for z in MBARARA_ZONES:
        if ad==z.lower() or z.lower() in ad or ad in z.lower():
            if z in TOWN_CENTRE: return z,int(get_setting("boda_town_fee","3000"))
            if z in NEAR_TOWN: return z,int(get_setting("boda_near_fee","4000"))
            return z,int(get_setting("boda_outskirt_fee","5000"))
    return None,0
def init_db():
    c=get_db()
    c.execute("""CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT UNIQUE, alt_phone TEXT DEFAULT '', email TEXT DEFAULT '', password TEXT, role TEXT DEFAULT 'user', shop_name TEXT DEFAULT '', shop_desc TEXT DEFAULT '', business_type TEXT DEFAULT '', business_reg TEXT DEFAULT '', tin TEXT DEFAULT '', zone TEXT DEFAULT '', village TEXT DEFAULT '', landmark TEXT DEFAULT '', address TEXT DEFAULT '', verified INTEGER DEFAULT 0, is_banned INTEGER DEFAULT 0, pickup_location TEXT DEFAULT 'High Street, Mbarara', pickup_zone TEXT DEFAULT 'High Street', pickup_landmark TEXT DEFAULT '', momo_number TEXT DEFAULT '', whatsapp_number TEXT DEFAULT '', bank TEXT DEFAULT '', bank_account TEXT DEFAULT '', subscription TEXT DEFAULT 'free', subscription_until TEXT DEFAULT '', profile_complete INTEGER DEFAULT 0, created_at TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, price INTEGER, desc TEXT, image TEXT, category TEXT, stock INTEGER DEFAULT 10, seller_id INTEGER DEFAULT 1, product_type TEXT DEFAULT 'physical', digital_file TEXT DEFAULT '', condition TEXT DEFAULT 'New', delivery_type TEXT DEFAULT 'delivery', file_size TEXT DEFAULT '', boda_available INTEGER DEFAULT 1, pickup_only INTEGER DEFAULT 0, delivery_zones TEXT DEFAULT '', pickup_location TEXT DEFAULT '', is_featured INTEGER DEFAULT 0, is_active INTEGER DEFAULT 1, featured_until TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, user_phone TEXT, items TEXT, total INTEGER, status TEXT DEFAULT 'Pending', payment_method TEXT, customer_name TEXT, customer_phone TEXT, customer_alt_phone TEXT DEFAULT '', customer_email TEXT DEFAULT '', address TEXT, address_zone TEXT DEFAULT '', address_landmark TEXT DEFAULT '', morze_reference TEXT DEFAULT '', seller_id INTEGER DEFAULT 1, seller_name TEXT DEFAULT '', seller_phone TEXT DEFAULT '', seller_business TEXT DEFAULT '', seller_pickup TEXT DEFAULT '', product_ids TEXT DEFAULT '', delivery_option TEXT DEFAULT '', delivery_fee INTEGER DEFAULT 0, download_token TEXT DEFAULT '', delivery_zone TEXT DEFAULT '', commission_amount INTEGER DEFAULT 0, seller_earnings INTEGER DEFAULT 0, delivery_markup INTEGER DEFAULT 0, order_type TEXT DEFAULT 'sale', created_at TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS downloads(id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, product_id INTEGER, user_phone TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS payouts(id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER, amount INTEGER, method TEXT, status TEXT DEFAULT 'Pending', created_at TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS earnings(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, description TEXT, amount INTEGER, related_id INTEGER DEFAULT 0, created_at TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS banners(id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER, title TEXT, image TEXT, link TEXT, amount INTEGER DEFAULT 0, status TEXT DEFAULT 'Pending', created_at TEXT DEFAULT '')""")
    defaults={"site_name":"ZukaPay","commission_rate":"10","boda_town_fee":"3000","boda_near_fee":"4000","boda_outskirt_fee":"5000","boda_cost_town":"2500","boda_cost_near":"3500","boda_cost_outskirt":"4500","admin_whatsapp":"256764578583","support_email":"support@zukapay.ug","support_phone":"0764578583","support_whatsapp":"256764578583","morzepay_api_key":"","morzepay_publishable_key":"","morzepay_merchant_id":"","morzepay_base_url":"https://morzepay.com/v1","morzepay_wallet_id":"","morzepay_mode":"test","morzepay_webhook_secret":"","morzepay_success_url":"https://zukapay.onrender.com/morze/success","morzepay_cancel_url":"https://zukapay.onrender.com/cart","morzepay_callback_url":"https://zukapay.onrender.com/morze/webhook","featured_fee":"5000","featured_days":"7","subscription_pro_price":"15000","subscription_pro_days":"30","digital_listing_fee":"1000","digital_listing_enabled":"0","banner_fee":"20000","banner_days":"7","delivery_markup_enabled":"1","announcement":"Welcome to ZukaPay — Buy Physical + Digital in Mbarara City! 📲 Install App below."}
    for k,v in defaults.items(): c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k,v))
    cur=c.execute("SELECT * FROM users WHERE phone=?", (ADMIN_PHONE,))
    if not cur.fetchone(): c.execute("INSERT INTO users(name,phone,password,role,shop_name,verified,momo_number,whatsapp_number,email,zone,address,profile_complete,subscription) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", ("ZukaPay Admin",ADMIN_PHONE,generate_password_hash(ADMIN_PASSWORD),"admin","ZukaPay Official",1,ADMIN_PHONE,"256764578583","support@zukapay.ug","High Street","High Street, Mbarara",1,"pro"))
    else: c.execute("UPDATE users SET password=?, role='admin' WHERE phone=?", (generate_password_hash(ADMIN_PASSWORD),ADMIN_PHONE))
    cur=c.execute("SELECT * FROM users WHERE phone='0711111111'")
    if not cur.fetchone(): c.execute("INSERT INTO users(name,phone,alt_phone,email,password,role,shop_name,shop_desc,business_type,verified,pickup_location,pickup_zone,momo_number,whatsapp_number,zone,village,landmark,address,profile_complete,subscription) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("Demo Seller","0711111111","0701111111","seller@zukapay.ug",generate_password_hash("seller123"),"seller","Mbarara Fresh Foods","Fresh food & digital books","Food & Retail",1,"High Street, Mbarara","High Street","0711111111","256711111111","High Street","Kakoba","Near High Street Market","High Street, Near Market",1,"free"))
    cur=c.execute("SELECT COUNT(*) as c FROM products")
    if cur.fetchone()["c"]==0:
        demo=[("Fresh Rolex Combo",5000,"Rolex + Soda - Hot, delivered fast","","Food",20,1,"physical","","New","delivery","",1,0,"High Street,Kamukuzi,Kijungu,Kakoba","High Street, Mbarara",1,1,""),("Tecno Spark - UK Used",250000,"Clean Tecno Spark, 64GB. Boda all Mbarara City.","","Phones",3,2,"physical","","UK Used","delivery","",1,0,"ALL_MBARARA","Kakoba, Mbarara",0,1,""),("ZukaPay T-Shirt",30000,"Official T-Shirt. Pickup Only.","","Fashion",15,1,"physical","","New","pickup","",0,1,"","High Street, Mbarara",0,1,""),("Power Bank 20000mAh",65000,"20000mAh Power Bank, Fast Charge.","","Electronics",10,2,"physical","","New","delivery","",1,0,"High Street,Kamukuzi,Kijungu,Kakoba","Kakoba, Mbarara",0,1,""),("How to Start Business in Uganda - eBook (PDF)",15000,"50-page eBook. Instant PDF download.","","eBooks",100,1,"digital","","New","download","2.5 MB",0,0,"","",1,1,""),("Amapiano Beats Pack - 10 Beats (ZIP)",20000,"10 Royalty-free beats.","","Music",100,2,"digital","","New","download","120 MB",0,0,"","",0,1,""),("CV Template Pack - Uganda Jobs (DOCX)",5000,"5 CV templates.","","Templates",100,1,"digital","","New","download","5 MB",0,0,"","",0,1,""),("Learn Python in 7 Days - Video Course",30000,"7-day video course.","","Courses",100,1,"digital","","New","download","850 MB",0,0,"","",0,1,"")]
        c.executemany("INSERT INTO products(name,price,desc,image,category,stock,seller_id,product_type,digital_file,condition,delivery_type,file_size,boda_available,pickup_only,delivery_zones,pickup_location,is_featured,is_active,featured_until) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", demo)
    c.commit(); c.close()
init_db()

def add_earning(t,d,a,rid=0):
    if a and a>0:
        c=get_db(); c.execute("INSERT INTO earnings(type,description,amount,related_id,created_at) VALUES(?,?,?,?,?)", (t,d,int(a),rid,datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))); c.commit(); c.close()
def earnings_graph_data():
    c=get_db(); rows=c.execute("SELECT * FROM earnings ORDER BY id DESC LIMIT 200").fetchall(); c.close()
    days=[]
    for i in range(13,-1,-1): days.append((datetime.datetime.now()-datetime.timedelta(days=i)).strftime("%Y-%m-%d"))
    totals=[]; comm=[]; feat=[]; sub=[]; mark=[]
    for d in days:
        dr=[r for r in rows if r["created_at"] and r["created_at"].startswith(d)]
        totals.append(sum([r["amount"] for r in dr])); comm.append(sum([r["amount"] for r in dr if r["type"]=="commission"])); feat.append(sum([r["amount"] for r in dr if r["type"]=="featured"])); sub.append(sum([r["amount"] for r in dr if r["type"]=="subscription"])); mark.append(sum([r["amount"] for r in dr if r["type"]=="delivery_markup"]))
    return {"labels":[d[5:] for d in days],"totals":totals,"commission":comm,"featured":feat,"subscription":sub,"markup":mark}
@app.after_request
def sec_headers(resp):
    resp.headers["X-Content-Type-Options"]="nosniff"; resp.headers["X-Frame-Options"]="DENY"; resp.headers["X-XSS-Protection"]="1; mode=block"; return resp
def morze_create_checkout(oid, amt, cname, cphone, network="MTN"):
    cfg=get_morze_config()
    if not cfg["api_key"] or "PASTE" in cfg["api_key"]: return None, f"demo_{oid}"
    try:
        url=f"{cfg['base_url']}/checkouts"; headers={"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
        payload={"wallet_id":cfg["wallet_id"],"amount":int(amt),"currency":"UGX","reference":f"ZUKA-{oid}","customer_name":cname,"customer_phone":cphone,"description":f"{get_site_name()} Order #{oid}","success_url":f"{cfg['success_url']}?order_id={oid}","cancel_url":cfg["cancel_url"],"network":network,"preferred_network":network,"metadata":{"order_id":str(oid),"source":get_site_name()}}
        r=requests.post(url, headers=headers, json=payload, timeout=20)
        if r.status_code in [200,201]:
            d=r.json(); return (d.get("checkout_url") or d.get("hosted_url") or d.get("url")), (d.get("id") or d.get("reference") or f"morze_{oid}")
    except Exception as e: print("MorzePay:",e)
    return None,None
def morze_verify_signature(payload, sig):
    cfg=get_morze_config()
    if not cfg["webhook_secret"] or "PASTE" in cfg["webhook_secret"]: return True
    exp=hmac.new(cfg["webhook_secret"].encode(), payload, hashlib.sha256).hexdigest(); return hmac.compare_digest(exp, sig or "")
def whatsapp_link(phone, msg):
    clean=re.sub(r"[\s+]", "", phone or "")
    if clean.startswith("0"): clean="256"+clean[1:]
    return f"https://wa.me/{clean}?text={urllib.parse.quote(msg)}"
def wa_order_msg(oid,n,items,total,status,pay): return f"Hello {n}, your {get_site_name()} Order #{oid}\nItems: {items}\nTotal: UGX {total:,}\nPayment: {pay}\nStatus: {status}\nThank you!"
def wa_new_order(oid,n,phone,items,total,pay,addr): return f"🛒 NEW {get_site_name()} Order #{oid}\nCustomer: {n} ({phone})\nItems: {items}\nTotal: UGX {total:,}\nPayment: {pay}\nAddress: {addr}"
def cart(): return session.get("cart", {})
def cart_total():
    c=get_db(); total=0; items=[]; has_dig=False; has_phys=False; any_boda=False; all_pickup=True
    for pid,qty in cart().items():
        try: pi=int(pid)
        except: continue
        p=c.execute("SELECT * FROM products WHERE id=? AND is_active=1", (pi,)).fetchone()
        if p:
            qty=max(1,min(int(qty),99)); total+=p["price"]*qty; items.append((p,qty))
            if p["product_type"]=="digital": has_dig=True
            else:
                has_phys=True
                if p["boda_available"]==1: any_boda=True; all_pickup=False
    c.close(); return items,total,has_dig,has_phys,any_boda,all_pickup
def current_user():
    if "user_id" not in session: return None
    c=get_db(); u=c.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone(); c.close(); return u
def is_admin(u): return u and u["role"]=="admin"
def base_template(title, body, user=None):
    site=get_site_name(); ann=get_setting("announcement","")
    return render_template_string("""
<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>{{title}} - {{site}}</title>
<link rel="manifest" href="/manifest.json"><meta name="theme-color" content="#0a1a2f"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="ZukaPay"><link rel="apple-touch-icon" href="/icon-192.png"><link rel="icon" type="image/png" href="/icon-192.png">
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800;900&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box;font-family:'Inter',Arial,sans-serif}body{margin:0;background:#f4f6fb;color:#111827;padding-bottom:86px}
.top{background:linear-gradient(135deg,#0a1a2f 0%,#12294d 100%);color:white;padding:14px 18px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;position:sticky;top:0;z-index:100;box-shadow:0 4px 18px rgba(0,0,0,.18)}
.top a{color:white;text-decoration:none;margin-left:12px;font-weight:700;font-size:14px}
.logo{font-size:26px;font-weight:900;letter-spacing:-.5px}.logo span{color:#ffc107}.logo small{font-size:11px;background:#ffc107;color:#000;padding:2px 7px;border-radius:20px;vertical-align:middle}
.wrap{max-width:1120px;margin:16px auto;padding:0 14px}
.hero{background:linear-gradient(135deg,#0a1a2f 0%,#1e3a5f 60%,#ff8a00 130%);color:white;border-radius:22px;padding:30px 24px}
.hero h1{font-size:34px;line-height:1.08;margin:10px 0;font-weight:900}.hero p{opacity:.88;line-height:1.5}
.hero-tag{background:#ffc107;color:#000;padding:6px 11px;border-radius:20px;font-size:12px;font-weight:900}
.card{background:white;border-radius:18px;padding:18px;margin-bottom:14px;box-shadow:0 4px 18px rgba(0,0,0,.06);border:1px solid #eef1f6}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
.product-card{background:white;border-radius:18px;overflow:hidden;box-shadow:0 4px 16px rgba(0,0,0,.07);border:1px solid #eef1f6;padding-bottom:14px}
.product-card img{width:100%;height:175px;object-fit:cover}
.product-card .p-body{padding:13px 15px}
.btn{background:linear-gradient(135deg,#ffc107,#ffaa00);border:0;padding:12px 18px;border-radius:12px;font-weight:900;cursor:pointer;text-decoration:none;color:#000;display:inline-block}
.btn2{background:#0a1a2f;color:white;border:0;padding:12px 18px;border-radius:12px;font-weight:800;cursor:pointer;text-decoration:none}
.btn-blue{background:linear-gradient(135deg,#2563eb,#1d4ed8);color:white;border:0;padding:12px 18px;border-radius:12px;font-weight:800;cursor:pointer;text-decoration:none}
.btn-green{background:#25D366;color:white;border:0;padding:9px 13px;border-radius:10px;font-weight:800;text-decoration:none;display:inline-block}
.btn-whatsapp-big{background:#25D366;color:white;border:0;padding:13px 20px;border-radius:13px;font-weight:900;text-decoration:none;display:inline-block}
input,select,textarea{width:100%;padding:13px;margin:6px 0;border:1.5px solid #e5e7eb;border-radius:12px;font-size:15px;background:#fbfbfc}input:focus,select:focus,textarea:focus{outline:none;border-color:#ffc107;background:white}
img{width:100%;border-radius:12px;height:160px;object-fit:cover;background:#eef1f6}
.badge{background:#dcfce7;color:#166534;padding:5px 10px;border-radius:20px;font-size:12px;font-weight:800}
.badge-digital{background:#dbeafe;color:#1e40af;padding:5px 10px;border-radius:20px;font-size:12px;font-weight:800}
.badge-physical{background:#ffedd5;color:#9a3412;padding:5px 10px;border-radius:20px;font-size:12px;font-weight:800}
.badge-boda{background:#dcfce7;color:#166534;padding:5px 10px;border-radius:20px;font-size:12px;font-weight:800}
.badge-pickup{background:#ffe4e6;color:#9f1239;padding:5px 10px;border-radius:20px;font-size:12px;font-weight:800}
.price{font-size:22px;font-weight:900;color:#0a1a2f}
.flash{background:#fef3c7;border:1px solid #fde68a;padding:12px;border-radius:12px;margin-bottom:12px}
.footer{background:#0a1a2f;color:#9ca3af;text-align:center;padding:26px;font-size:13px;margin-top:20px;line-height:1.6}
.wa-box{background:#dcfce7;border:1px solid #25D366;padding:14px;border-radius:14px;margin-top:12px}
.nav2{background:white;padding:12px 18px;display:flex;gap:14px;overflow-x:auto;white-space:nowrap;box-shadow:0 1px 6px rgba(0,0,0,.05);position:sticky;top:58px;z-index:90}
.nav2 a{color:#0a1a2f;text-decoration:none;font-weight:700;font-size:14px}
.step-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;text-align:center}
.earn-box{background:linear-gradient(135deg,#ecfdf5,#d1fae5);border:1px solid #6ee7b7;padding:16px;border-radius:16px}
.earn-admin{background:linear-gradient(135deg,#fffbeb,#fef3c7);border:1px solid #fcd34d;padding:16px;border-radius:16px}
.ann{background:#ffc107;color:#000;text-align:center;padding:9px;font-weight:800;font-size:14px}
.profile-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.bottom-nav{position:fixed;bottom:0;left:0;right:0;background:white;border-top:1px solid #e5e7eb;display:flex;justify-content:space-around;padding:10px 6px 12px;z-index:999;box-shadow:0 -4px 16px rgba(0,0,0,.06)}
.bottom-nav a{text-decoration:none;color:#6b7280;font-size:12px;font-weight:700;text-align:center;line-height:1.2}.bottom-nav a.active{color:#0a1a2f}.bottom-nav span{font-size:20px;display:block}
.secret-box{background:#f8fafc;border:1.5px dashed #cbd5e1;border-radius:14px;padding:14px;margin:10px 0}
.secret-row{display:flex;gap:8px;align-items:center}.secret-row input{flex:1}.secret-row button{white-space:nowrap;padding:10px 12px;border-radius:10px;border:0;font-weight:800;cursor:pointer}
.stat-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.stat-card{background:white;border-radius:16px;padding:14px;text-align:center;box-shadow:0 3px 12px rgba(0,0,0,.05);border:1px solid #eef1f6}.stat-card b{font-size:19px;display:block}.stat-card small{color:#6b7280}
#installBtn{position:fixed;bottom:76px;right:14px;z-index:9999;background:linear-gradient(135deg,#ffc107,#ffaa00);color:#000;border:0;border-radius:50px;padding:12px 16px;font-weight:900;font-size:14px;cursor:pointer;box-shadow:0 8px 22px rgba(0,0,0,.3);display:none;line-height:1.2;animation:zukapop 2.5s infinite}
@keyframes zukapop{0%,100%{transform:scale(1)}50%{transform:scale(1.07)}}
#installModal{display:none;position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,.6);align-items:center;justify-content:center;padding:16px}
#installModal .box{background:white;border-radius:20px;padding:22px;max-width:360px;width:100%;text-align:center}
@media(max-width:700px){.step-grid{grid-template-columns:repeat(2,1fr)}.hero h1{font-size:27px}.profile-grid{grid-template-columns:1fr}.stat-grid{grid-template-columns:repeat(2,1fr)}}
</style></head><body>
{% if ann %}<div class="ann">{{ann}}</div>{% endif %}
<div class="top"><div class="logo">Z<span>Pay</span> <small>🇺🇬 MBARARA</small></div><div><a href="/">Home</a><a href="/shop">Shop</a><a href="/shop?type=digital">📥 Digital</a><a href="/cart">🛒 Cart ({{cart_count}})</a>{% if user %}<a href="/dashboard">My Account</a>{% if user['role']=='seller' %}<a href="/seller">Seller</a>{% endif %}{% if user['role']=='admin' %}<a href="/admin">Admin ⚙️</a>{% endif %}<a href="/logout">Logout</a>{% else %}<a href="/login">Login</a><a href="/register">Register</a>{% endif %}</div></div>
<div class="nav2"><a href="/shop?cat=Food">🍔 Food</a><a href="/shop?cat=Phones">📱 Phones</a><a href="/shop?cat=Fashion">👕 Fashion</a><a href="/shop?cat=Electronics">💻 Electronics</a><a href="/shop?cat=eBooks">📚 eBooks</a><a href="/shop?cat=Music">🎵 Music</a><a href="/shop?cat=Courses">🎓 Courses</a><a href="/how">How It Works</a><a href="/how-earn">💰 Earnings</a><a href="/zones">📍 Zones</a></div>
<div class="wrap">{% with m=get_flashed_messages() %}{% if m %}{% for x in m %}<div class="flash">{{x}}</div>{% endfor %}{% endif %}{% endwith %}{{body|safe}}</div>
<div class="footer"><b style="color:white;font-size:17px">{{site}} 🇺🇬 — Mbarara City Marketplace</b><br>Physical + Digital • Mobile Money (MTN • Airtel) • Boda ONLY Mbarara City<br>Support: {{support_email}} • {{support_phone}} • <a href="/zones" style="color:#ffc107">Zones</a> • <a href="/terms" style="color:#ffc107">Terms</a> • <a href="/privacy" style="color:#ffc107">Privacy</a></div>
<div class="bottom-nav"><a href="/" class="active"><span>🏠</span>Home</a><a href="/shop"><span>🛍️</span>Shop</a><a href="/shop?type=digital"><span>📥</span>Digital</a><a href="/cart"><span>🛒</span>Cart ({{cart_count}})</a><a href="/dashboard"><span>👤</span>Account</a></div>
<button id="installBtn" onclick="installZukaPay()">📲 Install ZukaPay App<br><small>Tap to add to Home Screen</small></button>
<div id="installModal" onclick="if(event.target.id=='installModal') closeInstallModal()"><div class="box"><div style="font-size:52px">📲</div><h2 style="margin:8px 0">Install ZukaPay App</h2><p id="installText" style="color:#555;line-height:1.5">Add ZukaPay to your home screen — fast, full-screen, like a real app. No Play Store needed.</p><div id="installActions"><button class="btn" style="width:100%;padding:14px;font-size:16px" onclick="doInstall()">📲 Install Now</button></div><p style="font-size:12px;color:#888;margin-top:10px">Free • 1 tap • Works offline</p><button class="btn2" onclick="closeInstallModal()" style="width:100%;margin-top:8px">Maybe Later</button></div></div>
<script>
if ('serviceWorker' in navigator) { window.addEventListener('load', ()=>{ navigator.serviceWorker.register('/sw.js').catch(()=>{}); }); }
let deferredPrompt=null; const installBtn=document.getElementById('installBtn'); const isIOS=/iphone|ipad|ipod/i.test(navigator.userAgent); const isStandalone=window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone===true;
if(!isStandalone){ setTimeout(()=>{ installBtn.style.display='block'; }, 2000); }
window.addEventListener('beforeinstallprompt', e=>{ e.preventDefault(); deferredPrompt=e; installBtn.style.display='block'; });
window.addEventListener('appinstalled', ()=>{ installBtn.style.display='none'; deferredPrompt=null; alert('✅ ZukaPay App Installed!'); });
function installZukaPay(){ if(isIOS){ document.getElementById('installText').innerHTML='On iPhone:<br><b>1.</b> Tap <b>Share ⬆️</b><br><b>2.</b> Tap <b>Add to Home Screen</b><br><b>3.</b> Tap <b>Add</b>'; document.getElementById('installActions').innerHTML='<p style="font-size:26px">⬆️ Share → Add to Home Screen</p>'; document.getElementById('installModal').style.display='flex'; return; } if(deferredPrompt){ doInstall(); } else { document.getElementById('installModal').style.display='flex'; } }
function doInstall(){ if(deferredPrompt){ deferredPrompt.prompt(); deferredPrompt.userChoice.then(c=>{ if(c.outcome==='accepted') installBtn.style.display='none'; deferredPrompt=null; closeInstallModal(); }); } else { document.getElementById('installText').innerHTML='In Chrome: Tap <b>⋮ Menu → Install App / Add to Home Screen</b>'; document.getElementById('installModal').style.display='flex'; } }
function closeInstallModal(){ document.getElementById('installModal').style.display='none'; }
if(isStandalone) installBtn.style.display='none';
function toggleSecret(id, btn){ const el=document.getElementById(id); if(el.type==='password'){ el.type='text'; btn.textContent='🙈 Hide'; } else { el.type='password'; btn.textContent='👁️ Show'; } }
function copySecret(id){ const el=document.getElementById(id); navigator.clipboard.writeText(el.value).then(()=>alert('✅ Copied!')); }
</script>
</body></html>
""", title=title, body=body, user=user, cart_count=sum(cart().values()), site=site, ann=ann, support_email=get_support_email(), support_phone=get_support_phone())
def product_card(p):
    if p["product_type"]=="digital": badge='<span class="badge-digital">📥 DIGITAL</span>'; extra=f"<br><small>📁 {p['file_size']} • Instant Download</small>"; delivery_info='<br><small>✅ No delivery</small>'
    else:
        badge='<span class="badge-physical">📦 PHYSICAL</span>'; extra=f"<br><small>{p['condition']}</small>"
        if p["pickup_only"]==1 or p["boda_available"]==0: delivery_info=f'<br><span class="badge-pickup">🏃 Pickup Only</span><br><small>{p["pickup_location"]}</small>'
        else:
            zones=p["delivery_zones"] or "ALL_MBARARA"; zt="All Mbarara City" if zones=="ALL_MBARARA" else zones; delivery_info=f'<br><span class="badge-boda">🛵 Boda Available</span><br><small>{zt}</small>'
    ver=" ✅" if p["shop_verified"] else ""; feat=" ⭐ Featured" if p["is_featured"] else ""; img=f"/uploads/{p['image']}" if p['image'] else "https://via.placeholder.com/300x170?text=ZukaPay"
    return f"""<div class="product-card"><img src="{img}" onerror="this.src='https://via.placeholder.com/300x170?text=ZukaPay'"><div class="p-body"><h3 style="margin:6px 0;font-size:16px">{p['name']}{feat}</h3><p style="color:#6b7280;font-size:13px;line-height:1.4">{p['desc'][:85]}...</p>{badge}{extra}{delivery_info}<p style="font-size:13px">by <a href="/shop-seller/{p['seller_id']}">{p['shop_name'] or 'ZukaPay'}{ver}</a></p><p class="price">UGX {p['price']:,}</p><a class="btn" href="/add/{p['id']}">Add to Cart</a> <a class="btn2" href="/product/{p['id']}">View</a></div></div>"""
    
    @app.route("/manifest.json")
def manifest(): return jsonify({"name":get_site_name()+" - Buy Anything in Mbarara","short_name":get_site_name(),"description":"Buy Physical + Digital in Mbarara City. Mobile Money. Boda + Instant Download.","start_url":"/","display":"standalone","background_color":"#0a1a2f","theme_color":"#0a1a2f","orientation":"portrait","icons":[{"src":"/icon-192.png","sizes":"192x192","type":"image/png","purpose":"any"},{"src":"/icon-512.png","sizes":"512x512","type":"image/png","purpose":"any"},{"src":"/icon-512.png","sizes":"512x512","type":"image/png","purpose":"maskable"}]})
@app.route("/sw.js")
def sw():
    s="""const CACHE='zukapay-v9'; const CORE=['/','/shop','/manifest.json']; self.addEventListener('install', e=>{ e.waitUntil(caches.open(CACHE).then(c=>c.addAll(CORE)).then(()=>self.skipWaiting())); }); self.addEventListener('activate', e=>{ e.waitUntil(clients.claim()); }); self.addEventListener('fetch', e=>{ if(e.request.method!=='GET') return; e.respondWith(fetch(e.request).then(res=>{ const copy=res.clone(); if(res.status===200 && e.request.url.startsWith(self.location.origin)) caches.open(CACHE).then(c=>c.put(e.request, copy)); return res; }).catch(()=>caches.match(e.request))); });"""
    r=make_response(s); r.headers["Content-Type"]="application/javascript"; r.headers["Service-Worker-Allowed"]="/"; return r
def _gen_icon(sz):
    img=Image.new("RGB",(sz,sz),"#0a1a2f"); d=ImageDraw.Draw(img); pad=sz//5; d.rounded_rectangle([pad,pad,sz-pad,sz-pad], radius=sz//8, fill="#ffc107")
    try:
        f=ImageFont.truetype("arial.ttf", int(sz*0.45)); bb=d.textbbox((0,0),"Z",font=f); tw=bb[2]-bb[0]; th=bb[3]-bb[1]; d.text(((sz-tw)//2,(sz-th)//2 - sz*0.04),"Z",fill="#000",font=f)
    except:
        x0,y0=sz*0.32,sz*0.32; x1,y1=sz*0.68,sz*0.68; lw=max(8,sz//18); d.line([(x0,y0),(x1,y0)],fill="#000",width=lw); d.line([(x1,y0),(x0,y1)],fill="#000",width=lw); d.line([(x0,y1),(x1,y1)],fill="#000",width=lw)
    buf=io.BytesIO(); img.save(buf,format="PNG"); buf.seek(0); resp=make_response(buf.getvalue()); resp.headers["Content-Type"]="image/png"; return resp
@app.route("/icon-192.png")
def i192(): return _gen_icon(192)
@app.route("/icon-512.png")
def i512(): return _gen_icon(512)
@app.route("/api/earnings-graph")
def api_graph():
    u=current_user()
    if not is_admin(u): return jsonify({"error":"admin only"}),403
    return jsonify(earnings_graph_data())
@app.route("/api/morze-test")
def api_morze_test():
    u=current_user()
    if not is_admin(u): return jsonify({"ok":False,"msg":"admin only"}),403
    cfg=get_morze_config()
    if not cfg["api_key"] or not cfg["wallet_id"] or not cfg["webhook_secret"]: return jsonify({"ok":False,"msg":"❌ Missing secrets: API Key, Wallet ID, Webhook Secret all required."})
    if cfg["mode"]=="live": return jsonify({"ok":True,"msg":"✅ Live mode — Secrets present. Ready for real money. Webhook URL in MorzePay = "+cfg["callback_url"]})
    return jsonify({"ok":True,"msg":"✅ Test mode — Secrets present. Switch to Live when ready."})
@app.route("/")
def home():
    c=get_db(); dig=c.execute("SELECT p.*, u.shop_name, u.verified as shop_verified FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.product_type='digital' AND p.is_active=1 ORDER BY p.is_featured DESC, p.id DESC LIMIT 4").fetchall(); phy=c.execute("SELECT p.*, u.shop_name, u.verified as shop_verified FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.product_type='physical' AND p.is_active=1 ORDER BY p.is_featured DESC, p.id DESC LIMIT 4").fetchall(); banners=c.execute("SELECT * FROM banners WHERE status='Approved' ORDER BY id DESC LIMIT 2").fetchall(); c.close()
    wa=whatsapp_link(get_admin_whatsapp(),"Hello ZukaPay"); dc="".join([product_card(p) for p in dig]); pc="".join([product_card(p) for p in phy]); bh="".join([f"""<div class="card" style="background:linear-gradient(135deg,#0a1a2f,#1e3a5f);color:white;text-align:center"><h3>📢 {b['title']}</h3><a href="{b['link']}" style="color:#ffc107;font-weight:800">Shop Now →</a></div>""" for b in banners])
    body=f"""<div class="hero"><span class="hero-tag">📍 Mbarara City ONLY • 📲 Install App Below</span><h1>Buy Anything in<br>Mbarara. <span style="color:#ffc107">Physical or Digital.</span></h1><p>Shop local food, phones, fashion & digital downloads — pay with MTN / Airtel, get Boda delivery or instant download.</p><a class="btn" href="/shop">🛍️ Shop Now →</a> <a class="btn-blue" href="/shop?type=digital">📥 Digital Products</a> <a class="btn-whatsapp-big" href="{wa}" target="_blank">💬 WhatsApp Us</a><p style="font-size:13px;margin-top:14px">✅ Secure Mobile Money • 🛵 Boda ONLY Mbarara City • ⚡ Instant Download<br>Admin: {ADMIN_PHONE} | Seller Demo: 0711111111 / seller123</p></div>{bh}<div class="stat-grid"><div class="stat-card"><b>🛵 Boda</b><small>3k / 4k / 5k<br>Mbarara City Only</small></div><div class="stat-card"><b>⚡ Instant</b><small>Digital Download<br>After Payment</small></div><div class="stat-card"><b>✅ Verified</b><small>Verified Sellers<br>Trusted Shops</small></div></div><div class="card"><h3>How It Works — 4 Steps</h3><div class="step-grid"><div><div style="font-size:30px">🔍</div><b>Browse</b><br><small>Physical & Digital</small></div><div><div style="font-size:30px">📱</div><b>Pay</b><br><small>MTN • Airtel</small></div><div><div style="font-size:30px">📥 / 🛵</div><b>Get It</b><br><small>Download / Boda</small></div><div><div style="font-size:30px">🎉</div><b>Enjoy</b><br><small>Support Local</small></div></div></div><h2>📥 Digital — Instant Download</h2><div class="grid">{dc}</div><h2>📦 Physical — Boda in Mbarara City</h2><div class="grid">{pc}</div><div class="card" style="background:linear-gradient(135deg,#fffbeb,#fef3c7)"><h3>Are you a seller in Mbarara?</h3><p>You earn 90%, Admin takes {get_commission_rate():.0f}% commission. <a href="/how-earn">How earnings work →</a></p><a class="btn" href="/register">Become a Seller →</a></div>"""
    return base_template("Home", body, current_user())
@app.route("/how-earn")
def how_earn():
    rate=get_commission_rate(); return base_template("How Earnings Work", f"""<div class="card"><h1>💰 How Admin & Seller Earn — 6 Ways</h1><div class="earn-box"><h3>Seller Earns {100-rate:.0f}%</h3><p>Seller gets {100-rate:.0f}% of every sale + delivery fee minus markup.</p></div><div class="earn-admin"><h3>👑 Admin Earns 6 Ways</h3><p>1. Commission {rate:.0f}%<br>2. Featured {get_setting('featured_fee','5000')} / {get_setting('featured_days','7')} days<br>3. Subscription Pro {get_setting('subscription_pro_price','15000')} / month<br>4. Delivery Markup (Fee - Cost)<br>5. Digital Listing {get_setting('digital_listing_fee','1000')} (if ON)<br>6. Banner {get_setting('banner_fee','20000')} / 7 days</p></div></div>""", current_user())
@app.route("/zones")
def zones_page():
    town="<br>".join([f"• {z}" for z in MBARARA_ZONES if z in TOWN_CENTRE]); near="<br>".join([f"• {z}" for z in MBARARA_ZONES if z in NEAR_TOWN]); out="<br>".join([f"• {z}" for z in MBARARA_ZONES if z not in TOWN_CENTRE and z not in NEAR_TOWN])
    return base_template("Zones", f"""<div class="card"><h1>📍 Delivery Zones — ALL Mbarara City ({len(MBARARA_ZONES)} Areas)</h1><h3>🟢 Town Centre — {get_setting('boda_town_fee','3000')}</h3><p>{town}</p><h3>🟡 Near Town — {get_setting('boda_near_fee','4000')}</h3><p>{near}</p><h3>🟠 Outskirt — {get_setting('boda_outskirt_fee','5000')}</h3><p>{out}</p><h3>🔴 NO Boda To:</h3><p>Bushenyi, Ntungamo, Isingiro, Kampala, etc.</p></div>""", current_user())
@app.route("/privacy")
def privacy(): return base_template("Privacy", f"""<div class="card"><h1>Privacy Policy</h1><p>We collect Name, Phone, Alt Phone, Email, Zone, Village, Landmark, Address, Business Name, Pickup, MoMo for payouts.<br>We NEVER collect MoMo PIN, Bank PIN, Passwords in plain text (hashed).<br>Payments via MorzePay. ZukaPay never sees PIN.<br>Contact: {get_support_email()} / {get_support_phone()}</p></div>""", current_user())
@app.route("/shop")
def shop():
    q=clean_text(request.args.get("q",""),100); cat=request.args.get("cat",""); typ=request.args.get("type",""); filt=request.args.get("filter","")
    c=get_db(); sql="SELECT p.*, u.shop_name, u.verified as shop_verified FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.is_active=1"; params=[]
    if q: sql+=" AND (p.name LIKE ? OR p.desc LIKE ?)"; params+=[f"%{q}%",f"%{q}%"]
    if cat: sql+=" AND p.category=?"; params.append(cat)
    if typ: sql+=" AND p.product_type=?"; params.append(typ)
    if filt=="boda": sql+=" AND p.boda_available=1 AND p.product_type='physical'"
    if filt=="pickup": sql+=" AND p.pickup_only=1"
    sql+=" ORDER BY p.is_featured DESC, p.id DESC"; prods=c.execute(sql, params).fetchall(); c.close(); cards="".join([product_card(p) for p in prods]) or "<p>No products found.</p>"
    return base_template("Shop", f"""<div class="card"><form><input name="q" placeholder="🔍 Search products..." value="{q}"><button class="btn2">Search</button></form><p><a href="/shop">All</a> | <a href="/shop?type=physical">📦 Physical</a> | <a href="/shop?type=digital">📥 Digital</a> | <a href="/shop?filter=boda">🛵 Boda</a> | <a href="/shop?filter=pickup">🏃 Pickup</a> | <a href="/zones">📍 Zones</a></p></div><div class="grid">{cards}</div>""", current_user())
@app.route("/shop-seller/<int:sid>")
def seller_shop(sid):
    c=get_db(); s=c.execute("SELECT * FROM users WHERE id=?", (sid,)).fetchone(); prods=c.execute("SELECT p.*, u.shop_name, u.verified as shop_verified FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.seller_id=? AND p.is_active=1 ORDER BY p.id DESC", (sid,)).fetchall(); c.close()
    if not s: return "Seller not found",404
    wa=whatsapp_link(s["whatsapp_number"] or s["phone"], f"Hello {s['shop_name']}, I saw your shop on {get_site_name()}"); cards="".join([product_card(p) for p in prods]) or "<p>No products yet.</p>"
    return base_template(s["shop_name"] or "Seller", f"""<div class="card"><h1>{s['shop_name'] or s['name']} {'✅ Verified' if s['verified'] else ''} • {s['subscription'].upper()}</h1><div class="profile-grid"><div><h3>🏪 Business</h3><p><b>{s['shop_name']}</b><br>Type: {s['business_type']}<br>{s['shop_desc']}<br>Reg: {s['business_reg']} / TIN: {s['tin']}</p></div><div><h3>📍 Location & Contact</h3><p>Pickup: {s['pickup_location']}<br>Zone: {s['pickup_zone']} • Landmark: {s['pickup_landmark']}<br>Phone: {s['phone']} • Alt: {s['alt_phone']}<br>WhatsApp: {s['whatsapp_number'] or s['phone']}<br>Email: {s['email']}</p></div></div><a class="btn-green" href="{wa}" target="_blank">💬 WhatsApp Seller</a> <a class="btn2" href="tel:{s['phone']}">📞 Call</a></div><div class="grid">{cards}</div>""", current_user())
@app.route("/product/<int:pid>")
def product(pid):
    c=get_db(); p=c.execute("SELECT p.*, u.shop_name, u.phone as seller_phone, u.whatsapp_number as seller_wa, u.verified as shop_verified, u.pickup_location as seller_pickup, u.pickup_zone as seller_zone FROM products p LEFT JOIN users u ON p.seller_id=u.id WHERE p.id=?", (pid,)).fetchone(); c.close()
    if not p or p["is_active"]==0: return "Not found",404
    wa=whatsapp_link(p["seller_wa"] or p["seller_phone"] or get_admin_whatsapp(), f"Hello {p['shop_name']}, I want {p['name']} - UGX {p['price']}")
    if p["product_type"]=="digital": info=f"""<div class="card" style="background:#eff6ff"><h3>📥 DIGITAL</h3><p>✅ Instant Download • {p['file_size']}</p></div>"""; btn=f"""<a class="btn" href="/add/{p['id']}">Add to Cart</a>"""
    else:
        if p["pickup_only"]==1 or p["boda_available"]==0: info=f"""<div class="card" style="background:#fff1f2"><h3>🏃 PICKUP ONLY</h3><p>Pickup: <b>{p['pickup_location']}</b></p></div>"""; btn=f"""<a class="btn" href="/add/{p['id']}">Add to Cart - Pickup Only</a>"""
        else:
            zones=p["delivery_zones"] or "ALL_MBARARA"; zt="All Mbarara City" if zones=="ALL_MBARARA" else zones; info=f"""<div class="card" style="background:#f0fdf4"><h3>🛵 BODA AVAILABLE</h3><p>Delivers to: <b>{zt}</b><br>Fee: {get_setting('boda_town_fee','3000')} Town / {get_setting('boda_near_fee','4000')} Near / {get_setting('boda_outskirt_fee','5000')} Outskirt<br>Pickup: {p['pickup_location']} (Free)</p></div>"""; btn=f"""<a class="btn" href="/add/{p['id']}">Add to Cart</a>"""
    sb=f"""<div class="card"><h3>🏪 Seller — Full Details</h3><p><b>{p['shop_name']}</b> {'✅ Verified' if p['shop_verified'] else ''}<br>Pickup: {p['seller_pickup']} • Zone: {p['seller_zone']}<br>Phone: {p['seller_phone']} • WhatsApp: {p['seller_wa'] or p['seller_phone']}</p><a class="btn-green" href="{wa}" target="_blank">💬 WhatsApp Seller</a> <a class="btn2" href="/shop-seller/{p['seller_id']}">View Shop →</a></div>"""
    img=f"/uploads/{p['image']}" if p['image'] else "https://via.placeholder.com/600x300?text=ZukaPay"
    return base_template(p["name"], f"""<div class="card"><img style="height:280px" src="{img}" onerror="this.src='https://via.placeholder.com/600x300?text=ZukaPay'"><h1>{p['name']}</h1><p>{p['desc']}</p><p class="price">UGX {p['price']:,}</p><p>{p['category']} • {p['condition']}</p>{info}{btn} <a class="btn2" href="/shop">Back</a></div>{sb}""", current_user())
@app.route("/how")
def how(): return base_template("How It Works", """<div class="card"><h1>How It Works</h1><p>Physical: Boda/Pickup → Checkout → Pay Mobile Money/Cash → Boda ONLY Mbarara City OR Pickup<br>Digital: Pay Mobile Money → Download instantly<br><a href="/how-earn">How Admin & Seller Earn →</a></p></div>""", current_user())
@app.route("/terms")
def terms(): return base_template("Terms", f"""<div class="card"><h1>Terms</h1><p>1. Boda ONLY Mbarara City.<br>2. Seller sets Boda per product.<br>3. Digital: Download after Mobile Money.<br>4. Admin commission {get_commission_rate():.0f}% on every sale.<br>5. Support: {get_support_email()} / {get_support_phone()}</p></div>""", current_user())
@app.route("/profile", methods=["GET","POST"])
def profile():
    u=current_user()
    if not u: return redirect("/login")
    if request.method=="POST":
        phone=clean_text(request.form.get("phone",""),20); alt=clean_text(request.form.get("alt_phone",""),20); email=clean_text(request.form.get("email",""),100)
        if not is_valid_phone(phone): flash("❌ Invalid phone"); return redirect("/profile")
        if alt and not is_valid_phone(alt): flash("❌ Invalid Alt Phone"); return redirect("/profile")
        if email and not is_valid_email(email): flash("❌ Invalid Email"); return redirect("/profile")
        c=get_db()
        if phone!=u["phone"]:
            ex=c.execute("SELECT * FROM users WHERE phone=? AND id!=?", (phone,u["id"])).fetchone()
            if ex: c.close(); flash("Phone already used"); return redirect("/profile")
        c.execute("""UPDATE users SET name=?, phone=?, alt_phone=?, email=?, zone=?, village=?, landmark=?, address=?, shop_name=?, shop_desc=?, business_type=?, business_reg=?, tin=?, pickup_location=?, pickup_zone=?, pickup_landmark=?, momo_number=?, whatsapp_number=?, bank=?, bank_account=?, profile_complete=1 WHERE id=?""", (clean_text(request.form.get("name",""),100),phone,alt,email,request.form.get("zone",""),clean_text(request.form.get("village",""),100),clean_text(request.form.get("landmark",""),200),clean_text(request.form.get("address",""),300),clean_text(request.form.get("shop_name",""),100),clean_text(request.form.get("shop_desc",""),500),clean_text(request.form.get("business_type",""),100),clean_text(request.form.get("business_reg",""),100),clean_text(request.form.get("tin",""),50),clean_text(request.form.get("pickup_location",""),200),request.form.get("pickup_zone",""),clean_text(request.form.get("pickup_landmark",""),200),clean_text(request.form.get("momo_number",""),20),clean_text(request.form.get("whatsapp_number",""),20),clean_text(request.form.get("bank",""),100),clean_text(request.form.get("bank_account",""),100),u["id"])); c.commit(); c.close(); session["user_phone"]=phone; flash("✅ Profile updated!"); return redirect("/profile")
    zo="".join([f'<option value="{z}" {"selected" if u["zone"]==z else ""}>{z}</option>' for z in MBARARA_ZONES]); pzo="".join([f'<option value="{z}" {"selected" if u["pickup_zone"]==z else ""}>{z}</option>' for z in MBARARA_ZONES])
    body=f"""<div class="card"><h2>👤 My Profile — Full Details</h2><p>Role: {u['role']} • Plan: {u['subscription'].upper()} • {'✅ Verified' if u['verified'] else '⏳ Not Verified'}</p><form method="post"><h3>🧑 Personal</h3><div class="profile-grid"><div><label>Full Name *</label><input name="name" value="{u['name']}" required></div><div><label>Phone *</label><input name="phone" value="{u['phone']}" required></div><div><label>Alt Phone</label><input name="alt_phone" value="{u['alt_phone'] or ''}"></div><div><label>Email</label><input name="email" value="{u['email'] or ''}"></div><div><label>WhatsApp</label><input name="whatsapp_number" value="{u['whatsapp_number'] or ''}"></div><div><label>MoMo for Payouts</label><input name="momo_number" value="{u['momo_number'] or ''}"></div></div><h3>📍 Your Location</h3><div class="profile-grid"><div><label>Zone *</label><select name="zone" required><option value="">-- Select Zone --</option>{zo}</select></div><div><label>Village / Cell</label><input name="village" value="{u['village'] or ''}"></div><div><label>Landmark</label><input name="landmark" value="{u['landmark'] or ''}"></div><div><label>Full Address</label><input name="address" value="{u['address'] or ''}"></div></div><h3>🏪 Business (Sellers)</h3><div class="profile-grid"><div><label>Business Name</label><input name="shop_name" value="{u['shop_name'] or ''}"></div><div><label>Business Type</label><input name="business_type" value="{u['business_type'] or ''}"></div><div><label>Reg No.</label><input name="business_reg" value="{u['business_reg'] or ''}"></div><div><label>TIN</label><input name="tin" value="{u['tin'] or ''}"></div></div><textarea name="shop_desc">{u['shop_desc'] or ''}</textarea><h3>📦 Pickup (Sellers)</h3><div class="profile-grid"><div><label>Pickup Zone</label><select name="pickup_zone"><option value="">-- Pickup Zone --</option>{pzo}</select></div><div><label>Pickup Landmark</label><input name="pickup_landmark" value="{u['pickup_landmark'] or ''}"></div></div><input name="pickup_location" value="{u['pickup_location'] or ''}"><h3>🏦 Bank</h3><div class="profile-grid"><div><input name="bank" value="{u['bank'] or ''}" placeholder="Bank"></div><div><input name="bank_account" value="{u['bank_account'] or ''}" placeholder="Account No."></div></div><button class="btn" style="width:100%">💾 Save Full Profile</button></form></div><div class="card"><h3>🔐 Change Password</h3><form method="post" action="/change-password"><input type="password" name="old_password" placeholder="Old Password" required><input type="password" name="new_password" placeholder="New Password (Min 6)" required><button class="btn2">Change Password</button></form></div>"""
    return base_template("My Profile", body, u)
@app.route("/change-password", methods=["POST"])
def change_password():
    u=current_user()
    if not u: return redirect("/login")
    if not check_password_hash(u["password"], request.form.get("old_password","")): flash("Old password wrong"); return redirect("/profile")
    np=request.form.get("new_password","")
    if len(np)<6: flash("Min 6 chars"); return redirect("/profile")
    c=get_db(); c.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(np),u["id"])); c.commit(); c.close(); flash("Password changed ✅"); return redirect("/profile")
    
    @app.route("/add/<int:pid>")
def add(pid):
    try: pid=int(pid)
    except: return redirect("/shop")
    c=cart(); c[str(pid)]=c.get(str(pid),0)+1; session["cart"]=c; flash("Added to cart ✅"); return redirect(request.referrer or "/shop")
@app.route("/cart")
def view_cart():
    items,total,hd,hp,ab,ap=cart_total(); rows="".join([f"<p><b>{p['name']}</b> {'📥 DIGITAL' if p['product_type']=='digital' else '📦 PHYSICAL'} x {qty} = UGX {p['price']*qty:,} <a href='/remove/{p['id']}'>❌</a></p>" for p,qty in items]) or "<p>Cart is empty.</p>"
    return base_template("Cart", f"""<div class="card"><h2>Your Cart</h2>{rows}<hr><p>Total: UGX {total:,}</p><a class="btn" href="/checkout">Checkout →</a></div>""", current_user())
@app.route("/remove/<int:pid>")
def remove(pid):
    c=cart(); c.pop(str(pid),None); session["cart"]=c; return redirect("/cart")
@app.route("/checkout", methods=["GET","POST"])
def checkout():
    items,total,hd,hp,ab,ap=cart_total()
    if not items: flash("Cart empty"); return redirect("/shop")
    rate=get_commission_rate(); u=current_user(); pn=u["name"] if u else ""; pp=u["phone"] if u else ""; pa=u["alt_phone"] if u else ""; pe=u["email"] if u else ""; pz=u["zone"] if u else ""; pl=u["landmark"] if u else ""; pad=u["address"] if u else ""
    if request.method=="POST":
        name=clean_text(request.form["name"],100); phone=clean_text(request.form["phone"],20); alt=clean_text(request.form.get("alt_phone",""),20); email=clean_text(request.form.get("email",""),100); az=request.form.get("address",""); ad=clean_text(request.form.get("address_detail",""),200); addr=f"{az} - {ad}" if ad else az
        if not is_valid_phone(phone): flash("Invalid phone"); return redirect("/checkout")
        if alt and not is_valid_phone(alt): flash("Invalid Alt Phone"); return redirect("/checkout")
        dopt=request.form.get("delivery_option","download" if not hp else "pickup"); pay=request.form["payment"]
        if hd and not hp and pay=="Cash on Delivery": flash("Digital cannot use Cash"); return redirect("/checkout")
        if hd and hp and pay=="Cash on Delivery": flash("Mixed cart cannot use Cash"); return redirect("/checkout")
        dfee=0; zname=""; markup=0
        if hp and dopt=="delivery":
            zname,fee=get_zone_for_address(az)
            if not zname: flash(f"❌ No Boda to '{az}'. Boda ONLY Mbarara City."); return redirect("/checkout")
            for p,qty in items:
                if p["product_type"]=="physical":
                    if p["pickup_only"]==1 or p["boda_available"]==0: flash(f"❌ '{p['name']}' is Pickup Only."); return redirect("/checkout")
                    zones=p["delivery_zones"] or "ALL_MBARARA"
                    if zones!="ALL_MBARARA" and not any([z.strip().lower() in az.lower() for z in zones.split(",")]): flash(f"❌ Seller does NOT deliver '{p['name']}' to {zname}."); return redirect("/checkout")
            dfee=fee
            if get_setting("delivery_markup_enabled","1")=="1":
                cost=int(get_setting("boda_cost_town","2500")) if zname in TOWN_CENTRE else int(get_setting("boda_cost_near","3500")) if zname in NEAR_TOWN else int(get_setting("boda_cost_outskirt","4500")); markup=max(0,dfee-cost)
        grand=total+dfee; comm=int(total*rate/100); searn=total-comm+(dfee-markup); items_str=", ".join([f"{p['name']} x{qty}" for p,qty in items]); pids=",".join([str(p["id"]) for p,qty in items])
        c=get_db(); seller=c.execute("SELECT * FROM users WHERE id=?", (items[0][0]["seller_id"],)).fetchone(); c.close(); sid=items[0][0]["seller_id"]; sn=seller["shop_name"] if seller else ""; sp=seller["phone"] if seller else ""; sb=seller["business_type"] if seller else ""; spu=seller["pickup_location"] if seller else ""; token=uuid.uuid4().hex[:16]
        c=get_db(); cur=c.execute("INSERT INTO orders(user_phone,items,total,status,payment_method,customer_name,customer_phone,customer_alt_phone,customer_email,address,address_zone,address_landmark,seller_id,seller_name,seller_phone,seller_business,seller_pickup,product_ids,delivery_option,delivery_fee,download_token,delivery_zone,commission_amount,seller_earnings,delivery_markup,order_type,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (session.get("user_phone","Guest"),items_str,grand,"Pending",pay,name,phone,alt,email,addr,az,ad,sid,sn,sp,sb,spu,pids,dopt,dfee,token,zname,comm,searn,markup,"sale",datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))); oid=cur.lastrowid; c.commit(); c.close()
        amsg=wa_new_order(oid,name,phone,items_str,grand,pay,f"{addr} | {dopt} | {zname} | Alt: {alt}"); session["last_order_wa_admin"]=whatsapp_link(get_admin_whatsapp(),amsg); session["last_order_wa_seller"]=whatsapp_link(seller["whatsapp_number"] or seller["phone"],amsg) if seller else session["last_order_wa_admin"]; session["last_order_id"]=oid; session["cart"]={}
        if pay=="Mobile Money": return redirect(f"/checkout/network/{oid}")
        flash(f"Order #{oid} placed! Cash on Delivery - UGX {grand:,}"); return redirect("/order-success")
    zd="".join([f'<option value="{z}" {"selected" if pz==z else ""}>{z}</option>' for z in MBARARA_ZONES])
    if hd and not hp: pay_opt="""<select name="payment"><option value="Mobile Money">Mobile Money - MTN / Airtel</option></select><input type="hidden" name="delivery_option" value="download">"""; af="""<input type="hidden" name="address" value="Digital - No delivery">"""; dn="<p>📥 Digital Only</p>"
    elif hp and not hd:
        if ap: pay_opt="""<select name="payment"><option value="Mobile Money">Mobile Money - MTN / Airtel</option><option value="Cash on Delivery">Cash on Delivery (Pay at Pickup)</option></select><input type="hidden" name="delivery_option" value="pickup">"""; dn="<p>🏃 All Pickup Only</p>"
        else: pay_opt="""<select name="payment"><option value="Mobile Money">Mobile Money - MTN / Airtel</option><option value="Cash on Delivery">Cash on Delivery</option></select><label>Delivery (Mbarara City ONLY):</label><select name="delivery_option"><option value="delivery">🛵 Boda Delivery - Fee by Zone</option><option value="pickup">🏃 Pickup - FREE</option></select>"""; dn=f"<p>🛵 Boda ONLY Mbarara City. <a href='/zones'>See {len(MBARARA_ZONES)} zones</a></p>"
        af=f"""<label>📍 Select Your Zone *</label><select name="address" required><option value="">-- Select Area --</option>{zd}</select><label>House / Plot / Landmark *</label><input name="address_detail" value="{pl} {pad}" required>"""
    else: pay_opt="""<select name="payment"><option value="Mobile Money">Mobile Money - MTN / Airtel</option></select><label>Delivery for Physical:</label><select name="delivery_option"><option value="delivery">🛵 Boda</option><option value="pickup">🏃 Pickup - FREE</option></select>"""; dn="<p>Mixed cart: Digital + Physical. Mobile Money only.</p>"; af=f"""<select name="address" required><option value="">-- Select Area --</option>{zd}</select><input name="address_detail" placeholder="House / Landmark" required>"""
    return base_template("Checkout", f"""<div class="card"><h2>Checkout — Products: UGX {total:,}</h2>{dn}<form method="post"><div class="profile-grid"><div><label>Full Name *</label><input name="name" value="{pn}" required></div><div><label>Phone *</label><input name="phone" value="{pp}" required></div><div><label>Alt Phone</label><input name="alt_phone" value="{pa}"></div><div><label>Email</label><input name="email" value="{pe}"></div></div>{af}<label>Payment:</label>{pay_opt}<button class="btn" style="width:100%;font-size:17px;padding:14px">Pay with Mobile Money →</button></form></div>""", current_user())
@app.route("/checkout/network/<int:order_id>")
def choose_network(order_id):
    c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone(); c.close()
    if not o: return redirect("/shop")
    return base_template("Choose Network", f"""<div class="card" style="text-align:center"><h2>Choose Your Mobile Money Network</h2><p>Order <b>#{o['id']}</b> • {o['items']}</p><p>Customer: {o['customer_name']} ({o['customer_phone']}) • Alt: {o['customer_alt_phone']} • Zone: {o['address_zone']} • Landmark: {o['address_landmark']}<br>Seller: {o['seller_name']} ({o['seller_phone']}) • Pickup: {o['seller_pickup']}<br>Delivery: {o['delivery_option']} | Fee: {o['delivery_fee']:,}</p><p style="font-size:24px;font-weight:900">Total: UGX {o['total']:,}</p><a href="/checkout/pay/{order_id}/MTN" style="display:block;background:#FFCC00;color:black;padding:18px;border-radius:14px;font-weight:900;font-size:20px;text-decoration:none;margin:12px 0">🟡 MTN MoMo</a><a href="/checkout/pay/{order_id}/Airtel" style="display:block;background:#E40000;color:white;padding:18px;border-radius:14px;font-weight:900;font-size:20px;text-decoration:none;margin:12px 0">🔴 Airtel Money</a></div>""", current_user())
@app.route("/checkout/pay/<int:order_id>/<network>")
def pay_with_network(order_id, network):
    if network not in ["MTN","Airtel"]: return redirect(f"/checkout/network/{order_id}")
    c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone(); c.close()
    if not o: return redirect("/shop")
    c=get_db(); c.execute("UPDATE orders SET payment_method=? WHERE id=?", (f"Mobile Money - {network}",order_id)); c.commit(); c.close()
    url,ref=morze_create_checkout(order_id,o["total"],o["customer_name"],o["customer_phone"],network); c=get_db(); c.execute("UPDATE orders SET morze_reference=? WHERE id=?", (ref,order_id)); c.commit(); c.close()
    if url: return redirect(url)
    flash(f"Order #{order_id} placed! Mobile Money ({network}) - Demo Mode. Total UGX {o['total']:,}"); return redirect("/order-success")
@app.route("/order-success")
def order_success():
    oid=session.get("last_order_id"); wa_a=session.get("last_order_wa_admin", whatsapp_link(get_admin_whatsapp(),"Hello ZukaPay")); wa_s=session.get("last_order_wa_seller", wa_a)
    return base_template("Order Success", f"""<div class="card"><h2>✅ Order #{oid} Placed!</h2><div class="wa-box"><a class="btn-whatsapp-big" href="{wa_s}" target="_blank">💬 WhatsApp Seller</a><br><br><a class="btn-green" href="{wa_a}" target="_blank">💬 WhatsApp Admin</a></div><p><a class="btn2" href="/dashboard">My Orders</a></p></div>""", current_user())
@app.route("/morze/success")
def morze_success():
    oid=request.args.get("order_id")
    if oid:
        c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(); c.close()
        if o:
            dl=f"""<p><a class="btn-blue" href="/download/{o['id']}">📥 Download Digital</a></p>""" if o["status"]=="Paid" else ""
            return base_template("Payment Success", f"""<div class="card"><h2>✅ Mobile Money Payment Sent!</h2><p>Order #{oid} - UGX {o['total']:,} - {o['delivery_option']} - {o['delivery_zone']}</p><p>Customer: {o['customer_name']} • {o['customer_phone']}<br>Seller: {o['seller_name']} • {o['seller_phone']}</p>{dl}<p><a class="btn2" href="/dashboard">My Orders</a></p></div>""", current_user())
    return redirect("/")
@app.route("/morze/webhook", methods=["POST"])
def morze_webhook():
    raw=request.get_data(); sig=request.headers.get("X-MorzePay-Signature") or request.headers.get("X-Signature")
    if not morze_verify_signature(raw, sig): return jsonify({"ok":False}),400
    d=request.get_json(silent=True) or {}; ref=d.get("reference") or ""; st=(d.get("status") or "").lower(); oid=ref.replace("ZUKA-","") if ref.startswith("ZUKA-") else (d.get("metadata") or {}).get("order_id")
    if oid and st in ["paid","successful","success","completed"]:
        c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if o and o["status"]!="Paid":
            c.execute("UPDATE orders SET status='Paid' WHERE id=?", (oid,)); c.commit(); add_earning("commission", f"Commission Order #{oid}", o["commission_amount"], int(oid))
            if o["delivery_markup"]>0: add_earning("delivery_markup", f"Delivery markup Order #{oid}", o["delivery_markup"], int(oid))
        c.close()
    return jsonify({"ok":True})
@app.route("/download/<int:order_id>")
def download_page(order_id):
    if "user_phone" not in session: flash("Login to download"); return redirect("/login")
    c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone(); c.close()
    if not o: return "Not found",404
    u=current_user(); own=(session.get("user_phone")==o["user_phone"]) or (u and u["role"] in ["admin","seller"] and (u["role"]=="admin" or u["id"]==o["seller_id"]))
    if not own: return "Not allowed",403
    if o["status"] not in ["Paid","Completed"]: return base_template("Download", f"""<div class="card"><h2>⏳ Payment Not Confirmed</h2><p>Order #{o['id']} - {o['status']}</p><p><a class="btn" href="/checkout/network/{o['id']}">Pay Now →</a></p></div>""", u)
    c=get_db(); prods=[]
    if o["product_ids"]:
        for pid in o["product_ids"].split(","):
            try: p=c.execute("SELECT * FROM products WHERE id=?", (int(pid.strip()),)).fetchone()
            except: continue
            if p and p["product_type"]=="digital": prods.append(p)
    c.close()
    if not prods: return base_template("Download", """<div class="card"><h2>No Digital Files</h2><p>Physical order.</p></div>""", u)
    rows="".join([f"""<div class="card"><h3>{p['name']}</h3><a class="btn-blue" href="/download-file/{o['id']}/{p['id']}">📥 Download {p['name']}</a></div>""" for p in prods])
    return base_template("Download", f"""<div class="card"><h2>📥 Your Downloads - Order #{o['id']}</h2><p>Paid ✅ - {o['customer_name']} ({o['customer_phone']})</p></div>{rows}""", u)
@app.route("/download-file/<int:order_id>/<int:product_id>")
def download_file(order_id, product_id):
    c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone(); p=c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone(); c.close()
    if not o or not p: return "Not found",404
    u=current_user(); own=(session.get("user_phone")==o["user_phone"]) or (u and u["role"] in ["admin","seller"] and (u["role"]=="admin" or u["id"]==o["seller_id"]))
    if not own: return "Not allowed",403
    if o["status"] not in ["Paid","Completed"]: return redirect(f"/download/{order_id}")
    if not p["digital_file"] or ".." in p["digital_file"] or "/" in p["digital_file"]: return "Invalid file",400
    c=get_db(); c.execute("INSERT INTO downloads(order_id,product_id,user_phone) VALUES(?,?,?)", (order_id,product_id,o["user_phone"])); c.commit(); c.close()
    return send_from_directory(DIGITAL_FOLDER, p["digital_file"], as_attachment=True)
    
    @app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        name=clean_text(request.form.get("name",""),100); phone=clean_text(request.form.get("phone",""),20); pw=request.form.get("password",""); email=clean_text(request.form.get("email",""),100); zone=request.form.get("zone",""); vill=clean_text(request.form.get("village",""),100); land=clean_text(request.form.get("landmark",""),200)
        if len(pw)<6: flash("❌ Password min 6 chars"); return redirect("/register")
        if not name or not phone: flash("Name and Phone required"); return redirect("/register")
        if not is_valid_phone(phone): flash("❌ Invalid phone"); return redirect("/register")
        if email and not is_valid_email(email): flash("❌ Invalid email"); return redirect("/register")
        if not zone or zone not in MBARARA_ZONES: flash("❌ Select valid Zone"); return redirect("/register")
        role=request.form.get("role","user")
        if role not in ["user","seller"]: role="user"
        c=get_db()
        try: c.execute("INSERT INTO users(name,phone,alt_phone,email,password,role,shop_name,shop_desc,business_type,zone,village,landmark,address,pickup_location,pickup_zone,pickup_landmark,momo_number,whatsapp_number,profile_complete) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (name,phone,clean_text(request.form.get("alt_phone",""),20),email,generate_password_hash(pw),role,clean_text(request.form.get("shop_name",""),100),clean_text(request.form.get("shop_desc",""),500),clean_text(request.form.get("business_type",""),100),zone,vill,land,f"{zone} - {land}",clean_text(request.form.get("pickup_location","High Street, Mbarara"),200),request.form.get("pickup_zone","High Street"),clean_text(request.form.get("pickup_landmark",""),200),clean_text(request.form.get("momo_number",phone),20),clean_text(request.form.get("whatsapp_number",phone),20),1)); c.commit(); flash("✅ Account created! Now login."); return redirect("/login")
        except: flash("Phone already used")
        finally: c.close()
    zo="".join([f'<option value="{z}">{z}</option>' for z in MBARARA_ZONES])
    return base_template("Register", f"""<div class="card"><h2>Create Account — Full Details</h2><form method="post"><h3>🧑 Personal</h3><input name="name" placeholder="Full Name *" required><input name="phone" placeholder="Phone 077... *" required><input name="alt_phone" placeholder="Alt Phone"><input name="email" placeholder="Email"><input type="password" name="password" placeholder="Password (Min 6) *" required><input name="whatsapp_number" placeholder="WhatsApp 256..."><h3>📍 Location *</h3><select name="zone" required><option value="">-- Select Zone --</option>{zo}</select><input name="village" placeholder="Village / Cell"><input name="landmark" placeholder="Landmark"><h3>Account Type</h3><select name="role"><option value="user">Buyer</option><option value="seller">Seller — You earn 90%</option></select><h3>🏪 Business (Sellers)</h3><input name="shop_name" placeholder="Business / Shop Name"><input name="business_type" placeholder="Business Type"><textarea name="shop_desc" placeholder="Shop Description"></textarea><input name="pickup_location" placeholder="Pickup Location"><select name="pickup_zone"><option value="">-- Pickup Zone --</option>{zo}</select><input name="pickup_landmark" placeholder="Pickup Landmark"><input name="momo_number" placeholder="MoMo for Payouts"><button class="btn">Register — Save Full Profile</button></form></div>""", current_user())
@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        phone=clean_text(request.form.get("phone",""),20); pwd=request.form.get("password",""); lock=check_login_lock(phone)
        if lock>0: flash(f"🔒 Too many tries. Wait {lock//60} min."); return redirect("/login")
        c=get_db(); u=c.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone(); c.close()
        if u and check_password_hash(u["password"], pwd):
            if u["is_banned"]: flash("Account banned"); return redirect("/login")
            LOGIN_ATTEMPTS.pop(phone,None); session.clear(); session["user_id"]=u["id"]; session["user_phone"]=u["phone"]; session.permanent=True; flash(f"Welcome {u['name']}!")
            if u["role"]=="seller": return redirect("/seller")
            if u["role"]=="admin": return redirect("/admin")
            return redirect("/dashboard")
        record_failed_login(phone); flash("Wrong phone or password. 5 wrong = 15 min lock.")
    return base_template("Login", f"""<div class="card"><h2>Login — Secure</h2><p>🔒 5 wrong = 15 min lock. Passwords hashed.</p><form method="post"><input name="phone" placeholder="Phone" required><input type="password" name="password" placeholder="Password" required><button class="btn">Login</button></form><p>Admin: {ADMIN_PHONE} / admin123<br>Seller: 0711111111 / seller123<br>Support: {get_support_email()} / {get_support_phone()}</p></div>""", current_user())
@app.route("/logout")
def logout(): session.clear(); return redirect("/")
@app.route("/dashboard")
def dashboard():
    u=current_user()
    if not u: return redirect("/login")
    if not u["profile_complete"]: flash("⚠️ Complete profile: My Profile")
    c=get_db(); orders=c.execute("SELECT * FROM orders WHERE user_phone=? ORDER BY id DESC", (u["phone"],)).fetchall(); c.close(); rows=""
    for o in orders:
        dl=""
        if o["status"] in ["Paid","Completed"] and o["product_ids"]:
            c=get_db(); prods=[]
            for pid in o["product_ids"].split(","):
                try: pr=c.execute("SELECT * FROM products WHERE id=?", (int(pid.strip()),)).fetchone()
                except: continue
                if pr: prods.append(pr)
            c.close()
            if any([p["product_type"]=="digital" for p in prods]): dl=f""" <a class="btn-blue" href="/download/{o['id']}">📥 Download</a>"""
        elif o["status"]=="Pending": dl=f""" <a class="btn" href="/checkout/network/{o['id']}">Pay Now</a>"""
        wa=whatsapp_link(get_admin_whatsapp(), wa_order_msg(o["id"],o["customer_name"],o["items"],o["total"],o["status"],o["payment_method"])); rows+=f"<div class='card'><p><b>Order #{o['id']}</b> - {o['items']} - UGX {o['total']:,} - {o['payment_method']} - <span class='badge'>{o['status']}</span> {dl} <a class='btn-green' href='{wa}' target='_blank'>💬 WhatsApp Admin</a></p><p style='font-size:13px'><b>Customer:</b> {o['customer_name']} • {o['customer_phone']} • Alt: {o['customer_alt_phone']} • {o['customer_email']}<br><b>Address:</b> {o['address']} • Zone: {o['address_zone']} • {o['address_landmark']}<br><b>Seller:</b> {o['seller_name']} ({o['seller_phone']}) • {o['seller_business']} • Pickup: {o['seller_pickup']}<br><b>Delivery:</b> {o['delivery_option']} ({o['delivery_zone']}) Fee: {o['delivery_fee']:,}</p></div>"
    rows=rows or "<p>No orders yet.</p>"; pb=f"""<div class="card"><h2>Hello, {u['name']} 👋</h2><p><b>Phone:</b> {u['phone']} • Alt: {u['alt_phone'] or '-'} • Email: {u['email'] or '-'} • Role: {u['role']} • Plan: {u['subscription'].upper()}<br><b>Location:</b> {u['zone']} • Village: {u['village']} • Landmark: {u['landmark']} • {u['address']}<br><b>Business:</b> {u['shop_name']} • {u['business_type']} • Reg: {u['business_reg']} • TIN: {u['tin']}<br><b>Pickup:</b> {u['pickup_location']} • {u['pickup_zone']} • {u['pickup_landmark']}<br><b>MoMo:</b> {u['momo_number']} • WhatsApp: {u['whatsapp_number']} • Bank: {u['bank']} {u['bank_account']}</p><a class="btn" href="/profile">Edit Full Profile →</a></div>"""
    return base_template("Dashboard", pb+f"""<div class="card"><h3>My Orders — Full Details</h3>{rows}</div>""", u)
    
    @app.route("/seller")
def seller_panel():
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return redirect("/login")
    rate=get_commission_rate(); ff=int(get_setting("featured_fee","5000")); fd=int(get_setting("featured_days","7")); sp=int(get_setting("subscription_pro_price","15000")); bf=int(get_setting("banner_fee","20000"))
    c=get_db(); prods=c.execute("SELECT * FROM products WHERE seller_id=? ORDER BY id DESC", (u["id"],)).fetchall(); orders=c.execute("SELECT * FROM orders WHERE seller_id=? ORDER BY id DESC", (u["id"],)).fetchall(); payouts=c.execute("SELECT * FROM payouts WHERE seller_id=? ORDER BY id DESC", (u["id"],)).fetchall(); banners=c.execute("SELECT * FROM banners WHERE seller_id=? ORDER BY id DESC", (u["id"],)).fetchall(); c.close()
    ts=sum([o["total"] for o in orders if o["status"] in ["Paid","Completed"]]); tc=sum([o["commission_amount"] for o in orders if o["status"] in ["Paid","Completed"]]); te=sum([o["seller_earnings"] for o in orders if o["status"] in ["Paid","Completed"]]); po=sum([p["amount"] for p in payouts if p["status"]=="Paid"]); bal=te-po; can=True; lm=""
    if u["subscription"]!="pro" and len(prods)>=5: can=False; lm=f"<p style='color:red'>Free Plan: Max 5 products. Upgrade to Pro ({sp}/30 days).</p>"
    prows=""
    for p in prods:
        typ="📥 DIGITAL" if p["product_type"]=="digital" else "📦 PHYSICAL " + ("🛵 Boda" if p["boda_available"]==1 else "🏃 Pickup Only"); bb=f"""<a class="btn" href="/seller/boost/{p['id']}">⭐ Boost - {ff} / {fd} days</a>""" if not p["is_featured"] else "<span>⭐ Featured</span>"; prows+=f"<p>{typ} {p['name']} - UGX {p['price']:,} - Zones: {p['delivery_zones'] or 'N/A'} | {bb} | <a href='/seller/delete-product/{p['id']}'>Delete</a> | <a href='/seller/toggle-product/{p['id']}'>Hide/Show</a></p>"
    prows=prows or "<p>No products yet.</p>"; orows=""
    for o in orders:
        wl=whatsapp_link(o["customer_phone"], wa_order_msg(o["id"],o["customer_name"],o["items"],o["total"],o["status"],o["payment_method"])); orows+=f"<div class='card'><p>#{o['id']} - {o['items']} - Total {o['total']:,} - Comm -{o['commission_amount']:,} - <b>You Earn: {o['seller_earnings']:,}</b> - {o['status']} - {o['delivery_option']}/{o['delivery_zone']}</p><p style='font-size:13px'><b>Customer:</b> {o['customer_name']} • {o['customer_phone']} • Alt: {o['customer_alt_phone']} • {o['customer_email']}<br><b>Address:</b> {o['address']} • {o['address_zone']} • {o['address_landmark']}</p><a class='btn-green' href='{wl}' target='_blank'>💬 WhatsApp Customer</a> <a href='/seller/order-done/{o['id']}'>Mark Done</a></div>"
    orows=orows or "<p>No orders yet.</p>"; pr="".join([f"<p>Payout {p['amount']:,} via {p['method']} - {p['status']}</p>" for p in payouts]) or "<p>No payouts.</p>"; br="".join([f"<p>Banner: {b['title']} - {b['amount']:,} - {b['status']}</p>" for b in banners]) or "<p>No banners.</p>"
    zo="".join([f'<label class="zone-item" style="display:block;font-weight:normal"><input type="checkbox" name="delivery_zones" value="{z}" style="width:auto"> {z}</label>' for z in MBARARA_ZONES])
    af=f"""<div class="card"><h3>Add Product</h3>{lm}<form method="post" action="/seller/add-product" enctype="multipart/form-data"><select name="product_type" onchange="document.getElementById('digitalBox').style.display=this.value=='digital'?'block':'none';document.getElementById('bodaBox').style.display=this.value=='physical'?'block':'none'"><option value="physical">📦 Physical</option><option value="digital">📥 Digital</option></select><input name="name" placeholder="Product Name" required><input name="price" type="number" placeholder="Price UGX" required><input name="category" placeholder="Category" required><input name="stock" type="number" value="10"><textarea name="desc" placeholder="Description"></textarea><label>Photo (png/jpg/webp):</label><input type="file" name="image" accept=".png,.jpg,.jpeg,.webp,.gif"><div id="digitalBox" style="display:none;background:#eff6ff;padding:12px;border-radius:10px"><label>📥 Digital File (pdf/mp3/zip/mp4/docx):</label><input type="file" name="digital_file"></div><div id="bodaBox" style="background:#f0fdf4;padding:12px;border-radius:10px"><h4>🛵 Boda Settings</h4><select name="boda_available"><option value="1">✅ YES - Boda Available</option><option value="0">❌ NO - Pickup Only</option></select><input name="pickup_location" value="{u['pickup_location']}"><input type="text" placeholder="🔍 Search area..." onkeyup="var v=this.value.toLowerCase();document.querySelectorAll('.zone-item').forEach(function(el){{el.style.display=el.textContent.toLowerCase().includes(v)?'block':'none'}})"><div style="max-height:200px;overflow:auto;border:1px solid #ddd;padding:8px;background:white"><label><input type="checkbox" name="delivery_zones" value="ALL_MBARARA" checked style="width:auto"> ✅ ALL Mbarara City ({len(MBARARA_ZONES)})</label>{zo}</div><select name="condition"><option>New</option><option>UK Used</option><option>Refurbished</option></select></div><button class="btn" {'disabled' if not can else ''}>Add Product</button></form></div>""" if can else f"""<div class="card"><h3>Limit Reached</h3>{lm}<a class="btn" href="/seller/subscribe">Upgrade to Pro →</a></div>"""
    body=f"""<div class="card"><h2>Seller Panel — {u['shop_name'] or u['name']} {'✅ Verified' if u['verified'] else '⏳ Not Verified'} • {u['subscription'].upper()}</h2><p><b>Full Details:</b> {u['name']} • {u['phone']} • Alt: {u['alt_phone']} • {u['email']}<br><b>Business:</b> {u['shop_name']} • {u['business_type']} • Reg: {u['business_reg']} • TIN: {u['tin']}<br><b>Location:</b> {u['zone']} • {u['village']} • {u['landmark']}<br><b>Pickup:</b> {u['pickup_location']} • {u['pickup_zone']} • {u['pickup_landmark']}<br><b>MoMo:</b> {u['momo_number']} • WhatsApp: {u['whatsapp_number']} • Bank: {u['bank']} {u['bank_account']} • <a href="/profile">Edit Profile →</a></p></div><div class="earn-box"><h3>💰 Your Earnings</h3><p>Total Sales: {ts:,} | Commission ({rate:.0f}%): -{tc:,} | <b>Balance: {bal:,}</b></p><form method="post" action="/seller/request-payout"><input name="amount" type="number" placeholder="Amount" max="{bal}" required><select name="method"><option>MTN MoMo</option><option>Airtel Money</option><option>Bank</option></select><button class="btn">Request Payout →</button></form><div>{pr}</div></div><div class="card"><h3>⭐ Boost & 📢 Banner & 💎 Subscription</h3><p>Boost: {ff} / {fd} days | Pro: {sp} / 30 days | Banner: {bf} / 7 days <a class="btn" href="/seller/subscribe">Upgrade →</a> <a class="btn-blue" href="/seller/banner">Request Banner →</a></p><div>{br}</div></div>{af}<div class="card"><h3>My Products</h3>{prows}</div><div class="card"><h3>My Orders — Full Customer Details</h3>{orows}</div>"""
    return base_template("Seller Panel", body, u)
@app.route("/seller/add-product", methods=["POST"])
def seller_add():
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return "Seller only",403
    c=get_db(); cnt=c.execute("SELECT COUNT(*) as c FROM products WHERE seller_id=?", (u["id"],)).fetchone()["c"]; c.close()
    if u["subscription"]!="pro" and u["role"]=="seller" and cnt>=5: flash("Free Plan: Max 5"); return redirect("/seller")
    pt=request.form.get("product_type","physical"); boda=int(request.form.get("boda_available",1)) if pt=="physical" else 0; po=1 if (pt=="physical" and boda==0) else 0; zl=request.form.getlist("delivery_zones"); zones="ALL_MBARARA" if "ALL_MBARARA" in zl else ",".join(zl)
    if pt=="digital": zones=""
    f=request.files.get("image"); fname=""
    if f and f.filename:
        if not allowed_file(f.filename, ALLOWED_IMAGES): flash("❌ Photo must be png/jpg/webp/gif"); return redirect("/seller")
        fname=secure_filename(f"{uuid.uuid4().hex}_{f.filename}"); f.save(os.path.join(UPLOAD_FOLDER,fname))
    df=request.files.get("digital_file"); dn=""; fs=""
    if df and df.filename:
        if not allowed_file(df.filename, ALLOWED_DIGITAL): flash("❌ Digital must be pdf/mp3/zip/mp4/docx etc. No exe/php"); return redirect("/seller")
        dn=secure_filename(f"{uuid.uuid4().hex}_{df.filename}"); df.save(os.path.join(DIGITAL_FOLDER,dn)); sz=os.path.getsize(os.path.join(DIGITAL_FOLDER,dn)); fs=f"{sz//1024} KB" if sz<1024*1024 else f"{sz//(1024*1024)} MB"
    c=get_db(); cur=c.execute("INSERT INTO products(name,price,desc,image,category,stock,seller_id,product_type,digital_file,condition,delivery_type,file_size,boda_available,pickup_only,delivery_zones,pickup_location) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (clean_text(request.form["name"],200),int(request.form["price"]),clean_text(request.form["desc"],1000),fname,clean_text(request.form["category"],100),int(request.form.get("stock",10)),u["id"],pt,dn,request.form.get("condition","New"),"delivery" if boda else "pickup",fs,boda,po,zones,clean_text(request.form.get("pickup_location") or u["pickup_location"],200))); pid=cur.lastrowid; c.commit(); c.close()
    if pt=="digital" and get_setting("digital_listing_enabled","0")=="1": add_earning("digital_listing", f"Digital listing - Product #{pid}", int(get_setting("digital_listing_fee","1000")), pid)
    flash("Product added!"); return redirect("/seller" if u["role"]=="seller" else "/admin")
@app.route("/seller/delete-product/<int:pid>")
def seller_del(pid):
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return "Seller only",403
    c=get_db()
    if u["role"]=="seller": c.execute("DELETE FROM products WHERE id=? AND seller_id=?", (pid,u["id"]))
    else: c.execute("DELETE FROM products WHERE id=?", (pid,))
    c.commit(); c.close(); return redirect("/seller" if u["role"]=="seller" else "/admin")
@app.route("/seller/toggle-product/<int:pid>")
def seller_toggle(pid):
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return "Seller only",403
    c=get_db(); p=c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if p and (u["role"]=="admin" or p["seller_id"]==u["id"]): c.execute("UPDATE products SET is_active=? WHERE id=?", (0 if p["is_active"] else 1,pid)); c.commit()
    c.close(); return redirect("/seller" if u["role"]=="seller" else "/admin")
@app.route("/seller/order-done/<int:oid>")
def seller_done(oid):
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return "Seller only",403
    c=get_db()
    if u["role"]=="seller": c.execute("UPDATE orders SET status='Completed' WHERE id=? AND seller_id=?", (oid,u["id"]))
    else: c.execute("UPDATE orders SET status='Completed' WHERE id=?", (oid,))
    c.commit(); c.close(); return redirect("/seller" if u["role"]=="seller" else "/admin")
@app.route("/seller/request-payout", methods=["POST"])
def seller_payout():
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return redirect("/login")
    try: amt=int(request.form["amount"])
    except: flash("Invalid amount"); return redirect("/seller")
    if amt<=0: flash("Amount must be >0"); return redirect("/seller")
    c=get_db(); c.execute("INSERT INTO payouts(seller_id,amount,method,status) VALUES(?,?,?,?)", (u["id"],amt,clean_text(request.form["method"],50),"Pending")); c.commit(); c.close(); flash(f"Payout {amt} sent to Admin."); return redirect("/seller")
@app.route("/seller/boost/<int:pid>")
def seller_boost(pid):
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return redirect("/login")
    fee=int(get_setting("featured_fee","5000")); days=int(get_setting("featured_days","7")); c=get_db(); p=c.execute("SELECT * FROM products WHERE id=? AND seller_id=?", (pid,u["id"])).fetchone()
    if not p: c.close(); flash("Not yours"); return redirect("/seller")
    until=(datetime.datetime.now()+datetime.timedelta(days=days)).strftime("%Y-%m-%d"); c.execute("UPDATE products SET is_featured=1, featured_until=? WHERE id=?", (until,pid)); c.commit(); c.close(); add_earning("featured", f"Featured Boost - Product #{pid} - {p['name']}", fee, pid); flash(f"Boosted! ⭐ {days} days. Fee {fee}"); return redirect("/seller")
@app.route("/seller/subscribe")
def seller_subscribe():
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return redirect("/login")
    price=int(get_setting("subscription_pro_price","15000")); days=int(get_setting("subscription_pro_days","30")); c=get_db(); c.execute("UPDATE users SET subscription='pro', subscription_until=? WHERE id=?", ((datetime.datetime.now()+datetime.timedelta(days=days)).strftime("%Y-%m-%d"),u["id"])); c.commit(); c.close(); add_earning("subscription", f"Pro - {u['shop_name']} ({u['phone']})", price, u["id"]); flash(f"Upgraded to Pro! Fee {price}"); return redirect("/seller")
@app.route("/seller/banner", methods=["GET","POST"])
def seller_banner():
    u=current_user()
    if not u or u["role"] not in ["seller","admin"]: return redirect("/login")
    fee=int(get_setting("banner_fee","20000"))
    if request.method=="POST":
        c=get_db(); c.execute("INSERT INTO banners(seller_id,title,link,amount,status) VALUES(?,?,?,?,?)", (u["id"],clean_text(request.form["title"],200),clean_text(request.form["link"],200),fee,"Pending")); c.commit(); c.close(); flash(f"Banner sent! Fee {fee}. Admin will approve."); return redirect("/seller")
    return base_template("Request Banner", f"""<div class="card"><h2>📢 Request Banner Ad</h2><p>Fee: {fee} / 7 days. Admin must approve.</p><form method="post"><input name="title" placeholder="Banner Title" required><input name="link" placeholder="Link e.g. /product/1"><button class="btn">Request Banner - {fee}</button></form></div>""", u)
    
    @app.route("/admin")
def admin():
    u=current_user()
    if not is_admin(u): return f"Admin only. Login {ADMIN_PHONE} / admin123",403
    rate=get_commission_rate(); cfg=get_morze_config(); gd=earnings_graph_data()
    c=get_db(); prods=c.execute("SELECT p.*, u.shop_name FROM products p LEFT JOIN users u ON p.seller_id=u.id ORDER BY p.id DESC").fetchall(); orders=c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall(); users=c.execute("SELECT * FROM users").fetchall(); payouts=c.execute("SELECT pa.*, u.shop_name, u.phone, u.momo_number FROM payouts pa LEFT JOIN users u ON pa.seller_id=u.id ORDER BY pa.id DESC").fetchall(); earnings=c.execute("SELECT * FROM earnings ORDER BY id DESC LIMIT 50").fetchall(); banners=c.execute("SELECT b.*, u.shop_name FROM banners b LEFT JOIN users u ON b.seller_id=u.id ORDER BY b.id DESC").fetchall(); c.close()
    ts=sum([o["total"] for o in orders if o["status"] in ["Paid","Completed"]]); tse=sum([o["seller_earnings"] for o in orders if o["status"] in ["Paid","Completed"]])
    ec=sum([e["amount"] for e in earnings if e["type"]=="commission"]); ef=sum([e["amount"] for e in earnings if e["type"]=="featured"]); es=sum([e["amount"] for e in earnings if e["type"]=="subscription"]); em=sum([e["amount"] for e in earnings if e["type"]=="delivery_markup"]); el=sum([e["amount"] for e in earnings if e["type"]=="digital_listing"]); eb=sum([e["amount"] for e in earnings if e["type"]=="banner"]); total_admin=ec+ef+es+em+el+eb; pp=sum([p["amount"] for p in payouts if p["status"]=="Pending"])
    morze_ready = bool(cfg["api_key"] and cfg["wallet_id"] and cfg["webhook_secret"])
    morze_status = f"✅ LIVE READY — Mode: {cfg['mode'].upper()} — All secrets present" if morze_ready else "❌ DEMO MODE — Missing secrets. Fill API Key + Wallet ID + Webhook Secret below, then Test Connection."
    morze_mask = lambda v: (v[:6]+"••••••••"+v[-4:]) if v and len(v)>12 else (v or "")
    prows="".join([f"<p>{'📥 DIGITAL' if p['product_type']=='digital' else '📦 PHYSICAL'} {p['name']} - UGX {p['price']:,} - by {p['shop_name']} - {'🛵 '+p['delivery_zones'] if p['boda_available']==1 else '🏃 Pickup'} - Pickup: {p['pickup_location']} | <a href='/admin/edit-product/{p['id']}'>Edit</a> | <a href='/admin/toggle-featured/{p['id']}'>Feature</a> | <a href='/admin/toggle-product/{p['id']}'>Hide/Show</a> | <a href='/admin/delete-product/{p['id']}'>Delete</a></p>" for p in prods])
    orows=""
    for o in orders:
        wl=whatsapp_link(o["customer_phone"], wa_order_msg(o["id"],o["customer_name"],o["items"],o["total"],o["status"],o["payment_method"])); orows+=f"<div class='card'><p>#{o['id']} - {o['items']} - Total {o['total']:,} - Comm {o['commission_amount']:,} - Seller {o['seller_earnings']:,} - Markup {o['delivery_markup']:,} - {o['payment_method']} - {o['status']} - {o['delivery_option']}/{o['delivery_zone']}</p><p style='font-size:13px'><b>Customer:</b> {o['customer_name']} • {o['customer_phone']} • Alt: {o['customer_alt_phone']} • {o['customer_email']}<br><b>Address:</b> {o['address']} • Zone: {o['address_zone']} • {o['address_landmark']}<br><b>Seller:</b> {o['seller_name']} • {o['seller_phone']} • {o['seller_business']} • Pickup: {o['seller_pickup']}</p><a class='btn-green' href='{wl}' target='_blank'>💬 WhatsApp Customer</a> <a href='/admin/order-done/{o['id']}'>Done</a> <a href='/admin/mark-paid/{o['id']}'>Mark Paid</a> <a href='/admin/delete-order/{o['id']}'>Delete</a></div>"
    orows=orows or "<p>No orders</p>"
    user_rows="".join([f"<div class='card'><p><b>{x['name']}</b> - {x['phone']} - Alt: {x['alt_phone']} - {x['email']} - {x['role']} - {x['subscription']} - {'✅ Verified' if x['verified'] else '⏳'} - {'🚫 Banned' if x['is_banned'] else '✅ Active'}</p><p style='font-size:13px'><b>Business:</b> {x['shop_name']} • {x['business_type']} • Reg: {x['business_reg']} • TIN: {x['tin']}<br><b>Location:</b> {x['zone']} • {x['village']} • {x['landmark']} • {x['address']}<br><b>Pickup:</b> {x['pickup_location']} • {x['pickup_zone']} • {x['pickup_landmark']}<br><b>Payout:</b> MoMo: {x['momo_number']} • WhatsApp: {x['whatsapp_number']} • Bank: {x['bank']} {x['bank_account']}</p><a href='/admin/edit-user/{x['id']}'>Edit Full Profile</a> | <a href='/admin/verify/{x['id']}'>Verify</a> | <a href='/admin/ban/{x['id']}'>Ban</a> | <a href='/admin/delete-user/{x['id']}'>Delete</a></div>" for x in users])
    payout_rows="".join([f"<p>Payout #{p['id']} - {p['shop_name']} ({p['phone']}) - {p['amount']:,} via {p['method']} to {p['momo_number']} - {p['status']} | <a href='/admin/pay-payout/{p['id']}'>Mark Paid</a> | <a href='/admin/delete-payout/{p['id']}'>Delete</a></p>" for p in payouts]) or "<p>No payouts.</p>"
    earn_rows="".join([f"<p>{e['type']} - {e['description']} - <b>+{e['amount']:,}</b> - {e['created_at']}</p>" for e in earnings]) or "<p>No earnings yet.</p>"
    banner_rows="".join([f"<p>Banner #{b['id']} - {b['shop_name']} - {b['title']} - {b['amount']:,} - {b['status']} | <a href='/admin/approve-banner/{b['id']}'>Approve</a> | <a href='/admin/delete-banner/{b['id']}'>Delete</a></p>" for b in banners]) or "<p>No banners.</p>"
    graph_json=json.dumps(gd)
    body=f"""<div class="card"><h2>👑 Admin Panel — FULL CONTROL</h2><p>Logged in as <b>{u['name']} - {u['phone']}</b> | Support: {get_support_email()} / {get_support_phone()} | WhatsApp: {get_admin_whatsapp()}</p></div>
    <div class="card"><h2>📈 Admin Earnings Progress — Last 14 Days</h2><div class="stat-grid"><div class="stat-card" style="background:#fef3c7"><small>💰 TOTAL ADMIN EARNINGS</small><b>UGX {total_admin:,}</b></div><div class="stat-card"><small>Total Sales</small><b>UGX {ts:,}</b></div><div class="stat-card"><small>Sellers Earn</small><b>UGX {tse:,}</b></div><div class="stat-card"><small>1. Commission ({rate:.0f}%)</small><b>{ec:,}</b></div><div class="stat-card"><small>2. Featured</small><b>{ef:,}</b></div><div class="stat-card"><small>3. Subscription</small><b>{es:,}</b></div><div class="stat-card"><small>4. Delivery Markup</small><b>{em:,}</b></div><div class="stat-card"><small>5. Digital Listing</small><b>{el:,}</b></div><div class="stat-card"><small>6. Banner / Ads</small><b>{eb:,}</b></div></div><p>Pending Payouts: <b>{pp:,}</b></p><canvas id="earnChart" height="120"></canvas></div>
    <script>const gd={graph_json}; const ctx=document.getElementById('earnChart').getContext('2d'); new Chart(ctx,{{type:'bar',data:{{labels:gd.labels,datasets:[{{label:'Total',data:gd.totals,backgroundColor:'#0a1a2f'}},{{label:'Commission',data:gd.commission,backgroundColor:'#ffc107'}},{{label:'Featured',data:gd.featured,backgroundColor:'#2563eb'}},{{label:'Subscription',data:gd.subscription,backgroundColor:'#16a34a'}},{{label:'Markup',data:gd.markup,backgroundColor:'#ec4899'}}]}},options:{{responsive:true,scales:{{y:{{beginAtZero:true}}}}}}}});</script>
    <div class="card" style="border:2px solid #0a1a2f"><h2>🔐 MorzePay Secrets — VISIBLE HERE — Fill All To Go Live</h2><p style="background:#fef3c7;padding:10px;border-radius:10px"><b>{morze_status}</b><br><small>Get these from <b>morzepay.com → Dashboard → API Keys / Wallet / Webhooks</b>. Paste below, Save, then Test Connection.</small></p>
    <form method="post" action="/admin/settings">
    <div class="secret-box"><h3>1️⃣ MorzePay API Key — Secret Key (sk_test_... / sk_live_...)</h3><div class="secret-row"><input id="api_key" type="password" name="morzepay_api_key" value="{cfg['api_key']}" placeholder="Paste sk_test_... or sk_live_... here"><button type="button" class="btn2" onclick="toggleSecret('api_key',this)">👁️ Show</button><button type="button" class="btn2" onclick="copySecret('api_key')">📋 Copy</button></div><small>Current: {morze_mask(cfg['api_key']) if cfg['api_key'] else '❌ EMPTY — Paste key'}</small></div>
    <div class="secret-box"><h3>2️⃣ MorzePay Wallet ID — Where money goes</h3><div class="secret-row"><input id="wallet_id" type="text" name="morzepay_wallet_id" value="{cfg['wallet_id']}" placeholder="Paste Wallet ID"><button type="button" class="btn2" onclick="copySecret('wallet_id')">📋 Copy</button></div><small>Current: {cfg['wallet_id'] or '❌ EMPTY'}</small></div>
    <div class="secret-box"><h3>3️⃣ MorzePay Webhook Secret — Verifies payments are real</h3><div class="secret-row"><input id="webhook_secret" type="password" name="morzepay_webhook_secret" value="{cfg['webhook_secret']}" placeholder="Paste Webhook Secret"><button type="button" class="btn2" onclick="toggleSecret('webhook_secret',this)">👁️ Show</button><button type="button" class="btn2" onclick="copySecret('webhook_secret')">📋 Copy</button></div><small>Current: {morze_mask(cfg['webhook_secret']) if cfg['webhook_secret'] else '❌ EMPTY'}</small><p style="font-size:12px">⚠️ In MorzePay Dashboard → Webhooks, set URL to: <b>{cfg['callback_url']}</b></p></div>
    <div class="secret-box"><h3>4️⃣ Other MorzePay Settings</h3><label>Publishable Key (pk_... — Optional):</label><input name="morzepay_publishable_key" value="{cfg['publishable_key']}" placeholder="pk_test_..."><label>Merchant ID (Optional):</label><input name="morzepay_merchant_id" value="{cfg['merchant_id']}" placeholder="Merchant ID"><label>Base URL:</label><input name="morzepay_base_url" value="{cfg['base_url']}"><label>Mode:</label><select name="morzepay_mode"><option value="test" {'selected' if cfg['mode']=='test' else ''}>Test — Test Money</option><option value="live" {'selected' if cfg['mode']=='live' else ''}>Live — Real Money</option></select><label>Success URL:</label><input name="morzepay_success_url" value="{cfg['success_url']}"><label>Cancel URL:</label><input name="morzepay_cancel_url" value="{cfg['cancel_url']}"><label>Callback / Webhook URL (Copy to MorzePay):</label><input name="morzepay_callback_url" value="{cfg['callback_url']}"></div>
    <button type="button" class="btn-blue" onclick="fetch('/api/morze-test').then(r=>r.json()).then(d=>alert(d.msg))" style="width:100%;margin-bottom:10px">🧪 Test MorzePay Connection</button>
    <h3>📱 Contact & Support</h3><label>Admin WhatsApp (256...):</label><input name="admin_whatsapp" value="{get_admin_whatsapp()}"><label>Support WhatsApp:</label><input name="support_whatsapp" value="{get_setting('support_whatsapp','256764578583')}"><label>Support Email:</label><input name="support_email" value="{get_support_email()}"><label>Support Phone:</label><input name="support_phone" value="{get_support_phone()}"><label>Site Name:</label><input name="site_name" value="{get_site_name()}"><label>Announcement:</label><input name="announcement" value="{get_setting('announcement','')}">
    <h3>💰 Earnings Settings</h3><label>Commission %:</label><input name="commission_rate" type="number" step="0.5" value="{rate}"><label>Featured Fee:</label><input name="featured_fee" type="number" value="{get_setting('featured_fee','5000')}"><label>Featured Days:</label><input name="featured_days" type="number" value="{get_setting('featured_days','7')}"><label>Pro Price:</label><input name="subscription_pro_price" type="number" value="{get_setting('subscription_pro_price','15000')}"><label>Pro Days:</label><input name="subscription_pro_days" type="number" value="{get_setting('subscription_pro_days','30')}"><label>Digital Listing Fee:</label><input name="digital_listing_fee" type="number" value="{get_setting('digital_listing_fee','1000')}"><label>Digital Listing Enabled:</label><select name="digital_listing_enabled"><option value="0" {'selected' if get_setting('digital_listing_enabled','0')=='0' else ''}>OFF — Free for now</option><option value="1" {'selected' if get_setting('digital_listing_enabled','0')=='1' else ''}>ON — Charge fee</option></select><label>Banner Fee:</label><input name="banner_fee" type="number" value="{get_setting('banner_fee','20000')}"><label>Banner Days:</label><input name="banner_days" type="number" value="{get_setting('banner_days','7')}">
    <h3>🛵 Boda Fees & Costs (Markup = Fee - Cost = Admin Profit)</h3><label>Boda Fee Town:</label><input name="boda_town_fee" value="{get_setting('boda_town_fee','3000')}"><label>Boda Cost Town:</label><input name="boda_cost_town" value="{get_setting('boda_cost_town','2500')}"><label>Boda Fee Near:</label><input name="boda_near_fee" value="{get_setting('boda_near_fee','4000')}"><label>Boda Cost Near:</label><input name="boda_cost_near" value="{get_setting('boda_cost_near','3500')}"><label>Boda Fee Outskirt:</label><input name="boda_outskirt_fee" value="{get_setting('boda_outskirt_fee','5000')}"><label>Boda Cost Outskirt:</label><input name="boda_cost_outskirt" value="{get_setting('boda_cost_outskirt','4500')}"><label>Markup Enabled:</label><select name="delivery_markup_enabled"><option value="1" {'selected' if get_setting('delivery_markup_enabled','1')=='1' else ''}>ON — Admin keeps markup</option><option value="0" {'selected' if get_setting('delivery_markup_enabled','1')=='0' else ''}>OFF — All delivery fee to Seller</option></select>
    <button class="btn" style="width:100%;font-size:17px;padding:14px;margin-top:10px">💾 Save ALL Settings — MorzePay + WhatsApp + Email + Fees</button></form>
    <p style="font-size:12px;color:#666">MorzePay Mode: {cfg['mode']} | Zones: {len(MBARARA_ZONES)} | Webhook URL: {cfg['callback_url']}</p></div>
    <div class="card"><h3>📊 Earnings History — All 6 Ways</h3>{earn_rows}</div><div class="card"><h3>📢 Banners</h3>{banner_rows}</div><div class="card"><h3>💸 Payouts</h3>{payout_rows}</div><div class="card"><h3>👥 All Users — Full Profiles</h3>{user_rows}</div><div class="card"><h3>📦 All Products</h3>{prows}</div><div class="card"><h3>🧾 All Orders — Full Details</h3>{orows}</div>"""
    return base_template("Admin", body, u)
    
    @app.route("/admin/settings", methods=["POST"])
def admin_settings():
    u=current_user()
    if not is_admin(u): return "Admin only",403
    keys=["morzepay_api_key","morzepay_publishable_key","morzepay_merchant_id","morzepay_wallet_id","morzepay_webhook_secret","morzepay_base_url","morzepay_mode","morzepay_success_url","morzepay_cancel_url","morzepay_callback_url","admin_whatsapp","support_whatsapp","support_email","support_phone","site_name","announcement","commission_rate","featured_fee","featured_days","subscription_pro_price","subscription_pro_days","digital_listing_fee","digital_listing_enabled","banner_fee","banner_days","boda_town_fee","boda_near_fee","boda_outskirt_fee","boda_cost_town","boda_cost_near","boda_cost_outskirt","delivery_markup_enabled"]
    for k in keys:
        if k in request.form: set_setting(k, clean_text(request.form[k],500))
    flash("✅ ALL Settings saved! MorzePay Secrets, WhatsApp, Email, Commission, Fees updated."); return redirect("/admin")
@app.route("/admin/edit-product/<int:pid>", methods=["GET","POST"])
def admin_edit_product(pid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); p=c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if not p: c.close(); return "Not found",404
    if request.method=="POST":
        c.execute("UPDATE products SET name=?, price=?, desc=?, category=?, stock=?, condition=? WHERE id=?", (clean_text(request.form["name"],200), int(request.form["price"]), clean_text(request.form["desc"],1000), clean_text(request.form["category"],100), int(request.form["stock"]), request.form["condition"], pid)); c.commit(); c.close(); flash("Product updated"); return redirect("/admin")
    c.close()
    return base_template("Edit Product", f"""<div class="card"><h2>Edit Product #{pid}</h2><form method="post"><input name="name" value="{p['name']}"><input name="price" type="number" value="{p['price']}"><input name="category" value="{p['category']}"><input name="stock" type="number" value="{p['stock']}"><textarea name="desc">{p['desc']}</textarea><input name="condition" value="{p['condition']}"><button class="btn">Save</button></form></div>""", u)
@app.route("/admin/edit-user/<int:uid>", methods=["GET","POST"])
def admin_edit_user(uid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); x=c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not x: c.close(); return "Not found",404
    if request.method=="POST":
        phone=clean_text(request.form["phone"],20)
        if not is_valid_phone(phone): flash("Invalid phone"); return redirect(f"/admin/edit-user/{uid}")
        c.execute("UPDATE users SET name=?, phone=?, alt_phone=?, email=?, role=?, shop_name=?, shop_desc=?, business_type=?, business_reg=?, tin=?, zone=?, village=?, landmark=?, address=?, pickup_location=?, pickup_zone=?, pickup_landmark=?, momo_number=?, whatsapp_number=?, bank=?, bank_account=?, subscription=? WHERE id=?", (clean_text(request.form["name"],100), phone, clean_text(request.form["alt_phone"],20), clean_text(request.form["email"],100), request.form["role"], clean_text(request.form["shop_name"],100), clean_text(request.form["shop_desc"],500), clean_text(request.form["business_type"],100), clean_text(request.form["business_reg"],100), clean_text(request.form["tin"],50), request.form["zone"], clean_text(request.form["village"],100), clean_text(request.form["landmark"],200), clean_text(request.form["address"],300), clean_text(request.form["pickup_location"],200), request.form["pickup_zone"], clean_text(request.form["pickup_landmark"],200), clean_text(request.form["momo_number"],20), clean_text(request.form["whatsapp_number"],20), clean_text(request.form["bank"],100), clean_text(request.form["bank_account"],100), request.form["subscription"], uid)); c.commit(); c.close(); flash("User full profile updated by Admin"); return redirect("/admin")
    c.close()
    zo="".join([f'<option value="{z}" {"selected" if x["zone"]==z else ""}>{z}</option>' for z in MBARARA_ZONES])
    return base_template("Edit User", f"""<div class="card"><h2>Admin Edit User #{uid} — Full Profile</h2><form method="post"><input name="name" value="{x['name']}"><input name="phone" value="{x['phone']}"><input name="alt_phone" value="{x['alt_phone'] or ''}"><input name="email" value="{x['email'] or ''}"><select name="role"><option value="user" {'selected' if x['role']=='user' else ''}>Buyer</option><option value="seller" {'selected' if x['role']=='seller' else ''}>Seller</option><option value="admin" {'selected' if x['role']=='admin' else ''}>Admin</option></select><input name="shop_name" value="{x['shop_name'] or ''}"><textarea name="shop_desc">{x['shop_desc'] or ''}</textarea><input name="business_type" value="{x['business_type'] or ''}"><input name="business_reg" value="{x['business_reg'] or ''}"><input name="tin" value="{x['tin'] or ''}"><select name="zone"><option value="">-- Zone --</option>{zo}</select><input name="village" value="{x['village'] or ''}"><input name="landmark" value="{x['landmark'] or ''}"><input name="address" value="{x['address'] or ''}"><input name="pickup_location" value="{x['pickup_location'] or ''}"><input name="pickup_zone" value="{x['pickup_zone'] or ''}"><input name="pickup_landmark" value="{x['pickup_landmark'] or ''}"><input name="momo_number" value="{x['momo_number'] or ''}"><input name="whatsapp_number" value="{x['whatsapp_number'] or ''}"><input name="bank" value="{x['bank'] or ''}"><input name="bank_account" value="{x['bank_account'] or ''}"><select name="subscription"><option value="free" {'selected' if x['subscription']=='free' else ''}>Free</option><option value="pro" {'selected' if x['subscription']=='pro' else ''}>Pro</option></select><button class="btn">Save Full Profile</button></form></div>""", u)
@app.route("/admin/delete-product/<int:pid>")
def admin_del(pid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); c.execute("DELETE FROM products WHERE id=?", (pid,)); c.commit(); c.close(); return redirect("/admin")
@app.route("/admin/toggle-product/<int:pid>")
def admin_toggle_product(pid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); p=c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if p: c.execute("UPDATE products SET is_active=? WHERE id=?", (0 if p["is_active"] else 1, pid)); c.commit()
    c.close(); return redirect("/admin")
@app.route("/admin/toggle-featured/<int:pid>")
def admin_toggle_featured(pid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); p=c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if p: c.execute("UPDATE products SET is_featured=? WHERE id=?", (0 if p["is_featured"] else 1, pid)); c.commit()
    c.close(); return redirect("/admin")
@app.route("/admin/order-done/<int:oid>")
def admin_done(oid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); c.execute("UPDATE orders SET status='Completed' WHERE id=?", (oid,)); c.commit(); c.close(); return redirect("/admin")
@app.route("/admin/delete-order/<int:oid>")
def admin_del_order(oid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); c.execute("DELETE FROM orders WHERE id=?", (oid,)); c.commit(); c.close(); return redirect("/admin")
@app.route("/admin/verify/<int:uid>")
def admin_verify(uid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); x=c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if x: c.execute("UPDATE users SET verified=? WHERE id=?", (0 if x["verified"] else 1, uid)); c.commit()
    c.close(); return redirect("/admin")
@app.route("/admin/ban/<int:uid>")
def admin_ban(uid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); x=c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if x: c.execute("UPDATE users SET is_banned=? WHERE id=?", (0 if x["is_banned"] else 1, uid)); c.commit()
    c.close(); return redirect("/admin")
@app.route("/admin/delete-user/<int:uid>")
def admin_del_user(uid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    if uid==u["id"]: flash("Cannot delete yourself"); return redirect("/admin")
    c=get_db(); c.execute("DELETE FROM users WHERE id=?", (uid,)); c.commit(); c.close(); return redirect("/admin")
@app.route("/admin/pay-payout/<int:pid>")
def admin_pay_payout(pid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); c.execute("UPDATE payouts SET status='Paid' WHERE id=?", (pid,)); c.commit(); c.close(); flash("Payout marked Paid. Send MoMo to seller."); return redirect("/admin")
@app.route("/admin/delete-payout/<int:pid>")
def admin_del_payout(pid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); c.execute("DELETE FROM payouts WHERE id=?", (pid,)); c.commit(); c.close(); return redirect("/admin")
@app.route("/admin/approve-banner/<int:bid>")
def admin_approve_banner(bid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); b=c.execute("SELECT * FROM banners WHERE id=?", (bid,)).fetchone()
    if b:
        c.execute("UPDATE banners SET status='Approved' WHERE id=?", (bid,)); c.commit(); add_earning("banner", f"Banner Ad - {b['title']} - Seller {b['seller_id']}", b["amount"], bid)
    c.close(); return redirect("/admin")
@app.route("/admin/delete-banner/<int:bid>")
def admin_del_banner(bid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); c.execute("DELETE FROM banners WHERE id=?", (bid,)); c.commit(); c.close(); return redirect("/admin")
@app.route("/admin/mark-paid/<int:oid>")
def admin_mark_paid(oid):
    u=current_user()
    if not is_admin(u): return "Admin only",403
    c=get_db(); o=c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if o and o["status"]!="Paid":
        c.execute("UPDATE orders SET status='Paid' WHERE id=?", (oid,)); c.commit(); add_earning("commission", f"Commission Order #{oid} (Manual)", o["commission_amount"], oid)
        if o["delivery_markup"]>0: add_earning("delivery_markup", f"Delivery markup Order #{oid} (Manual)", o["delivery_markup"], oid)
    c.close(); return redirect("/admin")
@app.route("/uploads/<name>")
def uploaded(name):
    if ".." in name or "/" in name or "\\" in name: return "Invalid",400
    return send_from_directory(UPLOAD_FOLDER, name)
if __name__=="__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)