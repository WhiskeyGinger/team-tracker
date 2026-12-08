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
# 🔔 Owner pings (2026-12-07): #my-teams is the owner's private channel, so EVERY new post @mentions them (the server can sit
# on "Only @mentions"). Edits never ping. OWNER_PINGS=off goes back to pinging on game start and final only.
OWNER_PINGS=os.environ.get('OWNER_PINGS','').strip().lower()!='off'
OWNER_ID=PING_USER_ID if PING_USER_ID.isdigit() else '1575909164377575586'

def owner_ping(body, owner=None):
    owner=OWNER_ID if owner is None else owner
    if not owner: return body
    b=dict(body); tag='<@%s>'%owner; text=b.get('content') or ''
    if tag not in text: b['content']=(tag+' '+text).rstrip()[:2000]
    am=dict(b.get('allowed_mentions') or {}); users=list(am.get('users') or [])
    if owner not in users: users.append(owner)
    am['parse']=[x for x in am.get('parse') or [] if x!='users']; am['users']=users; b['allowed_mentions']=am
    return b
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
LEAGUE={'basketball/nba':'NBA','football/college-football':'College football','baseball/college-softball':'College softball',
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

LEAGUE_ICON={'football/college-football':'🎓','basketball/nba':'🏀','football/nfl':'🏈','baseball/college-softball':'🥎'}
PERIOD_WORD={'basketball':'quarter','football':'quarter','hockey':'period'}

def ordinal(n): return '%d%s'%(n,'th' if 10<=n%100<=20 else {1:'st',2:'nd',3:'rd'}.get(n%10,'th'))

def side(c, college):
    t=c.get('team') or {}
    name=(t.get('location') if college else t.get('shortDisplayName')) or t.get('displayName') or '?'
    rank=((c.get('curatedRank') or {}).get('current')) or 99
    sc=c.get('score'); sc=sc.get('displayValue') if isinstance(sc,dict) else sc
    return {'id':str(t.get('id') or ''),'name':('#%d %s'%(rank,name)) if rank<=25 else name,'score':str(sc if sc not in (None,'') else '0')}

def clock_text(st, status, path):
    """'4th quarter · 4:36 left', 'Halftime', 'OT · 2:10 left', soccer minute, or ESPN's own short text."""
    sport=path.split('/')[0]; word=PERIOD_WORD.get(sport); period=int(status.get('period') or 0); clk=status.get('displayClock') or ''
    short=st.get('shortDetail') or st.get('detail') or ''
    if 'half' in short.lower() and 'time' in short.lower(): return 'Halftime'
    if word and period:
        regular=4 if sport!='hockey' else 3
        when='%s %s'%(ordinal(period),word) if period<=regular else ('OT' if period==regular+1 else '%dOT'%(period-regular))
        return '%s · %s left'%(when,clk) if clk and clk not in ('0:00','0.0') else ('End of '+when if clk else when)
    return short

def parse(event, team, path):
    """One game for `team`, or None if the team is not in it."""
    comp=(event.get('competitions') or [{}])[0]; teams=comp.get('competitors') or []
    names=lambda c:{(c.get('team') or {}).get(k,'') for k in ('displayName','name','shortDisplayName','location')}
    mine=[c for c in teams if names(c)&set(team['match'])]
    if not mine or len(teams)!=2: return None
    me=mine[0]; opp=[c for c in teams if c is not me][0]
    status=event.get('status') or comp.get('status') or {}; st=status.get('type') or {}
    try: start=dt.datetime.fromisoformat(event['date'].replace('Z','+00:00'))
    except (KeyError,ValueError): return None
    college='college' in path
    home=[c for c in teams if c.get('homeAway')=='home'] or [teams[0]]; away=[c for c in teams if c is not home[0]]
    H,A,M,O=side(home[0],college),side(away[0],college),side(me,college),side(opp,college)
    poss=str(((comp.get('situation') or {}).get('possession')) or '')
    return {'id':str(event.get('id')),'team':team['name'],'icon':team['icon'],'league':LEAGUE.get(path,path),
            'league_icon':LEAGUE_ICON.get(path) or ('⚽' if path.startswith('soccer') else team['icon']),'start':start.isoformat(),
            'home':me.get('homeAway')=='home','me':M['name'],'opp':O['name'],'my_score':M['score'],'opp_score':O['score'],
            'away_name':A['name'],'home_name':H['name'],'away_score':A['score'],'home_score':H['score'],
            'possession':(H['name'] if poss==H['id'] else A['name'] if poss==A['id'] else '') if poss else '',
            'state':st.get('state','pre'),'completed':bool(st.get('completed')),'detail':st.get('shortDetail') or st.get('detail') or '',
            'clock':clock_text(st,status,path),'tv':tv(comp),'football':path.startswith('football')}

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

# --- messages (styled like the server's Crunch Time alerts) -----------------------------------------------------------
LIVE_COLOR=15105570; FINAL_COLOR=9807270; UPCOMING_COLOR=3447003

def local(iso): return dt.datetime.fromisoformat(iso).astimezone(CT)
def clock(iso): return local(iso).strftime('%I:%M %p').lstrip('0')+' CT'
def matchup(g): return '%s @ %s'%(g['away_name'],g['home_name'])
def scoreline(g): return '%s %s @ %s %s'%(g['away_name'],g['away_score'],g['home_name'],g['home_score'])
def result(g):
    try: a,b=float(g['my_score']),float(g['opp_score'])
    except ValueError: return ''
    return 'win' if a>b else 'loss' if a<b else 'draw'
def winner_line(g):
    r=result(g)
    if r=='draw': return 'Draw'
    win=g['me'] if r=='win' else g['opp']
    return '**%s** win %s'%(win,'✅' if r=='win' else '❌')
def tv_line(g): return '📺 %s'%g['tv'] if g['tv'] else ''

def live_lines(g):
    return [l for l in ('%s %s · %s'%(g['league_icon'],g['league'],g['clock']),
                        ('🏈 %s ball'%g['possession']) if g['football'] and g['possession'] else '',tv_line(g)) if l]

def card(g):
    """One game as its own card, like the server's Crunch Time posts."""
    if g['state']=='in':
        return {'title':'🔥 LIVE · %s'%scoreline(g),'color':LIVE_COLOR,'description':'\n'.join(live_lines(g))}
    if g['state']=='post':
        return {'title':'🏁 FINAL · %s'%scoreline(g),'color':FINAL_COLOR,'description':'%s %s · %s'%(g['league_icon'],g['league'],winner_line(g))}
    return {'title':'🕒 %s · %s'%(clock(g['start']),matchup(g)),'color':UPCOMING_COLOR,
            'description':'\n'.join(l for l in ('%s %s'%(g['league_icon'],g['league']),tv_line(g)) if l)}

def board(gs, now):
    """The daily scoreboard message: a header line, one card per game today (live first), and a 'This week' card.
    Returns (content, embeds). Discord allows 10 cards per message."""
    lt=now.astimezone(CT); today=lt.date()
    todays=[g for g in gs if local(g['start']).date()==today]; later=[g for g in gs if local(g['start']).date()>today]
    order={'in':0,'pre':1,'post':2}
    cards=[card(g) for g in sorted(todays,key=lambda g:(order.get(g['state'],1),g['start']))][:9]
    rows=['%s %s · %s %s%s'%(g['league_icon'],matchup(g),local(g['start']).strftime('%a %b ')+str(local(g['start']).day),clock(g['start']),
                             (' · 📺 '+g['tv']) if g['tv'] else '') for g in later[:12]]
    week={'title':'📅 This week','color':UPCOMING_COLOR,'description':('\n'.join(rows) or 'No more games this week.')[:4000],
          'footer':{'text':'Updated %s · scores from ESPN'%lt.strftime('%I:%M %p CT').lstrip('0')}}
    if not todays: cards=[{'title':'No games for your teams today','color':UPCOMING_COLOR}]
    head='**📺 My Teams · %s**'%(lt.strftime('%a %b ')+str(lt.day))
    return head, cards+[week]

def start_msg(g):
    return {'title':'🟢 STARTING · %s'%matchup(g),'color':LIVE_COLOR,
            'description':'\n'.join(l for l in ('%s %s · %s'%(g['league_icon'],g['league'],clock(g['start'])),tv_line(g)) if l)}

def final_msg(g):
    return {'title':'🏁 FINAL · %s'%scoreline(g),'color':FINAL_COLOR,'description':'%s %s · %s'%(g['league_icon'],g['league'],winner_line(g))}

def payload(embeds, ping=False):
    m={'username':'Team Tracker','allowed_mentions':{'parse':[]},'embeds':embeds}
    if ping and PING_USER_ID.isdigit(): m['content']='<@%s>'%PING_USER_ID; m['allowed_mentions']={'parse':[],'users':[PING_USER_ID]}
    return m

# --- Discord ---------------------------------------------------------------------------------------------------------
def send(hook, body, method='POST', message_id=None, opener=urllib.request.urlopen, sleep=time.sleep):
    """POST a message (returns its id) or PATCH an existing one (returns its id). None on failure."""
    if not hook: print('[no webhook]',method,json.dumps(body,ensure_ascii=False)[:500]); return message_id or 'dry'
    if method=='POST' and not message_id and OWNER_PINGS: body=owner_ping(body)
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
    head,cards=board(gs,now); body=payload(cards); body['content']=head; mid=s['boards'].get(day)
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
