import os, json, re, time, urllib.request, sys, subprocess
from pathlib import Path
from datetime import datetime, timezone, timedelta
from collections import Counter
from itertools import combinations
from cup_fixtures import merge_cup
AST=timezone(timedelta(hours=3))
def read(p): return json.loads(Path(p).read_text())
def stamp(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def ast(s): return stamp(s).astimezone(AST).isoformat()
def check(ok,msg):
    if not ok: raise ValueError(msg)
def api(path):
    time.sleep(7)
    req=urllib.request.Request('https://api.football-data.org/v4/'+path,headers={'X-Auth-Token':os.environ['FOOTBALL_DATA_TOKEN']})
    with urllib.request.urlopen(req,timeout=60) as r: return json.load(r)
def dump(x): return json.dumps(x,ensure_ascii=False,indent=2)+'\n'
def summary(s):
    print(s)
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f: f.write(s+'\n\n')
def compute():
    mapping=read('ops/team_mapping.json')
    ids=read('ops/match_id_map.json')
    oldt=read('site/feed/tables.json')
    oldm=read('site/feed/matches.json')
    old={str(m['id']):m for m in oldm['matches']}
    names=dict(re.findall(r"(\w+):\s*\['([^']+)'",Path('src/js/00-teams.js').read_text()))
    tables={'schema':'rm360-tables/1','source':'football-data.org'}
    matches=[]
    dates=[]
    overdue=[]
    for comp,kind,n in [('PD','liga',20),('CL','ucl',36)]:
        mp=mapping[comp]
        for v in mp.values():
            for k in ['tables','matches']: check(v[k] in names,'Unresolved Arabic code '+v[k])
            check(names[v['matches']]==v['arabic'],'Arabic mapping mismatch')
        def code(t,k): return mp[str(t['id'])][k]
        standings=api('competitions/'+comp+'/standings?season=2026')
        finished=api('competitions/'+comp+'/matches?season=2026&status=FINISHED')['matches']
        check(finished and all(m['status']=='FINISHED' for m in finished),'Incomplete finished matches')
        check(len({m['id'] for m in finished})==len(finished),'Duplicate finished IDs')
        finished_by_id={m['id']:m for m in finished}
        counts=Counter(str(m[k]['id']) for m in finished for k in ['homeTeam','awayTeam'])
        rows=[r for s in standings['standings'] if s['type']=='TOTAL' for r in s['table']]
        check(len(rows)==n and {str(r['team']['id']) for r in rows}==set(mp),'Incomplete standings '+comp)
        out=[]
        for r in rows:
            i=str(r['team']['id'])
            check(r['playedGames']==counts[i],'Played mismatch '+comp+' '+i)
            row=dict(r=r['position'],t=code(r['team'],'tables'),p=r['playedGames'],w=r['won'],d=r['draw'],l=r['lost'],pts=r['points'],gf=r['goalsFor'],ga=r['goalsAgainst'])
            check(row['p']==row['w']+row['d']+row['l'] and row['pts']==3*row['w']+row['d'],'Invalid arithmetic')
            out.append(row)
        check(sum(r['p'] for r in out)==2*len(finished),'Finished total mismatch')
        check(sum(r['w'] for r in out)==sum(r['l'] for r in out) and sum(r['d'] for r in out)%2==0 and sum(r['gf'] for r in out)==sum(r['ga'] for r in out),'Unbalanced table')
        check(len({r['t'] for r in out})==n,'Duplicate table code')
        for i,r in enumerate(out):
            check(r['r']==i+1 or (i>0 and r['r']==out[i-1]['r'] and r['pts']==out[i-1]['pts'] and r['gf']==out[i-1]['gf'] and r['gf']-r['ga']==out[i-1]['gf']-out[i-1]['ga']),'Invalid ranking')
        latest=max(stamp(m['utcDate']) for m in finished).astimezone(AST).isoformat()
        dates.append(latest)
        tables[kind]=out
        tables[kind+'UpdatedAt']=latest
        summary(f'{comp}: {len(finished)} finished, {n} clubs, max played {max(r["p"] for r in out)}, as of {latest}')
        fixtures=api('teams/86/matches?competitions='+comp+'&season=2026')['matches']
        check(len(fixtures)>= (38 if comp=='PD' else 8),'Partial fixture list')
        check(len({m['id'] for m in fixtures})==len(fixtures),'Duplicate source fixture IDs')
        for m in fixtures:
            fid=str(m['id']); sid=ids.get(fid,fid)
            check(re.fullmatch(r'[0-9]{4,12}',sid),'Invalid ID')
            h,a=code(m['homeTeam'],'matches'),code(m['awayTeam'],'matches')
            check((h=='RMA') != (a=='RMA'),'Not Real Madrid fixture')
            prior=old.get(sid)
            if prior:
                check((prior['c'],prior['h'],prior['a'])==(kind,h,a),'ID collision '+sid)
                if fid not in ids: check(abs(stamp(prior['d'])-stamp(m['utcDate']))<=timedelta(hours=36),'ID collision date '+sid)
            ids[fid]=sid
            # The competition's verified finished feed can lead the team fixture feed.
            confirmed=finished_by_id.get(m['id'])
            if confirmed:
                check(confirmed['homeTeam']['id']==m['homeTeam']['id'] and confirmed['awayTeam']['id']==m['awayTeam']['id'],'Finished fixture identity mismatch '+fid)
                if m['status']=='FINISHED':
                    check(m['score']['fullTime']==confirmed['score']['fullTime'],'Conflicting final scores '+fid)
                else:
                    summary('Using competition FINISHED record for stale team fixture '+fid)
                    m=confirmed
            status=m['status']
            check(status in ['FINISHED','TIMED','SCHEDULED','POSTPONED','SUSPENDED','IN_PLAY','PAUSED'],'Unknown status '+status)
            x=dict(id=sid,c=kind,d=ast(m['utcDate']),h=h,a=a,tc=status in ['FINISHED','TIMED','IN_PLAY','PAUSED'])
            if status=='FINISHED':
                score=m['score']['fullTime']
                check(all(type(score[k]) is int and 0<=score[k]<=20 for k in ['home','away']),'Invalid score')
                check(stamp(x['d'])<=datetime.now(timezone.utc),'Future result')
                x.update(hs=score['home'],**{'as':score['away']})
                if prior and 'goals' in prior:
                    check(len(prior['goals']['home'])==x['hs'] and len(prior['goals']['away'])==x['as'],'Goal minutes conflict')
                    x['goals']=prior['goals']
            elif prior and ('hs' in prior or 'goals' in prior): raise ValueError('Lost existing result '+sid)
            if status in ['TIMED','IN_PLAY','PAUSED'] and stamp(x['d']) < datetime.now(timezone.utc)-timedelta(hours=5):
                overdue.append(f'{fid}: {h}-{a} ({status}, kickoff {x["d"]})')
            matches.append(x)
    matches,cup_verified=merge_cup(matches+[m for m in old.values() if m['c']=='cup'],read('ops/cup_fixtures.json'),names)
    check(set(old)<= {m['id'] for m in matches},'Existing fixtures missing')
    check(len(matches)<=90 and len({m['id'] for m in matches})==len(matches),'ID collision or excess fixtures')
    for a,b in combinations(matches,2):
        check(not ((a['c'],a['h'],a['a'])==(b['c'],b['h'],b['a']) and abs(stamp(a['d'])-stamp(b['d']))<=timedelta(hours=36)),'Duplicate fixture')
    tables['updatedAt']=max(dates,key=stamp)
    matches.sort(key=lambda m:(stamp(m['d']),m['id']))
    newm={'schema':'rm360-matches/1','updatedAt':max(stamp(tables['updatedAt']),cup_verified).isoformat(),'matches':matches}
    changes={}
    for p,new,olddata in [('site/feed/tables.json',tables,oldt),('site/feed/matches.json',newm,oldm),('ops/match_id_map.json',ids,read('ops/match_id_map.json'))]:
        if new!=olddata: changes[p]=dump(new)
    summary('Changed files: '+(', '.join(changes) or 'NO CHANGE'))
    for m in matches:
        if m['id'] in ['72478740','564855']: summary(str(m))
    if overdue: summary('Unresolved overdue fixtures (no unverified score published): '+ '; '.join(overdue))
    return changes, overdue
def git(*args): subprocess.run(['git',*args],check=True)
mode=sys.argv[1]
if mode=='dry-run':
    changes, overdue=compute()
    import difflib
    for p,s in changes.items():
        summary('### '+p+'\n\n```diff\n'+''.join(difflib.unified_diff(Path(p).read_text().splitlines(True),s.splitlines(True)))+'\n```')
    check(not overdue,'Overdue fixtures require source review: '+ '; '.join(overdue))
elif mode=='publish':
    branch=os.environ['GITHUB_REF_NAME']
    check(branch in ('main','preview/frontend-aliases'),'Publish restricted to approved branches')
    for attempt in range(2):
        git('fetch','origin',branch)
        git('rebase','origin/'+branch)
        changes, overdue=compute()
        if not changes: break
        for p,s in changes.items(): Path(p).write_text(s)
        git('add','--',*changes)
        git('commit','-m','Update verified football data')
        try:
            git('push','origin','HEAD:refs/heads/'+branch)
            break
        except subprocess.CalledProcessError:
            if attempt: raise
            git('reset','--hard','origin/'+branch)
    # Publish other validated updates first, but do not mark stale results as a successful run.
    check(not overdue,'Overdue fixtures require source review: '+ '; '.join(overdue))
else: raise ValueError('Invalid mode')
