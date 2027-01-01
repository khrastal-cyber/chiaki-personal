"""C++17 offline tests of generated R9 code and isolated package preparation."""
import ast, hashlib, os, re, shutil, subprocess, sys, tempfile, zipfile, shlex
from pathlib import Path
import xml.etree.ElementTree as ET
root=Path(__file__).resolve().parent
def text(name):return (root/name).read_text(encoding='utf-8')
def literal(name):return ast.literal_eval(ast.parse(text('source/'+name+'.py')).body[0].value)
cpp=literal('gpu')
ui=literal('stream-interface')
assert 'gpuStats=new ulong[115]' in ui and 'count!=113&&count!=115' in cpp
assert 'if(count==115){out[113]' in cpp and 'if(count>=113){out[109]' in cpp
assert 'if(fgSession>=5)RecordFg14(now,dt);' in ui and 'now-z.end<10' in ui
assert 'if(fgAhead){EDGE_PS(fgFine,fg_early_final);}' in cpp
assert 'if(fgAhead){EDGE_PS(fgMidY,fg_early_y);}' in cpp
assert 'fgThin16=fgMode==7;gpu->fgEdge15=fgMode>=6;gpu->fgAhead=fgMode>=5;' in cpp
assert 'if(fgEdge15){EDGE_PS(fgMidY,fg_edge_y);}' in cpp and 'if(fgEdge15){EDGE_PS(fgMidUV,fg_edge_uv);}' in cpp
assert 'if(!fast77&&!(fgEdge15&&wakeVideo))' in cpp
assert 'if(fgEdge15&&!resumeReal)pairedInput15=PlaneViews{};' in cpp
assert 'if(!synth&&input15&&input15->y&&input15->uv)' in cpp
assert 'i==4?6:i==3?5:i==2?4:i==1?1:0' in ui and 'fgValue==6?4:fgValue==5?3:' in ui
assert ui.count('fgChoice.Items.Add(')==6 and 'Fast 4K Edge   30' in ui and 'Fast 4K Edge+   30' in ui
assert 'i==5?7:i==4?6:' in ui and 'fgValue==7?5:fgValue==6?4:' in ui and 'fgSession==7?"4K Edge+"' in ui
assert 'fgMode>7' in cpp and 'if(fgThin16){EDGE_PS(fgMidY,fg_thin_y);}' in cpp and 'if(fgThin16){EDGE_PS(fgMidUV,fg_thin_uv);}' in cpp
assert 'realCount16=gpuStats[1]-lastPresented,fgCount16=gpuStats[109]-fgLast' in ui
assert 'ready16=gpuStats[69]' in ui and 'low.ready16' in ui and 'low.local16' in ui and 'readySum16=0;' in ui
assert ui.index('RecordFg14(now,dt);')<ui.index('fgLast=gpuStats[109];')<ui.index('lastPresented=gpuStats[1];')
snap=cpp[cpp.index('API int __cdecl chiaki_gpu_stats('):].split('uint64_t wanted=')[0]
assert all(snap.count('out['+str(i)+']=')==1 for i in (0,1,17,18,35,36,69,109,110,113,114))
assert 'vertical15(chosen15-left16,gy15)' in text('source/gpu.py') and 'EDGE_THIN16' in text('source/gpu.py')
def span(start,end):
    i=cpp.index(start)
    return cpp[i:cpp.index(end,i)]
def cpp_test(tmp):
    harness=text('render-r8.cpp.in')
    fields='\n'.join([span('    RefreshR4 refresh4;', '    void monitor4()'),
                  span('    unsigned hdmi100=0;', '    struct PlaneViews'),
                  span('    static void lockMetric','    const int effect;'),
                  span('    std::atomic<uint64_t> timingCount','    ComPtr<ISwapChainPanelNative> panel;'),
                  span('    std::atomic<bool> stop{false};','    explicit Backend(')])
    for name,code in {'fields':fields,
             'timers':span('    struct GpuTimingSlot {','    AVCodecContext *codec=nullptr;'),
             'telemetry':span('// LAB8_BEGIN','std::mutex logMutex;'),
             'legacy':span('struct RefreshR4','struct Backend {'),
             'fgPolicy':span('    void fgAccepted(', '    void fgResetPredictor('),
             'render':span('    void renderLoop(){','\n};\nstd::unique_ptr<Backend> gpu;')}.items():
        assert harness.count('// @'+name)==1
        harness=harness.replace('// @'+name,code)
    src=tmp/'r8.cpp';src.write_text(harness,encoding='utf-8')
    out=tmp/'render-r8'
    cxx=os.environ.get('CXX') or shutil.which('c++') or 'g++'
    subprocess.run([cxx,'-std=c++17','-O2','-pthread',*shlex.split(os.environ.get('R8_TEST_FLAGS','')),str(src),'-o',str(out)],check=True)
    subprocess.run([str(out)],check=True,timeout=40)
def stage(tmp):
    # Prepare the same starter files and use the two unmodified packaging entry points.
    dest=tmp/'smoke';dest.mkdir()
    for name,data in literal('uwp-app').items():(dest/name).write_text(data,encoding='utf-8')
    (tmp/'logs').mkdir()
    (tmp/'logs/fidelityfx-notices.txt').write_text('offline fixture only',encoding='utf-8')
    shutil.copytree(root/'branding',tmp/'branding')
    (tmp/'personal69-resources/branding/personal-0071').mkdir(parents=True)
    shutil.copy2(root/'branding/personal-0071/assets.zip',tmp/'personal69-resources/branding/personal-0071')
    for f in ('pairing.py','stream-interface.py'):
        subprocess.run([sys.executable,str(root/'source'/f)],cwd=tmp,check=True)
    assert (dest/'App.cs').read_text(encoding='utf-8')==ui
    doc=ET.parse(dest/'Package.appxmanifest')
    ns='{http://schemas.microsoft.com/appx/manifest/foundation/windows10}'
    ident=doc.find(ns+'Identity')
    assert ident.get('Name')=='ChiakiXbox.Edge100' and ident.get('Version')=='1.0.0.16'
    assert ident.get('Publisher')=='CN=ChiakiXboxDev'
    assert doc.find('.//'+ns+'DisplayName').text=='Chiaki Edge'
    assert doc.find('{http://schemas.microsoft.com/appx/2014/phone/manifest}PhoneIdentity').get('PhoneProductId')=='c9ac40c4-1185-4ab9-a6e6-53736c370281'
    with zipfile.ZipFile(root/'branding/personal-0071/assets.zip') as z:
        assert z.testzip() is None and len(z.namelist())==91
        for n in z.namelist():assert z.read(n)==(dest/'Assets'/n).read_bytes()
    print('PASS prepared Edge manifest and frozen assets')
def analyzer_test(tmp):
    import runpy
    a=runpy.run_path(str(root/'analyze-r8.py'))
    h,rx,gpu=a['HEAD'],a['RX'],a['DRAW']
    data=bytearray(a['SIZE'])
    h.pack_into(data,0,808,1,8192,14,28,1000000,13,6,5994,2,1,9,2000000,4,50,17)
    for k,(seq,pid,rc) in enumerate(zip([65534,65535,0,1,4,4,9,10,11],[1,2,3,4,6,7,8,9,10],[1,2,4,5,7,9,11,12,13]),1):
        now=500000+rc*16683
        r=[k,seq,now-20100,now-17900,0,0,1,now-17900,now-17800,0,int(k>=8),now-15000,0,0]
        d=[k,0,now-14500,now-14300,0,now-14000,now-11500,0,now+600,now-11400,now-11000,0,pid,now,12000,1,now+1300,rc,rc,now,0,11900,2100,7000,2800,1,10,5]
        if k==4:d[18]=rc+1
        if k==7:d[20]=1
        if k==9:d[0]=k+8192
        rx.pack_into(data,h.size+k*rx.size,*r)
        gpu.pack_into(data,h.size+8192*rx.size+k*gpu.size,*d)
    head,rows=a['parse'](data);counts,stats,events=a['analyze'](head,rows)
    assert events[2]['id_unwrapped']==65536 and events[-1]['draw_key'] is None
    assert counts['two']==2 and counts['one']==1 and counts['matched']==7
    assert counts['source_missing_ids']==6 and counts['repeat_id']==1 and counts['reset']==2
    assert a['quantiles'](stats['gpu'])==[11.9]*3
    for bad in (data[:-1],bytes(a['SIZE'])):
        try:a['parse'](bad)
        except ValueError:pass
        else:raise AssertionError('bad input accepted')
    f=tmp/'fixture.bin';f.write_bytes(data)
    out=tmp/'stats.csv'
    cmd=[sys.executable,str(root/'analyze-r8.py'),str(f),'--csv',str(out)]
    subprocess.run(cmd,check=True,capture_output=True)
    assert len(out.read_text(encoding='utf-8-sig').splitlines())==10
    assert subprocess.run(cmd,capture_output=True).returncode!=0
    print('PASS trace analysis, 16-bit wrap, gaps, epoch, discontinuity, overwritten slots and CSV')
def baseline():
    # SHA256 of each frozen R7 generator suffix, including all shader source strings.
    for f,expected in {
        'gpu':'72e11a17bf3dc751ebd2fe4288516c92b394782d575d58410f387a4fb7ddb568',
        'stream':'ca3f5cb3c770475b2905ef0e50100e66cc107bd59d60dcebdd70c121ec5fc6f9',
        'stream-interface':'e92a9bb59624f3cd9e102ce657e9dc89530bbe0d1441601f49b7e6e45378aa0c'
    }.items():
        payload=text('source/'+f+'.py').partition(chr(10))[2]
        if f=='gpu':
            extra=payload[payload.index('fgShaders = '):payload.index('for entry,profile,header in')]
            assert 'flowPS' in extra and 'dst_flow' not in extra and 'midUV' in extra and 'ps_5_0' in extra
            payload=payload.replace(extra,'')
        if f=='stream-interface':
            payload=payload.replace('ChiakiXbox.Edge100','ChiakiXbox.Lab100').replace('Chiaki Edge','Chiaki Lab').replace('c9ac40c4-1185-4ab9-a6e6-53736c370281','256f1b4e-fb99-45b6-96de-7e43ba57574a')
            payload=payload.replace('Version="1.0.0.16"','Version="1.0.0.7"')
        assert hashlib.sha256(payload.encode()).hexdigest()==expected,f
    choices=re.findall(r'pacingChoice[.]Items[.]Add[(]"([^"]+)"[)]',ui)
    assert choices==['Immediate (latency 1, baseline)','Display locked (FIFO)','Immediate L2',
                    'Early EASU / late slot (RCAS)' ]
    assert ui.count('Version 1.0 E16')==2 and 'savedPace18>=4?2:' in ui
    assert 'pacingChoice.IsEnabled=' in ui and 'lab-r8-trace.on' in ui
    assert 'if(presentationProbe.IsChecked==true && (pacingChoice.SelectedIndex==2))' in ui
    assert 'if((videoWakeMode&8)&&presentationDiagnostics&&(paceMode==2))' in cpp
    assert 'EXPORT void __cdecl chiaki_uwp_stamp8' in literal('stream')
    assert literal('stream').count('if(capture8)memcpy(popped8,p->diag8')==2
    assert 'actualLatency.load()==2 && gpuTimingEnabled' in cpp and 'hdmi100>=5900&&hdmi100<=6100' in cpp
    assert 'st.f8=desc8.Format==DXGI_FORMAT_NV12;' in cpp
    assert cpp.count('observer4=std::thread(')==1
    assert 'int n=chiaki_gpu_stop8(data,data.Length)' in ui
    assert 'chiaki_gpu_stop8(uint8_t *dest,int cap)' in cpp
    assert 'chiaki_gpu_stop8' in text('source/verify-package.py')
    print('PASS E16 generators, four choices, opt-in, trace ABI and guards')
def receive_test(tmp):
    c=literal('stream')
    def section(x,y):return c[c.index(x):c.index(y,c.index(x))]
    parts=[section('#define VIDEO_CAP','void chiaki77_gap'),
           section('static void video_clear_locked(void)', 'static void video_reset(void)'),
           section('static void video_queue(', 'EXPORT int __cdecl chiaki_uwp_video_recover'),
           section('EXPORT int __cdecl chiaki_uwp_video_read','EXPORT int __cdecl chiaki_uwp_video_metrics')]
    program=r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#define __declspec(x)
#define __cdecl
#define EXPORT
typedef unsigned long long ULONGLONG;
typedef uint32_t DWORD;
typedef int SRWLOCK, CONDITION_VARIABLE, LONG;
typedef struct { int64_t QuadPart; } LARGE_INTEGER;
#define SRWLOCK_INIT 0
#define CONDITION_VARIABLE_INIT 0
static bool probe_started;
static struct {int stream_connection;}probe_session;
static int64_t t=20000;
static int QueryPerformanceFrequency(LARGE_INTEGER* f){f->QuadPart=1000000;return 1;}
static void QueryPerformanceCounter(LARGE_INTEGER* f){f->QuadPart=t++;}
static ULONGLONG GetTickCount64(void){return (ULONGLONG)t/1000;}
static int InterlockedCompareExchange(volatile int* x,int change,int expect){
    int old=*x;if(old==expect)*x=change;return old;
}
static void InterlockedIncrement(volatile int* x){++*x;}
static void InterlockedExchange(volatile int* x,int v){*x=v;}
static void AcquireSRWLockExclusive(int* p){assert(!*p);*p=1;}
static void ReleaseSRWLockExclusive(int* p){assert(*p);*p=0;}
#define WakeConditionVariable(p) ((void)(p))
#define SleepConditionVariableSRW(a,b,c,d) ((void)(c))
#define qp_sample(a,b,c) ((void)(a))
#define stream_connection_send_idr_request(x) ((void)(x))
'''+''.join(parts).replace('__declspec(thread)','_Thread_local')+r'''
int main(void){
    lab77_fast=1;
    uint8_t *pool[11];
    for(int i=0;i<11;i++){
        size_t n=i<6?LAB77_SIZE:i<9?2*LAB77_SIZE:4*LAB77_SIZE;
        pool[i]=lab77_alloc(n);assert(pool[i]==slot19(i));pool[i][n+63]=0;
    }
    uint8_t *extra=lab77_alloc(1);assert(extra&&lab77_heap==1);
    chiaki_uwp_lab_release(extra);
    for(int i=0;i<11;i++)chiaki_uwp_lab_release(pool[i]);
    for(int mode=0;mode<=1;++mode)for(int measure=0;measure<=3;++measure){
        if(measure==2)continue;
        assert(chiaki_uwp_lab_config(mode,1,2,measure)==0);
        assert(capture8==(measure==3));
        video_need_idr=video_discontinuity=true;
        uint8_t sample[3]={1,2,3},buf[3],*raw=NULL;
        for(int j=0;j<3;j++){
            unsigned sid=(65535+j)&65535;
            if(measure&&j!=2){chiaki77_first(sid);t+=100;chiaki77_frame(sid);}
            sample[2]=(uint8_t)j;
            video_queue(sample,3,0,false,j?1:15);
        }
        for(int j=0;j<3;j++){
            int flags=0;int64_t enqueue=0,meta[6]={};
            int rc=mode?chiaki_uwp_video_take(0,&raw,&flags,&enqueue)
                       :chiaki_uwp_video_read(0,buf,3,&flags,&enqueue,0);
            assert(rc==3&&flags==(j?0:3));
            assert((mode?raw:buf)[2]==j);
            if(mode)chiaki_uwp_lab_release(raw);
            if(capture8){
                chiaki_uwp_stamp8(meta);
                assert(meta[0]==(j==0?65535:j==1?0:-1));
                if(j<2)assert(0<meta[1]&&meta[1]<meta[2]&&meta[2]<enqueue);
                else assert(meta[1]==0&&meta[2]==0);
                assert(meta[5]==j+1);
            }
        }
        assert(!video_count);
        for(int k=0;k<LAB77_SLOTS;k++)assert(!lab77_held[k]);
    }
    return 0;
}
'''
    src=tmp/'queue.c';src.write_text(program,encoding='utf-8')
    out=tmp/'queue'
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2',*shlex.split(os.environ.get('R8_TEST_FLAGS','')),str(src),'-o',str(out)],check=True)
    subprocess.run([str(out)],check=True,timeout=20)
    print('PASS extracted video queue, read / take, no stale sequence on missing callback, opt-in only')
def main():
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td);baseline();receive_test(tmp);cpp_test(tmp);stage(tmp);analyzer_test(tmp)
if __name__=='__main__':main()
