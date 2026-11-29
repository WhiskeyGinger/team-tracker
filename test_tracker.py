import unittest, datetime as dt, json
import tracker as T

UTC=dt.timezone.utc
NOW=dt.datetime(2026,11,29,0,30,tzinfo=UTC)          # Sat Nov 28, 6:30 PM Central
def ev(i, home, away, start, state='pre', completed=False, detail='7:00 PM CST', hs='0', as_='0', tv=('ESPN',)):
    return {'id':i,'date':start,'status':{'type':{'state':state,'completed':completed,'shortDetail':detail}},
            'competitions':[{'broadcasts':[{'market':'national','names':list(tv)}],'competitors':[
                {'homeAway':'home','score':hs,'team':{'displayName':home,'shortDisplayName':home.split()[-1]}},
                {'homeAway':'away','score':as_,'team':{'displayName':away,'shortDisplayName':away.split()[-1]}}]}]}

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
        f=fetcher({'basketball/nba':[ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T00:00Z','in',detail='Q2 4:12',hs='48',as_='41')],
                   'football/college-football':[ev('2','LSU Tigers','Oklahoma Sooners','2026-11-28T18:00Z','post',True,'Final',hs='17',as_='24',tv=('ABC',))],
                   'football/nfl':[ev('3','Pittsburgh Steelers','Baltimore Ravens','2026-12-01T01:15Z',tv=('NBC',))],
                   'soccer/ger.1':[ev('4','Bayern Munich','Borussia Dortmund','2026-11-29T17:30Z',tv=())]})
        gs=T.games(NOW,f,log=lambda *a:None,cache={}); b=T.board(gs,NOW); txt=json.dumps(b,ensure_ascii=False)
        self.assertIn('🔴 **LIVE** · Q2 4:12 · 📺 ESPN',txt); self.assertIn('Thunder 48 – 41 Nuggets',txt)
        self.assertIn('🏁 **FINAL** ✅ W · **Sooners 24 – 17 Tigers**',txt); self.assertIn('Sooners @ Tigers',txt)
        self.assertIn('📅 This week',txt); self.assertIn('Steelers vs Ravens',txt); self.assertIn('📺 NBC',txt)
        self.assertEqual(b['color'],15548997)
    def test_alerts_once_and_board_edited_in_place(self):
        calls=[]
        def post(hook,body,method='POST',mid=None): calls.append((method,mid,body['embeds'][0]['title'])); return mid or 'm%d'%len(calls)
        live=fetcher({'basketball/nba':[ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T00:20Z','in',detail='Q1 9:00',hs='4',as_='2')]})
        s=T.load('/nonexistent/x.json')
        T._CACHE.clear(); T.tick(s,NOW,live,post,log=lambda *a:None); T.tick(s,NOW+dt.timedelta(minutes=2),live,post,log=lambda *a:None)
        titles=[c[2] for c in calls]
        self.assertEqual(sum('is starting' in t for t in titles),1)
        self.assertEqual([c[0] for c in calls if c[2].startswith('📺')],['POST','PATCH'])
        T._CACHE.clear(); done=fetcher({'basketball/nba':[ev('1','Oklahoma City Thunder','Denver Nuggets','2026-11-29T00:20Z','post',True,'Final',hs='112',as_='108')]})
        T.tick(s,NOW+dt.timedelta(hours=3),done,post,log=lambda *a:None); T.tick(s,NOW+dt.timedelta(hours=3,minutes=2),done,post,log=lambda *a:None)
        finals=[c[2] for c in calls if c[2].startswith('🏁')]
        self.assertEqual(finals,['🏁 FINAL ✅ W · 🏀 Thunder 112 – 108 Nuggets'])
    def test_no_stale_start_alert_for_game_found_late(self):
        calls=[]; post=lambda h,b,m='POST',mid=None:(calls.append(b['embeds'][0]['title']),'x')[1]
        T._CACHE.clear(); late=fetcher({'football/nfl':[ev('9','Pittsburgh Steelers','Cleveland Browns','2026-11-28T21:00Z','in',detail='Q4 2:00')]})
        T.tick(T.load('/nonexistent/x.json'),NOW,late,post,log=lambda *a:None)
        self.assertFalse([t for t in calls if 'is starting' in t])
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

if __name__=='__main__': unittest.main()
