"""Compare complete Jakarta hours within one advertising plan."""
import json
import math
import re
from datetime import timedelta
from statistics import median

COUNTS=('impr','click','cart','orders','spend','gmv')
RATES={'ctr':('click','impr'),'atc':('cart','click'),'cvr':('orders','click'),'roas':('gmv','spend')}

def metrics(points):
    result={}
    for k in COUNTS:
        values=[p.get(k) for p in points]
        result[k]=sum(values) if values and None not in values else None
    for k,(num,den) in RATES.items():
        result[k]=result[num]/result[den] if result[num] is not None and result[den] else None
    return result

def prior_hours(root,day,plan):
    days={}
    for n in range(1,8):
        stamp=day-timedelta(days=n)
        path=root/'分时'/f"{stamp}_{plan['cid']}.json"
        if path.exists():
            data=json.loads(path.read_bytes())
            if data['pid']==plan['pid'] and data['cid']==plan['cid'] and valid(data.get('hours',[])):
                days[str(stamp)]=data['hours']
    return days

def valid(hours):
    return [h.get('hour') for h in hours]==[f'{i:02d}:00' for i in range(24)]

def reference(samples):
    base={}
    for k in COUNTS:
        v=[s[k] for s in samples]
        base[k]=sum(v)/len(v) if v and None not in v else None
    return metrics([base])

# Count thresholds are operational alert defaults. All rate baselines use pooled counts.
def signals(cur,history):
    found=[]
    for key,den,min_den,min_gap in [('impr',None,100,80),('ctr','impr',200,5),
                                    ('atc','click',25,3),('cvr','click',30,3),('roas','spend',20000,50000)]:
        if cur[key] is None:continue
        samples=[s for s in history if s[key] is not None]
        if len(samples)<3:continue
        ref=reference(samples)
        if ref[key] is None or not ref[key]:continue
        if den and (not cur[den] or cur[den]<min_den or not ref[den] or ref[den]<min_den):continue
        if den is None and ref[key]<min_den:continue
        if key=='roas' and ((cur['click'] or 0)<20 or (ref['click'] or 0)<20 or ref['orders'] is None or ref['orders']*cur['spend']/ref['spend']<3):
            continue
        typical=median(s[key] for s in samples)
        spread=median(abs(s[key]-typical) for s in samples)
        actual=cur[key]
        if actual>=typical or typical-actual<spread:continue
        decline=1-actual/ref[key]
        if decline<0.30 or sum(actual<s[key] for s in samples)<math.ceil(.7*len(samples)):continue
        gap=(ref[key]-actual)*(cur[den] if den else 1)
        if gap<min_gap:continue
        units={'impr':'impr','ctr':'click','atc':'cart','cvr':'orders','roas':'gmv'}[key]
        estimated=gap*ref['gmv']/ref[units] if ref[units] and ref['gmv'] is not None else None
        found.append(dict(metric=key,actual=actual,base=ref[key],drop=decline,gap=gap,units=units,
                          gmvGap=estimated,days=len(samples)))
    return sorted(found,key=lambda x:(x['gmvGap'] or 0,x['drop']),reverse=True)

def time_slots(plan,days):
    hours=plan['hours']
    result=[]
    for start in range(0,24,3):
        hist_clicks=[metrics(h[start:start+3])['click'] for h in days.values()]
        samples=[x for x in hist_clicks if x is not None]
        step=1 if len(samples)>=3 and median(samples)>=90 and (metrics(hours[start:start+3])['click'] or 0)>=90 else 3
        for h in range(start,start+3,step):
            cur=metrics(hours[h:h+step])
            history=[metrics(p[h:h+step]) for p in days.values()]
            issues=signals(cur,history)
            result.append(dict(start=h,end=h+step,actual=cur,baseline=reference(history),days=len(history),
                               signals=issues,state='alert' if issues and issues[0]['days']==7 else
                               'watch' if issues else 'low' if len(history)<3 or (cur['click'] or 0)<25 else 'normal'))
    return result

def intent(action,detail):
    if action=='Pause Ad' or action=='Stop Ad':return '暂停'
    if 'resume' in action.lower() or 'restart' in action.lower() or 'Paused -> Ongoing' in detail:return '恢复'
    if 'Budget' in action and '->' in detail:
        before,after=detail.lower().split('->',1)
        if 'unlimited' in before and 'unlimited' not in after:return '收紧'
        if 'unlimited' in after and 'unlimited' not in before:return '放量'
    if action=='Rapid Boost':return '放量' if detail.rstrip().endswith('On') else '收紧'
    change=re.search(r'([\d.,]+)\s*->\s*(?:(?:Rp\.?|IDR)\s*)?([\d.,]+)',detail,re.I)
    if change and ('ROAS' in action or 'Budget' in action):
        if 'Budget' in action:
            a,b=(float(v.replace(',','').replace('.','')) for v in change.groups())
        else:
            a,b=(float(v.replace(',','.')) for v in change.groups())
        if a!=b:return '收紧' if (b>a)==('ROAS' in action) else '放量'
    return '观察'

def effect(event,plan,history,all_events):
    stamp=event['time'];h=int(stamp[11:13]);day=stamp[:10]
    goal=intent(event['action'],event['detail'])
    result=dict(goal=goal,status='待确认',reason='缺少独立的前后分时窗口',days=0)
    others=[int(e['time'][11:13]) for e in all_events if e['time'][:10]==day and any(e[k]!=event[k] for k in ('time','action','detail'))]
    width=min(3,h,23-h)
    while width and any(abs(x-h)<=width for x in others):width-=1
    if not width or not plan:
        if any(abs(x-h)<=1 for x in others):result['reason']='邻近时段有其他调整，影响重叠'
        return result
    def windows(hours):
        return metrics(hours[h-width:h]),metrics(hours[h+1:h+width+1])
    before,after=windows(plan['hours'])
    samples=[windows(hours) for d,hours in history.items()
             if not any(e['time'][:10]==d and abs(int(e['time'][11:13])-h)<=width for e in all_events)]
    result.update(before=before,after=after,start=h-width,split=h,end=h+width+1,days=len(samples))
    if samples:
        a=reference([p[0] for p in samples]);b=reference([p[1] for p in samples])
        result.update(referenceBefore=a,referenceAfter=b)
    target_values=[p.get('targetRoas') for p in plan['hours'][h+1:h+width+1]]
    if target_values and all(t is not None for t in target_values) and len(set(target_values))==1:
        result['target']=target_values[0]
    if goal=='暂停' and after['spend'] is not None:
        result.update(status='花费已停止' if after['spend']==0 else '仍有花费',reason='核对暂停后的完整小时花费');return result
    if goal=='恢复' and before['spend']==0 and after['spend'] is not None:
        result.update(status='已恢复投放' if after['spend']>0 else '尚未恢复花费',reason='核对恢复后完整小时的投放交付，效率需积累样本')
        return result
    if len(samples)<3:
        result['reason']='可比历史不足 3 天';return result
    if goal=='观察':
        result['reason']='排期或配置变更，保留同期表现供观察';return result
    if min(before['click'] or 0,after['click'] or 0)<20 or before['roas'] is None or after['roas'] is None:
        result['reason']='前后窗口点击或花费不足';return result
    if any(v is None for v in (a['gmv'],b['gmv'],a['roas'],b['roas'])) or not a['gmv'] or not before['gmv']:
        result['reason']='同段销售基准不足';return result
    growth=after['gmv']/before['gmv']-1
    normal=b['gmv']/a['gmv']-1
    eff=after['roas']-before['roas']
    extra=eff-(b['roas']-a['roas'])
    result.update(gmvLift=growth,usualLift=normal,roasExcess=extra)
    if goal in ('放量','恢复'):
        better=growth>max(0,normal)
        result['status']='短时放量改善' if better and eff>=0 else '放量伴随效率下降' if better else '未见超出常态的放量'
        result['reason']='对照相同时段的 GMV 增幅和实际 ROAS'
    else:
        result['status']='短时效率改善' if eff>0 and extra>0 else '未见超出常态的效率改善'
        result['reason']='比较实际与历史同期的 ROAS 变化，并核对成交规模'
    if goal in ('放量','恢复') and before['orders'] is not None and after['orders'] is not None and after['orders']<=before['orders'] and better:
        result['status']='GMV 放大，订单未增长'
    if result.get('target') and after['roas']<result['target']:
        result['reason']+='；调整后 ROAS 低于当时目标'
        if result['status']=='短时放量改善':result['status']='放量增长，ROAS 未达标'
    if len(samples)<7:result['status']+=' · 初步'
    return result

def build(root,day,plans,events):
    alerts=[]; lookup={}
    for p in plans:
        if not valid(p['hours']):continue
        history=prior_hours(root,day,p)
        p['slots']=time_slots(p,history)
        p['hourBaseline']=[reference([metrics([v[i]]) for v in history.values()]) for i in range(24)]
        p['comparisonDays']=len(history)
        lookup[p['cid']]=(p,history)
        for slot in p['slots']:
            if slot['signals']:
                issue=slot['signals'][0]
                alerts.append(dict(pid=p['pid'],cid=p['cid'],start=slot['start'],end=slot['end'],state=slot['state'],**issue))
    logs={}
    for e in events:
        cid=e['cid']
        if cid not in logs:
            f=root/'操作记录'/f'{cid}.json'
            logs[cid]=json.loads(f.read_bytes())['events'] if f.is_file() else []
        p,hist=lookup.get(cid,(None,{}))
        e['effect']=effect(e,p,hist,logs[cid])
    return sorted(alerts,key=lambda x:(x['state']=='alert',x['gmvGap'] or 0,x['drop']),reverse=True)
