"""Inspect one local R8 capture. No dependencies, no upload, no cross-session merge."""
import argparse,csv,math,struct,sys
from collections import Counter,defaultdict
from pathlib import Path

HEAD=struct.Struct('<16q')
RX=struct.Struct('<14q')
DRAW=struct.Struct('<28q')
N=8192
SIZE=HEAD.size+N*(RX.size+DRAW.size)
RECV='key id16 first_qpc sample_qpc lost recovered compressed_depth enqueue_qpc dequeue_qpc flags epoch decoded_qpc replaced_by replace_phase'.split()
GPU='draw_key early wait_start_qpc wait_end_qpc wait_result draw_start_qpc commands_qpc last_pending_qpc complete_seen_qpc present_pre_qpc present_return_qpc hr present_id target_qpc budget_us flight_depth observed_qpc present_refresh sync_refresh sync_qpc discontinuities gpu_us convert_us easu_us output_us decision draw_lock_us present_lock_us'.split()
assert len(RECV)==14 and len(GPU)==28

def parse(data):
    if len(data)!=SIZE:raise ValueError('长度不符，可能未写完或版本不同')
    h=HEAD.unpack_from(data)
    if h[:5]!=(808,1,8192,14,28) or not 0<h[5]<10**12 or h[7] not in (2,6,7,8) or h[11]<1:
        raise ValueError('无效的 R8 文件头或时钟')
    rows=[]
    for key in range(max(1,h[11]-N+1),h[11]+1):
        k=key%N
        r=RX.unpack_from(data,HEAD.size+k*RX.size)
        d=DRAW.unpack_from(data,HEAD.size+N*RX.size+k*DRAW.size)
        if r[0]!=key:raise ValueError('环形记录序号断裂')
        if d[0]!=key or r[11]<0:d=(0,)*28
        rows.append((r,d))
    return h,rows

def analyze(h,rows):
    hz=h[5];stats=defaultdict(list);counts=Counter();details=[]
    previous=None;previous_id=None;unwrapped=None;last_present=None;epoch=None
    def ms(delta):return delta*1000/hz
    def elapsed(name,start,end):
        if 0<start<=end:stats[name].append(ms(end-start))
    seen_ids=Counter(d[12] for r,d in rows if d[9] and d[11]==0 and d[12]>0)
    # Source progression follows dequeue order. Timestamps below are all QPC ticks.
    for r,d in rows:
        if epoch!=r[10]:
            epoch=r[10];previous_id=None;unwrapped=None
            counts['epochs']+=1
        sid=None;event=''
        if 0<=r[1]<=65535 and r[3]>0:
            if previous_id is None:unwrapped=r[1];event='start'
            else:
                step=(r[1]-previous_id)&65535
                if step==0:event='repeated_id';counts['repeat_id']+=1
                elif step>=32768:event='reverse_or_reset';counts['reverse']+=1;unwrapped=r[1]
                else:
                    unwrapped+=step
                    if step>1:event='gap';counts['source_gaps']+=1;counts['source_missing_ids']+=step-1
            sid=unwrapped;previous_id=r[1]
        else:
            event='unknown';previous_id=unwrapped=None;counts['unknown_id']+=1
        counts['ambiguous']+=int(r[11]<0)
        counts['replaced']+=int(r[12]>0)
        counts['slot_replaced']+=int(r[12]>0 and r[13]==1)
        counts['decoded']+=int(r[11]>0)
        if r[6]>0:stats['compressed_depth'].append(r[6])
        elapsed('first_to_sample',r[2],r[3]);elapsed('queue',r[7],r[8]);elapsed('decode',r[8],r[11])
        guard=None;matches=None
        if d[0] and h[7]==8:
            guard=(d[25]>>8)&65535;matches=d[25]>>24
            d=d[:25]+(d[25]&255,)+d[26:]
            stats['feedback_guard'].append(guard/1000)
        if d[0]:
            counts['draw_rows']+=1;counts['early']+=int(d[1]==1)
            counts['kept']+=int(d[25]==2);counts['superseded']+=int(d[25]==3)
            counts['early_abort']+=int(d[25]==4)
            stats['flight_depth'].append(d[15])
            elapsed('ready_to_draw',r[11],d[5]);elapsed('slot',d[2],d[3])
            if d[5]:stats['draw_lock'].append(d[26]/1000)
            if d[9]:stats['present_lock'].append(d[27]/1000)
            elapsed('draw_to_commands',d[5],d[6]);elapsed('commands_to_seen',d[6],d[8])
            elapsed('event_bracket',d[7],d[8]);elapsed('present_call',d[9],d[10])
            if d[21]>0:
                for i,name in enumerate(('gpu','convert','easu','output'),21):stats[name].append(d[i]/1000)
        if d[9] and d[13]:
            counts['targets']+=1;counts['cpu_late']+=int(d[9]>d[13])
        if d[9] and d[11]!=0:counts['nonzero_hr']+=1
        is_ok=bool(d[9] and d[10]>=d[9] and d[11]==0)
        matched=bool(is_ok and d[12]>0 and seen_ids[d[12]]==1 and d[17]==d[18] and d[17]>0 and d[9]<=d[19]<=d[16])
        if is_ok:
            counts['accepted']+=1
            elapsed('enqueue_to_return',r[7],d[10]);elapsed('enqueue_to_observe',r[7],d[16])
        if matched:
            counts['matched']+=1;elapsed('enqueue_to_sync',r[7],d[19])
        details.append({'feedback_guard_us':guard,'feedback_pairs_since_reset':matches,'id_unwrapped':sid,'source_event':event,'matched':int(matched),
                        'refresh_delta':None,'sync_delta_ms':None,'pair_status':'',
                        **dict(zip(RECV,r)),**dict(zip(GPU,d if d[0] else [None]*28))})
    # Preserve real submission order even for reordered decoder output.
    for i in sorted((i for i,(_,d) in enumerate(rows) if d[9]>0),key=lambda i:rows[i][1][9]):
        r,d=rows[i]
        if d[11]!=0 or d[10]<d[9]:
            previous=last_present=None;continue
        if last_present and last_present[0]==r[10]:elapsed('present_gap',last_present[1],d[9])
        last_present=(r[10],d[9])
        if not details[i]['matched']:
            previous=None;continue
        if previous:
            e,last=previous
            if e!=r[10] or d[20]!=last[20]:status='reset'
            elif d[12]!=last[12]+1:status='nonadjacent'
            elif d[17]<=last[17] or d[19]<=last[19]:status='invalid'
            else:
                dr=d[17]-last[17];dt=ms(d[19]-last[19])
                if dr>240 or not 4<=dt/dr<=45:status='invalid'
                else:
                    status='adjacent';stats['sync_gap'].append(dt);stats['refresh_period'].append(dt/dr)
                    counts['one' if dr==1 else 'two' if dr==2 else 'long']+=1
                    details[i].update(refresh_delta=dr,sync_delta_ms=round(dt,5))
            details[i]['pair_status']=status;counts[status]+=1
        previous=(r[10],d)
    return counts,stats,details

def quantiles(v):
    v=sorted(v)
    return [v[math.ceil(len(v)*p/100)-1] for p in (50,95,99)] if v else []

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace',type=Path)
    parser.add_argument('--csv',type=Path,help='逐帧输出，新文件，不覆盖已有文件')
    a=parser.parse_args()
    try:
        if a.trace.stat().st_size!=SIZE:raise ValueError('长度不符，请核对文件是否写完')
        h,rows=parse(a.trace.read_bytes())
        c,stats,details=analyze(h,rows)
        if a.csv:
            with a.csv.open('x',encoding='utf-8-sig',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=['qpc_hz','session_generation',*details[0]])
                writer.writeheader()
                for row in details:writer.writerow(dict(qpc_hz=h[5],session_generation=h[6],**row))
    except (ValueError,OSError) as exc:parser.error(str(exc))
    print(f'R8/R9  会话 {h[6]}  初始化模式 {h[7]}  DXGI limit {h[9]}  QPC {h[5]} Hz')
    print(f'保留 {len(rows)} / {h[11]} 条取包记录，代次 {c["epochs"]}。以下帧统计只用保留窗口。')
    print(f'源序号重复 {c["repeat_id"]}，反向或重置 {c["reverse"]}，跳号段 {c["source_gaps"]}，未知 {c["unknown_id"]}，多输出歧义 {c["ambiguous"]}')
    print(f'解码标记 {c["decoded"]}，就绪替换 {c["replaced"]}，其中等槽 {c["slot_replaced"]}')
    print(f'提前绘制 {c["early"]}，保留 {c["kept"]}，让给新帧 {c["superseded"]}，其他作废 {c["early_abort"]}')
    print(f'CPU 调用前已过目标 {c["cpu_late"]}/{c["targets"]}，Present 非零返回 {c["nonzero_hr"]}')
    print(f'S_OK {c["accepted"]}，严格匹配 {c["matched"]}，未匹配 {c["accepted"]-c["matched"]}，非相邻 {c["nonadjacent"]}，断序 {c["reset"]}，无效 {c["invalid"]}')
    print(f'相邻匹配 {c["adjacent"]}，一拍 {c["one"]}，两拍 {c["two"]}，三拍及以上 {c["long"]}')
    print('整次会话 DXGI 轮询',h[13],'次，累计 / 最大耗时',h[14], '/',h[15],'μs')
    print('指标                         n      P50      P95      P99  （depth 为帧数，其他为 ms）')
    for key,v in stats.items():
        if v:print(f'{key:24} {len(v):5}',*(f'{x:8.3f}' for x in quantiles(v)))
    print('同步数据只反映可匹配的 DXGI 刷新。未匹配、跳号和多拍均需结合原始记录解释，不能直接推算面板丢帧或输入延迟。')
if __name__=='__main__':main()
