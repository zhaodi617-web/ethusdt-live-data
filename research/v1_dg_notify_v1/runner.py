"""V1-DG independent research notifications. No orders. No backfill."""
import base64, json, math, os, re, signal, sys, time, uuid
import urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path

MIN=60000
HORIZON=60*MIN
FRESH=5*MIN
COOLDOWN=63*MIN
VERSION='v1_dg_research_1.0'
RULE='1.0_restored_2026_11_24'
PUBLIC='zhaodi617-web/ethusdt-live-data'
PRIVATE='zhaodi617-web/observer-ladder-private-data'
STATE='research/v1_dg_notify_v1/state.json'
SMOKE_BRANCH='research/v1-dg-cas-smoke-20261209'
SOURCE_BRANCH='research/v1-dg-admission-20261209'
MAX_BYTES=600000
MAX_REQUESTS=36
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def clock():return time.time_ns()//1000000
def integer(x):return type(x) is int
def stamp(t):return datetime.fromtimestamp(t/1000,timezone(timedelta(hours=6,minutes=30))).strftime('%Y-%m-%d %H:%M:%S')+' UTC+06:30'
def number(x):return type(x) in (float,int) and math.isfinite(x)
def sha(x):return isinstance(x,str) and bool(re.fullmatch('[0-9a-f]{40}',x))
def classify(row):
    p=row.get('candidate');t=row.get('observed_at_ms')
    if not isinstance(p,dict) or not integer(t) or t<=0:return None
    if row.get('timestamps_valid') is not True or row.get('simulation_only') is not True or row.get('live_order_allowed') is not False or p.get('simulation_only') is not True:return None
    if row.get('rule_version')!=RULE or p.get('rule_version')!=RULE or p.get('exchange')!='OKX' or p.get('symbol')!='ETH-USDT-SWAP' or p.get('prediction_time')!=t or p.get('target_time')!=t+HORIZON or row.get('slot')!=t//FRESH:return None
    for k,age in [('ticker_time_ms',FRESH),('last_15m_close_ms',15*MIN),('last_1h_close_ms',HORIZON),('oi_time_ms',15*MIN)]:
        x=row.get(k)
        if not integer(x) or not 0<=t-x<=age:return None
    old=row.get('previous_oi_time_ms')
    if not integer(old) or not 20*MIN<=row['oi_time_ms']-old<=100*MIN:return None
    if not all(number(p.get(k)) for k in ('reference_price','support','resistance','momentum_1h','oi_change','volume_ratio','score')):return None
    price,lo,hi=p['reference_price'],p['support'],p['resistance']
    if not (price>0 and 0<lo<hi):return None
    pos=(price-lo)/(hi-lo)
    if p['score']!=-3 or row.get('candidate_score')!=-3 or p.get('signal')!='EARLY_DOWN' or row.get('candidate_signal')!='EARLY_DOWN':return None
    if not (-.02<p['momentum_1h']<0 and p['oi_change']>=.005 and p['volume_ratio']>1 and pos<=1/3):return None
    return dict(t=t,target=t+HORIZON,price=price,position=pos,oi=p['oi_change'],volume=p['volume_ratio'],hour=p['momentum_1h'],score=-3)
def fresh_candidates(rows,activation,now):
    groups={}
    for row in rows:
        if isinstance(row,dict) and integer(row.get('observed_at_ms')):
            groups.setdefault(row['observed_at_ms']//FRESH,[]).append(row)
    out=[]
    for slot,items in sorted(groups.items()):
        if any(x!=items[0] for x in items[1:]):continue
        t=items[0]['observed_at_ms']
        if activation<=t<=now<=t+FRESH:
            f=classify(items[0])
            if f:out.append(f)
    return out
def initial(t,mode):
    return dict(version=VERSION,activation=t,events={},nonce=uuid.uuid4().hex,research_only=True,official_score=False,live_order_allowed=False,mode=mode)
def valid(s,mode):
    return isinstance(s,dict) and s.get('version')==VERSION and integer(s.get('activation')) and s['activation']>0 and s.get('mode')==mode and s.get('research_only') is True and s.get('official_score') is False and s.get('live_order_allowed') is False and isinstance(s.get('events'),dict) and isinstance(s.get('nonce'),str)
def enc(s):
    raw=(json.dumps(s,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n').encode()
    if len(raw)>MAX_BYTES:raise ValueError('ledger capacity; no discard')
    return base64.b64encode(raw).decode()
class Store:
    def __init__(self,token,mode,run):
        if not token:raise ValueError('private credential')
        if mode not in ('auto','smoke') or not run.isdigit():raise ValueError('scope')
        self.token=token;self.mode=mode;self.calls=0
        self.branch='main' if mode=='auto' else SMOKE_BRANCH
        self.path=STATE if mode=='auto' else 'research/v1_dg_cas_smoke_v1/integration/'+run+'.json'
        self.url='https://api.github.com/repos/'+PRIVATE+'/contents/'+self.path
    def req(self,method,body=None):
        self.calls+=1
        if self.calls>(60 if self.mode=='smoke' else MAX_REQUESTS):raise ValueError('request budget')
        url=self.url+('?ref='+urllib.parse.quote(self.branch,safe='') if method=='GET' else '')
        req=urllib.request.Request(url,data=None if body is None else json.dumps(body,allow_nan=False).encode(),headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','Content-Type':'application/json','User-Agent':'V1-DG'},method=method)
        try:
            with urllib.request.build_opener(NoRedirect()).open(req,timeout=8) as r:
                raw=r.read(1000001)
                if len(raw)>1000000:raise ValueError('response cap')
                return r.status,json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code in (404,409,422):return e.code,{}
            raise RuntimeError('private API failure') from None
    def read(self):
        status,x=self.req('GET')
        if status==404:return None,None
        if status!=200 or x.get('path')!=self.path or x.get('encoding')!='base64' or not sha(x.get('sha')):raise ValueError('read identity')
        raw=base64.b64decode(''.join(x['content'].split()),validate=True)
        if len(raw)>MAX_BYTES:raise ValueError('state cap')
        s=json.loads(raw)
        if not valid(s,self.mode):raise ValueError('state invalid')
        return x['sha'],s
    def write(self,old,s):
        if not valid(s,self.mode):raise ValueError('invalid state')
        if old is None and self.mode!='smoke':raise ValueError('no auto activation')
        s=dict(s,nonce=uuid.uuid4().hex)
        body=dict(message='Record independent V1-DG research metadata',branch=self.branch,content=enc(s))
        if old is not None:
            if not sha(old):raise ValueError('old SHA')
            body['sha']=old
        status,x=self.req('PUT',body)
        if status in (409,422):return False
        if status!=(201 if old is None else 200) or not sha(x.get('commit',{}).get('sha')) or not sha(x.get('content',{}).get('sha')):raise ValueError('write unknown')
        rev,got=self.read()
        return rev==x['content']['sha'] and got==s
def transport(text,token,chat):
    if not token or not re.fullmatch(r'-?\d+',chat):raise ValueError('credential')
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=urllib.parse.urlencode(dict(chat_id=chat,text=text)).encode(),method='POST')
    def alarm(*_):raise TimeoutError('send deadline')
    signal.signal(signal.SIGALRM,alarm);signal.setitimer(signal.ITIMER_REAL,10)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=8) as r:
            raw=r.read(100001)
            if len(raw)>100000:raise ValueError('response size')
            x=json.loads(raw)
        m=x.get('result',{})
        if x.get('ok') is not True or str(m.get('chat',{}).get('id'))!=chat or not integer(m.get('message_id')) or m['message_id']<=0 or not integer(m.get('date')):raise ValueError('ACK')
        return dict(message_id=m['message_id'],date_ms=m['date']*1000)
    except Exception:raise RuntimeError('send unknown; no retry') from None
    finally:signal.setitimer(signal.ITIMER_REAL,0)
def prediction(e):
    f=e['f']
    return '\n'.join(['🔴【V1-DG｜下跌预测｜研究通知】','预测编号：'+e['id'],'预测时间：'+stamp(f['t']),'目标时间：'+stamp(f['target']),'预测期限：60分钟',f"原始参考价：{f['price']:.2f} USDT",f"OI增长：{f['oi']*100:+.3f}%｜量比：{f['volume']:.2f}",f"区间位置：{f['position']*100:.2f}%｜1h变化：{f['hour']*100:+.3f}%",'模型特长：下跌延续、强OI与成交量共振、过度下跌防御。','独立研究，不计入原V1正式成绩；非成交价。'])
def settle(e,quotes,now):
    f=e['f'];target=f['target']
    if now<target+10*MIN:return None
    by={}
    for q in quotes:
        if q.get('exchange')=='OKX' and q.get('symbol')=='ETH-USDT-SWAP' and integer(q.get('market_time')) and q['market_time']<=now and number(q.get('price')) and q['price']>0:
            by.setdefault(q['market_time'],set()).add(q['price'])
    qs=sorted((t,next(iter(v))) for t,v in by.items() if len(v)==1)
    ends=[(t,p) for t,p in qs if abs(t-target)<=3*MIN and t>f['t']]
    if not ends:return dict(status='MISSING_ENDPOINT',visible_status='MISSING_ENDPOINT')
    et,ep=min(ends,key=lambda z:(abs(z[0]-target),z[0]))
    def calc(p):
        g=(1-ep/p)*100
        return dict(result='FLAT' if abs(g)<=.05 else 'HIT' if g>0 else 'MISS',net_pct=g-.1)
    s=dict(status='VERIFIED',endpoint_time=et,endpoint_price=ep,reference=calc(f['price']),visible_status='NO_ACK')
    if e.get('delivery')=='ACK':
        a=e['ack']['date_ms'];entries=[(t,p) for t,p in qs if a<t<=a+6*MIN and t<target and t<et]
        if entries:
            t,p=entries[0];s.update(visible_status='COMPLETE',visible_entry_time=t,visible_entry_price=p,visible=calc(p))
        else:s['visible_status']='MISSING_VISIBLE_ENTRY'
    return s
def result_message(e):
    s=e['settlement'];ref=s.get('reference');vis=s.get('visible')
    return '\n'.join(['【V1-DG｜60分钟核验｜研究通知】','预测编号：'+e['id'],'目标时间：'+stamp(e['f']['target']),'方向：↓ 下跌','原始模拟净收益：'+(f"{ref['net_pct']:+.3f}% ({ref['result']})" if ref else s['status']),'通知后模拟净收益：'+(f"{vis['net_pct']:+.3f}% ({vis['result']})" if vis else s['visible_status']),'模型特长：下跌延续、强OI与成交量共振、过度下跌防御。','独立研究；固定目标，非成交收益。'])
def claim(store,rows,now,muted=False):
    rev,s=store.read()
    if not s:return None
    if now<s['activation']:raise ValueError('clock')
    for f in fresh_candidates(rows,s['activation'],now):
        t=f['t'];k=str(t//FRESH)
        if k in s['events'] or any(abs(t-e['f']['t'])<COOLDOWN for e in s['events'].values()):continue
        if now+12000>t+FRESH:continue
        e=dict(id='V1-DG:'+str(t),f=f,claim=uuid.uuid4().hex,delivery='MUTED_BY_POLICY' if muted else 'ATTEMPTED',attempt_at=now)
        s['events'][k]=e
        if not store.write(rev,s):return None
        _,got=store.read()
        if got['events'].get(k)==e:return k,e
        return None
    return None
def send_claim(store,k,e,send,now_fn=clock,result=False):
    start=now_fn();deadline=e['f']['target']+30*MIN if result else e['f']['t']+FRESH
    ack=None
    if start+12000<=deadline:
        try:ack=send(result_message(e) if result else prediction(e))
        except Exception:pass
    end=now_fn()
    good=isinstance(ack,dict) and integer(ack.get('message_id')) and ack['message_id']>0 and integer(ack.get('date_ms')) and start-1000<=ack['date_ms']<=end+1000
    for _ in range(2):
        rev,s=store.read();n=s['events'][k]
        if result:
            if n.get('result_delivery')!=e['result_delivery']:return 'NO_RETRY'
            n['result_delivery'].update(status='ACK' if good else 'UNKNOWN',settled_at=end)
            if good:n['result_delivery']['ack']=ack
        else:
            if n.get('claim')!=e['claim'] or n.get('delivery')!='ATTEMPTED':return 'NO_RETRY'
            n.update(delivery='ACK' if good else 'UNKNOWN',settled_at=end)
            if good:n['ack']=ack
        if store.write(rev,s):return 'ACK' if good else 'UNKNOWN'
    return 'NO_RETRY'
def run_cycle(store,rows,quotes,send,now_fn=clock,muted=False):
    now=now_fn(); rev,s=store.read()
    if not s:return 'NOT_ACTIVE'
    # Handle fresh prediction before bounded settlement. Reserve before any transport.
    c=claim(store,rows,now,muted=muted)
    pred=('MUTED_BY_POLICY' if muted else send_claim(store,*c,send,now_fn)) if c else 'NO_SIGNAL'
    rev,s=store.read()
    pending=[(k,e) for k,e in s['events'].items() if 'settlement' not in e and now>=e['f']['target']+10*MIN]
    if pending:
        for k,e in pending:e['settlement']=settle(e,quotes,now)
        if not store.write(rev,s):return pred+'/SETTLE_CONFLICT'
    rev,s=store.read()
    for k,e in sorted(s['events'].items()):
        if e.get('delivery')!='ACK' or 'settlement' not in e or 'result_delivery' in e:continue
        t=now_fn()
        e['result_delivery']=dict(claim=uuid.uuid4().hex,status='ATTEMPTED' if t+12000<=e['f']['target']+30*MIN else 'EXPIRED',attempt_at=t)
        if not store.write(rev,s):return pred+'/RESULT_CONFLICT'
        _,got=store.read()
        if got['events'].get(k)!=e:return pred+'/RESULT_UNCONFIRMED'
        if e['result_delivery']['status']=='ATTEMPTED':return pred+'/'+send_claim(store,k,e,send,now_fn,True)
        return pred+'/RESULT_EXPIRED'
    return pred
def read_rows(name):
    return [json.loads(x) for x in Path(name).read_text().splitlines() if x.strip()]
def main():
    mode=os.environ['MODE'];run=os.environ['GITHUB_RUN_ID'];ref=os.environ['GITHUB_REF']
    if os.environ['GITHUB_REPOSITORY']!=PUBLIC or os.environ['GITHUB_RUN_ATTEMPT']!='1':raise ValueError('run scope')
    payload=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    if mode=='auto':
        w=payload.get('workflow_run',{})
        if ref!='refs/heads/main' or os.environ['GITHUB_EVENT_NAME']!='workflow_run' or w.get('conclusion')!='success' or w.get('head_branch')!='main' or w.get('head_repository',{}).get('full_name')!=PUBLIC or w.get('path','').split('@')[0]!='.github/workflows/update-okx.yml':raise ValueError('trigger scope')
    elif mode=='smoke':
        if ref!='refs/heads/'+SOURCE_BRANCH or os.environ['GITHUB_EVENT_NAME']!='push':raise ValueError('smoke scope')
    else:raise ValueError('mode')
    store=Store(os.environ.pop('PRIVATE_DATA_TOKEN',''),mode,run)
    rows=read_rows('v1_lifecycle_observations.jsonl');quotes=read_rows('v3_quote_observations.jsonl')
    if mode=='smoke':
        if os.environ.get('TELEGRAM_BOT_TOKEN') or os.environ.get('TELEGRAM_CHAT_ID'):raise ValueError('smoke must have no Telegram credentials')
        t=clock();last=rows[-1]['observed_at_ms']
        if not 0<=t-last<=15*MIN:raise ValueError('stale source')
        if store.read()[1] is not None:raise ValueError('smoke already exists')
        # Activation is now, so old production rows cannot send.
        if not store.write(None,initial(t,'smoke')):raise ValueError('smoke init')
        calls=[]
        def no_send(_):calls.append(1);raise AssertionError('unexpected real row')
        status=run_cycle(store,rows,quotes,no_send)
        assert not calls and status=='NO_SIGNAL'
        # Exercise exact runtime on synthetic qualifying row and exact target quotes.
        f=t+1000
        sample=dict(observed_at_ms=f,slot=f//FRESH,timestamps_valid=True,simulation_only=True,live_order_allowed=False,rule_version=RULE,candidate_score=-3,candidate_signal='EARLY_DOWN',ticker_time_ms=f,last_15m_close_ms=f,last_1h_close_ms=f,oi_time_ms=f,previous_oi_time_ms=f-HORIZON,candidate=dict(rule_version=RULE,exchange='OKX',symbol='ETH-USDT-SWAP',prediction_time=f,target_time=f+HORIZON,simulation_only=True,reference_price=100,support=99,resistance=105,momentum_1h=-.01,oi_change=.006,volume_ratio=1.5,score=-3,signal='EARLY_DOWN'))
        fake_calls=[]
        def fake(_):fake_calls.append(1);return dict(message_id=len(fake_calls),date_ms=f if len(fake_calls)==1 else f+HORIZON+10*MIN)
        assert run_cycle(store,[sample],[],fake,lambda:f)=='ACK'
        assert run_cycle(store,[sample],[],fake,lambda:f)=='NO_SIGNAL'
        q=[dict(exchange='OKX',symbol='ETH-USDT-SWAP',market_time=f+MIN,price=99.9),dict(exchange='OKX',symbol='ETH-USDT-SWAP',market_time=f+HORIZON,price=99)]
        assert run_cycle(store,[sample],q,fake,lambda:f+HORIZON+10*MIN)=='NO_SIGNAL/ACK'
        assert run_cycle(store,[sample],q,fake,lambda:f+HORIZON+10*MIN)=='NO_SIGNAL'
        assert len(fake_calls)==2
        print(json.dumps(dict(status='INTEGRATION_SMOKE_PASS',synthetic_acks=2,real_sends=0,source_age_ms=t-last,requests=store.calls)))
    else:
        token=os.environ.pop('TELEGRAM_BOT_TOKEN','');chat=os.environ.pop('TELEGRAM_CHAT_ID','')
        if not token or not chat:raise ValueError('notification credential')
        print(json.dumps(dict(status=run_cycle(store,rows,quotes,lambda msg:transport(msg,token,chat),muted=True),requests=store.calls,official_score=False)))
if __name__=='__main__':
    try:main()
    except Exception as e:
        print(json.dumps(dict(status='BLOCKED',error_type=type(e).__name__)));sys.exit(1)
