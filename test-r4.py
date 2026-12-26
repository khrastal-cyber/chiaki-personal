"""Offline tests: no Xbox or driver calls. Run with python3 test-r4.py."""
from pathlib import Path
import ast,subprocess,tempfile,os,hashlib,json
root=Path(__file__).resolve().parent
os.chdir(root)
def literal(name):return ast.literal_eval(ast.parse(Path('source/'+name+'.py').read_text(encoding='utf-8')).body[0].value)
cpp=literal('gpu')
ui=literal('stream-interface')
assert ui.count('pacingChoice.Items.Add(')==6
assert 'hudPage==9?PacingPage4()' in ui and 'hudPage==8?LabPage77()' in ui
assert 'detail4=new ulong[40]' in ui and 'count!=40' in cpp
assert 'gpuStats=new ulong[109]' in ui and 'std::atomic<uint64_t> counts4[24]' in cpp
assert 'if(observer4.joinable())observer4.join();' in cpp
assert 'if(pacing==4)observer4=std::thread' in cpp
assert 'pacing==2||pacing==4' in cpp
for path,expected in json.loads(Path('reference/file-sha256.json').read_text()).items():
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==expected,path
test = '''
#include <atomic>
#include <cstdint>
#include <mutex>
#include <cmath>
#include <algorithm>
#include <cassert>
#include <thread>
#include <iostream>
''' +cpp[cpp.index('struct Quantiles77'):cpp.index('struct PresentProbe')]+cpp[cpp.index('struct RefreshR4'):cpp.index('struct Backend {')]+'''
int main(){
    constexpr int64_t f=10000000;
    uint64_t hz=0;unsigned samples=0;
    MoonImmediate11 p;
    for(int mode=0;mode<=10;++mode)for(int flags=0;flags<4;flags++){
        assert(p.warmup12(mode,flags,false)==3);
        assert(p.warmup12(mode,flags,true)==(mode==10&&flags==3?0:3));
    }
    assert(p.lateWindow13()==0);
    MoonImmediate11 z;z.render=60;assert(z.lateWindow13()==1000);
    z.render=700;assert(z.lateWindow13()==500);
    int64_t t=1000000,step=16683;
    auto pair13=[&](int gen,int age){t+=step;return z.trim13(gen,t,step,t-28000,t-age);};
    for(int i=0;i<100;i++)assert(!pair13(0,2000));
    for(int i=0;i<7;i++)assert(!pair13(0,11000));
    for(int i=0;i<7;i++)assert(!pair13(1,11000));
    assert(pair13(1,11000));
    for(int i=0;i<179;i++)assert(!pair13(1,11000));
    for(int i=0;i<7;i++)assert(!pair13(1,11000));
    t+=3*step;assert(!pair13(1,11000));
    assert(!pair13(1,-1));
    assert(!p.expired14(100000,0,96000,16683));
    assert(!p.expired14(100000,33269,96000,16683));
    assert(p.expired14(100000,33268,96000,16683));
    assert(!p.expired14(100000,10000,100001,16683));
    assert(p.dispatch14(10,true,12000,1));
    assert(!p.dispatch14(9,true,16000,0));
    assert(!p.dispatch14(10,false,16000,0));
    assert(!p.dispatch14(10,true,11999,0));
    assert(!p.dispatch14(10,true,16000,2));
    {
        MoonImmediate11 a;
        auto pair15=[&](int age,int gap){t+=step;return a.trim13(1,t,step,t-age-gap,t-age);};
        for(int i=0;i<100;++i)assert(!pair15(21000,1200));
        for(int i=0;i<7;++i)assert(!pair15(4100,16683));
        a.onEmpty15(t);
        for(int i=0;i<36;++i)assert(!pair15(4100,16683));
        assert(pair15(4100,16683));
        for(int i=0;i<179;++i)assert(!pair15(4100,16683));
        for(int i=0;i<100;++i)assert(!pair15(2600,16683));
    }
    assert(p.reserve()==4500);
    p.update(5000,16000,false);assert(p.reserve()==5000);
    p.update(7000,5500,true);assert(p.reserve()==6000);
    p.update(500,10000,true);assert(p.reserve()==5600);
    assert(p.enqueue(0,false)==MoonImmediate11::Accept);
    assert(p.enqueue(3,false)==MoonImmediate11::Reject);
    assert(p.enqueue(3,false)==MoonImmediate11::RemoveHead);
    assert(p.enqueue(3,true)==MoonImmediate11::Accept);
    assert(p.enqueue(4,true)==MoonImmediate11::Accept);
    assert(p.enqueue(5,true)==MoonImmediate11::RemoveHead);
    assert(!p.catchUp(1)&&p.catchUp(2));
    assert(p.fallback(5994,f)==f*100/5994&&p.fallback(6000,f)==f/60);
    assert(p.fallback(11988,f)==f*100/5994&&p.fallback(0,f)==f/60);
    for(int hz100:{5994,6000}){
        auto step=p.fallback(hz100,f);
        int64_t now=f;
        unsigned depth=0;
        for(int i=0;i<216000;i++){
            auto t=p.advance(now,f,step);assert(t>now&&t-now<=step);
            int arrivals=i%113==0?5:i%19==0?0:1;
            for(int j=0;j<arrivals;j++){
                auto a=p.enqueue(depth,i%59==0);
                if(a==MoonImmediate11::Accept)++depth;
                assert(depth<=5);
            }
            if(depth){--depth;if(p.catchUp(depth))--depth;}
            p.update(250+i%12000,16000,i%71==0);
            assert(p.reserve()>=1500&&p.reserve()<=17500);
            now=t+(i%113)*5;
        }
    }
    std::cout<<"PASS Moonlight clock, EWMA, queue, 432000 synthetic cycles"<<std::endl;
    RefreshR4 hw;
    hw.moonSample(1,f,f);
    for(unsigned i=2;i<=600;++i)hw.moonSample(i,f+int64_t(i-1)*166833,f);
    assert(hw.used==512 && hw.period==166833);
    hw.moonSample(600,hw.anchor,f);assert(hw.period==166833);
    hw.reset();assert(!hw.used && !hw.anchor && !hw.period);
    RefreshR4 r;
    assert(!r.next(1,f,hz,samples));
    for(double rate:{60000./1001,60.,120.,24000./1001}){
        r.reset();
        int64_t t=0;
        for(int i=1;i<5000;i++){
            if(i%7==0)continue;
            t=llround(i*f/rate);
            r.observe(i,t,f);r.observe(i,t,f);
        }
        auto target=r.next(t+50,f,hz,samples);
        assert(target>t+50&&target<=t+f/rate+2);
        assert(samples==512&&std::abs(hz/1000.-rate)<.001);
        std::cout<<hz<<" mHz, "<<samples<<" samples"<<std::endl;
        assert(!r.next(t+f,f,hz,samples));
    }
    r.observe(1,10,f);assert(!r.next(100,f,hz,samples));
    BudgetR4 b;auto base=b.cost();
    b.cpuSample(5000,true);assert(b.cost()>base);
    for(int n=0;n<10000;n++){b.gpuSample(30000);b.cpuSample(30000,true);assert(b.cost()<=14000);}
    assert(!b.replace(1000,10000,1000)&&!b.replace(20000,500,1000)&&b.replace(20000,8000,1000));
    Quantiles77 q;uint64_t out[3];q.read(out);assert(out[0]==0);
    for(int i=0;i<100;i++)q.add(i<95?16000:30000);
    q.read(out);assert(out[1]==16250&&out[2]==30250);
    std::thread writer([&]{for(int n=1;n<100000;n++)r.observe(n,int64_t(n)*166667,f);});
    for(int n=1;n<100000;n++){r.next(int64_t(n)*166667,f,hz,samples);assert(samples<=512);}
    writer.join();
    std::cout<<"PASS refresh, budgets, percentiles, concurrency"<<std::endl;
}
'''
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/'r4.cpp';p.write_text(test,encoding='utf-8')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
gpu6=ast.parse(Path('source/gpu.py').read_text())
s6=next(ast.literal_eval(a.value) for a in gpu6.body if isinstance(a,ast.Assign) and getattr(a.targets[0],'id','')=='shaders6')
assert len(s6)==6 and ui.count('pipelineChoice.Items.Add(')==12
for name,src in s6.items():
    assert name+'.h' in cpp and ' main(' in src and 'fromPQ(' not in src
    assert src.count('{')==src.count('}') and src.count('(')==src.count(')')
    if name in ('gpu_kr6','gpu_fr6','gpu_mr7'):assert 'FSR_RCAS_DENOISE 1' in src and 'FsrRcasCon(c,0.0)' in src
weights=list(map(float,s6['gpu_kr6'].split('weights6[48]={')[1].split('}')[0].split(',')))
assert len(weights)==48 and all(abs(sum(weights[i:i+6])-1)<1e-7 for i in range(0,48,6))
for shift in (-.25,0,.25):
    for x in range(3840):
        assert round((((x+.5)/4-.5+shift)%1)*8) in (1,3,5,7)
print('PASS R7 shader sources, denoise, phase indices and DC gain')

assert 'opt==1036' in cpp and '==11?1036' in ui and '==10?524' in ui
assert 'DXGI_FORMAT_R32G32_FLOAT' in cpp and 'computeUsed=bilinear7?8:7' in cpp
assert 'SampleLevel(linearClamp' in s6['gpu_mr7'] and 'GetDimensions' in s6['gpu_mr7']
assert 'weights6' not in s6['gpu_mr7'] and 'rowTex7.Load' in s6['gpu_kr6']
assert s6['gpu_kh7'].split('weights6[48]={')[1].split('}')[0]==s6['gpu_kr6'].split('weights6[48]={')[1].split('}')[0]
for n,padded in [(960,960),(540,544)]:
 for shift in [-.25,0,.25]:
  for x in range(n*4):
   coord=(x+.5)*.25+shift
   hw=min(n-.5,max(.5,coord))/padded
   assert abs(hw*padded-.5-min(n-1,max(0,coord-.5)))<1e-9
print('PASS R7 K/M routing, identical kernels, M chroma bounds and padded surface')

