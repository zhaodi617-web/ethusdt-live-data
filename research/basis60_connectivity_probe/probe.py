"""Connectivity only: no scoring, secrets, account APIs or recurring collection."""
import os, json, time, threading, urllib.request, urllib.parse, urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
EXPIRES_MS=1797746366815
def ms(): return time.time_ns()//1_000_000
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def log(x): print("BASIS60_PROBE "+json.dumps(x,separators=(",",":")),flush=True)
def probe():
    if ms() >= EXPIRES_MS:
        log({"status":"EXPIRED_NO_REQUEST","time_ms":ms()}); return
    t=ms()//900000*900000
    expected=set(range(t-9*900000,t-900000,900000))
    endpoints=[
        ("oi","openInterestHist",{"symbol":"ETHUSDT"}),
        ("taker","takerlongshortRatio",{"symbol":"ETHUSDT"}),
        ("basis","basis",{"pair":"ETHUSDT","contractType":"PERPETUAL"})]
    opener=urllib.request.build_opener(NoRedirect())
    for name,path,args in endpoints:
        if ms() >= EXPIRES_MS: break
        args.update(period="15m",startTime=t-9*900000,endTime=t-900000,limit=15)
        url="https://fapi.binance.com/futures/data/"+path+"?"+urllib.parse.urlencode(args)
        a=ms()
        try:
            req=urllib.request.Request(url,headers={"User-Agent":"ObserverLadder-ReadOnly-Connectivity/1.0"})
            with opener.open(req,timeout=8) as response:
                raw=response.read(262145)
                if len(raw)>262144: raise ValueError("response oversized")
                data=json.loads(raw)
                if not isinstance(data,list): raise ValueError("not list")
                stamps=[r.get("timestamp") for r in data if isinstance(r,dict)]
                log({"source":name,"status":response.status,"start_ms":a,"end_ms":ms(),"anchor":t,"n":len(data),"matched":len(expected.intersection(stamps)),"missing":sorted(expected-set(stamps)),"score_allowed":False})
        except urllib.error.HTTPError as e:
            log({"source":name,"status":e.code,"start_ms":a,"end_ms":ms(),"stopped":True,"score_allowed":False}); return
        except Exception as e:
            log({"source":name,"status":"ERROR","error_class":type(e).__name__,"start_ms":a,"end_ms":ms(),"stopped":True,"score_allowed":False}); return
    log({"status":"PROBE_FINISHED","time_ms":ms(),"score_allowed":False})
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path=="/healthz" else 404)
        self.send_header("Content-Length","0")
        self.end_headers()
    def log_message(self,*args): pass
if __name__=="__main__":
    server=HTTPServer(("0.0.0.0",int(os.environ.get("PORT","10000"))),Handler)
    threading.Thread(target=probe,daemon=True).start()
    server.serve_forever()
