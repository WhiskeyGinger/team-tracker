"""Team Tracker: a live Discord scoreboard for your favorite teams, with game-start and final-score alerts.

Data: ESPN's public scoreboards (scores, game status, TV channels); no keys, no paid data.
One scoreboard message per day is posted and then EDITED in place as games progress, so the channel stays tidy.
Separate short messages announce when a game starts and when it ends.
"""
import datetime as dt, json, os, time, urllib.error, urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ESPN='https://site.api.espn.com/apis/site/v2/sports/%s/scoreboard'
CT=ZoneInfo('America/Chicago')
HOOK=os.environ.get('DISCORD_WEBHOOK_URL','').strip()
PING_USER_ID=os.environ.get('PING_USER_ID','').strip()        # optional: @mention on game start and final
STATE_PATH=Path(os.environ.get('STATE_PATH','.state/tracker.json'))
POLL=int(os.environ.get('POLL_SECONDS','120') or 120)
MAX_MINUTES=int(os.environ.get('MAX_MINUTES','340') or 340)
WEEK_DAYS=7
UA={'User-Agent':'TeamTracker/1.0','Accept':'application/json'}

# name: what to show; match: ESPN display names that count as this team; paths: ESPN sport/league scoreboards; params: extras
TEAMS=[
    {'name':'Oklahoma City Thunder','icon':'🏀','match':('Oklahoma City Thunder',),'paths':('basketball/nba',)},
    {'name':'Oklahoma Sooners football','icon':'🏈','match':('Oklahoma Sooners',),'paths':('football/college-football',),'params':{'groups':'80'}},
    {'name':'Oklahoma Sooners softball','icon':'🥎','match':('Oklahoma Sooners',),'paths':('baseball/college-softball',)},
    {'name':'Pittsburgh Steelers','icon':'🏈','match':('Pittsburgh Steelers',),'paths':('football/nfl',)},
    {'name':'Bayern Munich','icon':'⚽','match':('Bayern Munich','FC Bayern Munich','Bayern München'),
     'paths':('soccer/ger.1','soccer/uefa.champions','soccer/ger.dfb_pokal')},
]
LEAGUE={'basketball/nba':'NBA','football/college-football':'College Football','baseball/college-softball':'College Softball',
        'football/nfl':'NFL','soccer/ger.1':'Bundesliga','soccer/uefa.champions':'Champions League','soccer/ger.dfb_pokal':'DFB-Pokal'}

# --- data ------------------------------------------------------------------------------------------------------------
def get(url, opener=urllib.request.urlopen, tries=3, sleep=time.sleep):
    for a in range(tries):
        try:
            with opener(urllib.request.Request(url,headers=UA),timeout=25) as r: return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code<500 or a==tries-1: raise                 # 4xx: the request itself is wrong, retrying will not help
        except (urllib.error.URLError,TimeoutError,ValueError):
            if a==tries-1: raise
            sleep(3*(a+1))

def url_for(path, day, params=None):
    """One day's scoreboard (ESPN rejects multi-day ranges on these endpoints)."""
    return ESPN%path+'?dates=%s'%day.strftime('%Y%m%d')+''.join('&%s=%s'%kv for kv in (params or {}).items())

_CACHE={}        # (url) -> (fetched_at, data); future days are refreshed hourly, today on every tick

def tv(comp):
    names=[]
    for b in comp.get('broadcasts') or []:
        names+=b.get('names') or []
    for g in comp.get('geoBroadcasts') or []:
        n=((g.get('media') or {}).get('shortName'))
        if n: names.append(n)
    out=[]
    for n in names:
        if n and n not in out: out.append(n)
    return ', '.join(out[:3])

def parse(event, team, path):
    """One game for `team`, or None if the team is not in it."""
    comp=(event.get('competitions') or [{}])[0]; teams=comp.get('competitors') or []
    names=lambda c:{(c.get('team') or {}).get(k,'') for k in ('displayName','name','shortDisplayName','location')}
    mine=[c for c in teams if names(c)&set(team['match'])]
    if not mine or len(teams)!=2: return None
    me=mine[0]; opp=[c for c in teams if c is not me][0]
    st=(event.get('status') or comp.get('status') or {}).get('type') or {}
    try: start=dt.datetime.fromisoformat(event['date'].replace('Z','+00:00'))
    except (KeyError,ValueError): return None
    short=lambda c:(c.get('team') or {}).get('shortDisplayName') or (c.get('team') or {}).get('displayName') or '?'
    score=lambda c:str(c.get('score',{}).get('displayValue') if isinstance(c.get('score'),dict) else c.get('score') or '0')
    return {'id':str(event.get('id')),'team':team['name'],'icon':team['icon'],'league':LEAGUE.get(path,path),'start':start.isoformat(),
            'home':me.get('homeAway')=='home','me':short(me),'opp':short(opp),'my_score':score(me),'opp_score':score(opp),
            'state':st.get('state','pre'),'completed':bool(st.get('completed')),'detail':st.get('shortDetail') or st.get('detail') or '',
            'tv':tv(comp)}

def games(now, fetch=get, log=print, teams=TEAMS, cache=None):
    """All games for the tracked teams from today (Central) through the next WEEK_DAYS days, sorted by start time."""
    cache=_CACHE if cache is None else cache
    today=now.astimezone(CT).date(); out={}
    for team in teams:
        for path in team['paths']:
            for i in range(WEEK_DAYS+1):
                url=url_for(path,today+dt.timedelta(days=i),team.get('params'))
                hit=cache.get(url)
                if i and hit and now-hit[0]<dt.timedelta(hours=1): data=hit[1]
                else:
                    try: data=fetch(url); cache[url]=(now,data)
                    except urllib.error.HTTPError as e: log('scoreboard error',path,e.code); continue
                    except Exception as e: log('scoreboard error',path,type(e).__name__); continue
                for ev in data.get('events') or []:
                    g=parse(ev,team,path)
                    if g: out[(g['team'],g['id'])]=g
    return sorted(out.values(),key=lambda g:g['start'])

# --- messages --------------------------------------------------------------------------------------------------------
def local(iso): return dt.datetime.fromisoformat(iso).astimezone(CT)
def clock(iso): return local(iso).strftime('%I:%M %p').lstrip('0')+' CT'
def matchup(g): return '%s %s %s'%(g['me'],'vs' if g['home'] else '@',g['opp'])
def line(g): return '%s %s – %s %s'%(g['me'],g['my_score'],g['opp_score'],g['opp'])
def result_word(g):
    try: a,b=float(g['my_score']),float(g['opp_score'])
    except ValueError: return ''
    return '✅ W' if a>b else '❌ L' if a<b else '➖ D'

def board(gs, now):
    """The daily scoreboard embed: today's games (live, upcoming, final) and the rest of the week."""
    today=now.astimezone(CT).date()
    todays=[g for g in gs if local(g['start']).date()==today]; later=[g for g in gs if local(g['start']).date()>today]
    fields=[]
    for g in todays:
        tvs=' · 📺 %s'%g['tv'] if g['tv'] else ''
        if g['state']=='in': val='🔴 **LIVE** · %s%s\n**%s**'%(g['detail'],tvs,line(g))
        elif g['state']=='post': val='🏁 **FINAL** %s · **%s**'%(result_word(g),line(g))
        else: val='🕒 %s%s'%(clock(g['start']),tvs)
        fields.append({'name':'%s %s · %s'%(g['icon'],matchup(g),g['league']),'value':val,'inline':False})
    if not todays: fields.append({'name':'Today','value':'No games for your teams today.','inline':False})
    if later:
        rows=['%s %s · %s %s%s'%(g['icon'],matchup(g),local(g['start']).strftime('%a %b ')+str(local(g['start']).day),clock(g['start']),
                                 (' · 📺 '+g['tv']) if g['tv'] else '') for g in later[:12]]
        fields.append({'name':'📅 This week','value':'\n'.join(rows)[:1024],'inline':False})
    live=any(g['state']=='in' for g in todays)
    return {'title':'📺 My Teams · %s'%(now.astimezone(CT).strftime('%a %b ')+str(now.astimezone(CT).day)),'color':15548997 if live else 3447003,
            'fields':fields[:25],'footer':{'text':'Updated %s · scores from ESPN'%now.astimezone(CT).strftime('%I:%M %p CT').lstrip('0')}}

def start_msg(g):
    return {'title':'🟢 %s %s is starting'%(g['icon'],matchup(g)),'color':5763719,
            'description':'%s · %s%s'%(g['league'],clock(g['start']),(' · 📺 **%s**'%g['tv']) if g['tv'] else '')}

def final_msg(g):
    return {'title':'🏁 FINAL %s · %s %s'%(result_word(g),g['icon'],line(g)),'color':5763719 if result_word(g).startswith('✅') else 9807270,
            'description':'%s · %s'%(g['league'],matchup(g))}

def payload(embeds, ping=False):
    m={'username':'Team Tracker','allowed_mentions':{'parse':[]},'embeds':embeds}
    if ping and PING_USER_ID.isdigit(): m['content']='<@%s>'%PING_USER_ID; m['allowed_mentions']={'parse':[],'users':[PING_USER_ID]}
    return m

# --- Discord ---------------------------------------------------------------------------------------------------------
def send(hook, body, method='POST', message_id=None, opener=urllib.request.urlopen, sleep=time.sleep):
    """POST a message (returns its id) or PATCH an existing one (returns its id). None on failure."""
    if not hook: print('[no webhook]',method,json.dumps(body,ensure_ascii=False)[:500]); return message_id or 'dry'
    url=hook+('/messages/%s'%message_id if message_id else '')+('&' if '?' in hook else '?')+'wait=true'
    for a in range(3):
        try:
            req=urllib.request.Request(url,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','User-Agent':'TeamTracker/1.0'},method=method)
            with opener(req,timeout=20) as r:
                mid=json.loads(r.read() or b'{}').get('id') or message_id; print('discord ok',method,mid); return mid
        except urllib.error.HTTPError as e:
            if e.code==429: sleep(3); continue
            if e.code==404 and message_id: return None          # board message was deleted: caller posts a new one
            if e.code<500:
                try: why=e.read()[:300]
                except Exception: why=b''
                print('discord error',method,e.code,why); return None
        except (urllib.error.URLError,TimeoutError): pass
        sleep(2**a)
    return None

# --- state + loop ----------------------------------------------------------------------------------------------------
def load(path=STATE_PATH):
    try: s=json.loads(Path(path).read_text())
    except (OSError,ValueError): s={}
    s.setdefault('boards',{}); s.setdefault('started',{}); s.setdefault('finals',{}); return s

def save(s, now, path=STATE_PATH):
    keep=(now-dt.timedelta(days=10)).isoformat()
    for k in ('started','finals'): s[k]={i:t for i,t in s[k].items() if t>=keep}
    s['boards']={d:m for d,m in s['boards'].items() if d>=(now.astimezone(CT).date()-dt.timedelta(days=3)).isoformat()}
    Path(path).parent.mkdir(parents=True,exist_ok=True); Path(path).write_text(json.dumps(s))

def tick(s, now, fetch=get, post=send, log=print):
    """Refresh the board and send start/final alerts. Returns the games seen."""
    gs=games(now,fetch,log); day=now.astimezone(CT).date().isoformat()
    for g in gs:
        if local(g['start']).date().isoformat()!=day and g['state']=='pre': continue
        if g['state'] in ('in','post') and g['id'] not in s['started'] and now-dt.datetime.fromisoformat(g['start'])<dt.timedelta(hours=1):
            if post(HOOK,payload([start_msg(g)],ping=True)): s['started'][g['id']]=now.isoformat()
        elif g['state'] in ('in','post') and g['id'] not in s['started']:
            s['started'][g['id']]=now.isoformat()                 # found late (already well under way): no stale "starting" alert
        if g['state']=='post' and g['completed'] and g['id'] not in s['finals']:
            if post(HOOK,payload([final_msg(g)],ping=True)): s['finals'][g['id']]=now.isoformat()
    body=payload([board(gs,now)]); mid=s['boards'].get(day)
    if mid: mid=post(HOOK,body,'PATCH',mid)
    if not mid and now.astimezone(CT).hour<6: return gs        # the new day's board starts at 6 AM Central
    if not mid: mid=post(HOOK,body)
    if mid: s['boards'][day]=mid
    return gs

def keep_watching(gs, now):
    """Keep polling while a game is live or starts within the next 2 hours (Central today)."""
    day=now.astimezone(CT).date()
    for g in gs:
        st=dt.datetime.fromisoformat(g['start'])
        if g['state']=='in': return True
        if g['state']=='pre' and local(g['start']).date()==day and st-now<=dt.timedelta(hours=2): return True
    return False

def main():
    s=load(); start=time.time()
    if os.environ.get('NEW_BOARD','').lower() in ('1','true','yes'): s['boards']={}     # post a fresh scoreboard (e.g. after moving channels)
    try:
        while True:
            now=dt.datetime.now(dt.timezone.utc); gs=tick(s,now); save(s,now)
            if not keep_watching(gs,now) or (time.time()-start)/60>=MAX_MINUTES: break
            time.sleep(POLL)
    finally: save(s,dt.datetime.now(dt.timezone.utc))
if __name__=='__main__': main()
