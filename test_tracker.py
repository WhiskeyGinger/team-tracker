import unittest, datetime as dt, json
import tracker as T

UTC=dt.timezone.utc
NOW=dt.datetime(2026,11,29,0,30,tzinfo=UTC)          # Sat Nov 28, 6:30 PM Central
LOC={'Oklahoma Sooners':'Oklahoma','Missouri Tigers':'Missouri','LSU Tigers':'LSU'}
def ev(i, home, away, start, state='pre', completed=False, detail='7:00 PM CST', hs='0', as_='0', tv=('ESPN',), period=0, clock='', ranks=(99,99), poss=None):
    team=lambda n,k:{'id':k,'displayName':n,'shortDisplayName':n.split()[-1],'location':LOC.get(n,' '.join(n.split()[:-1]))}
    return {'id':i,'date':start,'status':{'period':period,'displayClock':clock,'type':{'state':state,'completed':completed,'shortDetail':detail}},
            'competitions':[{'broadcasts':[{'market':'national','names':list(tv)}],'situation':{'possession':poss} if poss else {},'competitors':[
                {'homeAway':'home','score':hs,'curatedRank':{'current':ranks[0]},'team':team(home,'1')},
                {'homeAway':'away','score':as_,'curatedRank':{'current':ranks[1]},'team':team(away,'2')}]}]}

def fetcher(by_path):
    def fetch(url):
        for path,events in by_path.items():
            if '/%s/scoreboard'%path in url:
                day=url.split('dates=')[1][:8]
                return {'events':[e for e in events if T.local(e['date'].replace('Z','+00:00')).strftime('%Y%m%d')==day]}
        return {'events':[]}
    return fetch

class Tracker(unittest.TestCase):
    def test_parse_and_filter_and_tv(self):
        e=ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T01:00Z',tv=('ESPN','FDSN Oklahoma'))
        g=T.parse(e,T.TEAMS[0],'basketball/nba')
        self.assertEqual((g['me'],g['opp'],g['home'],g['tv'],g['league']),('Thunder','Nuggets',True,'ESPN, FDSN Oklahoma','NBA'))
        self.assertIsNone(T.parse(ev('2','Boston Celtics','Denver Nuggets','2026-11-29T01:00Z'),T.TEAMS[0],'basketball/nba'))
    def test_board_live_upcoming_final_and_week(self):
        f=fetcher({'basketball/nba':[ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T00:00Z','in',detail='Q2 4:12',hs='48',as_='41',period=2,clock='4:12')],
                   'football/college-football':[ev('2','Missouri Tigers','Oklahoma Sooners','2026-11-28T18:00Z','post',True,'Final',hs='31',as_='34',tv=('SEC Network',),ranks=(23,17))],
                   'football/nfl':[ev('3','Pittsburgh Steelers','Baltimore Ravens','2026-12-01T01:15Z',tv=('NBC',))],
                   'soccer/ger.1':[ev('4','Bayern Munich','Borussia Dortmund','2026-11-29T17:30Z',tv=())]})
        gs=T.games(NOW,f,log=lambda *a:None,cache={}); head,b=T.board(gs,NOW); txt=json.dumps(b,ensure_ascii=False)
        self.assertEqual(head,'**📺 My Teams · Sat Nov 28**'); self.assertEqual([c['title'][:7] for c in b[:2]],['🔥 LIVE ','🏁 FINAL']); self.assertEqual(b[-1]['title'],'📅 This week')
        self.assertIn('🔥 LIVE · Nuggets 41 @ Thunder 48',txt); self.assertIn('🏀 NBA · 2nd quarter · 4:12 left\\n📺 ESPN',txt)
        self.assertIn('🏁 FINAL · #17 Oklahoma 34 @ #23 Missouri 31',txt); self.assertIn('🎓 College football · **#17 Oklahoma** win ✅',txt)
        self.assertIn('📅 This week',txt); self.assertIn('Ravens @ Steelers',txt); self.assertIn('📺 NBC',txt)
        self.assertEqual((b[0]['color'],b[1]['color']),(T.LIVE_COLOR,T.FINAL_COLOR))
    def test_football_possession_and_clock(self):
        g=T.parse(ev('5','Missouri Tigers','Oklahoma Sooners','2026-11-29T00:00Z','in',hs='31',as_='31',tv=('SEC Network',),period=4,clock='4:36',ranks=(23,17),poss='2'),
                  T.TEAMS[1],'football/college-football')
        self.assertEqual(T.live_lines(g),['🎓 College football · 4th quarter · 4:36 left','🏈 #17 Oklahoma ball','📺 SEC Network'])
        self.assertEqual(T.clock_text({'shortDetail':'Halftime'},{'period':2,'displayClock':'0:00'},'football/nfl'),'Halftime')
        self.assertEqual(T.clock_text({},{'period':5,'displayClock':'2:10'},'basketball/nba'),'OT · 2:10 left')
    def test_alerts_once_and_board_edited_in_place(self):
        calls=[]
        def post(hook,body,method='POST',mid=None):
            calls.append((method,mid,('BOARD ' if 'content' in body else '')+body['embeds'][0]['title'])); return mid or 'm%d'%len(calls)
        live=fetcher({'basketball/nba':[ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T00:20Z','in',detail='Q1 9:00',hs='4',as_='2')]})
        s=T.load('/nonexistent/x.json')
        T._CACHE.clear(); T.tick(s,NOW,live,post,log=lambda *a:None); T.tick(s,NOW+dt.timedelta(minutes=2),live,post,log=lambda *a:None)
        titles=[c[2] for c in calls]
        self.assertEqual(sum(t.startswith('🟢 STARTING') for t in titles),1)
        self.assertEqual([c[0] for c in calls if c[2].startswith('BOARD')],['POST','PATCH'])
        T._CACHE.clear(); done=fetcher({'basketball/nba':[ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T00:20Z','post',True,'Final',hs='112',as_='108')]})
        T.tick(s,NOW+dt.timedelta(hours=3),done,post,log=lambda *a:None); T.tick(s,NOW+dt.timedelta(hours=3,minutes=2),done,post,log=lambda *a:None)
        finals=[c[2] for c in calls if c[2].startswith('🏁')]
        self.assertEqual(finals,['🏁 FINAL · Nuggets 108 @ Thunder 112'])
    def test_no_stale_start_alert_for_game_found_late(self):
        calls=[]; post=lambda h,b,m='POST',mid=None:(calls.append(b['embeds'][0]['title']),'x')[1]
        T._CACHE.clear(); late=fetcher({'football/nfl':[ev('9','Pittsburgh Steelers','Cleveland Browns','2026-11-28T21:00Z','in',detail='Q4 2:00')]})
        T.tick(T.load('/nonexistent/x.json'),NOW,late,post,log=lambda *a:None)
        self.assertFalse([t for t in calls if t.startswith('🟢 STARTING')])
    def test_keep_watching(self):
        soon=T.parse(ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T02:00Z'),T.TEAMS[0],'basketball/nba')
        later=T.parse(ev('2','Oklahoma City Thunder','Denver Nuggets','2026-11-29T05:00Z'),T.TEAMS[0],'basketball/nba')
        self.assertTrue(T.keep_watching([soon],NOW)); self.assertFalse(T.keep_watching([later],NOW))
    def test_ping_only_when_configured(self):
        self.assertNotIn('content',T.payload([{}],ping=True))
        T.PING_USER_ID='123'
        try: self.assertEqual(T.payload([{}],ping=True)['content'],'<@123>'); self.assertNotIn('content',T.payload([{}]))
        finally: T.PING_USER_ID=''
    def test_board_waits_for_morning(self):
        calls=[]; post=lambda h,b,m='POST',mid=None:(calls.append(b),'x')[1]
        T.tick(T.load('/nonexistent/x.json'),dt.datetime(2026,11,29,8,0,tzinfo=UTC),fetcher({}),post,log=lambda *a:None)   # 2 AM Central
        self.assertEqual(calls,[])

class Requests(unittest.TestCase):
    def test_one_day_per_request_and_week_cached(self):
        urls=[]; f=lambda u:(urls.append(u),{'events':[]})[1]; cache={}
        T.games(NOW,f,log=lambda *a:None,teams=[T.TEAMS[0]],cache=cache)
        self.assertEqual(len(urls),8); self.assertTrue(all('dates=' in u and '-' not in u.split('dates=')[1] for u in urls))
        T.games(NOW+dt.timedelta(minutes=2),f,log=lambda *a:None,teams=[T.TEAMS[0]],cache=cache)
        self.assertEqual(len(urls),9)                                   # only today is fetched again



class OwnerPingTest(unittest.TestCase):
    def test_owner_ping(self):
        import tracker as T
        b = T.owner_ping({'username': 'Team Tracker', 'allowed_mentions': {'parse': []}, 'embeds': []}, owner='7')
        self.assertEqual(b['content'], '<@7>')
        self.assertEqual(b['allowed_mentions'], {'parse': [], 'users': ['7']})
        b2 = T.owner_ping({'content': '<@7>', 'allowed_mentions': {'parse': [], 'users': ['7']}}, owner='7')
        self.assertEqual((b2['content'], b2['allowed_mentions']['users']), ('<@7>', ['7']))
        self.assertTrue(T.OWNER_ID)


if __name__=='__main__': unittest.main()
