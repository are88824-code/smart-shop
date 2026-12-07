const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const root=__dirname;
const source=fs.readFileSync(root+'/public/app.js','utf8');
const html=fs.readFileSync(root+'/public/index.html','utf8');
const callbacks={};const nodes={};
const mk=()=>({textContent:'',innerHTML:'',className:'',dataset:{},classList:{toggle(){}},setAttribute(){},removeAttribute(){},focus(){},value:'',hidden:false,open:false,close(){this.open=false},showModal(){this.open=true}});
const $=s=>nodes[s]??=(mk());
const document={querySelector:$,querySelectorAll:()=>[],addEventListener:(name,fn)=>callbacks[name]=fn};
const product={id:1,shop_id:1,shop_kind:'official',shop_name:'แกสั่งฉันส่ง Official',name:'Test product',category:'งาน DIY',description:'demo',origin:'ไทย',eta:'2–4 วัน',price:10000,stock:10,art:'box',kind:'ready',source_url:'',active:1};
const shop={id:1,name:'แกสั่งฉันส่ง Official',kind:'official',status:'approved'};
const boot={products:[product,{...product,id:2,kind:'preorder'}],categories:['อิเล็กทรอนิกส์','แฟชั่น','บ้านและไลฟ์สไตล์','งาน DIY','กีฬาและเดินทาง','ของใช้ทั่วไป'],shop:null,user:null};
let user=null;const store={'smart-shop-cart':'{"1":2}'};
const fetch=async(url,options)=>({ok:true,json:async()=>url==='/api/bootstrap'?{...boot,user,shop:user?shop:null}:url==='/api/requests'?[]:url==='/api/orders'?[]:url==='/api/seller'?{shop,orders:[],products:boot.products}:url==='/api/admin'?{shops:[shop],orders:[],products:boot.products,requests:[],returns:[],audit:[]}:({})});
const sandbox={document,localStorage:{getItem:k=>store[k],setItem:(k,v)=>store[k]=v},window:{scrollTo(){}},fetch,URL,console,setTimeout:()=>0,clearTimeout(){},FormData:class{}};
// Remove only automatic bootstrap, run same functions explicitly and await completion.
const context=vm.createContext(sandbox);vm.runInContext(source.replace(/\(async\(\)=>\{try\{await refresh\(\);await render\(\);\}catch\(e\)\{main.innerHTML=pageError\(e\);\}\}\)\(\);\s*$/,''),context);
const run=s=>vm.runInContext(s,context);
(async()=>{
 assert(html.includes('แกสั่ง<span class="orange">ฉันส่ง</span>'));assert(html.includes('id="mobile-cart-count"'));assert(!html.includes('SMART<span'));
 await run('refresh()');await run('render()');assert($('#main').innerHTML.includes('quick-request'));assert.equal($('#cart-count').textContent,2);assert.equal($('#mobile-cart-count').textContent,2);
 $('#quick-url').value='https://example.com/product?a=1&b=2';await callbacks.submit({target:{id:'quick-request'},preventDefault(){}});assert.equal(run('state.page'),'request');assert.equal(run('state.draftUrl'),'https://example.com/product?a=1&b=2');
 user={name:'ลูกค้าทดลอง',role:'customer',email:'buyer@smartshop.test'};await run('logIn('+JSON.stringify(user)+')');assert($('#main').innerHTML.includes('value="https://example.com/product?a=1&amp;b=2"'));
 await run("go('shop')");assert($('#main').innerHTML.includes('Test product'));assert($('#main').innerHTML.includes('ล้างตัวกรอง'));run('add(1)');assert.equal($('#cart-count').textContent,3);assert.equal($('#mobile-cart-count').textContent,3);await run("go('cart')");assert($('#main').innerHTML.includes('สรุปคำสั่งซื้อ'));await run("go('checkout')");assert($('#main').innerHTML.includes('ชำระเงิน'));
 user={name:'ผู้ดูแล แกสั่งฉันส่ง',role:'admin',email:'admin@smartshop.test'};await run('refresh()');await run("go('admin')");assert($('#main').innerHTML.includes('dashboard-nav'));assert($('#main').innerHTML.includes('จัดการแพลตฟอร์ม'));await run("go('seller')");assert($('#main').innerHTML.includes('dashboard-nav'));assert($('#main').innerHTML.includes('จัดการร้านค้า'));assert.equal(run("state.user.role"),'admin');
 $('#quick-url').value='ftp://example.com/x';await callbacks.submit({target:{id:'quick-request'},preventDefault(){}});assert.equal(run('state.page'),'seller');assert($('#toast').textContent.includes('ลิงก์'));
 console.log('PASS: brand markup, mobile cart, legacy cart, quick-link draft across login, invalid link rejection, catalog, cart, checkout, seller/admin dashboard (Node VM with mocked DOM/API)');
})().catch(e=>{console.error(e);process.exitCode=1});
