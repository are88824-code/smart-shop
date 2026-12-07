#!/usr/bin/env python3
"""แกสั่งฉันส่ง local, demo-only marketplace. Python 3.10+, no external packages."""
import os, json, sqlite3, secrets, hashlib, hmac, time, re, webbrowser, threading
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs
from http.cookies import SimpleCookie
from collections import defaultdict
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('SMART_SHOP_DB',str(ROOT/'data'/'shop.sqlite3')))
PUBLIC=ROOT/'public'
PHOTO_DIR=DB.parent/'photos'
REFERENCE_DIR=DB.parent/'reference_photos'
PORT=int(os.environ.get('PORT',os.environ.get('SMART_SHOP_PORT','8000')))
HOST=os.environ.get('SMART_SHOP_HOST','0.0.0.0' if ('PORT' in os.environ or 'RENDER' in os.environ) else '127.0.0.1')
DEMO_PASSWORD='Demo12345!'
LEGACY_CATEGORIES=['อิเล็กทรอนิกส์','แฟชั่น','บ้านและไลฟ์สไตล์','งาน DIY','กีฬาและเดินทาง','ของใช้ทั่วไป']
CATEGORIES=['ของสะสมและอนิเมะ', 'แฟชั่นญี่ปุ่น', 'บิวตี้และดูแลตัวเอง', 'เครื่องเขียน', 'บ้านและไลฟ์สไตล์', 'อิเล็กทรอนิกส์', 'ขนมและชา']
METHODS=['promptpay','transfer','card','cod']
FLOWS={'ready':['confirmed','packing','shipped','delivered','completed'], 'preorder':['confirmed','purchased','origin_shipping','international_shipping','customs','thai_warehouse','shipped','delivered','completed']}
class ApiError(Exception):
    def __init__(self,message,status=400): self.message=message; self.status=status

def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def conn():
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); return c

def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),310000).hex()

def verify(password,stored): return hmac.compare_digest(password_hash(password,stored.split(':')[0]),stored)
def tokenhash(t): return hashlib.sha256(t.encode()).hexdigest()
def rows(c,sql,args=()): return [dict(r) for r in c.execute(sql,args).fetchall()]
def one(c,sql,args=()):
    r=c.execute(sql,args).fetchone(); return dict(r) if r else None

def need(condition,message,status=400):
    if not condition: raise ApiError(message,status)

def txt(d,key,maxlen=200,required=True):
    x=d.get(key,''); need(isinstance(x,str),f'{key}: ข้อมูลไม่ถูกต้อง'); x=x.strip(); need(len(x)<=maxlen and (x or not required),f'{key}: กรุณากรอกข้อมูลให้ครบและไม่เกิน {maxlen} ตัวอักษร'); return x

def integer(d,key,lo,hi):
    x=d.get(key); need(type(x) is int and lo<=x<=hi,f'{key}: ตัวเลขไม่ถูกต้อง'); return x

def url_check(x):
    try:
        u=urlsplit(x); return u.scheme in ('http','https') and bool(u.hostname) and not u.username and not u.password and len(x)<=1000 and not any(ch.isspace() for ch in x)
    except ValueError: return False

def init():
    with conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE NOT NULL,name TEXT NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'customer' CHECK(role IN ('customer','seller','admin')),created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS shops(id INTEGER PRIMARY KEY,owner_id INTEGER UNIQUE NOT NULL REFERENCES users(id),name TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('official','partner')),status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY,shop_id INTEGER NOT NULL REFERENCES shops(id),name TEXT NOT NULL,category TEXT NOT NULL,description TEXT NOT NULL,price INTEGER NOT NULL CHECK(price>0),stock INTEGER NOT NULL CHECK(stock>=0),kind TEXT NOT NULL CHECK(kind IN ('ready','preorder')),origin TEXT NOT NULL,eta TEXT NOT NULL,art TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',active INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY,code TEXT UNIQUE NOT NULL,user_id INTEGER NOT NULL REFERENCES users(id),shop_id INTEGER NOT NULL REFERENCES shops(id),kind TEXT NOT NULL,subtotal INTEGER NOT NULL,shipping INTEGER NOT NULL,total INTEGER NOT NULL,payment_method TEXT NOT NULL,payment_status TEXT NOT NULL,status TEXT NOT NULL,recipient TEXT NOT NULL,phone TEXT NOT NULL,address TEXT NOT NULL,tracking TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,group_code TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY,order_id INTEGER NOT NULL REFERENCES orders(id),product_id INTEGER REFERENCES products(id),name TEXT NOT NULL,price INTEGER NOT NULL,qty INTEGER NOT NULL CHECK(qty>0));
        CREATE TABLE IF NOT EXISTS order_events(id INTEGER PRIMARY KEY,order_id INTEGER NOT NULL REFERENCES orders(id),status TEXT NOT NULL,note TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),url TEXT NOT NULL,detail TEXT NOT NULL,qty INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',quote INTEGER,note TEXT NOT NULL DEFAULT '',order_id INTEGER REFERENCES orders(id),created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS returns(id INTEGER PRIMARY KEY,order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),user_id INTEGER NOT NULL REFERENCES users(id),reason TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',note TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor INTEGER REFERENCES users(id),action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_products_shop ON products(shop_id); CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id); CREATE INDEX IF NOT EXISTS idx_orders_shop ON orders(shop_id);
        ''')
        # Rename only exact legacy demo names; retain all user/order IDs and data.
        c.execute("UPDATE shops SET name=? WHERE kind='official' AND name=?", ('แกสั่งฉันส่ง Official','SMART SHOP Official'))
        c.execute("UPDATE users SET name=? WHERE email=? AND role='admin' AND name=?", ('ผู้ดูแล แกสั่งฉันส่ง','admin@smartshop.test','ผู้ดูแล SMART SHOP'))
        # Additive migration: old user, product, order and payment records remain intact.
        for table in ('products','order_items'):
            if 'price_jpy' not in {x[1] for x in c.execute('PRAGMA table_info('+table+')')}:
                c.execute('ALTER TABLE '+table+' ADD COLUMN price_jpy INTEGER CHECK(price_jpy IS NULL OR price_jpy BETWEEN 1 AND 100000000)')
        c.execute('CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        if not c.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
            stamp=now()
            for email,name,role in [('admin@smartshop.test','ผู้ดูแล แกสั่งฉันส่ง','admin'),('seller@smartshop.test','ร้าน Design Lab','seller'),('buyer@smartshop.test','ลูกค้าทดลอง','customer')]:
                c.execute('INSERT INTO users(email,name,password,role,created_at) VALUES(?,?,?,?,?)',(email,name,password_hash(DEMO_PASSWORD),role,stamp))
            c.execute("INSERT INTO shops(owner_id,name,kind,status,created_at) VALUES(1,'แกสั่งฉันส่ง Official','official','approved',?)",(stamp,))
            c.execute("INSERT INTO shops(owner_id,name,kind,status,created_at) VALUES(2,'Design Lab Store','partner','approved',?)",(stamp,))
        if not one(c,"SELECT value FROM app_meta WHERE key='jp_catalog_v13'"):
            migrate_japan_catalog(c)

LEGACY_DEMO=[
  (1,'หูฟังไร้สาย Sound One','อิเล็กทรอนิกส์','หูฟังไร้สายพร้อมกล่องชาร์จ ดีไซน์กะทัดรัด สำหรับการใช้งานประจำวัน',69000,18,'ready','ไทย','2–4 วัน','headphones'),
  (1,'คีย์บอร์ด Mechanical 68','อิเล็กทรอนิกส์','คีย์บอร์ดขนาดกะทัดรัด 68 ปุ่ม เหมาะกับโต๊ะทำงานและการเล่นเกม',129000,20,'preorder','จีน','15–30 วัน','keyboard'),
  (2,'กระเป๋าสะพาย Urban','แฟชั่น','กระเป๋าสะพายทรงมินิมอล ช่องเก็บของหลายช่อง สีดำ',49000,12,'ready','ไทย','2–4 วัน','bag'),
  (1,'โคมไฟ LED Desk','บ้านและไลฟ์สไตล์','โคมไฟตั้งโต๊ะปรับมุมได้ เหมาะกับการอ่านหนังสือและทำงาน',39000,15,'preorder','จีน','15–30 วัน','lamp'),
  (1,'ชุด Arduino Starter Kit','งาน DIY','ชุดอุปกรณ์ทดลองวงจรสำหรับผู้เริ่มต้น พร้อมอุปกรณ์พื้นฐาน',89000,10,'ready','ไทย','2–4 วัน','circuit'),
  (2,'รองเท้า Everyday Sneaker','แฟชั่น','รองเท้าผ้าใบลำลอง ดีไซน์เรียบง่าย เหมาะกับการสวมใส่ทุกวัน',109000,9,'preorder','ญี่ปุ่น','18–35 วัน','shoes'),
  (2,'ขวดน้ำ Sport 750 ml','กีฬาและเดินทาง','ขวดน้ำสำหรับพกพา ความจุ 750 มล. ใช้งานสะดวก',29000,30,'ready','ไทย','2–4 วัน','bottle'),
  (1,'นาฬิกาดิจิทัล Minimal','อิเล็กทรอนิกส์','นาฬิกาดิจิทัลทรงเรียบง่าย สายปรับได้',79000,15,'preorder','จีน','15–30 วัน','watch'),
  (2,'กล่องจัดระเบียบ Desk Box','ของใช้ทั่วไป','กล่องจัดเก็บอุปกรณ์ขนาดเล็กสำหรับโต๊ะทำงาน',19000,25,'ready','ไทย','2–4 วัน','box'),
  (1,'ชุดเครื่องมือ Precision 24','งาน DIY','ชุดไขควงขนาดเล็กพร้อมหัวเปลี่ยน 24 แบบ สำหรับงานประกอบ',45000,15,'preorder','จีน','15–30 วัน','tools'),
  (2,'กระเป๋าเดินทาง Weekender','กีฬาและเดินทาง','กระเป๋าเดินทางน้ำหนักเบา พื้นที่จัดเก็บกว้าง',99000,8,'preorder','เกาหลี','18–35 วัน','travel'),
  (1,'แก้วเก็บอุณหภูมิ 500 ml','บ้านและไลฟ์สไตล์','แก้วสำหรับเครื่องดื่มร้อนและเย็น ดีไซน์สำหรับการพกพา',35000,14,'ready','ไทย','2–4 วัน','cup')]


# Fictional Japanese-themed sample catalog: JPY source amount and independent THB retail price.
# THB is the authoritative payable price; the JPY value is not a live currency conversion.
JAPAN_DEMO=[
(1,'ฟิกเกอร์แมวกวัก Maneki Neko','ของสะสมและอนิเมะ','ฟิกเกอร์แมวกวักสไตล์ญี่ปุ่นสำหรับตกแต่งโต๊ะ รุ่นตัวอย่าง',1800,490,12,'ready','figure'),
(2,'กระเป๋าผ้า Canvas Tokyo','แฟชั่นญี่ปุ่น','กระเป๋าผ้าแคนวาสสไตล์ญี่ปุ่น ช่องเก็บของกว้าง',2600,790,10,'preorder','bag'),
(1,'สมุดโน้ตญี่ปุ่น A5','เครื่องเขียน','สมุดกระดาษสีครีมสำหรับจดบันทึกและวาดภาพ',680,199,24,'ready','notebook'),
(1,'ชุดชาเขียวมัทฉะ 30 g','ขนมและชา','รายการตัวอย่างชาเขียวมัทฉะผงจากญี่ปุ่น ข้อมูลอาหารและการนำเข้ายังไม่ได้ตรวจสอบ',1500,449,15,'preorder','matcha'),
(2,'ชุดปากกาเจล 6 สี','เครื่องเขียน','ปากกาเจลโทนพาสเทลสำหรับงานเขียนและตกแต่งสมุด',980,299,18,'ready','pens'),
(1,'กล่องสุ่ม Mini Collectible','ของสะสมและอนิเมะ','โมเดลตัวการ์ตูนสมมติแบบสุ่ม ของสะสมสำหรับตั้งโชว์',1200,369,20,'preorder','toy'),
(2,'แก้วเซรามิกสไตล์ญี่ปุ่น','บ้านและไลฟ์สไตล์','แก้วเซรามิกทรงกลม ผิวด้าน สีครีม',2200,649,10,'preorder','ceramic'),
(1,'เซ็ตสกินแคร์ Sakura','บิวตี้และดูแลตัวเอง','เซ็ตบรรจุภัณฑ์สกินแคร์สมมติสำหรับแสดงระบบ ไม่ใช่สินค้าเครื่องสำอางที่ผ่านการตรวจสอบ',3200,990,9,'preorder','skincare'),
(2,'ขนมเซมเบ้รวมรส','ขนมและชา','ขนมข้าวอบกรอบตัวอย่าง ข้อมูลส่วนผสมและการนำเข้ายังไม่ได้ตรวจสอบ',880,269,20,'preorder','snack'),
(1,'นาฬิกาดิจิทัล Japan Style','อิเล็กทรอนิกส์','นาฬิกาดิจิทัลสไตล์ญี่ปุ่น รุ่นสมมติ',4500,1390,8,'preorder','watch'),
(2,'กล้องดิจิทัล Retro Mini','อิเล็กทรอนิกส์','กล้องดีไซน์ย้อนยุคขนาดพกพา รุ่นสมมติ',7800,2290,6,'preorder','camera'),
(1,'ถุงเท้าลายซากุระ','แฟชั่นญี่ปุ่น','ถุงเท้าลายดอกไม้สไตล์ญี่ปุ่น สีชมพูอ่อน',600,179,30,'ready','socks')]

def migrate_japan_catalog(c):
    # Archive only exact legacy demo records (stock may have changed due to orders).
    # No deletion, no reuse of IDs, no repricing of a historical order or user-edited product.
    for shop_id,name,category,desc,price,stock,kind,origin,eta,art in LEGACY_DEMO:
        c.execute("UPDATE products SET active=0 WHERE shop_id=? AND name=? AND category=? AND description=? AND price=? AND kind=? AND origin=? AND eta=? AND art=? AND source_url='' AND price_jpy IS NULL",(shop_id,name,category,desc,price,kind,origin,eta,art))
    official=one(c,"SELECT id FROM shops WHERE kind='official' ORDER BY id LIMIT 1")
    partner=one(c,"SELECT id FROM shops WHERE kind='partner' AND status='approved' AND owner_id IN (SELECT id FROM users WHERE email='seller@smartshop.test')")
    if not official: return
    for shop,name,category,desc,jpy,thb,stock,kind,art in JAPAN_DEMO:
        sid=(partner or official)['id'] if shop==2 else official['id']
        c.execute('INSERT INTO products(shop_id,name,category,description,price,price_jpy,stock,kind,origin,eta,art,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(sid,name,category,desc,thb*100,jpy,stock,kind,'ญี่ปุ่น','2–4 วัน' if kind=='ready' else '14–30 วัน',art,now()))
    c.execute("INSERT INTO app_meta(key,value) VALUES('jp_catalog_v13','1')")

def catalog_categories(c):
    return CATEGORIES+[x['category'] for x in rows(c,"SELECT DISTINCT p.category FROM products p JOIN shops s ON s.id=p.shop_id WHERE p.active=1 AND s.status='approved'") if x['category'] not in CATEGORIES]


def audit(c,u,action,detail): c.execute('INSERT INTO audit(actor,action,detail,created_at) VALUES(?,?,?,?)',(u,action,str(detail),now()))
def event(c,oid,status,note=''): c.execute('INSERT INTO order_events(order_id,status,note,created_at) VALUES(?,?,?,?)',(oid,status,note,now()))
def code(prefix): return prefix+'-'+secrets.token_hex(5).upper()
def me_public(u): return {k:u[k] for k in ('id','name','email','role')} if u else None

def product_list(c,where='p.active=1 AND s.status=\'approved\'',args=()):
    result=rows(c,'SELECT p.*,s.name shop_name,s.kind shop_kind FROM products p JOIN shops s ON s.id=p.shop_id WHERE '+where+' ORDER BY p.id DESC',args)
    for p in result:
        p['local_photo']=next(('/photos/'+str(p['id'])+'.'+ext for ext in ('jpg','png','webp') if (PHOTO_DIR/(str(p['id'])+'.'+ext)).is_file()),'')
        p['cached_reference']=('/reference-photos/'+p['art']+'.jpg') if re.fullmatch(r'[a-z]+',p['art']) and (REFERENCE_DIR/(p['art']+'.jpg')).is_file() else ''
    return result

def order_list(c,where='1=1',args=()):
    result=rows(c,'SELECT o.*,s.name shop_name, u.name customer_name FROM orders o JOIN shops s ON s.id=o.shop_id JOIN users u ON u.id=o.user_id WHERE '+where+' ORDER BY o.id DESC',args)
    for o in result:
        o['items']=rows(c,'SELECT product_id,name,price,qty,price_jpy FROM order_items WHERE order_id=? ORDER BY id',(o['id'],))
        o['events']=rows(c,'SELECT status,note,created_at FROM order_events WHERE order_id=? ORDER BY id',(o['id'],))
        o['return_request']=one(c,'SELECT id,status,reason,note FROM returns WHERE order_id=?',(o['id'],))
    return result

def create_order(c,u,shop,kind,items,shipping,method,address,group):
    subtotal=sum(i['price']*i['qty'] for i in items); total=subtotal+shipping
    status='confirmed' if method=='cod' else 'waiting_payment'; pay='cod_pending' if method=='cod' else 'pending'
    oid=c.execute('INSERT INTO orders(code,user_id,shop_id,kind,subtotal,shipping,total,payment_method,payment_status,status,recipient,phone,address,created_at,group_code) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(code('SS'),u,shop,kind,subtotal,shipping,total,method,pay,status,*address,now(),group)).lastrowid
    c.executemany('INSERT INTO order_items(order_id,product_id,name,price,qty,price_jpy) VALUES(?,?,?,?,?,?)',[(oid,i.get('product_id'),i['name'],i['price'],i['qty'],i.get('price_jpy')) for i in items]); event(c,oid,status,'สร้างคำสั่งซื้อ (ระบบทดลอง)'); return oid

def address_from(d):
    recipient=txt(d,'recipient',100); phone=txt(d,'phone',30); need(bool(re.fullmatch(r'[+0-9() -]{7,30}',phone)),'เบอร์โทรศัพท์ไม่ถูกต้อง'); return recipient,phone,txt(d,'address',500)

def checkout_method(d,kind=None):
    method=d.get('method'); need(method in METHODS,'เลือกวิธีชำระเงิน'); need(not(kind=='preorder' and method=='cod'),'สินค้าพรีออเดอร์ต้องชำระก่อน ไม่รองรับเก็บเงินปลายทางในรุ่นทดลอง'); return method

class Handler(BaseHTTPRequestHandler):
    server_version='SmartShopDemo/1.0'
    def log_message(self,fmt,*args): print('[แกสั่งฉันส่ง]',fmt%args,flush=True)
    def respond(self,data,status=200,cookie=None):
        raw=json.dumps(data,ensure_ascii=False).encode('utf-8'); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer');
        if cookie: self.send_header('Set-Cookie',cookie)
        self.end_headers(); self.wfile.write(raw)
    def body(self):
        try:
            size=int(self.headers.get('Content-Length','0')); need(0<=size<=65536,'ข้อมูลมีขนาดใหญ่เกินไป'); result=json.loads(self.rfile.read(size) or b'{}'); need(isinstance(result,dict),'ข้อมูลไม่ถูกต้อง'); return result
        except (ValueError,UnicodeError): raise ApiError('ข้อมูล JSON ไม่ถูกต้อง')
    def user(self,c):
        cookies=SimpleCookie()
        try: cookies.load(self.headers.get('Cookie',''))
        except Exception: return None
        token=cookies.get('smart_session'); return one(c,'SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?',(tokenhash(token.value),int(time.time()))) if token else None
    def require(self,u,role=None):
        need(u,'กรุณาเข้าสู่ระบบ',401); need(not role or u['role'] in role,'คุณไม่มีสิทธิ์ดำเนินการ',403); return u['id']
    def session(self,c,u):
        token=secrets.token_urlsafe(32); c.execute('DELETE FROM sessions WHERE expires<=?',(int(time.time()),)); c.execute('INSERT INTO sessions VALUES(?,?,?)',(tokenhash(token),u['id'],int(time.time())+86400*7)); return 'smart_session='+token+'; Path=/; HttpOnly; SameSite=Strict; Max-Age=604800'
    def do_GET(self): self.handle_request('GET')
    def do_POST(self): self.handle_request('POST')
    def do_PATCH(self): self.handle_request('PATCH')
    def handle_request(self,method):
        try:
            path=urlsplit(self.path).path
            if not path.startswith('/api/'):
                need(method=='GET','ไม่พบหน้า',404)
                files={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
                photo=re.fullmatch(r'/photos/([0-9]+\.(?:jpg|png|webp))',path)
                ref=re.fullmatch(r'/reference-photos/([a-z]+\.jpg)',path)
                if photo or ref:
                    f=(PHOTO_DIR if photo else REFERENCE_DIR)/(photo or ref).group(1)
                    need(f.is_file(),'ไม่พบรูปภาพ',404)
                    need(f.stat().st_size<=20*1024*1024,'รูปภาพใหญ่เกินไป',413)
                    mime={'jpg':'image/jpeg','png':'image/png','webp':'image/webp'}[f.suffix[1:]]; raw=f.read_bytes()
                else:
                    if path not in files: raise ApiError('ไม่พบหน้า',404)
                    file,mime=files[path]; raw=(PUBLIC/file).read_bytes()
                self.send_response(200); self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(raw))); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://upload.wikimedia.org; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"); self.send_header('Cache-Control','no-cache'); self.end_headers(); self.wfile.write(raw); return
            if method!='GET':
                need(self.headers.get('X-Smart-Shop')=='1','คำขอไม่ถูกต้อง',403)
                origin=self.headers.get('Origin'); host=self.headers.get("Host", ""); allowed={f'http://{host}',f'https://{host}'}; need(not origin or origin in allowed,'ไม่อนุญาตคำขอข้ามเว็บไซต์',403)
            with conn() as c:
                u=self.user(c); d=self.body() if method!='GET' else {}; data,cookie=self.route(c,u,method,path,d)
            self.respond(data,cookie=cookie)
        except ApiError as e: self.respond({'error':e.message},e.status)
        except sqlite3.IntegrityError as e: self.respond({'error':'ข้อมูลซ้ำหรือไม่สอดคล้องกับระบบ'},409)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e: print(type(e).__name__,str(e),flush=True); self.respond({'error':'เกิดข้อผิดพลาดในระบบทดลอง'},500)
    def route(self,c,u,m,p,d):
        def ok(x=None): return (x if x is not None else {'ok':True}),None
        if m=='GET' and p=='/api/bootstrap': return ok({'user':me_public(u),'products':product_list(c),'categories':catalog_categories(c),'shop':one(c,'SELECT * FROM shops WHERE owner_id=?',(u['id'],)) if u else None})
        if m=='POST' and p=='/api/register':
            name=txt(d,'name',100); email=txt(d,'email',254).lower(); password=txt(d,'password',128); need(bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email)),'อีเมลไม่ถูกต้อง'); need(len(password)>=8,'รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร'); need(not one(c,'SELECT id FROM users WHERE email=?',(email,)),'อีเมลนี้ถูกใช้งานแล้ว',409)
            uid=c.execute('INSERT INTO users(email,name,password,created_at) VALUES(?,?,?,?)',(email,name,password_hash(password),now())).lastrowid; new=one(c,'SELECT * FROM users WHERE id=?',(uid,)); return {'user':me_public(new)},self.session(c,new)
        if m=='POST' and p=='/api/login':
            email=txt(d,'email',254).lower(); password=txt(d,'password',128); found=one(c,'SELECT * FROM users WHERE email=?',(email,)); need(found and verify(password,found['password']),'อีเมลหรือรหัสผ่านไม่ถูกต้อง',401); return {'user':me_public(found)},self.session(c,found)
        if m=='POST' and p=='/api/logout':
            cookies=SimpleCookie(self.headers.get('Cookie','')); t=cookies.get('smart_session');
            if t: c.execute('DELETE FROM sessions WHERE token=?',(tokenhash(t.value),))
            return {'ok':True},'smart_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'
        if m=='POST' and p=='/api/checkout':
            uid=self.require(u); address=address_from(d); method=checkout_method(d); items=d.get('items'); need(isinstance(items,list) and 1<=len(items)<=50,'ตะกร้าสินค้าไม่ถูกต้อง'); counts=defaultdict(int)
            for item in items:
                need(isinstance(item,dict),'รายการสินค้าไม่ถูกต้อง'); pid=integer(item,'id',1,2**31-1); counts[pid]+=integer(item,'qty',1,99); need(counts[pid]<=99,'จำนวนสินค้ามากเกินไป')
            c.execute('BEGIN IMMEDIATE'); grouped=defaultdict(list)
            for pid,qty in counts.items():
                product=one(c,'SELECT p.*,s.status shop_status FROM products p JOIN shops s ON s.id=p.shop_id WHERE p.id=?',(pid,)); need(product and product['active'] and product['shop_status']=='approved','สินค้าบางรายการไม่พร้อมขาย'); need(product['stock']>=qty,'จำนวนคงเหลือไม่พอ: '+product['name'],409); checkout_method(d,product['kind']);
                cur=c.execute('UPDATE products SET stock=stock-? WHERE id=? AND stock>=?',(qty,pid,qty)); need(cur.rowcount==1,'สินค้าคงเหลือไม่พอ',409); grouped[(product['shop_id'],product['kind'])].append({'product_id':pid,'name':product['name'],'price':product['price'],'price_jpy':product['price_jpy'],'qty':qty})
            group=code('GR'); ids=[create_order(c,uid,shop,kind,its,4000 if kind=='ready' else 8000,method,address,group) for (shop,kind),its in grouped.items()]; audit(c,uid,'checkout',group); return ok({'ids':ids,'group':group})
        if m=='GET' and p=='/api/orders': return ok(order_list(c,'o.user_id=?',(self.require(u),)))
        if m=='POST' and re.fullmatch(r'/api/orders/\d+/(pay|cancel|return|complete)',p):
            uid=self.require(u); oid=int(p.split('/')[3]); action=p.split('/')[-1]; c.execute('BEGIN IMMEDIATE'); o=one(c,'SELECT * FROM orders WHERE id=? AND user_id=?',(oid,uid)); need(o,'ไม่พบคำสั่งซื้อ',404)
            if action=='pay':
                need(o['status']=='waiting_payment' and o['payment_status']=='pending','ไม่สามารถชำระรายการนี้ได้',409); c.execute("UPDATE orders SET status='confirmed',payment_status='paid_demo' WHERE id=?",(oid,)); event(c,oid,'confirmed','ชำระเงินจำลองสำเร็จ ไม่มีการรับเงินจริง')
            elif action=='cancel':
                need(o['status']=='waiting_payment' or (o['status']=='confirmed' and o['payment_status']=='cod_pending'),'ยกเลิกไม่ได้ในสถานะนี้ กรุณาติดต่อร้าน'); c.execute("UPDATE orders SET status='cancelled',payment_status='cancelled' WHERE id=?",(oid,));
                for item in rows(c,'SELECT product_id,qty FROM order_items WHERE order_id=?',(oid,)):
                    if item['product_id']: c.execute('UPDATE products SET stock=stock+? WHERE id=?',(item['qty'],item['product_id']))
                event(c,oid,'cancelled','ลูกค้ายกเลิกก่อนดำเนินการ')
            elif action=='complete':
                need(o['status']=='delivered','ยังไม่ได้รับสินค้า'); c.execute("UPDATE orders SET status='completed' WHERE id=?",(oid,)); event(c,oid,'completed','ลูกค้ายืนยันรับสินค้า')
            else:
                need(o['status'] in ('delivered','completed') and o['payment_status'] in ('paid_demo','cod_collected'),'ขอคืนสินค้าได้หลังรับสินค้าและชำระเงิน'); reason=txt(d,'reason',500); need(not one(c,'SELECT id FROM returns WHERE order_id=?',(oid,)),'ส่งคำขอคืนสินค้าแล้ว',409); c.execute('INSERT INTO returns(order_id,user_id,reason,created_at) VALUES(?,?,?,?)',(oid,uid,reason,now()))
            audit(c,uid,'order_'+action,oid); return ok()
        if m=='GET' and p=='/api/requests': return ok(rows(c,'SELECT * FROM requests WHERE user_id=? ORDER BY id DESC',(self.require(u),)))
        if m=='POST' and p=='/api/requests':
            uid=self.require(u); url=txt(d,'url',1000); need(url_check(url),'กรุณาใช้ลิงก์สินค้า http:// หรือ https:// ที่ถูกต้อง'); qty=integer(d,'qty',1,99); detail=txt(d,'detail',1000); rid=c.execute('INSERT INTO requests(user_id,url,detail,qty,created_at) VALUES(?,?,?,?,?)',(uid,url,detail,qty,now())).lastrowid; audit(c,uid,'request_create',rid); return ok({'id':rid})
        if m=='POST' and re.fullmatch(r'/api/requests/\d+/accept',p):
            uid=self.require(u); rid=int(p.split('/')[3]); address=address_from(d); method=checkout_method(d,'preorder'); c.execute('BEGIN IMMEDIATE'); req=one(c,'SELECT * FROM requests WHERE id=? AND user_id=?',(rid,uid)); need(req and req['status']=='quoted','ไม่พบใบเสนอราคาที่พร้อมยืนยัน',409); shop=one(c,"SELECT id FROM shops WHERE kind='official' AND status='approved'"); need(shop,'ร้านค้าหลักไม่พร้อมให้บริการ'); oid=create_order(c,uid,shop['id'],'preorder',[{'name':'พรีออเดอร์จากลิงก์ #'+str(rid)+' (รวม '+str(req['qty'])+' ชิ้น)','price':req['quote'],'qty':1}],0,method,address,code('GR')); c.execute("UPDATE requests SET status='accepted',order_id=? WHERE id=?",(oid,rid)); audit(c,uid,'quote_accept',rid); return ok({'id':oid})
        if m=='POST' and p=='/api/shops/apply':
            uid=self.require(u); need(u['role']!='admin','บัญชีผู้ดูแลมีร้านหลักแล้ว'); name=txt(d,'name',100); need(not one(c,'SELECT id FROM shops WHERE owner_id=?',(uid,)),'คุณมีร้านค้าหรือคำขอแล้ว',409); c.execute("INSERT INTO shops(owner_id,name,kind,status,created_at) VALUES(?,?,'partner','pending',?)",(uid,name,now())); audit(c,uid,'shop_apply',name); return ok()
        if m=='GET' and p=='/api/seller':
            uid=self.require(u,('seller','admin')); shop=one(c,'SELECT * FROM shops WHERE owner_id=? AND status=\'approved\'',(uid,)); need(shop,'ยังไม่มีร้านค้าที่ได้รับอนุมัติ',403); return ok({'shop':shop,'products':product_list(c,'p.shop_id=?',(shop['id'],)),'orders':order_list(c,'o.shop_id=?',(shop['id'],))})
        if (m=='POST' and p=='/api/seller/products') or (m=='PATCH' and re.fullmatch(r'/api/seller/products/\d+',p)):
            uid=self.require(u,('seller','admin')); shop=one(c,"SELECT * FROM shops WHERE owner_id=? AND status='approved'",(uid,)); need(shop,'ยังไม่มีร้านค้าที่ได้รับอนุมัติ',403); name=txt(d,'name',150); category=txt(d,'category',100); need(category in CATEGORIES+LEGACY_CATEGORIES,'เลือกหมวดหมู่สินค้า'); description=txt(d,'description',2000); price=integer(d,'price',1,100000000); stock=integer(d,'stock',0,100000); kind=d.get('kind'); need(kind in FLOWS,'เลือกประเภทสินค้า'); origin=txt(d,'origin',100); eta=txt(d,'eta',100); source=txt(d,'source_url',1000,False); need(not source or url_check(source),'ลิงก์ต้นทางไม่ถูกต้อง'); active=integer(d,'active',0,1); art=txt(d,'art',30,False) or 'box'; need(art in ['headphones','keyboard','bag','lamp','circuit','shoes','bottle','watch','box','tools','travel','cup','figure','notebook','matcha','pens','toy','ceramic','skincare','snack','camera','socks'],'รูปแบบภาพไม่ถูกต้อง')
            jpy=d.get('price_jpy')
            if 'price_jpy' not in d and m=='PATCH':
                old=one(c,'SELECT price_jpy FROM products WHERE id=? AND shop_id=?',(int(p.split('/')[-1]),shop['id'])); jpy=old['price_jpy'] if old else None
            need(jpy is None or (type(jpy) is int and 1<=jpy<=100000000),'ราคาเยนต้องเป็นจำนวนเต็มบวกหรือเว้นว่าง')
            vals=(name,category,description,price,stock,kind,origin,eta,art,source,active,jpy)
            if m=='POST': pid=c.execute('INSERT INTO products(shop_id,name,category,description,price,stock,kind,origin,eta,art,source_url,active,price_jpy,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(shop['id'],*vals,now())).lastrowid
            else:
                pid=int(p.split('/')[-1]); cur=c.execute('UPDATE products SET name=?,category=?,description=?,price=?,stock=?,kind=?,origin=?,eta=?,art=?,source_url=?,active=?,price_jpy=? WHERE id=? AND shop_id=?',(*vals,pid,shop['id'])); need(cur.rowcount==1,'ไม่พบสินค้าของร้านคุณ',404)
            audit(c,uid,'product_save',pid); return ok({'id':pid})
        if m=='POST' and re.fullmatch(r'/api/(seller|admin)/orders/\d+/advance',p):
            role=p.split('/')[2]; uid=self.require(u,('admin',) if role=='admin' else ('seller','admin')); oid=int(p.split('/')[4]); c.execute('BEGIN IMMEDIATE'); o=one(c,'SELECT o.*,s.owner_id FROM orders o JOIN shops s ON s.id=o.shop_id WHERE o.id=?',(oid,)); need(o and (role=='admin' or o['owner_id']==uid),'ไม่พบคำสั่งซื้อ',404); flow=FLOWS[o['kind']]; need(o['status'] in flow[:-1] and o['status']!='delivered','ไม่สามารถเปลี่ยนสถานะได้',409); need(o['payment_status'] in ('paid_demo','cod_pending','cod_collected'),'ยังไม่ได้ชำระเงิน'); nxt=flow[flow.index(o['status'])+1]; tracking=txt(d,'tracking',100,False); need(nxt!='shipped' or tracking,'กรุณาระบุเลขพัสดุ'); pay='cod_collected' if nxt=='delivered' and o['payment_status']=='cod_pending' else o['payment_status']; c.execute('UPDATE orders SET status=?,payment_status=?,tracking=? WHERE id=?',(nxt,pay,tracking or o['tracking'],oid)); event(c,oid,nxt,'อัปเดตโดยผู้ดูแล/ผู้ขาย (ทดลอง)'); audit(c,uid,'order_advance',oid); return ok()
        if m=='GET' and p=='/api/admin':
            self.require(u,('admin',)); return ok({'shops':rows(c,'SELECT s.*,u.email owner_email FROM shops s JOIN users u ON u.id=s.owner_id ORDER BY s.id DESC'),'products':product_list(c,'1=1'),'orders':order_list(c),'requests':rows(c,'SELECT r.*,u.name customer_name FROM requests r JOIN users u ON u.id=r.user_id ORDER BY r.id DESC'),'returns':rows(c,'SELECT r.*,o.code order_code,o.total FROM returns r JOIN orders o ON o.id=r.order_id ORDER BY r.id DESC'),'audit':rows(c,'SELECT a.*,u.name actor_name FROM audit a LEFT JOIN users u ON u.id=a.actor ORDER BY a.id DESC LIMIT 40')})
        if m=='POST' and re.fullmatch(r'/api/admin/shops/\d+/approve',p):
            uid=self.require(u,('admin',)); sid=int(p.split('/')[4]); s=one(c,'SELECT * FROM shops WHERE id=?',(sid,)); need(s and s['status']=='pending','ไม่พบคำขอเปิดร้าน',409); c.execute("UPDATE shops SET status='approved' WHERE id=?",(sid,)); c.execute("UPDATE users SET role='seller' WHERE id=? AND role='customer'",(s['owner_id'],)); audit(c,uid,'shop_approve',sid); return ok()
        if m=='POST' and re.fullmatch(r'/api/admin/requests/\d+/quote',p):
            uid=self.require(u,('admin',)); rid=int(p.split('/')[4]); quote=integer(d,'quote',1,100000000); note=txt(d,'note',1000); cur=c.execute("UPDATE requests SET status='quoted',quote=?,note=? WHERE id=? AND status IN ('pending','quoted')",(quote,note,rid)); need(cur.rowcount==1,'ไม่สามารถเสนอราคารายการนี้ได้',409); audit(c,uid,'quote_create',rid); return ok()
        if m=='POST' and re.fullmatch(r'/api/admin/returns/\d+/resolve',p):
            uid=self.require(u,('admin',)); rid=int(p.split('/')[4]); decision=d.get('decision'); need(decision in ('approved','rejected'),'เลือกผลการตรวจสอบ'); note=txt(d,'note',1000); c.execute('BEGIN IMMEDIATE'); r=one(c,"SELECT * FROM returns WHERE id=? AND status='pending'",(rid,)); need(r,'ไม่พบคำขอคืนสินค้าที่รอดำเนินการ',409); c.execute('UPDATE returns SET status=?,note=? WHERE id=?',(decision,note,rid));
            if decision=='approved': c.execute("UPDATE orders SET status='refunded',payment_status='refunded_demo' WHERE id=?",(r['order_id'],)); event(c,r['order_id'],'refunded','คืนเงินจำลอง ไม่มีธุรกรรมจริง')
            audit(c,uid,'return_'+decision,rid); return ok()
        raise ApiError('ไม่พบเส้นทาง API',404)

def main():
    init(); server=ThreadingHTTPServer((HOST,PORT),Handler); url=f'http://{"127.0.0.1" if HOST=="0.0.0.0" else HOST}:{PORT}'
    print('\nแกสั่งฉันส่ง — LOCAL DEMO ONLY\n'+url+'\nกด Ctrl+C เพื่อปิดระบบ\n',flush=True)
    if '--no-browser' not in __import__('sys').argv and 'PORT' not in os.environ and 'RENDER' not in os.environ: threading.Timer(0.8,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: print('\nปิดระบบแล้ว')
    finally: server.server_close()
if __name__=='__main__': main()
