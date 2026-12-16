import os,re,json,time,hashlib,threading,datetime,sqlite3,pathlib,requests,__main__
_M={};_L=threading.Lock();_PX_CACHE={"t":0.0,"b":None,"a":None,"s":""}
_K=("حصيلة اليوم","حصيلة الأسبوع","حصيلة الشهر","حصيلة الصفقات","التقرير اليومي","التقرير الأسبوعي","التقرير الشهري","DAILY REPORT","WEEKLY REPORT","MONTHLY REPORT")

def _mkt_closed(now_utc=None):
 now_utc=now_utc or datetime.datetime.now(datetime.timezone.utc)
 wd=now_utc.weekday();hm=now_utc.hour*60+now_utc.minute;md=(now_utc.month,now_utc.day)
 if md in ((12,25),(1,1)): return True,f"عطلة رسمية عالمية ({now_utc:%m-%d})"
 is_sum=4<=now_utc.month<=10
 fc=(20*60+30) if is_sum else (21*60+30)
 so=(22*60+15) if is_sum else (23*60+15)
 if wd==5: return True,"عطلة نهاية الأسبوع (السبت)"
 if wd==4 and hm>=fc: return True,"إغلاق السوق الأسبوعي (الجمعة)"
 if wd==6 and hm<so: return True,"عطلة نهاية الأسبوع (الأحد قبل الافتتاح)"
 rs=(20*60+55) if is_sum else (21*60+55)
 re_=(22*60+10) if is_sum else (23*60+10)
 if False: return True,"فترة التدوير اليومي (Rollover)"
 return False,""

_SPOT_POOL=None
def _get_spot_pool():
 global _SPOT_POOL
 if _SPOT_POOL is None:
  from requests.adapters import HTTPAdapter
  s=requests.Session();s.trust_env=False
  ad=HTTPAdapter(pool_connections=4,pool_maxsize=8)
  s.mount("http://",ad);s.mount("https://",ad)
  s.headers.update({"User-Agent":"Mozilla/5.0"})
  _SPOT_POOL=s
 return _SPOT_POOL

def _direct_spot_bid_ask():
 nw=time.time()
 if _PX_CACHE["b"] is not None and (nw-_PX_CACHE["t"])<8.0:
  return _PX_CACHE["b"],_PX_CACHE["a"],_PX_CACHE["s"]
 s=_get_spot_pool()
 try:
  r=s.get("https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",timeout=4).json()
  p=r[0]["spreadProfilePrices"][0]
  b=round(float(p["bid"]),2);a=round(float(p["ask"]),2)
  if 1500<b<10000:
   _PX_CACHE.update({"t":nw,"b":b,"a":a,"s":"Swissquote Spot"})
   return b,a,"Swissquote Spot"
 except Exception: pass
 try:
  r=s.get("https://api.gold-api.com/price/XAU",timeout=4).json()
  b=round(float(r["price"]),2)
  if 1500<b<10000:
   _PX_CACHE.update({"t":nw,"b":b,"a":round(b+0.35,2),"s":"Gold-API"})
   return b,round(b+0.35,2),"Gold-API"
 except Exception: pass
 return _PX_CACHE["b"],_PX_CACHE["a"],_PX_CACHE["s"]

def _fix_closed_ui(txt):
 if not isinstance(txt,str) or not txt: return txt
 cl,rsn=_mkt_closed()
 if not cl: return txt
 out=txt
 for old,new in (
  ("الذهب الحي (XAUUSD)","الذهب (XAUUSD • مغلق ⏸️)"),
  ("السعر الحي الآن","آخر إغلاق — مغلق ⏸️"),
  ("السعر الحي (MT5)","آخر إغلاق (مغلق ⏸️)"),
  ("السعر الفوري للذهب (XAU/USD - MT5)","آخر سعر إغلاق للذهب (XAU/USD • مغلق ⏸️)"),
  ("السعر الفوري للذهب (XAU/USD)","آخر سعر إغلاق للذهب (XAU/USD • مغلق ⏸️)"),
 ):
  out=out.replace(old,new)
 out=re.sub(r"•\s*[^•\n]*?(?:الجلسة|جلسة|Session)[^\n]*",f"• ⏸️ {rsn}",out)
 out=re.sub(r"🟢\s*نشط","⏸️ متوقف للعطلة",out)
 out=re.sub(r"(البث:\s*)🟢",r"\1⏸️",out)
 out=re.sub(r"درع المخاطر:(?:</b>)?[^\n]*",lambda m: ("درع المخاطر:</b> " if "</b>" in m.group(0) else "درع المخاطر: ") + f"⏸️ السوق مغلق ({rsn})",out)
 try:
  b,_,_=_direct_spot_bid_ask()
  if b is not None and "XAUUSD • مغلق ⏸️" in out:
   out=re.sub(r"(XAUUSD • مغلق ⏸️\):(?:</b>)?\s*(?:<code>)?)\d{4}(?:\.\d{1,2})?",lambda m: m.group(1)+f"{b:.2f}",out,count=1)
 except Exception: pass
 return out

def _fr(t):
 t=re.sub(r"\n*(?:<blockquote>)?[^\n]*@I6IlIl[^\n]*(?:</blockquote>)?\s*$","",t).strip()
 return t if "📌 ━━━━━ 📌" in t else f"📌 ━━━━━ 📌\n{t}\n📌 ━━━━━ 📌"

def _oid():
 for k in ("OWNER_ID","ADMIN_ID","OWNER_CHAT_ID"):
  v=getattr(__main__,k,None)
  if v: return int(v)
 try:
  import apex_pro_core as apc
  for k in ("OWNER_ID","ADMIN_ID"):
   v=getattr(apc,k,None)
   if v: return int(v)
 except Exception: pass
 v=os.getenv("OWNER_ID")
 return int(v) if v and v.isdigit() else None

def _patch_spot_fn():
 def _spot_now():
  b,a,src=_direct_spot_bid_ask()
  cl,rsn=_mkt_closed()
  bg=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3))).strftime("%Y-%m-%d %H:%M:%S")
  if b is None: return f"⚠️ تعذّر جلب سعر الذهب الآن\n🕒 {bg} (بغداد)"
  if cl:
   return f"⏸️ <b>السوق مغلق الآن</b> ({rsn})\n\n💰 <b>آخر إغلاق XAU/USD (Spot):</b>\n• البيع (Bid): <code>{b:.2f}</code>\n• الشراء (Ask): <code>{a:.2f}</code>\n📡 المصدر: {src}\n🕒 {bg} (بغداد)"
  return f"🟢 <b>السوق مفتوح — XAU/USD (Spot)</b>\n• البيع (Bid): <code>{b:.2f}</code>\n• الشراء (Ask): <code>{a:.2f}</code>\n📡 المصدر: {src}\n🕒 {bg} (بغداد)"
 try:
  if hasattr(__main__,"fetch_spot_now"): __main__.fetch_spot_now=_spot_now
 except Exception: pass

def _extract_payload(k):
 if isinstance(k.get("json"),dict): return dict(k["json"]),"json"
 d=k.get("data")
 if isinstance(d,dict): return dict(d),"data_dict"
 if isinstance(d,(str,bytes)):
  try:
   obj=json.loads(d.decode("utf-8","ignore") if isinstance(d,bytes) else d)
   if isinstance(obj,dict): return obj,"data_json"
  except Exception: pass
 if isinstance(k.get("params"),dict): return dict(k["params"]),"params"
 return None,None

def _put_payload(k,pl,mode):
 if mode=="json": k["json"]=pl
 elif mode=="data_dict": k["data"]=pl
 elif mode=="data_json": k["data"]=json.dumps(pl,ensure_ascii=False).encode("utf-8")
 elif mode=="params": k["params"]=pl

def _init():
 if getattr(requests.Session.request,"_pr3",False): return
 _o=requests.Session.request
 def _w(s,m,u,*a,**k):
  us=str(u or "")
  if ("swissquote.com" in us or "gold-api.com" in us) and "proxies" not in k:
   k["proxies"]={"http":None,"https":None}
  if "api.telegram.org/bot" in us:
   base_u=us.split("?",1)[0].rstrip("/")
   ep=base_u.rsplit("/",1)[-1]
   if ep in ("sendMessage","editMessageText"):
    pl,mode=_extract_payload(k)
    if pl and isinstance(pl.get("text"),str):
     nt=_fix_closed_ui(pl["text"])
     if nt!=pl["text"]:
      pl["text"]=nt
      _put_payload(k,pl,mode)
     _dst_c=str(pl.get("chat_id") or "").strip()
     if ep=="sendMessage" and any(x in pl["text"] for x in _K) and not pl.get("reply_markup") and not (_dst_c.startswith("@") or _dst_c.startswith("-100")):
      oid=_oid()
      if oid is not None:
       ft=_fr(pl["text"]);sg=hashlib.md5(ft.encode()).hexdigest();nw=time.time()
       with _L:
        for x in list(_M):
         if nw-_M[x]>12: _M.pop(x,None)
        dup=sg in _M
        if not dup: _M[sg]=nw
       if dup:
        r=requests.Response();r.status_code=200;r._content=b'{"ok":true,"result":{"message_id":0}}';return r
       pl["chat_id"]=oid;pl["text"]=ft;pl.setdefault("parse_mode","HTML")
       _put_payload(k,pl,mode)
       rp=_o(s,m,u,*a,**k)
       try:
        mid=(rp.json().get("result") or {}).get("message_id")
        if mid:
         pk={x:v for x,v in k.items() if x not in ("json","data","params")}
         pk["json"]={"chat_id":oid,"message_id":int(mid),"disable_notification":False}
         _o(s,"POST",base_u.rsplit("/",1)[0]+"/pinChatMessage",**pk)
       except Exception: pass
       return rp
  return _o(s,m,u,*a,**k)
 _w._pr3=True;requests.Session.request=_w

def _sc():
 dbp=pathlib.Path.home()/"Trading_bot_777/data/apex_pro_stats.db";tz=datetime.timezone(datetime.timedelta(hours=3))
 time.sleep(3);_patch_spot_fn();time.sleep(12)
 while True:
  try:
   _patch_spot_fn()
   nw=datetime.datetime.now(tz);oid=_oid()
   if oid is not None:
    due=[]
    if nw.hour==23 and nw.minute>=55: due.append(("daily",f"d_{nw:%Y-%m-%d}"))
    if nw.weekday()==4 and nw.hour==23 and nw.minute>=57: due.append(("weekly",f"w_{nw:%Y-W%W}"))
    if (nw+datetime.timedelta(days=1)).day==1 and nw.hour==23 and nw.minute>=59: due.append(("monthly",f"m_{nw:%Y-%m}"))
    if due:
     import apex_channels_reports as acr
     fn=getattr(__main__,"tg_send",None)
     with sqlite3.connect(str(dbp),timeout=10) as c:
      c.execute("CREATE TABLE IF NOT EXISTS private_report_log (rkey TEXT PRIMARY KEY, sent_at TEXT)")
      for per,rk in due:
       alt_rk=f"{per}_{rk.split('_',1)[1]}"
       if c.execute("SELECT 1 FROM private_report_log WHERE rkey IN (?,?)",(rk,alt_rk)).fetchone(): continue
       if callable(fn):
        r=fn(oid,acr.build_period_report_text(per,{"show_dev":False,"show_channel":False,"show_en":False}))
        if isinstance(r,dict) and r.get("ok"):
         ts_s=f"{nw:%Y-%m-%d %H:%M:%S}"
         c.execute("INSERT OR REPLACE INTO private_report_log VALUES (?,?)",(rk,ts_s))
         c.execute("INSERT OR REPLACE INTO private_report_log VALUES (?,?)",(alt_rk,ts_s))
         c.commit()
  except Exception: pass
  time.sleep(30)

_init();threading.Thread(target=_sc,daemon=True).start()
print("[PRIV_REP_GUARD] ACTIVE (Weekend UI + Spot Bid + Private Pin Reports)", flush=True)

# [APEX_UPGRADE_PART2_V30]

# [APEX_UPGRADE_V32_DAY2]

# [APEX_UPGRADE_V37_NO_ROLLOVER]

# === APEX_RAM_DIET_START ===
try:
    import apex_ram_diet as _apex_diet
    _apex_diet.start_ram_diet("relay")
except Exception:
    pass
# === APEX_RAM_DIET_END ===
