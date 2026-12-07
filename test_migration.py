"""Upgrade test, isolated DB. Usage: python test_migration.py /path/to/V1.2.zip"""
import os, sys, tempfile, zipfile, importlib.util
from pathlib import Path

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

def run(previous_zip):
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td); os.environ['SMART_SHOP_DB']=str(folder/'migration.sqlite3')
        # The old server is read from the user's trusted previous release ZIP; don't extract arbitrary files.
        with zipfile.ZipFile(previous_zip) as z:
            oldfile=folder/'old_server.py'; oldfile.write_bytes(z.read('smart-shop/server.py'))
        old=load('old_server',oldfile);old.init()
        with old.conn() as c:
            before=old.product_list(c);assert len(before)==12
            item=next(p for p in before if p['kind']=='ready' and p['shop_id']==1)
            oid=old.create_order(c,3,1,'ready',[{'product_id':item['id'],'name':item['name'],'price':item['price'],'qty':1}],4000,'promptpay',('Test','0800000000','Test address'),'MIGRATION-TEST')
            c.execute('UPDATE products SET stock=stock-1 WHERE id=?',(item['id'],))
            edited=next(p for p in before if p['id']!=item['id']);c.execute('UPDATE products SET price=price+100,description=? WHERE id=?',('CUSTOM EDIT',edited['id']))
            oldorder=old.one(c,'SELECT * FROM orders WHERE id=?',(oid,)); oldusers=old.rows(c,'SELECT * FROM users ORDER BY id')
        new=load('new_server',Path(__file__).resolve().parent/'server.py');new.init();new.init()
        with new.conn() as c:
            after=new.product_list(c); assert len(after)==13, len(after)
            assert sum(p['origin']=='ญี่ปุ่น' and p['price_jpy'] is not None for p in after)==12
            assert new.rows(c,'SELECT * FROM users ORDER BY id')==oldusers
            assert new.one(c,'SELECT * FROM orders WHERE id=?',(oid,))==oldorder
            snap=new.one(c,'SELECT * FROM order_items WHERE order_id=?',(oid,)); assert snap['name']==item['name'] and snap['price']==item['price'] and snap['price_jpy'] is None
            archived=new.one(c,'SELECT * FROM products WHERE id=?',(item['id'],));assert archived['active']==0 and archived['stock']==item['stock']-1
            preserved=new.one(c,'SELECT * FROM products WHERE id=?',(edited['id'],));assert preserved['description']=='CUSTOM EDIT' and preserved['price']==edited['price']+100 and preserved['active']==1
            assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
            assert c.execute('SELECT COUNT(*) FROM products').fetchone()[0]==24
        print('PASS V1.2 -> V1.3: users, historical orders, IDs, stock, custom edits, old demo archival, 12 new products, idempotency, foreign keys')
if __name__=='__main__':run(sys.argv[1])
