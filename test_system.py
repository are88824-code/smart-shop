"""Integration tests; starts isolated local server and temporary DB. Run: python test_system.py."""
import json, subprocess, sys, os, time, tempfile, socket, urllib.request, urllib.error, http.cookiejar
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def run():
    with tempfile.TemporaryDirectory() as tmp:
        s=socket.socket(); s.bind(('127.0.0.1',0)); port=s.getsockname()[1]; s.close()
        base=f'http://127.0.0.1:{port}'; env={**os.environ,'SMART_SHOP_PORT':str(port),'SMART_SHOP_DB':str(Path(tmp)/'test.db')}
        with open(Path(tmp)/'server.log','w+',encoding='utf-8') as log:
            server=subprocess.Popen([sys.executable,str(ROOT/'server.py'),'--no-browser'],env=env,stdout=log,stderr=log)
            try:
                for _ in range(100):
                    try: urllib.request.urlopen(base+'/api/bootstrap',timeout=1).close(); break
                    except OSError: time.sleep(.1)
                else: raise RuntimeError('Server startup failed')
                class Client:
                    def __init__(self): self.o=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                    def call(self,path,data=None,method=None,status=200):
                        r=urllib.request.Request(base+path,data=None if data is None else json.dumps(data).encode(),method=method or ('GET' if data is None else 'POST'),headers={'Content-Type':'application/json','X-Smart-Shop':'1'})
                        try: res=self.o.open(r,timeout=10)
                        except urllib.error.HTTPError as e: res=e
                        payload=json.loads(res.read()); assert res.code==status,(path,res.code,payload); return payload
                    def login(self,role): return self.call('/api/login',{'email':role+'@smartshop.test','password':'Demo12345!'})
                guest=Client(); buyer=Client(); seller=Client(); admin=Client(); new=Client();
                boot=guest.call('/api/bootstrap'); assert len(boot['products'])==12 and boot['user'] is None; assert all(p['origin']=='ญี่ปุ่น' and type(p['price_jpy']) is int and p['price_jpy']>0 for p in boot['products'])
                guest.call('/api/orders',status=401); buyer.login('buyer'); seller.login('seller'); admin.login('admin');
                buyer.call('/api/admin',status=403); seller.call('/api/admin',status=403); buyer.call('/api/seller',status=403); print('PASS 01 catalog, login and role access')
                addr={'recipient':'Test User','phone':'0800000000','address':'Example test address'}
                p1=next(p for p in boot['products'] if p['shop_id']==1 and p['kind']=='ready'); p2=next(p for p in boot['products'] if p['shop_id']==2 and p['kind']=='preorder');
                buyer.call('/api/checkout',{**addr,'method':'cod','items':[{'id':p2['id'],'qty':1}]},status=400)
                buyer.call('/api/checkout',{**addr,'method':'card','items':[{'id':p1['id'],'qty':1},{'id':p2['id'],'qty':99}]},status=409)
                assert next(p for p in guest.call('/api/bootstrap')['products'] if p['id']==p1['id'])['stock']==p1['stock']
                r=buyer.call('/api/checkout',{**addr,'method':'promptpay','items':[{'id':p1['id'],'qty':1,'price':1},{'id':p2['id'],'qty':2}]}); assert len(r['ids'])==2
                orders=buyer.call('/api/orders'); first=next(o for o in orders if o['shop_id']==1); second=next(o for o in orders if o['shop_id']==2); assert first['subtotal']==p1['price'] and second['subtotal']==p2['price']*2 and first['group_code']==second['group_code']; assert first['items'][0]['price_jpy']==p1['price_jpy'] and second['items'][0]['price_jpy']==p2['price_jpy']; print('PASS 02 atomic stock, server THB, JPY snapshot, order split, COD rule')
                seller.call(f"/api/seller/orders/{first['id']}/advance",{},status=404); seller.call(f"/api/orders/{first['id']}/pay",{},status=404); assert len(seller.call('/api/seller')['orders'])==1
                buyer.call(f"/api/orders/{first['id']}/pay",{}); buyer.call(f"/api/orders/{first['id']}/pay",{},status=409); admin.call(f"/api/admin/orders/{first['id']}/advance",{}); admin.call(f"/api/admin/orders/{first['id']}/advance",{},status=400); admin.call(f"/api/admin/orders/{first['id']}/advance",{'tracking':'DEMO-0001'}); admin.call(f"/api/admin/orders/{first['id']}/advance",{}); buyer.call(f"/api/orders/{first['id']}/complete",{}); print('PASS 03 ownership, payment duplicate protection, shipping, completion')
                buyer.call(f"/api/orders/{second['id']}/cancel",{}); assert next(p for p in guest.call('/api/bootstrap')['products'] if p['id']==p2['id'])['stock']==p2['stock']; print('PASS 04 cancellation restores stock')
                buyer.call(f"/api/orders/{first['id']}/return",{'reason':'test return'}); ret=admin.call('/api/admin')['returns'][0]; admin.call(f"/api/admin/returns/{ret['id']}/resolve",{'decision':'approved','note':'demo refund'}); assert next(o for o in buyer.call('/api/orders') if o['id']==first['id'])['status']=='refunded'; print('PASS 05 return and simulated refund')
                buyer.call('/api/requests',{'url':'javascript:alert(1)','detail':'test','qty':1},status=400); rid=buyer.call('/api/requests',{'url':'https://example.com/product/1','detail':'black, size M','qty':2})['id']; admin.call(f'/api/admin/requests/{rid}/quote',{'quote':130000,'note':'All-in test quote'}); assert buyer.call('/api/requests')[0]['quote']==130000; oid=buyer.call(f'/api/requests/{rid}/accept',{**addr,'method':'transfer'})['id']; buyer.call(f'/api/requests/{rid}/accept',{**addr,'method':'transfer'},status=409); buyer.call(f'/api/orders/{oid}/pay',{}); 
                for n in ['purchased','origin_shipping','international_shipping','customs','thai_warehouse','shipped','delivered']:
                    admin.call(f'/api/admin/orders/{oid}/advance',{'tracking':'DEMO-IMPORT' if n=='shipped' else ''}); assert next(o for o in buyer.call('/api/orders') if o['id']==oid)['status']==n
                buyer.call(f'/api/orders/{oid}/complete',{}); print('PASS 06 supplier link request, quote, acceptance, full preorder tracking')
                r=new.call('/api/register',{'email':'new@example.test','name':'New seller','password':'testpass123'}); assert r['user']['role']=='customer'; new.call('/api/shops/apply',{'name':'New shop'}); sid=next(s['id'] for s in admin.call('/api/admin')['shops'] if s['name']=='New shop'); admin.call(f'/api/admin/shops/{sid}/approve',{}); assert new.call('/api/bootstrap')['user']['role']=='seller'; d={'name':'Test item','category':boot['categories'][0],'description':'Test description','price':10000,'price_jpy':350,'stock':3,'kind':'ready','origin':'ไทย','eta':'2–4 วัน','art':'box','source_url':'','active':1}; new.call('/api/seller/products',{**d,'price_jpy':-1},status=400); pid=new.call('/api/seller/products',d)['id']; new.call(f'/api/seller/products/{p1["id"]}',d,method='PATCH',status=404); new.call(f'/api/seller/products/{pid}',{**d,'stock':2,'price_jpy':400},method='PATCH'); edited=next(p for p in guest.call('/api/bootstrap')['products'] if p['id']==pid); assert edited['stock']==2 and edited['price_jpy']==400; print('PASS 07 registration, seller approval, product management and cross-shop isolation')
                r=buyer.call('/api/checkout',{**addr,'method':'cod','items':[{'id':pid,'qty':1}]}); oid=r['ids'][0]; new.call(f'/api/seller/orders/{oid}/advance',{}); new.call(f'/api/seller/orders/{oid}/advance',{'tracking':'COD-DEMO'}); new.call(f'/api/seller/orders/{oid}/advance',{}); assert next(o for o in buyer.call('/api/orders') if o['id']==oid)['payment_status']=='cod_collected'; print('PASS 08 COD flow')
                buyer.call('/api/logout',{}); buyer.call('/api/orders',status=401); print('PASS 09 logout'); print('ALL 9 INTEGRATION GROUPS PASSED')
            except Exception:
                log.seek(0); print(log.read()); raise
            finally: server.terminate(); server.wait(timeout=5)
if __name__=='__main__': run()
