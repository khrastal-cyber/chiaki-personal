gpu = r'''// Original Chiaki Xbox UWP video backend; FFmpeg D3D11VA + DXGI composition.
#include <windows.h>
#include <d3d11_1.h>
#include <dxgi1_5.h>
#include <xaudio2.h>
#include <mmreg.h>
#include <windows.ui.xaml.media.dxinterop.h>
#include <wrl/client.h>
#include <atomic>
#include <thread>
#include <mutex>
#include <condition_variable>
#include <deque>
#include <cstdarg>
#include <memory>
#include <new>
#include <vector>
#include <chrono>
#include <cstring>
#include <cstdint>
#include <cstdio>
#include <cerrno>
#include <cmath>
#include <algorithm>
#include <sstream>
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/buffer.h>
#include <libavutil/log.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_d3d11va.h>
}
#include "gpu_vs.h"
#include "gpu_ps.h"
#include "gpu_easu.h"
#include "gpu_rcas.h"
#include "gpu_f6.h"
#include "gpu_fr6.h"
#include "gpu_k6.h"
#include "gpu_kr6.h"
#include "gpu_kh7.h"
#include "gpu_mr7.h"

#include "gpu_cas.h"
#include "gpu_hdrwork.h"
#include "gpu_easu_half.h"
#include "gpu_rcas_half.h"
#include "gpu_easu_cs.h"
#include "gpu_easu_cs_half.h"
#include "gpu_easu_fixed64.h"
#include "gpu_easu_fixed256.h"
#include "gpu_easu_shared.h"
#include "gpu_rcas_fast.h"
#include "gpu_hdr_lut.h"
#include "gpu_bench.h"
#include "gpu_easu_lut.h"
#include "gpu_easu_half_lut.h"
#include "gpu_rcas_lut.h"
#include "gpu_rcas_half_lut.h"
#include "gpu_cas_lut.h"
using Microsoft::WRL::ComPtr;
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_video_read(uint32_t,uint8_t*,int,int*,int64_t*,int);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_video_metrics(uint32_t,uint8_t*,int);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_video_recover(uint32_t);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_video_take(uint32_t,uint8_t**,int*,int64_t*);
extern "C" __declspec(dllimport) void __cdecl chiaki_uwp_lab_release(uint8_t*);
extern "C" __declspec(dllimport) void __cdecl chiaki_uwp_stamp8(int64_t*);
static_assert(AV_INPUT_BUFFER_PADDING_SIZE<=64,"Increase LAB77_PAD in the video bridge");
static void releaseCompressed77(void*,uint8_t *data){chiaki_uwp_lab_release(data);}
#define API extern "C" __declspec(dllexport)
namespace {
struct FrameDelete { void operator()(AVFrame *p) const { av_frame_free(&p); } };
using FramePtr=std::unique_ptr<AVFrame,FrameDelete>;
// LAB8_BEGIN. Render-thread policy. Only the estimator consumes display timing.
// No sleeps, present calls, clock polling or frame ownership in this component.
struct AdaptiveR8 {
    // 6 preserves R8. 7 uses the new estimator. 8 adds matched presentation feedback.
    int mode9=6;
    double fast9=0,slow9=0,error9=0,extra9=0;
    unsigned boost9=0;
    uint32_t lastId9=0,lastRefresh9=0;
    int64_t lastSync9=0;
    unsigned matched9=0;
    void clearFeedback9(){
        extra9=0;lastId9=lastRefresh9=matched9=0;lastSync9=0;
    }
    void matchedRefresh9(uint32_t id,uint32_t rc,int64_t sync,int64_t target,int64_t submit,int64_t now){
        if(mode9!=8||!locked(now)||!id||!rc||submit<=0||submit>sync||sync>now||
           us(now-sync)>45000.||us(now-submit)>100000.)return;
        const bool pair=lastId9&&id>lastId9&&id-lastId9==1&&rc>lastRefresh9&&
            rc-lastRefresh9<=2&&sync>lastSync9&&
            std::abs(us(sync-lastSync9)-period*(rc-lastRefresh9))<900.;
        const bool crossed=pair&&rc-lastRefresh9==2;
        lastId9=id;lastRefresh9=rc;lastSync9=sync;
        // Only a verified two-refresh gap with a missed target increases the guard.
        // A permanent one-cycle compositor offset alone must never grow the guard.
        if(!pair||!target||target<submit||us(target-submit)>period+500.){
            extra9*=.95;return;
        }
        ++matched9;
        const double miss=us(sync-target);
        if(crossed&&miss>period*.5&&miss<period*2.5)
            extra9=(std::min)(1500.,extra9+375.);
        else extra9*=.985;
    }
    bool sample9(unsigned tick){
        if(mode9<7||!boost9)return tick%8==0;
        --boost9;return tick%4==0;
    }
    struct Plan { int64_t tick=0, budgetUs=0, slackUs=0; bool tryEarly=false; };
    double hz=0, period=0, jitter=0, correction=0;
    double cost[24]{}, typical=0, tail=0, pressure=0, arrivalJitter=0;
    uint32_t refresh=0;
    int64_t anchor=0, feedback=0, priced=0, backoff=0, priorArrival=0;
    unsigned confidence=0, samples=0, pos=0, stable=0;
    uint64_t resets=0;
    double us(int64_t ticks) const {return hz>0?double(ticks)*1000000.0/hz:0.;}
    int64_t ticks(double t) const {return int64_t(t*(hz/1000000.)+.5);}
    void invalidate(){
        if(anchor)++resets;clearFeedback9();
        confidence=0;anchor=feedback=0;correction=0;refresh=0;period=jitter=0;
    }
    void restart(){
        const double f=hz;const uint64_t r=resets+1;
        const int m=mode9;*this=AdaptiveR8{};hz=f;resets=r;mode9=m;
    }
    void observe(uint32_t count,int64_t sync,int64_t now){
        if(hz<=0||!count||sync<=0||sync>now||us(now-sync)>45000.){invalidate();return;}
        if(!anchor){anchor=sync;refresh=count;feedback=now;return;}
        if(count==refresh){
            if(sync!=anchor||us(now-feedback)>45000.)invalidate();
            return;
        }
        if(count<refresh||count-refresh>4||sync<=anchor||now<feedback){invalidate();return;}
        const unsigned n=count-refresh;
        const double dt=us(sync-anchor), raw=dt/n;
        if(raw<15800.||raw>17500.){invalidate();return;}
        if(!period)period=raw;
        const double error=dt+correction-n*period;
        if(std::abs(error)>1000.){invalidate();return;}
        // Filter phase separately from rate. A delayed reading cannot move the grid a whole cycle.
        period+=.06*error/n;
        correction=error*.65;
        jitter+=.15*(std::abs(error)-jitter);
        anchor=sync;refresh=count;feedback=now;
        if(confidence<1024)++confidence;
    }
    void price(uint64_t gpuUs,int64_t now){
        if(!gpuUs||gpuUs>100000){samples=pos=0;priced=0;fast9=slow9=error9=0;boost9=0;return;}
        if(mode9>=7){
            const double x=double(gpuUs);
            if(!samples||us(now-priced)>600000.){
                fast9=slow9=x;error9=0;samples=pos=0;stable=0;
            }else{
                double delta=x-fast9;
                if(std::abs(delta)>2500.&&boost9==0)boost9=24;
                error9+=.18*((std::min)(4000.,std::abs(delta))-error9);
                fast9+=(delta>0?.48:.14)*delta;
                slow9+=.085*(x-slow9);
            }
        }
        cost[pos]=double(gpuUs);pos=(pos+1)%24;
        if(samples<24)++samples;
        double temp[24];std::copy(cost,cost+samples,temp);std::sort(temp,temp+samples);
        typical=temp[(samples-1)/2];tail=temp[(samples*9-1)/10];priced=now;
        if(gpuUs>22000)defer(now);
    }
    void defer(int64_t now){backoff=now+ticks(250000.);}
    void waited(double waitUs){
        const double w=(std::min)(12000.,(std::max)(0.,waitUs));
        pressure+=(w-pressure)*(w>pressure?.25:.04);
    }
    bool locked(int64_t now) const {
        return confidence>=8&&period>=16400.&&period<=16950.&&jitter<=450.&&
               now>=anchor&&us(now-anchor)<=45000.&&now>=feedback&&us(now-feedback)<=45000.;
    }
    Plan choose(int64_t now,int64_t arrival,int64_t decoded,unsigned flying){
        Plan p;
        if(!arrival||arrival>decoded||decoded>now||!decoded){stable=0;priorArrival=0;return p;}
        if(priorArrival&&arrival!=priorArrival){
            const double gap=us(arrival-priorArrival);
            if(gap<6000.||gap>28000.){stable=0;arrivalJitter=0;}
            else {
                if(stable<100)++stable;
                arrivalJitter+=.10*(std::abs(gap-(period?period:16683.))-arrivalJitter);
            }
        }
        priorArrival=arrival;
        if(!locked(now)||samples<6||now<priced||us(now-priced)>600000.||typical<=0.)return p;
        const double margin=350.+(std::min)(1250.,2.*jitter+.15*arrivalJitter);
        double budget=typical+.50*(tail-typical)+margin;
        if(mode9>=7){
            const double estimate=(std::max)(fast9,slow9);
            budget=(std::max)(budget,estimate+margin+(std::min)(900.,.35*error9));
            if(mode9==8&&lastSync9&&us(now-lastSync9)>100000.)clearFeedback9();
            budget+=extra9;
        }
        p.budgetUs=int64_t(budget+.5);
        double age=us(now-anchor)+correction;
        double toNext=std::ceil((age+1.)/period)*period-age;
        p.tick=now+ticks(toNext);p.slackUs=int64_t(toNext-budget);
        // Keep the stock L2 policy during bursts, overload, stale work or a bad slot event.
        if(stable<4||arrivalJitter>3500.||now<backoff||flying>2||typical>=period*.97||
           tail>1.25*period||us(now-decoded)>period*.5||us(now-arrival)>period)return p;
        // A full draw started after waiting for capacity is at risk of missing this refresh.
        // Even if the current refresh is lost, starting the offscreen part now can help the next.
        if(mode9>=7){
            if(fast9>=period*.99||flying>=2||arrivalJitter>2800.)return p;
            // Limit speculative work when capacity repeatedly stalls.
            const double lead=(std::min)(4500.,period*.12+pressure+.3*error9);
            p.tryEarly=toNext-budget<=lead;
        }else p.tryEarly=toNext-budget<=period*.20+pressure;
        return p;
    }
    static bool eligible(int mode,bool hdr,int effect,int strength,int opt,unsigned w,unsigned h){
        return mode>=6&&mode<=8&&!hdr&&effect==1&&strength==10&&opt==268&&w==3840&&h==2160;
    }
    static unsigned waitLimit(double spentUs){
        if(spentUs>=40000.)return 0;
        if(spentUs<=0.)return 40;
        return unsigned((40000.-spentUs)/1000.);
    }
    static bool keepEarly(bool slot,bool sameEpoch,bool stopping,bool newer){
        return slot&&sameEpoch&&!stopping&&!newer;
    }
};
// Optional, session-local telemetry. Decoder owns rx, renderer owns draw.
// Never read a writer's ring from the other thread. Export only after both joins.
struct TraceR8 {
    static constexpr unsigned N=8192, RX=14, DRAW=28;
    struct In {int64_t v[RX];};
    struct Out {int64_t v[DRAW];};
    int64_t head[16]{808,1,N,RX,DRAW};
    In rx[N]{};
    Out draw[N]{};
    int64_t *begin(int64_t key){
        if(key<=0)return nullptr;
        auto &r=draw[uint64_t(key)%N];
        r=Out{};r.v[0]=key;return r.v;
    }
    int64_t *find(int64_t key){
        if(key<=0)return nullptr;
        auto &r=draw[uint64_t(key)%N];
        return r.v[0]==key?r.v:nullptr;
    }
    void replace(int64_t key,int64_t newer,unsigned phase){
        if(key<=0)return;
        auto &a=rx[uint64_t(key)%N];
        if(a.v[0]==key){a.v[12]=newer;a.v[13]=phase;}
    }
};
static_assert(sizeof(TraceR8)==(16+8192*(14+28))*8,"Lab8 binary trace layout");
// LAB8_END

struct Stamp {int64_t arrival,decoded,dequeued;int64_t key8=0;bool f8=false;};
static Stamp readStamp8(const AVFrame *frame){
    Stamp st={};
    if(frame&&frame->opaque_ref&&frame->opaque_ref->size>=sizeof(st))
        memcpy(&st,frame->opaque_ref->data,sizeof(st));
    return st;
}
static int64_t qpcNow(){LARGE_INTEGER x;QueryPerformanceCounter(&x);return x.QuadPart;}
static uint64_t elapsedUs(int64_t a,int64_t b){static const int64_t f=[](){LARGE_INTEGER x;QueryPerformanceFrequency(&x);return x.QuadPart;}();return a>0&&b>=a&&f>0?(uint64_t)((b-a)*1000000.0/f):0;}
// Observation only: a DXGI snapshot is not a per-frame notification or a photon measurement.
struct Quantiles77 {
    std::atomic<uint64_t> bins[401];
    Quantiles77(){for(auto &v:bins)v.store(0,std::memory_order_relaxed);}
    void add(uint64_t us){
        auto i=us/250;
        bins[i<400?i:400].fetch_add(1,std::memory_order_relaxed);
    }
    void read(uint64_t *out)const{
        uint64_t sample[401],n=0,cum=0;
        for(unsigned i=0;i<=400;++i){sample[i]=bins[i].load(std::memory_order_relaxed);n+=sample[i];}
        out[0]=n;out[1]=out[2]=0;
        for(unsigned i=0;i<=400&&n;++i){
            cum+=sample[i];
            if(!out[1]&&cum*100>=n*95)out[1]=(i+1)*250;
            if(cum*100>=n*99){out[2]=(i+1)*250;break;}
        }
    }
};

struct PresentProbe {
    AdaptiveR8 *clock8=nullptr;TraceR8 *trace8=nullptr;
    int64_t retryClock8=0;
    bool enabled=false; // Set before the render thread starts; immutable during a session.
    std::mutex lock;
    uint64_t calls=0,valid=0,disjoint=0,errors=0,zero=0,observed=0,unseen=0,adjacent=0,refreshSum=0,late=0,refreshMax=0;
    uint64_t pollMax=0,querySum=0,queryMax=0,submitN=0,submitSum=0,submitMax=0,submit25=0,submit50=0;
    uint64_t rateMilli=0,windowUs=0,winObserved=0;
    int status=0;HRESULT lastHr=S_OK,lastIdHr=E_FAIL;
    UINT lastId=0,lastRefresh=0,submitId=0;bool have=false,aheadValid=false;
    int64_t lastAttempt=0,lastValid=0,lastChange=0,lastSubmit=0,winStart=0;
    uint64_t ahead=0;unsigned failuresInRow=0;
    // Only the render thread touches the ID table. Never interpolate across a reset.
    struct LabId {UINT id; int64_t submit,arrival,key8,target9;};
    LabId pending77[32]{};
    Quantiles77 refresh77,observed77;
    void remember77(UINT id,int64_t submit,int64_t arrival,int64_t key8,int64_t target9=0){
        if(id&&arrival>0&&submit>=arrival)pending77[id%32]={id,submit,arrival,key8,target9};
    }
    void observe77(const DXGI_FRAME_STATISTICS &fs,int64_t now){
        auto &p=pending77[fs.PresentCount%32];
        if(!p.id||p.id!=fs.PresentCount)return;
        const int64_t sync=fs.SyncQPCTime.QuadPart;
        if(now>=p.submit&&elapsedUs(p.arrival,now)<1000000){
            if(clock8&&clock8->mode9==8&&fs.SyncRefreshCount==fs.PresentRefreshCount)
                clock8->matchedRefresh9(p.id,fs.PresentRefreshCount,sync,p.target9,p.submit,now);
            if(!enabled){p.id=0;return;}
            if(trace8)if(auto *a=trace8->find(p.key8)){
                a[16]=now;a[17]=fs.PresentRefreshCount;a[18]=fs.SyncRefreshCount;
                a[19]=sync;a[20]=disjoint+errors+zero;
            }
            observed77.add(elapsedUs(p.arrival,now));
            if(fs.SyncRefreshCount==fs.PresentRefreshCount&&sync>=p.submit&&sync<=now)
                refresh77.add(elapsedUs(p.arrival,sync));
        }
        p.id=0;
    }
    void resetSequence(){if(clock8)clock8->invalidate();for(auto &x:pending77)x.id=0;have=false;aheadValid=false;winStart=0;winObserved=0;windowUs=0;rateMilli=0;lastValid=0;lastChange=0;}
    void submitted(int64_t now){
        if(!enabled)return;
        std::lock_guard<std::mutex> g(lock);
        if(lastSubmit>0&&now>=lastSubmit){uint64_t us=elapsedUs(lastSubmit,now);++submitN;submitSum+=us;if(us>submitMax)submitMax=us;if(us>25000)++submit25;if(us>50000)++submit50;}
        lastSubmit=now;
    }
    void poll(IDXGISwapChain1* chain){
        if((!enabled&&!clock8)||!chain)return;
        // Render thread owns throttle state. Do not force a flush, wait for VSync, or spin.
        int64_t now=qpcNow();uint64_t gap=lastAttempt?elapsedUs(lastAttempt,now):0;
        uint64_t spacing=failuresInRow>=3?1000000:5000;
        if(lastAttempt&&gap<spacing)return;
        if(clock8&&now<retryClock8)return;
        lastAttempt=now;
        DXGI_FRAME_STATISTICS fs={};UINT sid=0;
        HRESULT hr=chain->GetFrameStatistics(&fs);
        HRESULT idhr=enabled&&SUCCEEDED(hr)?chain->GetLastPresentCount(&sid):E_FAIL;
        int64_t done=qpcNow();uint64_t cost=elapsedUs(now,done);
        std::lock_guard<std::mutex> g(lock);
        ++calls;querySum+=cost;if(cost>queryMax)queryMax=cost;
        if(clock8&&cost>2000){clock8->invalidate();retryClock8=done+clock8->ticks(1000000.);}
        lastHr=hr;lastIdHr=idhr;
        if(hr==DXGI_ERROR_FRAME_STATISTICS_DISJOINT){
            ++disjoint;status=2;resetSequence();if(clock8)++failuresInRow;else failuresInRow=0;return;
        }
        if(FAILED(hr)){++errors;status=3;resetSequence();++failuresInRow;return;}
        if(fs.PresentCount==0||fs.PresentRefreshCount==0){++zero;status=4;resetSequence();++failuresInRow;return;}
        failuresInRow=0;status=1;++valid;
        if(lastValid){uint64_t pg=elapsedUs(lastValid,done);if(pg>pollMax)pollMax=pg;}
        // A long unsampled interval, counter reset, or implausible delta breaks the sequence.
        if(have&&(elapsedUs(lastValid,done)>1000000 || fs.PresentCount<lastId || fs.PresentRefreshCount<lastRefresh ||
                  fs.PresentCount-lastId>240 || fs.PresentRefreshCount-lastRefresh>240)){
            ++disjoint;resetSequence();
        }
        if(clock8){
            if(hr!=S_OK||!fs.SyncRefreshCount||cost>2000)clock8->invalidate();
            else clock8->observe(fs.SyncRefreshCount,fs.SyncQPCTime.QuadPart,done);
        }
        if(!have||fs.PresentCount!=lastId)observe77(fs,done);
        lastValid=done;
        if(!have){have=true;lastId=fs.PresentCount;lastRefresh=fs.PresentRefreshCount;lastChange=done;winStart=done;winObserved=0;}
        else if(fs.PresentCount!=lastId){
            UINT di=fs.PresentCount-lastId,dr=fs.PresentRefreshCount-lastRefresh;
            ++observed;++winObserved;unseen+=di-1;lastChange=done;
            // An ID gap may be a skipped frame OR simply an unobserved intermediate sample.
            // Only adjacent IDs can provide a clean interval measurement.
            if(di==1&&dr>0){++adjacent;refreshSum+=dr;if(dr>1)++late;if(dr>refreshMax)refreshMax=dr;}
            lastId=fs.PresentCount;lastRefresh=fs.PresentRefreshCount;
        }
        uint64_t span=elapsedUs(winStart,done);
        if(span>=1000000){rateMilli=(uint64_t)(winObserved*1000000000.0/span+.5);windowUs=span;winStart=done;winObserved=0;}
        aheadValid=SUCCEEDED(idhr)&&sid>=fs.PresentCount&&sid-fs.PresentCount<240;
        submitId=sid;ahead=aheadValid?sid-fs.PresentCount:0;
    }
    void snapshot(uint64_t* out){
        std::lock_guard<std::mutex> g(lock);int64_t now=qpcNow();
        out[0]=enabled?1:0;out[1]=status;out[2]=(uint32_t)lastHr;out[3]=(uint32_t)lastIdHr;
        out[4]=calls;out[5]=valid;out[6]=disjoint;out[7]=errors;out[8]=zero;out[9]=observed;out[10]=unseen;
        out[11]=adjacent;out[12]=refreshSum;out[13]=late;out[14]=refreshMax;out[15]=submitId;out[16]=lastId;
        out[17]=aheadValid?ahead:UINT64_MAX;out[18]=rateMilli;out[19]=windowUs;out[20]=lastValid?elapsedUs(lastValid,now):UINT64_MAX;
        out[21]=pollMax;out[22]=queryMax;out[23]=submitN;out[24]=submitSum;out[25]=submitMax;out[26]=submit25;out[27]=submit50;
        out[28]=querySum;out[29]=lastChange?elapsedUs(lastChange,now):UINT64_MAX;
    }
};

struct Flight { FramePtr frame; ComPtr<ID3D11Query> completion; Stamp stamp; int64_t submitted=0; bool accepted=false; };
std::mutex logMutex;
char lastFFmpeg[256]={};
std::atomic<uint64_t> ffErrors{0}, ffWarnings{0};
void ffLog(void*, int level, const char *fmt, va_list args){
    if(level>AV_LOG_WARNING)return;
    char line[256]={}; vsnprintf(line,sizeof(line),fmt,args);
    for(char *p=line;*p;++p) if((unsigned char)*p<32) *p=' ';
    std::lock_guard<std::mutex> guard(logMutex);
    memcpy(lastFFmpeg,line,sizeof(line));
    if(level<=AV_LOG_ERROR)++ffErrors;else ++ffWarnings;
}
// R4: only the observer writes the history. The renderer reads a coherent pair.
struct RefreshR4 {
    std::mutex guard;
    int64_t history[512]{},sum=0,anchor=0,period=0,prior=0;
    uint32_t serial=0; unsigned used=0,pos=0;
    std::atomic<uint64_t> resets{0};
    void reset(){
        std::lock_guard<std::mutex> l(guard);
        sum=anchor=period=prior=0;serial=used=pos=0;++resets;
    }
    void observe(uint32_t seq,int64_t tick,int64_t freq){
        std::lock_guard<std::mutex> l(guard);
        if(!seq||tick<=0||freq<=0)return;
        if(!prior){prior=tick;serial=seq;return;}
        if(seq==serial)return;
        auto step=seq-serial;
        int64_t delta=tick-prior;
        prior=tick;serial=seq;
        if(step>16||delta<=0){sum=anchor=period=used=pos=0;++resets;return;}
        int64_t sample=delta/step;
        if(sample<freq/250||sample>freq/20)return;
        if(period&&std::abs(double(sample-period))>period*.08){
            sum=anchor=period=used=pos=0;++resets;
        }
        if(used==512)sum-=history[pos];else ++used;
        history[pos]=sample;pos=(pos+1)%512;sum+=sample;
        period=(sum+used/2)/used;anchor=tick;
    }
    int64_t next(int64_t now,int64_t freq,uint64_t &mhz,unsigned &samples){
        std::lock_guard<std::mutex> l(guard);
        samples=used;mhz=0;
        if(used<4||period<=0||now<anchor||now-anchor>freq/4)return 0;
        mhz=uint64_t(double(freq)*1000.0*used/sum+.5);
        return now+period-(now-anchor)%period;
    }
};
struct BudgetR4 {
    double cpu=1100,gpu=0,margin=500;
    static double smooth(double v,double sample){return v+(sample-v)*(sample>v?.25:.05);}
    void cpuSample(double us,bool missed){
        cpu=smooth(cpu,(std::min)(us,12000.0));
        margin=smooth(margin,missed?1400.:350.);
    }
    void gpuSample(double us){if(us>0&&us<40000)gpu=smooth(gpu,us);}
    int64_t cost()const{return int64_t((std::min)(14000.,(std::max)(cpu,gpu)+margin));}
    static bool replace(int64_t age,int64_t left,int64_t cost){
        return age>16000 && left>cost+500;
    }
};

struct Backend {
    RefreshR4 refresh4;
    BudgetR4 budget4; // render thread only
    std::thread observer4;
    std::atomic<uint64_t> counts4[24]{};
    std::atomic<int64_t> first4{0};
    std::atomic<unsigned> phase4{0}; // 1 slot, 2 processing
    std::atomic<bool> reset4{false};
    Quantiles77 times4[3];
    static int64_t frequency4(){
        static const int64_t f=[](){ LARGE_INTEGER n;QueryPerformanceFrequency(&n);return n.QuadPart;}();
        return f;
    }
    void skip4(unsigned reason,uint64_t amount=1){
        if(!amount)return;
        auto first=first4.load();
        counts4[first&&qpcNow()-first>=30*frequency4()?1:0]+=amount;
        counts4[reason]+=amount;
        skipped+=amount;
    }
    void monitor4(){

        SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
        while(!stop){
            if(reset4.exchange(false))refresh4.reset();
            DXGI_FRAME_STATISTICS st={};
            HRESULT r=chain->GetFrameStatistics(&st);
            if(r==S_OK)refresh4.observe(st.SyncRefreshCount,st.SyncQPCTime.QuadPart,frequency4());
            else if(r==DXGI_ERROR_FRAME_STATISTICS_DISJOINT)refresh4.reset();
            std::this_thread::sleep_for(std::chrono::milliseconds(r==S_OK?4:32));
        }
    }
    int64_t deadline4(){
        uint64_t rate;unsigned samples;
        auto now=qpcNow();auto target=refresh4.next(now,frequency4(),rate,samples);
        // A reported HDMI period needs an actual refresh anchor before use.
        if(!target&&samples<4&&hdmi100>=2300&&hdmi100<=24000){
            std::lock_guard<std::mutex> lock(refresh4.guard);
            auto a=refresh4.prior;
            if(a>0&&now>=a&&now-a<frequency4()/8){
                auto period=frequency4()*100/hdmi100;
                if(period>0)target=now+period-(now-a)%period;
            }
        }
        return target;
    }
    void snapshot4(uint64_t *v){
        for(int i=0;i<24;i++)v[i]=counts4[i].load();
        uint64_t rate;unsigned samples;
        refresh4.next(qpcNow(),frequency4(),rate,samples);
        v[24]=rate;v[25]=samples;v[26]=refresh4.resets.load();
        for(int i=0;i<3;i++)times4[i].read(v+27+3*i);
        uint64_t a[3];presentation.refresh77.read(a);
        v[36]=a[0];v[37]=presented.load();v[38]=pacing;v[39]=4;
        if(adaptive8){v[24]=rate8;v[25]=observations8;v[26]=resets8;v[38]=mode9;}
    }

    uint32_t generation;
    UINT renderW=1920, renderH=1080, chainW=0, chainH=0;
    std::atomic<uint64_t> frameSize{0}, corrupt{0}, warmup{0};
    unsigned warmupRemaining=3;
    bool awaitingRecovery=false; // decoder thread only
    const bool forceCopy, hevc, immediate, hdr;
    const int pacing;
    unsigned hdmi100=0;
    // P1 keeps retired modes (4..11) unreachable. The two trials share the
    // original L2 / Early swap chain limits, rendering and decoder ownership.
    static constexpr int L2Plus = 12, EarlyPlus = 13;
    static int baseMode(int requested){
        if(requested==L2Plus)return 2;
        if(requested==EarlyPlus)return 3;
        return (requested>=0&&requested<=3)?requested:-1;
    }
    int requestedPace=0; // set before init(), never changed while running
    bool trial() const {return requestedPace==L2Plus||requestedPace==EarlyPlus;}
    struct PaceCounters {
        std::atomic<uint64_t> direct{0},flush{0},fresh{0},cooldowns{0},coolSteps{0};
        std::atomic<uint64_t> rechecks{0},reopened{0},blocked{0},priority{0},faults{0};
        void read(uint64_t *v)const{
            v[0]=direct;v[1]=flush;v[2]=fresh;v[3]=cooldowns;v[4]=coolSteps;
            v[5]=rechecks;v[6]=reopened;v[7]=blocked;v[8]=priority;v[9]=faults;
        }
    } paceStats;
    void replaceImmediate16(const AVFrame* incoming){
        while(!readyFrames.empty()){
            auto phase=phase4.load();
            if(trace8)trace8->replace(readStamp8(readyFrames.front().get()).key8,readStamp8(incoming).key8,phase);
            readyFrames.pop_front();++decodedDrops;skip4(phase==1?2:(phase==2?3:4));++staleDrops;
        }
    }
    bool reuseObjects=false; // immutable after init
    bool wakeVideo=false,fast77=false,plus77=false;
    std::atomic<uint64_t> ready77{0},early77{0},newer77{0},stock77{0};
    Quantiles77 stage77[5];
    std::atomic<uint64_t> readCalls{0},emptyReads{0};
    struct StageMetric {
        std::atomic<uint64_t> sum{0},peak{0},over50{0};
        void add(uint64_t us){sum+=us;if(us>peak.load())peak=us;if(us>50000)++over50;}
        void snapshot(uint64_t* out){out[0]=sum;out[1]=peak;out[2]=over50;}
    };
    StageMetric ingressStage,decodeStage,readyStage,presentStage;
    std::atomic<uint64_t> stageN{0},age50{0},age100{0};
    std::atomic<uint64_t> eventCreates{0},eventReuses{0},viewHits{0},viewMisses{0},viewBypass{0};
    std::atomic<uint64_t> drawLockN{0},drawLockSum{0},drawLockMax{0},presentLockN{0},presentLockSum{0},presentLockMax{0};
    struct PlaneViews { ComPtr<ID3D11ShaderResourceView> y,uv; };
    ComPtr<ID3D11Texture2D> viewTexture;
    std::vector<PlaneViews> viewCache;
    static constexpr UINT viewCap=64;
    void resetViews(){viewCache.clear();viewTexture.Reset();}
    static void lockMetric(std::atomic<uint64_t>& n,std::atomic<uint64_t>& total,std::atomic<uint64_t>& peak,int64_t start){
        uint64_t us=elapsedUs(start,qpcNow());++n;total+=us;if(us>peak.load())peak=us;
    }
    std::atomic<uint64_t> actualLatency{0}, lateN{0},lateUs{0},lateDrops{0},drawStartUs{0},drawPresentUs{0},completionN{0},completionAgeUs{0},completionMaxUs{0},completionAfterSubmitUs{0},peakFlight{0};
    const int effect; const float sharpness; const int optMode;
    bool halfEasu=false,halfRcas=false,packedAvailable=false;
    std::atomic<uint64_t> packedUsed{0};
    float easuCache[16]={};UINT cachedIW=0,cachedIH=0,cachedOW=0,cachedOH=0;
    std::atomic<uint64_t> surfaceFormat{0}, colorTrc{0}, colorSpace{0}, colorPrimaries{0}, hdrFrames{0}, postFrames{0};
    std::atomic<uint64_t> timingCount{0}, totalUs{0}, maxUs{0}, decodeUs{0}, readyUs{0}, latestUs{0}, staleDrops{0};
    std::atomic<uint64_t> ageHistogram[251]{};
    HANDLE latencyHandle=nullptr;
    std::atomic<uint64_t> latencyWaitUs{0}, latencyWaitCount{0}, latencyWaitTimeout{0}, waitableMode{0};
    // FFmpeg and renderer share the same recursive lock for immediate/video context access.
    std::recursive_mutex deviceLock;
    std::mutex frameLock;
    std::condition_variable frameReady;
    std::deque<FramePtr> readyFrames;
    static constexpr size_t frameCap=3, flightCap=4;
    std::atomic<uint64_t> decodedDrops{0}, presentBusy{0}, presentTimeout{0}, occluded{0}, flightStalls{0}, readyCount{0}, flightCount{0}, resyncs{0}, presentMicros{0}, queryErrors{0};
    std::atomic<bool> decodeEnded{false};
    std::atomic<uint64_t> epoch{0};
    std::chrono::steady_clock::time_point lastRecovery{};
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<IDXGISwapChain1> chain;
    PresentProbe presentation;
    // Only the render thread writes adaptive estimates. The UI reads atomics.
    int mode9=6; // immutable after initialization, safe for HUD reads
    bool adaptive8=false;
    AdaptiveR8 planner8;
    std::atomic<uint64_t> rate8{0}, observations8{0}, resets8{0};
    std::unique_ptr<TraceR8> trace8;
    int64_t drawKey8=0;
    uint64_t planningEpoch8=0;
    bool currentF8=false;
    ComPtr<ISwapChainPanelNative> panel;
    ComPtr<ID3D11RenderTargetView> target;
    ComPtr<ID3D11VertexShader> vs;
    ComPtr<ID3D11PixelShader> ps;
    ComPtr<ID3D11SamplerState> sampler;
    ComPtr<ID3D11Buffer> constants;
    ComPtr<ID3D11Texture2D> copy;
    
    struct PostSurface { ComPtr<ID3D11Texture2D> tex; ComPtr<ID3D11RenderTargetView> rtv; ComPtr<ID3D11ShaderResourceView> srv; ComPtr<ID3D11UnorderedAccessView> uav; UINT w=0,h=0; DXGI_FORMAT format=DXGI_FORMAT_UNKNOWN; };
    PostSurface sourceRGB, scaledRGB;
    ComPtr<ID3D11PixelShader> easuPS,rcasPS,casPS,hdrWorkPS,easuHalfPS,rcasHalfPS;
    ComPtr<ID3D11Buffer> postConstants;
    ComPtr<ID3D11PixelShader> k6,kr6,fr6,kh7;
    ComPtr<ID3D11ComputeShader> f6;
    PostSurface luma6,rows7;
    bool failed6=false;
    HRESULT ensureSurface(PostSurface &p,UINT w,UINT h,DXGI_FORMAT fmt=DXGI_FORMAT_R16G16B16A16_FLOAT,bool wantUav=false){
        if(p.tex && p.w==w && p.h==h && p.format==fmt && (!!p.uav)==wantUav)return S_OK;
        p=PostSurface{};
        D3D11_TEXTURE2D_DESC d={};d.Width=w;d.Height=h;d.MipLevels=1;d.ArraySize=1;d.Format=fmt;d.SampleDesc.Count=1;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=D3D11_BIND_RENDER_TARGET|D3D11_BIND_SHADER_RESOURCE|(wantUav?D3D11_BIND_UNORDERED_ACCESS:0);
        HRESULT hr=device->CreateTexture2D(&d,nullptr,p.tex.GetAddressOf());if(FAILED(hr))return hr;
        hr=device->CreateRenderTargetView(p.tex.Get(),nullptr,p.rtv.GetAddressOf());if(FAILED(hr))return hr;
        hr=device->CreateShaderResourceView(p.tex.Get(),nullptr,p.srv.GetAddressOf());if(FAILED(hr))return hr;
        if(wantUav){hr=device->CreateUnorderedAccessView(p.tex.Get(),nullptr,p.uav.GetAddressOf());if(FAILED(hr)){p=PostSurface{};return hr;}}
        p.w=w;p.h=h;p.format=fmt;return S_OK;
    }
    void postPass(ID3D11PixelShader *shader,PostSurface &src,ID3D11RenderTargetView *dst,UINT w,UINT h,float inputSpace=0.f,float outputPQ=0.f){
        float p[24]={};fillPost(p,src,w,h,inputSpace,outputPQ,shader==easuPS.Get() || (easuHalfPS && shader==easuHalfPS.Get()));
        if(lutAvailable){auto lut=pqLut.Get();context->PSSetShaderResources(2,1,&lut);}
        context->UpdateSubresource(postConstants.Get(),0,nullptr,p,0,0);
        D3D11_VIEWPORT vp={0,0,(float)w,(float)h,0,1};context->RSSetViewports(1,&vp);
        context->OMSetRenderTargets(1,&dst,nullptr);context->PSSetShader(shader,nullptr,0);
        auto sr=src.srv.Get();auto cb=postConstants.Get();context->PSSetShaderResources(0,1,&sr);context->PSSetConstantBuffers(0,1,&cb);context->Draw(3,0);
        ID3D11ShaderResourceView *nil=nullptr;context->PSSetShaderResources(0,1,&nil);context->OMSetRenderTargets(0,nullptr,nullptr);
    }


    ComPtr<ID3D11ComputeShader> easuCS,fixedCS;
    unsigned fixedLanes=0;bool fastRcasUsed=false;
    ComPtr<ID3D11PixelShader> hdrLutPS;
    ComPtr<ID3D11ShaderResourceView> pqLut;
    bool computeAvailable=false,computeHalf=false,lutAvailable=false;
    std::atomic<uint64_t> computeUsed{0},lutUsed{0};
    static double eotf(double v){const double m1=2610.0/16384,m2=2523.0/32,c1=3424.0/4096,c2=2413.0/128,c3=2392.0/128;double p=std::pow(v,1/m2);return std::pow(std::max(p-c1,0.0)/std::max(c2-c3*p,1e-6),1/m1);}
    static double oetf(double v){const double m1=2610.0/16384,m2=2523.0/32,c1=3424.0/4096,c2=2413.0/128,c3=2392.0/128;double p=std::pow(v,m1);return std::pow((c1+c2*p)/(1+c3*p),m2);}
    bool createPqLut(){
        const UINT n=8192;std::vector<float> data(n*2);
        for(UINT i=0;i<n;++i){double x=(double)i/(n-1);data[i]=(float)eotf(x);data[n+i]=(float)oetf(x*x*x*x);}
        D3D11_TEXTURE2D_DESC d={};d.Width=n;d.Height=2;d.MipLevels=1;d.ArraySize=1;d.Format=DXGI_FORMAT_R32_FLOAT;d.SampleDesc.Count=1;d.Usage=D3D11_USAGE_IMMUTABLE;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        UINT support=0;if(FAILED(device->CheckFormatSupport(d.Format,&support)) || !(support&D3D11_FORMAT_SUPPORT_SHADER_SAMPLE))return false;
        D3D11_SUBRESOURCE_DATA init={};init.pSysMem=data.data();init.SysMemPitch=n*sizeof(float);
        ComPtr<ID3D11Texture2D> t;if(FAILED(device->CreateTexture2D(&d,&init,t.GetAddressOf())))return false;
        return SUCCEEDED(device->CreateShaderResourceView(t.Get(),nullptr,pqLut.GetAddressOf()));
    }
    bool canUav(DXGI_FORMAT f){
        UINT support=0;if(FAILED(device->CheckFormatSupport(f,&support))||!(support&D3D11_FORMAT_SUPPORT_TYPED_UNORDERED_ACCESS_VIEW))return false;
        D3D11_FEATURE_DATA_FORMAT_SUPPORT2 q={};q.InFormat=f;
        return SUCCEEDED(device->CheckFeatureSupport(D3D11_FEATURE_FORMAT_SUPPORT2,&q,sizeof(q))) && (q.OutFormatSupport2&D3D11_FORMAT_SUPPORT2_UAV_TYPED_STORE);
    }
    void initExperiments(){
        if((optMode&4)&&(effect==1||effect==3)&&sharpness>0.f){
            D3D11_FEATURE_DATA_SHADER_MIN_PRECISION_SUPPORT p={};
            if((optMode&1)&&GPU_EASU_CS_HALF_COMPILED && SUCCEEDED(device->CheckFeatureSupport(D3D11_FEATURE_SHADER_MIN_PRECISION_SUPPORT,&p,sizeof(p))) && (p.AllOtherShaderStagesMinPrecision&D3D11_SHADER_MIN_PRECISION_16_BIT)){
                computeHalf=SUCCEEDED(device->CreateComputeShader(gpu_easu_cs_half,sizeof(gpu_easu_cs_half),nullptr,easuCS.GetAddressOf()));
            }
            if(!computeHalf && GPU_EASU_CS_COMPILED){easuCS.Reset();device->CreateComputeShader(gpu_easu_cs,sizeof(gpu_easu_cs),nullptr,easuCS.GetAddressOf());}
            computeAvailable=!!easuCS;
            if(computeAvailable&&!computeHalf){
                if((optMode&64)&&GPU_EASU_SHARED_COMPILED&&SUCCEEDED(device->CreateComputeShader(gpu_easu_shared,sizeof(gpu_easu_shared),nullptr,fixedCS.GetAddressOf())))fixedLanes=128;
                else if((optMode&16)&&GPU_EASU_FIXED64_COMPILED&&SUCCEEDED(device->CreateComputeShader(gpu_easu_fixed64,sizeof(gpu_easu_fixed64),nullptr,fixedCS.GetAddressOf())))fixedLanes=64;
                else if((optMode&32)&&GPU_EASU_FIXED256_COMPILED&&SUCCEEDED(device->CreateComputeShader(gpu_easu_fixed256,sizeof(gpu_easu_fixed256),nullptr,fixedCS.GetAddressOf())))fixedLanes=256;
            }
        }
        if((optMode&8)&&hdr&&(effect==1||effect==3)){
            lutAvailable=createPqLut()&&GPU_HDR_LUT_COMPILED&&SUCCEEDED(device->CreatePixelShader(gpu_hdr_lut,sizeof(gpu_hdr_lut),nullptr,hdrLutPS.GetAddressOf()));
            if(lutAvailable){
                ComPtr<ID3D11PixelShader> finalLut;HRESULT hr=E_NOTIMPL;
                // Only the stage emitting PQ needs a LUT variant. Leave the EASU work-space shader unchanged when sharpening.
                if(sharpness<=0.f){
                    if(halfEasu && GPU_EASU_HALF_LUT_COMPILED)hr=device->CreatePixelShader(gpu_easu_half_lut,sizeof(gpu_easu_half_lut),nullptr,finalLut.GetAddressOf());
                    if(!halfEasu && GPU_EASU_LUT_COMPILED)hr=device->CreatePixelShader(gpu_easu_lut,sizeof(gpu_easu_lut),nullptr,finalLut.GetAddressOf());
                    if(SUCCEEDED(hr)){if(halfEasu)easuHalfPS=finalLut;else easuPS=finalLut;}
                }else if(effect==3){
                    if(GPU_CAS_LUT_COMPILED)hr=device->CreatePixelShader(gpu_cas_lut,sizeof(gpu_cas_lut),nullptr,finalLut.GetAddressOf());
                    if(SUCCEEDED(hr))casPS=finalLut;
                }else{
                    if(halfRcas && GPU_RCAS_HALF_LUT_COMPILED)hr=device->CreatePixelShader(gpu_rcas_half_lut,sizeof(gpu_rcas_half_lut),nullptr,finalLut.GetAddressOf());
                    if(!halfRcas && GPU_RCAS_LUT_COMPILED)hr=device->CreatePixelShader(gpu_rcas_lut,sizeof(gpu_rcas_lut),nullptr,finalLut.GetAddressOf());
                    if(SUCCEEDED(hr)&&!halfRcas&&(optMode&128)&&GPU_RCAS_FAST_COMPILED){ComPtr<ID3D11PixelShader> fast;
                        if(SUCCEEDED(device->CreatePixelShader(gpu_rcas_fast,sizeof(gpu_rcas_fast),nullptr,fast.GetAddressOf()))){finalLut=fast;fastRcasUsed=true;}}
                    if(SUCCEEDED(hr)){if(halfRcas)rcasHalfPS=finalLut;else rcasPS=finalLut;}
                }
                lutAvailable=SUCCEEDED(hr);
            }
            if(!lutAvailable){pqLut.Reset();hdrLutPS.Reset();}
        }
    }
    void fillPost(float (&p)[24],PostSurface &src,UINT w,UINT h,float inputSpace,float outputPQ,bool isEasu){
        p[0]=(float)src.w;p[1]=(float)src.h;p[2]=(float)w;p[3]=(float)h;p[4]=sharpness;p[5]=inputSpace;p[6]=outputPQ;p[7]=0.f;
        if(isEasu){
            if(cachedIW!=src.w||cachedIH!=src.h||cachedOW!=w||cachedOH!=h){
                float ix=1.f/src.w,iy=1.f/src.h,sx=(float)src.w/w,sy=(float)src.h/h;
                float c[16]={sx,sy,0.5f*sx-0.5f,0.5f*sy-0.5f,ix,iy,ix,-iy,-ix,2.f*iy,ix,2.f*iy,0.f,4.f*iy,0.f,0.f};
                memcpy(easuCache,c,sizeof(c));cachedIW=src.w;cachedIH=src.h;cachedOW=w;cachedOH=h;
            }
            memcpy(p+8,easuCache,sizeof(easuCache));
        }
    }
    bool wants6() const {return optMode==268||optMode==524||optMode==1036;}
    void computePass(PostSurface &src,PostSurface &dst,bool useF6=false){
        float p[24]={};fillPost(p,src,dst.w,dst.h,hdr?1.f:0.f,0.f,true);
        context->UpdateSubresource(postConstants.Get(),0,nullptr,p,0,0);
        auto cb=postConstants.Get();auto sr=src.srv.Get();auto uv=dst.uav.Get();auto sam=sampler.Get();
        context->OMSetRenderTargets(0,nullptr,nullptr);
        bool fixed=fixedCS&&src.w==1920&&src.h==1080&&dst.w==3840&&dst.h==2160;
        computeUsed=fixed?(fixedLanes==128?5:fixedLanes==64?3:4):(computeHalf?2:1);
        if(useF6)computeUsed=6;
        context->CSSetShader(useF6?f6.Get():fixed?fixedCS.Get():easuCS.Get(),nullptr,0);context->CSSetConstantBuffers(0,1,&cb);context->CSSetSamplers(0,1,&sam);context->CSSetShaderResources(0,1,&sr);context->CSSetUnorderedAccessViews(0,1,&uv,nullptr);
        context->Dispatch((dst.w+15)/16,(dst.h+15)/16,1);
        ID3D11UnorderedAccessView *nullU=nullptr;ID3D11ShaderResourceView *nullS=nullptr;
        context->CSSetUnorderedAccessViews(0,1,&nullU,nullptr);context->CSSetShaderResources(0,1,&nullS);context->CSSetShader(nullptr,nullptr,0);
    }

    HRESULT prepareScaled(UINT w,UINT h){
        auto fmt=packedAvailable?DXGI_FORMAT_R10G10B10A2_UNORM:DXGI_FORMAT_R16G16B16A16_FLOAT;
        if(scaledRGB.tex && scaledRGB.w==w && scaledRGB.h==h && scaledRGB.format==fmt && (!!scaledRGB.uav)==computeAvailable)return S_OK;
        // Cache unsupported typed store / creation failures; do not retry resource creation per frame.
        bool useCS=computeAvailable;
        if(useCS&&!canUav(fmt)){
            if(packedAvailable&&canUav(DXGI_FORMAT_R16G16B16A16_FLOAT)){packedAvailable=false;fmt=DXGI_FORMAT_R16G16B16A16_FLOAT;}
            else{computeAvailable=false;useCS=false;}
        }
        HRESULT hr=ensureSurface(scaledRGB,w,h,fmt,useCS);
        if(FAILED(hr)&&useCS){computeAvailable=false;useCS=false;scaledRGB=PostSurface{};hr=ensureSurface(scaledRGB,w,h,fmt);}
        if(FAILED(hr)&&packedAvailable){packedAvailable=false;scaledRGB=PostSurface{};hr=ensureSurface(scaledRGB,w,h);}
        if(SUCCEEDED(hr))packedUsed=scaledRGB.format==DXGI_FORMAT_R10G10B10A2_UNORM?1:0;
        return hr;
    }
    // Sample one draw in eight. Fixed query pool, no blocking or explicit GPU flush.
    struct GpuTimingSlot {
        int64_t key8=0,issued8=0;uint64_t epoch8=0;bool f8=false;
        ComPtr<ID3D11Query> disjoint, mark[5]; bool pending=false,discard=false;
    };
    GpuTimingSlot gpuTimer[4]; bool gpuTimingEnabled=false; unsigned gpuTimingTick=0;
    std::atomic<uint64_t> gpuHistogram[501]{};
    std::atomic<uint64_t> gpuTimingN{0},gpuTimingTotal{0},gpuTimingConvert{0},gpuTimingEasu{0},gpuTimingSharp{0},gpuTimingMax{0},gpuTimingInvalid{0};
    void initGpuTimers(){
        for(auto &slot:gpuTimer){
            D3D11_QUERY_DESC q={D3D11_QUERY_TIMESTAMP_DISJOINT,0};
            if(FAILED(device->CreateQuery(&q,slot.disjoint.GetAddressOf())))return;
            q.Query=D3D11_QUERY_TIMESTAMP;
            for(auto &m:slot.mark)if(FAILED(device->CreateQuery(&q,m.GetAddressOf())))return;
        }
        gpuTimingEnabled=true;
    }
    GpuTimingSlot *beginGpuTiming(){
        if(!gpuTimingEnabled || !planner8.sample9(++gpuTimingTick))return nullptr;
        for(auto &s:gpuTimer)if(!s.pending){
            s.key8=drawKey8;s.f8=currentF8&&computeUsed.load()==6;s.epoch8=planningEpoch8;s.issued8=adaptive8?qpcNow():0;
            s.discard=false;context->Begin(s.disjoint.Get());context->End(s.mark[0].Get());return &s;}
        return nullptr;
    }
    void markGpuTiming(GpuTimingSlot *s,unsigned i){if(s)context->End(s->mark[i].Get());}
    void endGpuTiming(GpuTimingSlot *s){if(s){context->End(s->disjoint.Get());s->pending=true;}}
    void pollGpuTimers(){
        if(!gpuTimingEnabled)return;
        for(auto &s:gpuTimer){
            if(!s.pending)continue;
            D3D11_QUERY_DATA_TIMESTAMP_DISJOINT d={};
            HRESULT hr=context->GetData(s.disjoint.Get(),&d,sizeof(d),D3D11_ASYNC_GETDATA_DONOTFLUSH);
            if(hr==S_FALSE)continue;
            if(FAILED(hr)){++gpuTimingInvalid;gpuTimingEnabled=false;return;}
            if(d.Disjoint||!d.Frequency){if(adaptive8)planner8.price(0,0);s.pending=false;++gpuTimingInvalid;continue;}
            UINT64 t[5]={};bool ready=true;
            for(unsigned i=0;i<5;++i){
                hr=context->GetData(s.mark[i].Get(),&t[i],sizeof(t[i]),D3D11_ASYNC_GETDATA_DONOTFLUSH);
                if(hr==S_FALSE){ready=false;break;}
                if(FAILED(hr)){++gpuTimingInvalid;gpuTimingEnabled=false;return;}
            }
            if(!ready)continue;
            s.pending=false;
            if(s.discard||t[0]>t[1]||t[1]>t[2]||t[2]>t[3]||t[3]>t[4]){++gpuTimingInvalid;continue;}
            auto us=[&](UINT64 a,UINT64 b){return (uint64_t)((b-a)*1000000.0/d.Frequency);};
            uint64_t total=us(t[0],t[2])+us(t[3],t[4]);
            if(trace8)if(auto *a=trace8->find(s.key8)){
                a[21]=int64_t(total);a[22]=int64_t(us(t[0],t[1]));
                a[23]=int64_t(us(t[1],t[2]));a[24]=int64_t(us(t[3],t[4]));
            }
            if(adaptive8&&s.f8&&s.epoch8==planningEpoch8&&s.issued8>planner8.priced&&
               elapsedUs(s.issued8,qpcNow())<500000)
                planner8.price(total,s.issued8);
            if(pacing==4)budget4.gpuSample(double(total));gpuTimingTotal+=total;gpuTimingConvert+=us(t[0],t[1]);gpuTimingEasu+=us(t[1],t[2]);gpuTimingSharp+=us(t[3],t[4]);
            if(total>gpuTimingMax.load())gpuTimingMax=total;
            ++gpuHistogram[std::min<uint64_t>(total/100,500)];++gpuTimingN;
        }
    }
    AVCodecContext *codec=nullptr;
    AVPacket *packet=nullptr;
    AVFrame *frame=nullptr;
    std::thread worker, renderWorker;
    std::atomic<bool> stop{false};
    std::atomic<uint64_t> decoded{0}, presented{0}, skipped{0}, failures{0}, micros{0}, packets{0}, gpuCopies{0};
    std::atomic<int> state{0}, error{0}, stage{0};
    explicit Backend(uint32_t g, UINT w, UINT h, bool c, int mode,int pace,int fx,int strength,int opt): generation(g), renderW(w), renderH(h), forceCopy(c), hevc(mode!=0), immediate(pace!=1), hdr(mode==2), pacing(pace), effect(fx), sharpness(strength/10.f), optMode(opt) {for(auto &x:counts4)x.store(0);for(auto &x:ageHistogram)x.store(0);for(auto &x:gpuHistogram)x.store(0);}
    ~Backend(){ close(); }
    void join8(){
        stop=true; frameReady.notify_all();
        if(observer4.joinable())observer4.join();
        if(worker.joinable()) worker.join();
        if(renderWorker.joinable()) renderWorker.join();
    }
    void close(){
        join8();
        readyFrames.clear();resetViews();
        if(panel) panel->SetSwapChain(nullptr);
        if(latencyHandle){CloseHandle(latencyHandle);latencyHandle=nullptr;}
        av_frame_free(&frame); av_packet_free(&packet); avcodec_free_context(&codec);
        av_log_set_callback(av_log_default_callback);
    }
    HRESULT initShaders(){
        HRESULT hr=S_OK;
        hr=device->CreateVertexShader(gpu_vs,sizeof(gpu_vs),nullptr,vs.GetAddressOf()); if(FAILED(hr)) return hr;
        hr=device->CreatePixelShader(gpu_ps,sizeof(gpu_ps),nullptr,ps.GetAddressOf()); if(FAILED(hr)) return hr;
        D3D11_SAMPLER_DESC sd={}; sd.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT; sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP; sd.MaxLOD=D3D11_FLOAT32_MAX; sd.ComparisonFunc=D3D11_COMPARISON_NEVER; sd.MaxAnisotropy=1;
        hr=device->CreateSamplerState(&sd,sampler.GetAddressOf()); if(FAILED(hr)) return hr;
        D3D11_BUFFER_DESC bd={}; bd.ByteWidth=32; bd.Usage=D3D11_USAGE_DEFAULT; bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        hr=device->CreateBuffer(&bd,nullptr,constants.GetAddressOf()); if(FAILED(hr)) return hr;
        if(!hdr&&effect==1&&sharpness==1.f&&wants6()){
            if(optMode==268){
                failed6=FAILED(device->CreateComputeShader(gpu_f6,sizeof(gpu_f6),nullptr,f6.GetAddressOf()))||
                        FAILED(device->CreatePixelShader(gpu_fr6,sizeof(gpu_fr6),nullptr,fr6.GetAddressOf()));
            }else{
                failed6=FAILED(device->CreatePixelShader(gpu_k6,sizeof(gpu_k6),nullptr,k6.GetAddressOf()))||
                        (optMode==1036 ?
                        FAILED(device->CreatePixelShader(gpu_mr7,sizeof(gpu_mr7),nullptr,kr6.GetAddressOf())) :
                        (FAILED(device->CreatePixelShader(gpu_kh7,sizeof(gpu_kh7),nullptr,kh7.GetAddressOf()))||
                         FAILED(device->CreatePixelShader(gpu_kr6,sizeof(gpu_kr6),nullptr,kr6.GetAddressOf()))));
            }
        }
        if(effect){
            bd.ByteWidth=96;hr=device->CreateBuffer(&bd,nullptr,postConstants.GetAddressOf());if(FAILED(hr))return hr;
            hr=device->CreatePixelShader(gpu_easu,sizeof(gpu_easu),nullptr,easuPS.GetAddressOf());if(FAILED(hr))return hr;
            hr=device->CreatePixelShader(gpu_rcas,sizeof(gpu_rcas),nullptr,rcasPS.GetAddressOf());if(FAILED(hr))return hr;
            hr=device->CreatePixelShader(gpu_cas,sizeof(gpu_cas),nullptr,casPS.GetAddressOf());if(FAILED(hr))return hr;
            if((optMode&1) && (effect==1||effect==3)){
                D3D11_FEATURE_DATA_SHADER_MIN_PRECISION_SUPPORT p={};
                if(SUCCEEDED(device->CheckFeatureSupport(D3D11_FEATURE_SHADER_MIN_PRECISION_SUPPORT,&p,sizeof(p))) && (p.PixelShaderMinPrecision&D3D11_SHADER_MIN_PRECISION_16_BIT)){
                    if(GPU_EASU_HALF_COMPILED)halfEasu=SUCCEEDED(device->CreatePixelShader(gpu_easu_half,sizeof(gpu_easu_half),nullptr,easuHalfPS.GetAddressOf()));
                    if(GPU_RCAS_HALF_COMPILED && effect==1 && sharpness>0.f)halfRcas=SUCCEEDED(device->CreatePixelShader(gpu_rcas_half,sizeof(gpu_rcas_half),nullptr,rcasHalfPS.GetAddressOf()));
                }
            }
            if(optMode&2){UINT support=0;const UINT req=D3D11_FORMAT_SUPPORT_TEXTURE2D|D3D11_FORMAT_SUPPORT_RENDER_TARGET|D3D11_FORMAT_SUPPORT_SHADER_LOAD;
                packedAvailable=SUCCEEDED(device->CheckFormatSupport(DXGI_FORMAT_R10G10B10A2_UNORM,&support)) && (support&req)==req;
            }
            if(hdr && (effect==1||effect==3)){
                hr=device->CreatePixelShader(gpu_hdrwork,sizeof(gpu_hdrwork),nullptr,hdrWorkPS.GetAddressOf());if(FAILED(hr))return hr;
            }
        }
        initExperiments();return S_OK;
    }
    HRESULT init(IUnknown *obj) {
        stage=1;
        if(!obj) return E_POINTER;
        HRESULT hr=obj->QueryInterface(IID_PPV_ARGS(panel.GetAddressOf())); if(FAILED(hr)) return hr;
        stage=2;
        D3D_FEATURE_LEVEL levels[]={D3D_FEATURE_LEVEL_11_1,D3D_FEATURE_LEVEL_11_0};
        hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT|D3D11_CREATE_DEVICE_VIDEO_SUPPORT,levels,2,D3D11_SDK_VERSION,device.GetAddressOf(),nullptr,context.GetAddressOf());
        if(FAILED(hr)) return hr;
        stage=3;
        ComPtr<IDXGIDevice1> dx; hr=device.As(&dx); if(FAILED(hr)) return hr;
        dx->SetMaximumFrameLatency(2);
        ComPtr<IDXGIAdapter> adapter; hr=dx->GetAdapter(adapter.GetAddressOf()); if(FAILED(hr)) return hr;
        ComPtr<IDXGIFactory2> factory; hr=adapter->GetParent(IID_PPV_ARGS(factory.GetAddressOf())); if(FAILED(hr)) return hr;
        DXGI_SWAP_CHAIN_DESC1 d={}; d.Width=renderW; d.Height=renderH; d.Format=hdr?DXGI_FORMAT_R10G10B10A2_UNORM:DXGI_FORMAT_B8G8R8A8_UNORM; d.SampleDesc.Count=1; d.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT; d.BufferCount=3; d.Scaling=DXGI_SCALING_STRETCH; d.SwapEffect=DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL; d.AlphaMode=DXGI_ALPHA_MODE_IGNORE;
        {
        d.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
        hr=factory->CreateSwapChainForComposition(device.Get(),&d,nullptr,chain.GetAddressOf());
        if(SUCCEEDED(hr)){
            ComPtr<IDXGISwapChain2> sc2;
            if(SUCCEEDED(chain.As(&sc2))){
                HRESULT lr=sc2->SetMaximumFrameLatency((pacing==2||pacing==4)?2:1);
                if(FAILED(lr)&&(pacing==2||pacing==4))lr=sc2->SetMaximumFrameLatency(1);
                if(SUCCEEDED(lr)){UINT actual=0;if(SUCCEEDED(sc2->GetMaximumFrameLatency(&actual)))actualLatency=actual;latencyHandle=sc2->GetFrameLatencyWaitableObject();}
            }
        }
        if(!latencyHandle){
            chain.Reset(); d.Flags=0; d.BufferCount=3;
            hr=factory->CreateSwapChainForComposition(device.Get(),&d,nullptr,chain.GetAddressOf());
            if(FAILED(hr))return hr;
            dx->SetMaximumFrameLatency(1);UINT actual=0;actualLatency=SUCCEEDED(dx->GetMaximumFrameLatency(&actual))?actual:0;
        }else waitableMode=1;
        }
        ComPtr<ID3D11Texture2D> bb; hr=chain->GetBuffer(0,IID_PPV_ARGS(bb.GetAddressOf())); if(FAILED(hr)) return hr;
        hr=device->CreateRenderTargetView(bb.Get(),nullptr,target.GetAddressOf()); if(FAILED(hr)) return hr;
        D3D11_TEXTURE2D_DESC actual={}; bb->GetDesc(&actual); renderW=actual.Width; renderH=actual.Height;
        DXGI_SWAP_CHAIN_DESC1 actualChain={}; hr=chain->GetDesc1(&actualChain); if(FAILED(hr)) return hr;
        counts4[21]=actualChain.BufferCount; chainW=actualChain.Width; chainH=actualChain.Height;
        if(hdr){
            ComPtr<IDXGISwapChain3> sc3;hr=chain.As(&sc3);if(FAILED(hr))return hr;
            const auto cs=DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020;UINT support=0;
            hr=sc3->CheckColorSpaceSupport(cs,&support);if(FAILED(hr))return hr;
            if(!(support&DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_PRESENT))return E_NOTIMPL;
            hr=sc3->SetColorSpace1(cs);if(FAILED(hr))return hr;
        }
        // Initialize the render target; the XAML cover remains until valid frames are submitted.
        const float black[4]={0,0,0,1}; context->ClearRenderTargetView(target.Get(),black);
        stage=4;
        hr=initShaders();if(FAILED(hr))return hr;

        initGpuTimers();
        stage=5;
        const AVCodec *dec=avcodec_find_decoder(hevc?AV_CODEC_ID_HEVC:AV_CODEC_ID_H264); if(!dec) return E_NOTIMPL;
        bool hw=false; for(int i=0;;i++){auto c=avcodec_get_hw_config(dec,i); if(!c) break; if(c->device_type==AV_HWDEVICE_TYPE_D3D11VA && c->pix_fmt==AV_PIX_FMT_D3D11 && (c->methods&AV_CODEC_HW_CONFIG_METHOD_HW_DEVICE_CTX)) hw=true;}
        if(!hw) return E_NOTIMPL;
        codec=avcodec_alloc_context3(dec); packet=av_packet_alloc(); frame=av_frame_alloc(); if(!codec||!packet||!frame) return E_OUTOFMEMORY;
        AVBufferRef *ref=av_hwdevice_ctx_alloc(AV_HWDEVICE_TYPE_D3D11VA); if(!ref) return E_OUTOFMEMORY;
        auto *hwctx=(AVHWDeviceContext*)ref->data; auto *d3=(AVD3D11VADeviceContext*)hwctx->hwctx;
        d3->device=device.Get(); d3->device->AddRef(); d3->device_context=context.Get(); d3->device_context->AddRef();
        d3->lock_ctx=&deviceLock;
        d3->lock=[](void *p){static_cast<std::recursive_mutex*>(p)->lock();};
        d3->unlock=[](void *p){static_cast<std::recursive_mutex*>(p)->unlock();};
        int rc=av_hwdevice_ctx_init(ref); if(rc<0){error=rc; av_buffer_unref(&ref); return E_FAIL;}
        codec->hw_device_ctx=ref; codec->width=1920; codec->height=1080; codec->thread_count=1; codec->flags|=AV_CODEC_FLAG_LOW_DELAY|AV_CODEC_FLAG_COPY_OPAQUE; codec->extra_hw_frames=10; codec->opaque=this;
        codec->get_format=[](AVCodecContext *c,const AVPixelFormat *formats)->AVPixelFormat {
            for(auto p=formats;*p!=AV_PIX_FMT_NONE;++p) if(*p==AV_PIX_FMT_D3D11){
                AVBufferRef *r=nullptr;
                if(avcodec_get_hw_frames_parameters(c,c->hw_device_ctx,AV_PIX_FMT_D3D11,&r)>=0 && r){
                    auto f=(AVHWFramesContext*)r->data; auto d=(AVD3D11VAFramesContext*)f->hwctx;
                    if(!static_cast<Backend*>(c->opaque)->forceCopy) d->BindFlags|=D3D11_BIND_SHADER_RESOURCE;
                    if(av_hwframe_ctx_init(r)>=0){av_buffer_unref(&c->hw_frames_ctx); c->hw_frames_ctx=r; return *p;}
                    av_buffer_unref(&r);
                }
                // Let FFmpeg allocate ordinary decode surfaces; renderer can use one GPU copy.
                av_buffer_unref(&c->hw_frames_ctx); return *p;
            }
            return AV_PIX_FMT_NONE; // never silently fall back to CPU decoding
        };
        {std::lock_guard<std::mutex> guard(logMutex); memset(lastFFmpeg,0,sizeof(lastFFmpeg)); ffErrors=0; ffWarnings=0;}
        av_log_set_callback(ffLog); av_log_set_level(AV_LOG_WARNING);
        rc=avcodec_open2(codec,dec,nullptr); if(rc<0){error=rc; return E_FAIL;}
        stage=6;
        hr=panel->SetSwapChain(chain.Get()); if(FAILED(hr)) return hr;
        state=1; stage=7;
        adaptive8=adaptive8 && latencyHandle && actualLatency.load()==2 && gpuTimingEnabled &&
                  computeAvailable && f6 && fr6 && !failed6 && frequency4()>0 &&
                  (hdmi100==0||(hdmi100>=5900&&hdmi100<=6100));
        if(adaptive8){planner8.mode9=mode9;planner8.hz=double(frequency4());presentation.clock8=&planner8;}
        if(trace8){
            trace8->head[5]=frequency4();trace8->head[6]=generation;
            trace8->head[7]=adaptive8?mode9:pacing;trace8->head[8]=hdmi100;
            trace8->head[9]=actualLatency.load();trace8->head[10]=qpcNow();
            presentation.trace8=trace8.get();
        }
        if(pacing==4)observer4=std::thread([this]{monitor4();});
        worker=std::thread([this]{run();}); renderWorker=std::thread([this]{renderLoop();}); return S_OK;
    }
    HRESULT resize(float w,float h){
        if(w<=0||h<=0)return S_FALSE;
        std::lock_guard<std::recursive_mutex> guard(deviceLock);
        ComPtr<IDXGISwapChain2> sc2; HRESULT hr=chain.As(&sc2); if(FAILED(hr))return hr;
        float sx=w/(float)chainW, sy=h/(float)chainH, scale=sx<sy?sx:sy;
        DXGI_MATRIX_3X2_F m={scale,0,0,scale,(w-chainW*scale)*0.5f,(h-chainH*scale)*0.5f};
        if((pacing>=4)||adaptive8)reset4=true;return sc2->SetMatrixTransform(&m);
    }
    HRESULT srvs(ID3D11Texture2D *tex,UINT slice,bool ten,ComPtr<ID3D11ShaderResourceView>& y,ComPtr<ID3D11ShaderResourceView>& uv){
        D3D11_SHADER_RESOURCE_VIEW_DESC d={}; d.ViewDimension=D3D11_SRV_DIMENSION_TEXTURE2DARRAY; d.Texture2DArray.MipLevels=1; d.Texture2DArray.ArraySize=1; d.Texture2DArray.FirstArraySlice=slice;
        d.Format=ten?DXGI_FORMAT_R16_UNORM:DXGI_FORMAT_R8_UNORM; HRESULT hr=device->CreateShaderResourceView(tex,&d,y.ReleaseAndGetAddressOf()); if(FAILED(hr)) return hr;
        d.Format=ten?DXGI_FORMAT_R16G16_UNORM:DXGI_FORMAT_R8G8_UNORM; return device->CreateShaderResourceView(tex,&d,uv.ReleaseAndGetAddressOf());
    }
    HRESULT decodeViews(ID3D11Texture2D *tex,UINT slice,bool ten,UINT slices,ComPtr<ID3D11ShaderResourceView>& y,ComPtr<ID3D11ShaderResourceView>& uv){
        if(!reuseObjects)return srvs(tex,slice,ten,y,uv);
        // A view references the resource, not the AVFrame/surface allocation.
        // Keep only one texture's views; never reuse across a texture change.
        if(viewTexture.Get()!=tex)resetViews();
        if(slices>viewCap||slice>=slices){++viewBypass;return srvs(tex,slice,ten,y,uv);}
        if(!viewTexture){viewTexture=tex;viewCache.resize(slices);}
        auto &entry=viewCache[slice];
        if(entry.y&&entry.uv){y=entry.y;uv=entry.uv;++viewHits;return S_OK;}
        ++viewMisses;HRESULT hr=srvs(tex,slice,ten,y,uv);
        if(SUCCEEDED(hr)){entry.y=y;entry.uv=uv;}
        return hr;
    }
    // Shared normalization for live frames and the offline color test.
    static void colorConstants(float (&cb)[8],float sx,float sy,bool ten,bool full,float kr,float kb){
        float maxCode=ten?65472.f:255.f,denom=ten?65535.f:255.f;
        float yMin=ten?4096.f:16.f,ySpan=ten?56064.f:219.f,cSpan=ten?57344.f:224.f,center=ten?32768.f:128.f;
        float values[8]={sx,sy,full?0.f:yMin/denom,full?denom/maxCode:denom/ySpan,full?denom/maxCode:denom/cSpan,kr,kb,center/denom};
        memcpy(cb,values,sizeof(values));
    }
    std::atomic<uint64_t> colorRange{0},hdrMetadataMissing{0},hdrMetadataConflict{0};
    template<class BeforeFinal> HRESULT draw(AVFrame *f,bool late,BeforeFinal beforeFinal){
        if(f->format!=AV_PIX_FMT_D3D11 || !f->data[0]) return E_NOTIMPL;
        auto tex=(ID3D11Texture2D*)f->data[0]; UINT slice=(UINT)(intptr_t)f->data[1]; D3D11_TEXTURE2D_DESC td; tex->GetDesc(&td);
        bool ten=td.Format==DXGI_FORMAT_P010;
        surfaceFormat=ten?10:td.Format==DXGI_FORMAT_NV12?8:0;colorTrc=f->color_trc;colorSpace=f->colorspace;colorPrimaries=f->color_primaries;
        if((!ten && td.Format!=DXGI_FORMAT_NV12)||slice>=td.ArraySize)return E_NOTIMPL;
        if(hdr && (!ten || (f->color_trc!=AVCOL_TRC_SMPTE2084 && f->color_trc!=AVCOL_TRC_UNSPECIFIED)))return E_NOTIMPL;
        if(!hdr && f->color_trc==AVCOL_TRC_SMPTE2084)return E_NOTIMPL;
        colorRange=f->color_range;
        if(hdr){++hdrFrames;
            if(f->color_range==AVCOL_RANGE_UNSPECIFIED||f->color_trc==AVCOL_TRC_UNSPECIFIED||f->colorspace==AVCOL_SPC_UNSPECIFIED||f->color_primaries==AVCOL_PRI_UNSPECIFIED)++hdrMetadataMissing;
            if((f->colorspace!=AVCOL_SPC_UNSPECIFIED&&f->colorspace!=AVCOL_SPC_BT2020_NCL)||(f->color_primaries!=AVCOL_PRI_UNSPECIFIED&&f->color_primaries!=AVCOL_PRI_BT2020))++hdrMetadataConflict;
        }
        ComPtr<ID3D11ShaderResourceView> y,uv; HRESULT hr=forceCopy?E_FAIL:decodeViews(tex,slice,ten,td.ArraySize,y,uv);
        if(FAILED(hr)){
            D3D11_TEXTURE2D_DESC cd={}; if(copy) copy->GetDesc(&cd);
            if(!copy||cd.Width!=td.Width||cd.Height!=td.Height||cd.Format!=td.Format){cd=td; cd.ArraySize=1; cd.MipLevels=1; cd.BindFlags=D3D11_BIND_SHADER_RESOURCE; cd.MiscFlags=0; cd.CPUAccessFlags=0; cd.Usage=D3D11_USAGE_DEFAULT; hr=device->CreateTexture2D(&cd,nullptr,copy.ReleaseAndGetAddressOf()); if(FAILED(hr)) return hr;}
            context->CopySubresourceRegion(copy.Get(),0,0,0,0,tex,D3D11CalcSubresource(0,slice,td.MipLevels),nullptr); ++gpuCopies;
            hr=srvs(copy.Get(),0,ten,y,uv); if(FAILED(hr)) return hr;
        }
        // H.264 8-bit SDR; respect limited/full range and BT.601/709 metadata.
        float sx=(float)f->width/td.Width, sy=(float)f->height/td.Height;
        bool full=f->color_range==AVCOL_RANGE_JPEG;
        bool bt601=f->colorspace==AVCOL_SPC_SMPTE170M||f->colorspace==AVCOL_SPC_BT470BG;
        bool bt2020=hdr||f->colorspace==AVCOL_SPC_BT2020_NCL;
        float kr=bt2020?0.2627f:bt601?0.299f:0.2126f,kb=bt2020?0.0593f:bt601?0.114f:0.0722f;
        // P010 stores 10-bit samples in the high bits of 16-bit UNORM planes.
        float cb[8];colorConstants(cb,sx,sy,ten,full,kr,kb);
        const bool sdr6=wants6()&&!failed6&&!hdr&&!ten&&effect==1&&sharpness==1.f&&
            f->width==1920&&f->height==1080&&renderW==3840&&renderH==2160;
        const bool bilinear7=optMode==1036;
        if(sdr6&&(optMode==524||bilinear7)&&k6&&kr6&&!late&&(pacing==2)&&!plus77){
            if(SUCCEEDED(ensureSurface(luma6,3840,2160,DXGI_FORMAT_R16_FLOAT))&&
               (bilinear7||(kh7&&SUCCEEDED(ensureSurface(rows7,3840,540,DXGI_FORMAT_R32G32_FLOAT))))){
                const auto loc=f->chroma_location;
                cb[0]=(loc==AVCHROMA_LOC_LEFT||loc==AVCHROMA_LOC_TOPLEFT||loc==AVCHROMA_LOC_BOTTOMLEFT)?0.25f:0.f;
                cb[1]=(loc==AVCHROMA_LOC_TOPLEFT||loc==AVCHROMA_LOC_TOP)?0.25f:
                      (loc==AVCHROMA_LOC_BOTTOMLEFT||loc==AVCHROMA_LOC_BOTTOM)?-0.25f:0.f;
                context->UpdateSubresource(constants.Get(),0,nullptr,cb,0,0);
                auto b6=constants.Get();context->PSSetConstantBuffers(1,1,&b6);
                context->IASetInputLayout(nullptr);context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                context->VSSetShader(vs.Get(),nullptr,0);
                D3D11_VIEWPORT vp6={0,0,3840.f,2160.f,0,1};context->RSSetViewports(1,&vp6);
                auto t6=beginGpuTiming();markGpuTiming(t6,1);
                auto rt6=luma6.rtv.Get();auto y6=y.Get();
                context->OMSetRenderTargets(1,&rt6,nullptr);context->PSSetShader(k6.Get(),nullptr,0);
                context->PSSetShaderResources(0,1,&y6);context->Draw(3,0);
                markGpuTiming(t6,2);markGpuTiming(t6,3);
                auto uv6=uv.Get();context->PSSetShaderResources(1,1,&uv6);
                if(!bilinear7){
                    // Preserve negative lobes and overshoot until the final color conversion.
                    auto rowRT7=rows7.rtv.Get();
                    D3D11_VIEWPORT rowVP7={0,0,3840.f,540.f,0,1};
                    context->OMSetRenderTargets(1,&rowRT7,nullptr);
                    context->RSSetViewports(1,&rowVP7);
                    context->PSSetShader(kh7.Get(),nullptr,0);context->Draw(3,0);
                    context->OMSetRenderTargets(0,nullptr,nullptr);
                    auto rowSR7=rows7.srv.Get();context->PSSetShaderResources(1,1,&rowSR7);
                }else{
                    auto sam7=sampler.Get();context->PSSetSamplers(0,1,&sam7);
                }
                postPass(kr6.Get(),luma6,target.Get(),3840,2160);
                ID3D11ShaderResourceView* n6=nullptr;context->PSSetShaderResources(1,1,&n6);
                ID3D11Buffer* z6=nullptr;context->PSSetConstantBuffers(1,1,&z6);
                markGpuTiming(t6,4);endGpuTiming(t6);computeUsed=bilinear7?8:7;++postFrames;return S_OK;
            }
            failed6=true;
        }
        context->UpdateSubresource(constants.Get(),0,nullptr,cb,0,0);
        bool useFSR=effect==1||effect==3;
        bool usePost=useFSR || (effect==2 && sharpness>0.f);
        UINT firstW=renderW,firstH=renderH;auto rt=target.Get();
        if(usePost){
            if(useFSR){firstW=(UINT)f->width;firstH=(UINT)f->height;}
            hr=ensureSurface(sourceRGB,firstW,firstH);if(FAILED(hr))return hr;
            if(useFSR && sharpness>0.f){
                hr=prepareScaled(renderW,renderH);if(FAILED(hr))return hr;
            }
            rt=sourceRGB.rtv.Get();
        }
        auto gpuSample=beginGpuTiming();
        context->OMSetRenderTargets(1,&rt,nullptr); D3D11_VIEWPORT vp={0,0,(float)firstW,(float)firstH,0,1}; context->RSSetViewports(1,&vp);
        context->IASetInputLayout(nullptr); context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST); context->VSSetShader(vs.Get(),nullptr,0); context->PSSetShader(hdr&&useFSR?(lutAvailable?hdrLutPS.Get():hdrWorkPS.Get()):ps.Get(),nullptr,0);
        if(lutAvailable){auto lut=pqLut.Get();context->PSSetShaderResources(2,1,&lut);}lutUsed=(hdr&&useFSR&&lutAvailable)?1:0;
        auto sam=sampler.Get(); auto c=constants.Get(); ID3D11ShaderResourceView *views[]={y.Get(),uv.Get()}; context->PSSetSamplers(0,1,&sam); context->PSSetConstantBuffers(0,1,&c); context->PSSetShaderResources(0,2,views); context->Draw(3,0);
        ID3D11ShaderResourceView *nil[2]={}; context->PSSetShaderResources(0,2,nil); context->OMSetRenderTargets(0,nullptr,nullptr);
        markGpuTiming(gpuSample,1);
        if(usePost){
            if(late&&(!useFSR||sharpness<=0.f)){
                if(!beforeFinal()){
                    markGpuTiming(gpuSample,2);markGpuTiming(gpuSample,3);markGpuTiming(gpuSample,4);
                    if(gpuSample)gpuSample->discard=true;
                    endGpuTiming(gpuSample);return S_FALSE;
                }
                context->IASetInputLayout(nullptr);context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                context->VSSetShader(vs.Get(),nullptr,0);context->PSSetSamplers(0,1,&sam);
            }
            if(useFSR){
                auto dst=sharpness>0.f?scaledRGB.rtv.Get():target.Get();
                const bool useF6=sdr6&&optMode==268&&f6&&fr6&&scaledRGB.uav;
                if(sharpness>0.f&&scaledRGB.uav){computePass(sourceRGB,scaledRGB,useF6);}
                else{postPass(halfEasu?easuHalfPS.Get():easuPS.Get(),sourceRGB,dst,renderW,renderH,hdr?1.f:0.f,(hdr && sharpness<=0.f)?1.f:0.f);computeUsed=0;}
                markGpuTiming(gpuSample,2);
                if(sharpness>0.f){
                    // Release the immediate-context lock during the experimental slot wait.
                    if(late&&!beforeFinal()){
                        markGpuTiming(gpuSample,3);markGpuTiming(gpuSample,4);
                        if(gpuSample)gpuSample->discard=true;endGpuTiming(gpuSample);return S_FALSE;
                    }
                    markGpuTiming(gpuSample,3);
                    // Rebind draw state after a possible unlocked wait (decoder may have used the context).
                    if(late){context->IASetInputLayout(nullptr);context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                        context->VSSetShader(vs.Get(),nullptr,0);auto finalSampler=sampler.Get();context->PSSetSamplers(0,1,&finalSampler);}
                    auto sharpPS=useF6?fr6.Get():effect==3?casPS.Get():(halfRcas?rcasHalfPS.Get():rcasPS.Get());
                    postPass(sharpPS,scaledRGB,target.Get(),renderW,renderH,hdr?1.f:0.f,hdr?1.f:0.f);
                }else markGpuTiming(gpuSample,3);
            }else {markGpuTiming(gpuSample,2);markGpuTiming(gpuSample,3);postPass(casPS.Get(),sourceRGB,target.Get(),renderW,renderH,hdr?2.f:0.f,hdr?1.f:0.f);}
            ++postFrames;
        }else {markGpuTiming(gpuSample,2);markGpuTiming(gpuSample,3);}
        markGpuTiming(gpuSample,4);endGpuTiming(gpuSample);
        return S_OK;
    }
    void clearReady(){
        std::lock_guard<std::mutex> guard(frameLock);
        decodedDrops+=readyFrames.size(); skip4(5,readyFrames.size()); readyFrames.clear(); readyCount=0; ++epoch;
    }
    void recover(){
        auto now=std::chrono::steady_clock::now();
        if(awaitingRecovery)return;
        awaitingRecovery=true;
        if(now-lastRecovery>=std::chrono::seconds(1)){lastRecovery=now;++resyncs;}
        clearReady(); chiaki_uwp_video_recover(generation);
    }
    void receive(){
        for(;;){
            int r=avcodec_receive_frame(codec,frame);
            if(r==AVERROR(EAGAIN)||r==AVERROR_EOF)break;
            if(r<0){++failures;error=r;recover();break;}
            ++decoded;
            frameSize=((uint64_t)(uint32_t)frame->width<<32)|(uint32_t)frame->height;
            if((frame->flags & AV_FRAME_FLAG_CORRUPT) || frame->decode_error_flags){++corrupt;av_frame_unref(frame);recover();continue;}
            if(awaitingRecovery){av_frame_unref(frame);continue;}
            if(warmupRemaining){--warmupRemaining;++warmup;av_frame_unref(frame);continue;}
            FramePtr queued(av_frame_alloc()); if(!queued){av_frame_unref(frame);++failures;error=AVERROR(ENOMEM);continue;}
            if(frame->opaque_ref && frame->opaque_ref->size>=sizeof(Stamp) && av_buffer_make_writable(&frame->opaque_ref)>=0){
                Stamp st={};memcpy(&st,frame->opaque_ref->data,sizeof(st));st.decoded=qpcNow();
                if(adaptive8&&frame->format==AV_PIX_FMT_D3D11&&frame->data[0]&&frame->width==1920&&frame->height==1080){
                    D3D11_TEXTURE2D_DESC desc8={};
                    reinterpret_cast<ID3D11Texture2D*>(frame->data[0])->GetDesc(&desc8);
                    st.f8=desc8.Format==DXGI_FORMAT_NV12;
                }
                if(trace8&&st.key8>0){
                    auto *a=trace8->rx[uint64_t(st.key8)%TraceR8::N].v;
                    if(a[0]!=st.key8)st.key8=0;
                    else if(a[11]){a[11]=-1;st.key8=0;}
                    else a[11]=st.decoded;
                }
                memcpy(frame->opaque_ref->data,&st,sizeof(st));
            }
            av_frame_move_ref(queued.get(),frame);
            {std::lock_guard<std::mutex> guard(frameLock);
                if(immediate)replaceImmediate16(queued.get());
                else if(readyFrames.size()>=frameCap){readyFrames.pop_front();++decodedDrops;skip4(6);}
                readyFrames.push_back(std::move(queued));readyCount=readyFrames.size();
            }
            frameReady.notify_one();
        }
    }
    void run(){
        try {
            std::vector<uint8_t> buf(fast77?0:4*1024*1024);
            int64_t key8=0;
            while(!stop){
                int flags=0;int64_t arrival=0;uint8_t *raw=nullptr;
                int n=fast77?chiaki_uwp_video_take(generation,&raw,&flags,&arrival)
                            :chiaki_uwp_video_read(generation,buf.data(),(int)buf.size(),&flags,&arrival,wakeVideo?8:0);
                std::unique_ptr<uint8_t,decltype(&chiaki_uwp_lab_release)> owner(raw,&chiaki_uwp_lab_release);
                ++readCalls;int64_t dequeued=qpcNow();
                if(n<0){if(n!=-1){++failures;error=n;state=-1;}break;}
                if(!n){
                    ++emptyReads;
                    if(!fast77)std::this_thread::sleep_for(std::chrono::milliseconds(1));
                    continue;
                }
                if(stop)break;
                ++packets;auto t=std::chrono::steady_clock::now();
                if(trace8){
                    ++key8;trace8->head[11]=key8;
                    auto &row=trace8->rx[uint64_t(key8)%TraceR8::N];row=TraceR8::In{};
                    auto *a=row.v;a[0]=key8;chiaki_uwp_stamp8(a+1);
                    a[7]=arrival;a[8]=dequeued;a[9]=flags;a[10]=epoch.load()+((flags&2)?1:0);
                }
                if(flags&2){avcodec_flush_buffers(codec);clearReady();warmupRemaining=3;awaitingRecovery=false;}
                else if(awaitingRecovery)continue;
                av_packet_unref(packet);
                int r=0;
                if(fast77){
                    packet->buf=av_buffer_create(raw,(size_t)n+AV_INPUT_BUFFER_PADDING_SIZE,
                                                 releaseCompressed77,nullptr,AV_BUFFER_FLAG_READONLY);
                    if(packet->buf){packet->data=owner.release();packet->size=n;}
                    else r=AVERROR(ENOMEM);
                }else{
                    r=av_new_packet(packet,n);
                    if(r>=0)memcpy(packet->data,buf.data(),n);
                }
                if(r<0){++failures;error=r;recover();continue;}
                if(flags&1)packet->flags|=AV_PKT_FLAG_KEY;
                packet->opaque_ref=av_buffer_alloc(sizeof(Stamp));
                if(packet->opaque_ref){Stamp st={arrival,0,dequeued,key8,false};memcpy(packet->opaque_ref->data,&st,sizeof(st));}
                r=avcodec_send_packet(codec,packet);
                if(r==AVERROR(EAGAIN)){receive();if(awaitingRecovery)continue;r=avcodec_send_packet(codec,packet);}
                if(r<0){++failures;error=r;recover();}else receive();
                micros+=(uint64_t)std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-t).count();
            }
        }catch(...){error=E_FAIL;state=-1;stop=true;}
        decodeEnded=true;frameReady.notify_all();
    }
    // Keep the AVFrame (including its decoder surface) alive until GPU finishes reading it.
    // Never wait for GPU or VSync while holding the shared immediate-context lock.
    void renderLoop(){
        std::deque<Flight> flight;
        // Render-thread only: an event becomes reusable only after GetData confirms completion.
        std::vector<ComPtr<ID3D11Query>> freeEvents;
        if(reuseObjects)freeEvents.reserve(flightCap);
        auto recycleEvent=[&](ComPtr<ID3D11Query> &q){
            if(reuseObjects&&q&&freeEvents.size()<flightCap)freeEvents.push_back(std::move(q));
        };
        auto lastProgress=std::chrono::steady_clock::now();
        // The decoder may make progress while we wait for a ready frame.
        // Never release a surface on S_FALSE or an error.
        auto retireCompleted=[&](std::unique_lock<std::recursive_mutex>& guard,bool recheck){
            while(!flight.empty()&&(!recheck||flight.size()>=2)){
                const int64_t probeStart8=trace8?qpcNow():0;
                if(recheck){if(!guard.try_lock())break;}else guard.lock();
                HRESULT hr=context->GetData(flight.front().completion.Get(),nullptr,0,!recheck&&flight.size()>=flightCap?0:D3D11_ASYNC_GETDATA_DONOTFLUSH);
                guard.unlock();
                if(hr==S_FALSE){
                    if(trace8)if(auto *a=trace8->find(flight.front().stamp.key8))a[7]=probeStart8;
                    break;
                }
                if(FAILED(hr)){++queryErrors;error=hr;state=-1;stop=true;break;}
                const auto &done=flight.front();int64_t observed=qpcNow();
                if(trace8)if(auto *a=trace8->find(done.stamp.key8))a[8]=observed;
                if(done.accepted&&done.stamp.arrival>0&&done.submitted>=done.stamp.arrival&&observed>=done.submitted){
                    uint64_t age=elapsedUs(done.stamp.arrival,observed);completionAgeUs+=age;completionAfterSubmitUs+=elapsedUs(done.submitted,observed);
                    if(age>completionMaxUs.load())completionMaxUs=age;++completionN;
                }
                recycleEvent(flight.front().completion);flight.pop_front();lastProgress=std::chrono::steady_clock::now();
            }
        };
        const bool isL2Plus=requestedPace==L2Plus;
        const bool isEarlyPlus=requestedPace==EarlyPlus;
        const bool isTrial=trial();
        if(isTrial)paceStats.priority=SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL)?1u:2u;
        const bool sync4=pacing==4;
        if(sync4)SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
        const int64_t freq4=frequency4();
        auto ticks4=[&](int64_t us){return us*freq4/1000000;};
        int64_t deadline=0,lastAccepted=0;
        auto remaining4=[&]()->int64_t{return deadline?(deadline-qpcNow())*1000000/freq4:0;};
        unsigned cooldown19=0; bool presentSlot=false; unsigned consecutiveWaitTimeout=0; bool useWaitable=latencyHandle!=nullptr;
        int64_t waitStart8=0,waitEnd8=0,waitBase8=0;
        int64_t waitResult8=-1;
        auto awaitSlot=[&]()->bool{
            if(stop)return false;
            if(!useWaitable||presentSlot)return true;
            auto beginWait=std::chrono::steady_clock::now();
            phase4=1;
            int64_t usLeft=remaining4();
            DWORD limit=sync4?(deadline?DWORD((std::max)(int64_t(0),(std::min)(int64_t(16),(usLeft-300)/1000))):8u):40u;
            if(trace8||adaptive8)waitStart8=qpcNow();
            if(waitBase8)limit=AdaptiveR8::waitLimit(planner8.us(waitStart8-waitBase8));
            DWORD wr=WaitForSingleObjectEx(latencyHandle,limit,FALSE);
            const DWORD lastError8=wr==WAIT_FAILED?GetLastError():0;
            if(trace8||adaptive8){waitEnd8=qpcNow();waitResult8=wr;}
            if(adaptive8){
                if(wr==WAIT_OBJECT_0)planner8.waited(planner8.us(waitEnd8-waitStart8));
                else {planner8.defer(waitEnd8);++counts4[12];}
            }
            phase4=2;
            times4[1].add(uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-beginWait).count()));
            if(sync4&&wr==WAIT_TIMEOUT){++counts4[12];return !stop;}
            latencyWaitUs+=(uint64_t)std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-beginWait).count();++latencyWaitCount;
            if(stop)return false;
            if(wr==WAIT_TIMEOUT){++latencyWaitTimeout;if(++consecutiveWaitTimeout>=3){useWaitable=false;waitableMode=2;}return false;}
            if(wr!=WAIT_OBJECT_0){++failures;error=HRESULT_FROM_WIN32(lastError8?lastError8:ERROR_GEN_FAILURE);state=-1;stop=true;return false;}
            presentSlot=true;consecutiveWaitTimeout=0;return true;
        };
        try {
            while(!stop){
                phase4=0;
                waitStart8=waitEnd8=waitBase8=0;waitResult8=-1;
                {std::unique_lock<std::recursive_mutex> guard(deviceLock);
                    if(adaptive8){
                        const uint64_t e=epoch.load();
                        if(reset4.exchange(false)||e!=planningEpoch8){
                            planner8.restart();planningEpoch8=e;
                            if(mode9==8)for(auto &p:presentation.pending77)p.id=0;
                            for(auto &slot8:gpuTimer)slot8.f8=false;
                        }
                    }
                    pollGpuTimers();
                    if(adaptive8&&presentation.clock8&&(!useWaitable||!gpuTimingEnabled)){
                        planner8.invalidate();presentation.clock8=nullptr;
                    }
                    guard.unlock();
                    presentation.poll(chain.Get());
                    if(adaptive8){
                        rate8=planner8.locked(qpcNow())?uint64_t(1.e9/planner8.period+.5):0;
                        observations8=planner8.confidence;resets8=planner8.resets;
                    }
                    retireCompleted(guard,false);
                }
                flightCount=flight.size();
                if(stop)break;
                if(flight.size()>=flightCap){
                    ++flightStalls;
                    if(std::chrono::steady_clock::now()-lastProgress>std::chrono::seconds(2)){++queryErrors;error=E_FAIL;state=-1;stop=true;break;}
                    std::this_thread::sleep_for(std::chrono::milliseconds(1));continue;
                }
                AdaptiveR8::Plan plan8{};
                FramePtr candidate8;uint64_t candidateEpoch8=0;int64_t plannedDecoded8=0;
                {
                    // No busy polling of Present. Only the opt-in F path can move offscreen work.
                    std::unique_lock<std::mutex> guard(frameLock);
                    auto ready4=[&]{return stop||decodeEnded||!readyFrames.empty();};
                    if(sync4){
                        deadline=deadline4();
                        counts4[13]=budget4.cost();
                        if(deadline&&!ready4()){
                            auto room=remaining4()-budget4.cost();
                            if(room>600)frameReady.wait_for(guard,std::chrono::microseconds(room-600),ready4);
                            room=remaining4()-budget4.cost();
                            if(!ready4()&&room>0){
                                ++counts4[14];
                                frameReady.wait_for(guard,std::chrono::microseconds((std::min)(room,int64_t(600))),ready4);
                                if(!readyFrames.empty())++counts4[15];
                            }
                        }
                        // No usable frame: remain event driven, never wait out a full refresh.
                        if(!ready4()){
                            int64_t idle=deadline?(std::max)(int64_t(0),(std::min)(remaining4(),int64_t(8000))):8000;
                            if(idle>0)frameReady.wait_for(guard,std::chrono::microseconds(idle),ready4);
                        }
                        if(!deadline||remaining4()<=0)deadline=deadline4();
                    }else frameReady.wait_for(guard,std::chrono::milliseconds(8),ready4);
                    if(stop)break;
                    if(readyFrames.empty()){if(decodeEnded)break;continue;}
                    if(adaptive8){
                        const auto st=readStamp8(readyFrames.front().get());
                        const int64_t now8=qpcNow();
                        const bool validF=st.f8&&computeUsed.load()==6&&scaledRGB.uav&&gpuTimingEnabled;
                        if(validF&&useWaitable&&epoch.load()==planningEpoch8){
                            plan8=planner8.choose(now8,st.arrival,st.decoded,unsigned(flight.size()));
                            plannedDecoded8=st.decoded;
                            if(!presentSlot&&plan8.tryEarly){
                                waitStart8=qpcNow();
                                const DWORD result=WaitForSingleObjectEx(latencyHandle,0,FALSE);
                                waitEnd8=qpcNow();waitResult8=result;
                                if(result==WAIT_OBJECT_0){
                                    presentSlot=true;consecutiveWaitTimeout=0;planner8.waited(0.);
                                    times4[1].add(elapsedUs(waitStart8,waitEnd8));
                                }else if(result==WAIT_TIMEOUT){
                                    // Capture exactly the NV12 frame we inspected, never a replacement of another format.
                                    waitBase8=waitStart8;
                                    candidate8=std::move(readyFrames.front());readyFrames.pop_front();
                                    readyCount=readyFrames.size();candidateEpoch8=epoch.load();++counts4[16];
                                }else{
                                    useWaitable=false;waitableMode=2;planner8.invalidate();
                                }
                            }
                        }
                        counts4[13]=uint64_t(plan8.budgetUs);
                    }
                }
                // A successful nonblocking check consumes the slot exactly once.
                // Direct rendering and unavailable waitable chains use the ordinary path.
                bool early=bool(candidate8);
                if(sync4&&useWaitable&&!presentSlot&&effect==1&&sharpness>0.f&&
                   actualLatency.load()==2&&remaining4()>budget4.cost()+300){
                    DWORD slot=WaitForSingleObjectEx(latencyHandle,0,FALSE);
                    if(slot==WAIT_OBJECT_0)presentSlot=true;
                    else if(slot==WAIT_TIMEOUT){early=true;++counts4[16];}
                }
                if(isL2Plus&&plus77&&!cooldown19&&!presentSlot&&useWaitable&&
                   actualLatency.load()==2&&flight.size()>=2){
                    // Do this after frameReady, outside frameLock. Do not poll in a loop on S_FALSE.
                    ++paceStats.rechecks;
                    std::unique_lock<std::recursive_mutex> lock(deviceLock,std::defer_lock);
                    retireCompleted(lock,true);
                    flightCount=flight.size();
                    if(stop)break;
                    if(flight.size()<2)++paceStats.reopened;else ++paceStats.blocked;
                }
                if(cooldown19){--cooldown19;if(isL2Plus)++paceStats.coolSteps;}
                else if(plus77&&pacing==2&&!adaptive8&&!presentSlot&&actualLatency.load()==2&&useWaitable&&
                        flight.size()<2&&effect==1&&sharpness>0.f){
                    DWORD test=presentSlot?WAIT_OBJECT_0:WaitForSingleObjectEx(latencyHandle,0,FALSE);
                    if(test==WAIT_OBJECT_0){presentSlot=true;consecutiveWaitTimeout=0;++ready77;}
                    else if(test==WAIT_TIMEOUT){early=true;++early77;++counts4[16];}
                    else {++stock77;if(isL2Plus)++paceStats.faults;useWaitable=false;waitableMode=2;}
                }else if(plus77)++stock77;
                const bool late=early||(pacing==3&&effect==1&&sharpness>0.f&&useWaitable);
                if(!late && !awaitSlot())continue;
                phase4=2;
                FramePtr next, superseded; uint64_t frameEpoch=0;
                if(candidate8){next=std::move(candidate8);frameEpoch=candidateEpoch8;}
                else {std::unique_lock<std::mutex> guard(frameLock);
                    if(!sync4)frameReady.wait_for(guard,std::chrono::milliseconds(4),[&]{return stop||decodeEnded||!readyFrames.empty();});
                    if(stop)break;
                    if(readyFrames.empty()){if(decodeEnded)break;continue;}
                    next=std::move(readyFrames.front());readyFrames.pop_front();
                    readyCount=readyFrames.size();frameEpoch=epoch.load();
                }
                ComPtr<ID3D11Query> query;
                HRESULT hr=S_OK;
                if(reuseObjects&&!freeEvents.empty()){query=std::move(freeEvents.back());freeEvents.pop_back();++eventReuses;}
                else{D3D11_QUERY_DESC qd={D3D11_QUERY_EVENT,0};hr=device->CreateQuery(&qd,query.GetAddressOf());if(SUCCEEDED(hr))++eventCreates;}
                if(FAILED(hr)){++queryErrors;error=hr;state=-1;stop=true;break;}
                int64_t drawStart=0,submitted=0;
                Stamp stamp=readStamp8(next.get());
                if(plannedDecoded8!=stamp.decoded)plan8={};
                drawKey8=stamp.key8;currentF8=stamp.f8;
                auto *row8=trace8?trace8->begin(drawKey8):nullptr;
                if(row8){
                    row8[1]=early;row8[2]=waitStart8;row8[3]=waitEnd8;row8[4]=waitResult8;
                    row8[13]=plan8.tick;row8[14]=plan8.budgetUs;row8[15]=int64_t(flight.size());
                    row8[25]=plan8.tryEarly?1:0;
                }
                {int64_t lockStart=qpcNow();std::unique_lock<std::recursive_mutex> guard(deviceLock);
                    lockMetric(drawLockN,drawLockSum,drawLockMax,lockStart);times4[2].add(elapsedUs(lockStart,qpcNow()));
                    if(frameEpoch!=epoch.load()){recycleEvent(query);++decodedDrops;skip4(7);continue;}
                    if(isEarlyPlus&&late&&readyCount.load()>0){
                        // Never block on frameLock under deviceLock. Move the old frame
                        // out so FFmpeg cannot reclaim it while either mutex is held.
                        std::unique_lock<std::mutex> pick(frameLock,std::try_to_lock);
                        if(pick.owns_lock()&&!readyFrames.empty()&&!stop&&frameEpoch==epoch.load()){
                            superseded=std::move(next);
                            next=std::move(readyFrames.front());readyFrames.pop_front();
                            readyCount=readyFrames.size();
                            stamp=readStamp8(next.get());drawKey8=stamp.key8;currentF8=stamp.f8;
                            ++decodedDrops;++staleDrops;skip4(3);++paceStats.fresh;
                        }
                    }
                    if(isTrial&&(stop||frameEpoch!=epoch.load())){
                        recycleEvent(query);++decodedDrops;skip4(7);continue;
                    }
                    drawStart=qpcNow();
                    if(row8){row8[5]=drawStart;row8[26]=int64_t(elapsedUs(lockStart,drawStart));}
                    hr=draw(next.get(),late,[&]()->bool{
                        // Only offscreen conversion/EASU are submitted before obtaining a slot.
                        // Do not hold deviceLock across a DXGI wait; never touch the backbuffer early.
                        int64_t t=qpcNow();
                        bool ok=false,needWait=true;
                        if(isTrial){
                            // A successful zero-time check consumes the slot. Do not
                            // call awaitSlot again or flush the offscreen pass in that case.
                            if(stop||frameEpoch!=epoch.load()||!useWaitable)needWait=false;
                            else {
                                const DWORD probe=presentSlot?WAIT_OBJECT_0:WaitForSingleObjectEx(latencyHandle,0,FALSE);
                                if(probe==WAIT_OBJECT_0){
                                    presentSlot=true;consecutiveWaitTimeout=0;
                                    ok=true;needWait=false;++paceStats.direct;
                                    const uint64_t us=elapsedUs(t,qpcNow());
                                    times4[1].add(us);latencyWaitUs+=us;++latencyWaitCount;
                                }else if(probe!=WAIT_TIMEOUT){
                                    // Abort this draw and fall back on following frames.
                                    ++paceStats.faults;useWaitable=false;waitableMode=2;needWait=false;
                                }
                            }
                        }
                        if(needWait){
                            if(isTrial)++paceStats.flush;
                            context->Flush();guard.unlock();
                            ok=awaitSlot();guard.lock();
                        }
                        lateUs+=elapsedUs(t,qpcNow());++lateN;
                        if(adaptive8){
                            if(row8){row8[2]=waitStart8;row8[3]=waitEnd8;row8[4]=waitResult8;}
                            const bool newer=readyCount.load()>0;
                            if(!AdaptiveR8::keepEarly(ok&&presentSlot,frameEpoch==epoch.load(),stop.load(),newer)){
                                if(newer)++newer77;
                                planner8.defer(qpcNow());
                                if(row8)row8[25]=newer?3:4;
                                return false;
                            }
                            ++counts4[17];if(row8)row8[25]=2;
                            return true;
                        }
                        if(plus77&&early){
                            if(row8){row8[2]=waitStart8;row8[3]=waitEnd8;row8[4]=waitResult8;}
                            const bool valid=ok&&presentSlot&&!stop&&frameEpoch==epoch.load();
                            if(!valid||readyCount.load()>0){
                                if(valid)++newer77;
                                // Only a real replacement with a valid slot gets the short cooldown.
                                // Preserve the R21 backoff on an invalid epoch, stop or timeout.
                                if(isL2Plus&&valid){cooldown19=3;++paceStats.cooldowns;}
                                else cooldown19=30;
                                if(row8)row8[25]=valid?3:4;
                                return false;
                            }
                            ++counts4[17];if(row8)row8[25]=2;
                            return true;
                        }
                        // Keep an acquired slot for the replacement. The next pass cannot
                        // skip again while this slot is held. Never drop an encoded reference.
                        if(early&&ok&&!stop&&frameEpoch==epoch.load()&&readyCount.load()>0){
                            if(sync4){
                                Stamp old={};
                                if(next->opaque_ref&&next->opaque_ref->size>=sizeof(old))memcpy(&old,next->opaque_ref->data,sizeof(old));
                                if(!presentSlot||!BudgetR4::replace(elapsedUs(old.decoded,qpcNow()),remaining4(),budget4.cost())){
                                    ++counts4[17];return true;
                                }
                            }
                            ++newer77;return false;
                        }
                        return ok&&!stop&&frameEpoch==epoch.load();
                    });
                    if(SUCCEEDED(hr)) {
                        context->End(query.Get());
                        submitted=qpcNow();
                    }
                }
                if(FAILED(hr)){++failures;error=hr;state=-1;stop=true;break;}
                if(row8){
                    row8[6]=submitted;
                    // Low byte retains the R8 decision. Extra fields only in feedback traces.
                    if(mode9==8)row8[25]|=(int64_t(planner8.extra9+.5)<<8)|
                        (int64_t(planner8.matched9)<<24);
                }
                if(flight.empty())lastProgress=std::chrono::steady_clock::now();
                bool drewFinal=hr==S_OK;
                flight.push_back(Flight{std::move(next),std::move(query),stamp,submitted,false});flightCount=flight.size();
                if(flight.size()>peakFlight.load())peakFlight=flight.size();
                if(!drewFinal){++lateDrops;++decodedDrops;++staleDrops;skip4(frameEpoch==epoch.load()?8:7);continue;}
                // A bounded phase correction, outside both locks. Never target the following refresh.
                if(sync4&&deadline&&!stop){
                    auto slack=remaining4()-int64_t(budget4.margin);
                    // Do not manufacture a queue when the frame is ready well in advance.
                    if(slack>0&&slack<=300&&readyCount.load()==0){
                        int64_t until=qpcNow()+ticks4(slack);
                        while(!stop&&qpcNow()<until&&!readyCount.load())YieldProcessor();
                        ++counts4[18];
                    }
                }
                auto begin=std::chrono::steady_clock::now();
                bool shown=false;
                UINT id77=0;int64_t pre77=0;
                if(!stop && frameEpoch==epoch.load()){

                    {int64_t lockStart=qpcNow();std::lock_guard<std::recursive_mutex> guard(deviceLock);lockMetric(presentLockN,presentLockSum,presentLockMax,lockStart);times4[2].add(elapsedUs(lockStart,qpcNow()));
                        if((adaptive8||pacing==2||isEarlyPlus)&&(stop||frameEpoch!=epoch.load())){skip4(7);continue;}
                        if(row8)row8[27]=int64_t(elapsedUs(lockStart,qpcNow()));
                        if(presentation.enabled||sync4||adaptive8)pre77=qpcNow();
                        if(sync4){
                            bool missed=deadline&&pre77>deadline;
                            if(deadline)++counts4[19];
                            if(missed)++counts4[11];
                            if(!late)budget4.cpuSample(double(elapsedUs(drawStart,submitted)),missed);
                            if(missed)counts4[20]=elapsedUs(deadline,pre77);
                        }
                        hr=chain->Present(immediate?0:1,DXGI_PRESENT_DO_NOT_WAIT);
                        const int64_t returned8=row8?qpcNow():0;
                        if(hr==S_OK&&(presentation.enabled||(adaptive8&&mode9==8&&presentation.clock8&&planner8.locked(pre77)))&&
                           FAILED(chain->GetLastPresentCount(&id77)))id77=0;
                        if(row8){row8[9]=pre77;row8[10]=returned8;row8[11]=int64_t(hr);row8[12]=id77;}
                        if(adaptive8){
                            if(plan8.tick){++counts4[19];if(pre77>plan8.tick)++counts4[11];}
                            if(hr!=S_OK){planner8.invalidate();planner8.defer(qpcNow());}
                        }
                    }
                    if(hr==DXGI_ERROR_WAS_STILL_DRAWING){++presentBusy; presentSlot=false;}
                    else if(hr==DXGI_STATUS_OCCLUDED){++occluded;presentSlot=false;}
                    else if(FAILED(hr)){++failures;error=hr;state=-1;stop=true;}
                    else {++presented;state=2;shown=true;presentSlot=false;flight.back().accepted=true;
                        int64_t now=qpcNow();presentation.submitted(now);
                        if(!lastAccepted)first4=now;
                        else times4[0].add(elapsedUs(lastAccepted,now));
                        lastAccepted=now;
                        if(id77)presentation.remember77(id77,pre77,stamp.arrival,stamp.key8,plan8.tick);
                        if(stamp.arrival>0 && stamp.decoded>=stamp.arrival && now>=stamp.decoded){
                            uint64_t age=elapsedUs(stamp.arrival,now);drawStartUs+=elapsedUs(stamp.decoded,drawStart);drawPresentUs+=elapsedUs(drawStart,now);totalUs+=age;decodeUs+=elapsedUs(stamp.arrival,stamp.decoded);readyUs+=elapsedUs(stamp.decoded,now);latestUs=age;
                            if(stamp.dequeued>=stamp.arrival&&stamp.decoded>=stamp.dequeued&&drawStart>=stamp.decoded&&now>=drawStart){
                                ingressStage.add(elapsedUs(stamp.arrival,stamp.dequeued));
                                decodeStage.add(elapsedUs(stamp.dequeued,stamp.decoded));
                                readyStage.add(elapsedUs(stamp.decoded,drawStart));
                                presentStage.add(elapsedUs(drawStart,now));
                                if(presentation.enabled){
                                    stage77[0].add(elapsedUs(stamp.arrival,stamp.dequeued));
                                    stage77[1].add(elapsedUs(stamp.dequeued,stamp.decoded));
                                    stage77[2].add(elapsedUs(stamp.decoded,drawStart));
                                    stage77[3].add(elapsedUs(drawStart,now));
                                    stage77[4].add(age);
                                }
                                if(age>50000)++age50;if(age>100000)++age100;++stageN;
                            }
                            if(age>maxUs.load())maxUs=age; ++ageHistogram[age/1000<250?age/1000:250]; ++timingCount;
                        }
                    }
                }
                if(!shown)skip4(frameEpoch!=epoch.load()?7:(hr==DXGI_ERROR_WAS_STILL_DRAWING?9:10));
                presentMicros+=(uint64_t)std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-begin).count();
            }
            // Stop decoding before releasing outstanding frame references on teardown.
            stop=true;frameReady.notify_all();
            while(!decodeEnded)std::this_thread::sleep_for(std::chrono::milliseconds(1));
            {std::lock_guard<std::recursive_mutex> guard(deviceLock); context->Flush();}
            flight.clear();flightCount=0;
            if(state.load()>=0)state=3;
        }catch(...){error=E_FAIL;state=-1;stop=true;frameReady.notify_all();}
    }
};
std::unique_ptr<Backend> gpu;
int initStage=0, initError=0;
}
API int __cdecl chiaki_gpu_start(uint32_t gen,IUnknown *panel,UINT width,UINT height,int copyMode,int codecMode,int paceMode,int effect,int strength,int opt,int presentationDiagnostics,int reuseMode,int videoWakeMode){
    if(effect<0||effect>3||strength<0||strength>10||opt<0||(!(opt<=15||(opt>=28&&opt<=31)||(opt>=44&&opt<=47)||opt==76||opt==140||opt==204||opt==268||opt==524||opt==1036)))return E_INVALIDARG;
    const int base=Backend::baseMode(paceMode);
    if(base<0)return E_INVALIDARG;
    if(codecMode<0||codecMode>2)return E_INVALIDARG;
    if(!((width==1920&&height==1080)||(width==2560&&height==1440)||(width==3840&&height==2160)))return E_INVALIDARG;
    try { gpu.reset(); gpu=std::make_unique<Backend>(gen,width,height,copyMode!=0,codecMode,base,effect,strength,opt);
        gpu->requestedPace=paceMode;gpu->mode9=base;gpu->adaptive8=false;
        if((videoWakeMode&8)&&presentationDiagnostics&&(paceMode==2))
            gpu->trace8.reset(new(std::nothrow) TraceR8());
        gpu->presentation.enabled=presentationDiagnostics!=0;gpu->reuseObjects=(base==2||gpu->trial()||reuseMode!=0);gpu->wakeVideo=(videoWakeMode&3)!=0;gpu->fast77=(videoWakeMode&2)!=0;gpu->plus77=base==2 && effect==1 && opt==268 && strength==10 && codecMode!=2 && !copyMode;gpu->hdmi100=unsigned(videoWakeMode)>>8; HRESULT hr=gpu->init(panel); initStage=gpu->stage; initError=gpu->error; if(FAILED(hr))gpu.reset();return hr; }
    catch(...){gpu.reset();return E_FAIL;}
}
API int __cdecl chiaki_gpu_r4(uint64_t *values,int count){
    if(!gpu||!values||(count!=40&&count!=50))return -1;
    gpu->snapshot4(values);
    if(count==50)gpu->paceStats.read(values+40);return 0;
}
API int __cdecl chiaki_gpu_stop8(uint8_t *dest,int cap){
    int bytes=0;
    if(gpu&&gpu->trace8&&dest&&cap>=int(sizeof(TraceR8))){
        gpu->join8();auto *t=gpu->trace8.get();
        t->head[12]=qpcNow();t->head[13]=gpu->presentation.calls;
        t->head[14]=gpu->presentation.querySum;t->head[15]=gpu->presentation.queryMax;
        if(t->head[11]){memcpy(dest,t,sizeof(TraceR8));bytes=int(sizeof(TraceR8));}
    }
    gpu.reset();return bytes;
}
API void __cdecl chiaki_gpu_stop(){gpu.reset();}
API int __cdecl chiaki_gpu_resize(float w,float h){return gpu?gpu->resize(w,h):E_FAIL;}
API int __cdecl chiaki_gpu_init_stage(){return initStage;}
API int __cdecl chiaki_gpu_init_error(){return initError;}
API int __cdecl chiaki_gpu_lab_stats(uint64_t *out,int count){
    if(!gpu||!out||count!=26)return -1;
    for(unsigned i=0;i<5;++i)gpu->stage77[i].read(out+i*3);
    gpu->presentation.refresh77.read(out+15);
    gpu->presentation.observed77.read(out+18);
    out[21]=gpu->plus77;out[22]=gpu->ready77;out[23]=gpu->early77;out[24]=gpu->newer77;out[25]=gpu->stock77;
    return 0;
}
API int __cdecl chiaki_gpu_stats(uint64_t *out,int count){
    if(!gpu||!out||(count!=76&&count!=88&&count!=106&&count!=109))return -1;
    out[0]=gpu->decoded;out[1]=gpu->presented;out[2]=gpu->skipped;out[3]=gpu->failures;out[4]=gpu->micros;out[5]=gpu->packets;out[6]=gpu->gpuCopies;out[7]=(uint64_t)(int64_t)gpu->state.load();out[8]=(uint64_t)(int64_t)gpu->error.load();
    uint64_t size=gpu->frameSize.load();out[9]=size>>32;out[10]=size&0xffffffffu;
    out[11]=gpu->renderW;out[12]=gpu->renderH;out[13]=gpu->chainW;out[14]=gpu->chainH;
    out[15]=gpu->corrupt;out[16]=gpu->warmup;
    out[17]=gpu->decodedDrops;out[18]=gpu->presentBusy;out[19]=gpu->counts4[11].load();out[20]=gpu->occluded;
    out[21]=gpu->flightStalls;out[22]=gpu->readyCount;out[23]=gpu->flightCount;out[24]=gpu->resyncs;
    out[25]=gpu->presentMicros;out[26]=gpu->queryErrors;out[27]=ffErrors;out[28]=ffWarnings;out[29]=gpu->forceCopy?1:0;out[30]=gpu->waitableMode;out[31]=gpu->latencyWaitUs;out[32]=gpu->latencyWaitCount;out[33]=gpu->latencyWaitTimeout;out[34]=gpu->immediate?1:0;out[35]=gpu->timingCount;out[36]=gpu->totalUs;out[37]=gpu->maxUs;out[38]=gpu->decodeUs;out[39]=gpu->readyUs;out[40]=gpu->latestUs;out[41]=gpu->staleDrops;uint64_t wanted=(out[35]*95+99)/100,seen=0;out[42]=0;if(wanted){for(unsigned i=0;i<=250;++i){seen+=gpu->ageHistogram[i];if(seen>=wanted){out[42]=i;break;}}}out[43]=gpu->surfaceFormat;out[44]=gpu->colorTrc;out[45]=gpu->colorSpace;out[46]=gpu->colorPrimaries;out[47]=gpu->hdrFrames;out[48]=gpu->postFrames;out[49]=gpu->gpuTimingN;out[50]=gpu->gpuTimingTotal;out[51]=gpu->gpuTimingConvert;out[52]=gpu->gpuTimingEasu;out[53]=gpu->gpuTimingSharp;out[54]=gpu->gpuTimingMax;out[55]=gpu->gpuTimingInvalid;out[56]=gpu->optMode;out[57]=gpu->halfEasu?1:0;out[58]=gpu->halfRcas?1:0;out[59]=gpu->packedUsed;out[60]=gpu->computeUsed;out[61]=gpu->lutUsed.load()|((gpu->lutUsed.load()&&gpu->fastRcasUsed)?2ULL:0ULL);
    out[64]=gpu->adaptive8?gpu->mode9:gpu->requestedPace;out[65]=gpu->actualLatency;out[66]=gpu->lateN;out[67]=gpu->lateUs;out[68]=gpu->lateDrops;
    out[69]=gpu->drawStartUs;out[70]=gpu->drawPresentUs;out[71]=gpu->completionN;out[72]=gpu->completionAgeUs;
    out[73]=gpu->completionMaxUs;out[74]=gpu->completionAfterSubmitUs;out[75]=gpu->peakFlight;
    if(count>=88){out[76]=gpu->reuseObjects?1:0;out[77]=gpu->eventCreates;out[78]=gpu->eventReuses;out[79]=gpu->viewHits;out[80]=gpu->viewMisses;out[81]=gpu->viewBypass;
        out[82]=gpu->drawLockN;out[83]=gpu->drawLockSum;out[84]=gpu->drawLockMax;out[85]=gpu->presentLockN;out[86]=gpu->presentLockSum;out[87]=gpu->presentLockMax;}
    if(count>=106){out[88]=gpu->wakeVideo?1:0;out[89]=gpu->readCalls;out[90]=gpu->emptyReads;out[91]=gpu->stageN;
        gpu->ingressStage.snapshot(out+92);gpu->decodeStage.snapshot(out+95);gpu->readyStage.snapshot(out+98);gpu->presentStage.snapshot(out+101);
        out[104]=gpu->age50;out[105]=gpu->age100;}
    if(count==109){out[106]=gpu->colorRange;out[107]=gpu->hdrMetadataMissing;out[108]=gpu->hdrMetadataConflict;}
    out[62]=out[63]=0;uint64_t n=out[49],cum=0;bool got95=false;
    if(n){for(unsigned i=0;i<=500;++i){cum+=gpu->gpuHistogram[i];if(!got95&&cum>=(n*95+99)/100){out[62]=i;got95=true;}if(cum>=(n*99+99)/100){out[63]=i;break;}}}return 0;
}

API int __cdecl chiaki_gpu_presentation_stats(uint64_t *out,int count){
    if(!gpu||!out||count!=30)return -1;
    gpu->presentation.snapshot(out);return 0;
}
API int __cdecl chiaki_gpu_last_log(uint8_t *out,int count){
    if(!out||count!=256)return -1;
    std::lock_guard<std::mutex> guard(logMutex);memcpy(out,lastFFmpeg,256);return 0;
}


// Native stereo playback; source buffers are owned until OnBufferEnd, never reused early.
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_pcm_pull(uint32_t,float*,int,int,int*);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_pcm_metrics(uint32_t,uint8_t*,int);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_pcm_wake_attach(uint32_t,HANDLE);
extern "C" __declspec(dllimport) void __cdecl chiaki_uwp_pcm_wake_detach(HANDLE);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_pcm_worker_snapshot(uint32_t,uint64_t*,int);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_pcm_lan3_pull(uint32_t,float*,int,int,int,int*);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_lan5_attach(uint32_t);
extern "C" __declspec(dllimport) void __cdecl chiaki_uwp_lan5_detach(uint32_t);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_lan5_snapshot(uint32_t,uint32_t*);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_lan5_take(uint32_t,float*,int,int,int*);
extern "C" __declspec(dllimport) int __cdecl chiaki_uwp_lan5_take_splice(uint32_t,float*,int,int,int*,int*);
namespace {
// Single worker writes; HUD snapshots atomics, no locks or allocations.
struct AudioWakeHistogram {
    static constexpr uint64_t edges[]={100,250,500,1000,2000,3000,5000,8000,10000,15000,20000,30000,50000,100000};
    std::atomic<uint64_t> count{0},total{0},peak{0},bins[15]{};
    void add(uint64_t us){
        unsigned i=0;while(i<14&&us>edges[i])++i;
        ++bins[i];total+=us;if(us>peak.load())peak=us;++count;
    }
    void snapshot(uint64_t *out) const {
        uint64_t b[15]={},n=0;for(unsigned i=0;i<15;++i){b[i]=bins[i].load();n+=b[i];}
        out[0]=n?total.load()/n:0;out[3]=peak.load();out[4]=n;
        for(unsigned p=0;p<2;++p){
            uint64_t goal=(n*(p?99:95)+99)/100,sum=0;out[1+p]=0;
            if(n)for(unsigned i=0;i<15;++i){sum+=b[i];if(sum>=goal){out[1+p]=i<14?edges[i]:out[3];break;}}
        }
    }
};
struct AudioBlock { float data[960]={}; std::atomic<bool> used{false}; std::atomic<int64_t> submitQpc{0}; };
struct AudioTuning {
    int base, current, ceiling, step; uint64_t stableSince=0, holdMs; bool stableValid=false;
    explicit AudioTuning(int frames,bool lan,bool fine=false):base(frames),current(frames),ceiling((std::min)(4800,frames+(lan?720:1440))),step((lan||fine)?240:480),holdMs((lan||fine)?10000:30000){}
    void unstable(){stableValid=false;}
    bool shortage(){unstable();int next=current+step;if(next>ceiling)next=ceiling;bool changed=next!=current;current=next;return changed;}
    bool stable(uint64_t now){
        if(!stableValid){stableSince=now;stableValid=true;return false;}
        if(now-stableSince<holdMs||current<=base)return false;
        current-=step;if(current<base)current=base;stableSince=now;return true;
    }
};
struct Lan3Policy {
    uint64_t highSince=0,lastTrim=0;bool high=false,trimmedOnce=false;
    double filtered=0;bool haveFilter=false;
    static uint64_t remaining(uint64_t submittedFrames,uint64_t played,unsigned blocks,int frames,bool &fallback){
        uint64_t cap=(uint64_t)blocks*frames;
        if(!blocks)return 0;
        uint64_t floor=(uint64_t)(blocks-1)*frames;
        if(played>submittedFrames||submittedFrames-played>cap||submittedFrames-played<floor){
            fallback=true;return cap;
        }
        return submittedFrames-played;
    }
    static bool ready(uint64_t pcm,uint64_t outstanding,int target,int budget){
        return pcm+outstanding>=(uint64_t)(target+budget)&&pcm>=240;
    }
    int trim(uint64_t now,uint64_t total,int goal){
        // Ignore packet bursts. Only sustained excess (>15ms) qualifies.
        if(total<=(uint64_t)(goal+720)){high=false;return 0;}
        if(!high){high=true;highSince=now;return 0;}
        if(now-highSince<250||(trimmedOnce&&now-lastTrim<100))return 0;
        return 120; // 2.5ms, at most 10 times/s, independently bounded in bridge
    }
    void usedTrim(uint64_t now){lastTrim=now;trimmedOnce=true;}
    void reset(){high=false;haveFilter=false;}
    float drift(uint64_t total,int goal,float previous){
        if(!haveFilter){filtered=(double)total;haveFilter=true;}
        else filtered=0.99*filtered+0.01*(double)total;
        double err=filtered-goal;
        // +/-2.5ms dead band, +/-0.3% maximum pitch/rate correction.
        if(err>120)err-=120;else if(err<-120)err+=120;else err=0;
        double adj=(std::max)(-0.003,(std::min)(0.003,err/96000.0));
        return 0.99f*previous+0.01f*(float)(1+adj);
    }
};
struct NativeAudio : IXAudio2VoiceCallback {
    uint32_t gen; int targetFrames; const bool adaptive,lan,lan3,lan5; const int blockFrames,voiceLimit,v5Preset; const bool fine,queueExperiment; const int schedule; AudioTuning tuning; HANDLE wake=nullptr;
    std::atomic<uint64_t> startN{0},startUs{0},startMax{0},demandPasses{0},demandBytes{0};
    bool emptyLatched=false;
    std::atomic<uint64_t> pcmShort{0},voiceEmpty{0},silenceFrames{0},raised{0},lowered{0},recoveryMs{0},recoveriesDone{0},workerGapMax{0},effectiveFrames{0},recoverySince{0};
    uint64_t lastWorker=0;
    int64_t lastWorkerQpc=0;
    std::atomic<int64_t> pendingEnd{0};
    AudioWakeHistogram loopGap,endNotice,pcmNotice;
    std::atomic<uint64_t> metricMax{0},pullMax{0},eventWaits{0},waitTimeouts{0},deferred{0},priorityError{0};
    bool attached=false;
    std::atomic<uint64_t> engineLatency{0},engineGlitches{0},engineSamples{0};
    uint64_t nextPerf=0;
    Lan3Policy lan3Policy;
    bool lan3Fade=true;
    int64_t lan3EmptyQpc=0;
    std::atomic<uint64_t> lan3Outstanding{0},lan3Total{0},lan3TotalSum{0},lan3TotalN{0},lan3TotalPeak{0},lan3CursorFallback{0};
    void waitAudio(DWORD legacy){WaitForSingleObjectEx(wake,legacy,FALSE);}
    void markEnd(){
        if(lan5)return;
        if((adaptive&&!lan)||lan3){int64_t empty=0;pendingEnd.compare_exchange_strong(empty,qpcNow());}
        if(wake)SetEvent(wake);
    }
    void updateMax(std::atomic<uint64_t>& value,uint64_t us){if(us>value.load())value=us;}

    void beginRecovery(uint64_t now){
        if(buffering)return;
        ++underruns;++rebuffers;buffering=true;state=1;recoverySince=now;
        if(tuning.shortage())++raised;targetFrames=tuning.current;effectiveFrames=targetFrames;
    }
    void finishRecovery(uint64_t now){
        uint64_t since=recoverySince.exchange(0);if(since){recoveryMs+=now-since;++recoveriesDone;}
        tuning.unstable();buffering=false;state=2;
    }
    ComPtr<IXAudio2> engine; IXAudio2MasteringVoice *master=nullptr; IXAudio2SourceVoice *voice=nullptr;
    AudioBlock blocks[4]; std::thread worker;
    std::atomic<bool> stop{false};
    std::atomic<int> state{0}, error{0}, ratioPpm{0};
    std::atomic<uint64_t> queued{0}, underruns{0}, rebuffers{0}, submitted{0}, trims{0};
    bool buffering=true, started=false; float lastL=0,lastR=0,ratio=1.f; uint64_t lastDropped=0;
    NativeAudio(uint32_t g,int ms,int mode,int profile=0,bool f=false,int sched=0):gen(g),targetFrames(ms*48),adaptive(mode!=0),lan(((mode>=4&&mode<=7)||mode==9||mode==10||mode==11||mode==12||mode==13)),lan3(((mode>=4&&mode<=7)||mode==9||mode==10||mode==11||mode==12||mode==13)),lan5(((mode>=5&&mode<=7)||mode==9||mode==10||mode==11||mode==12||mode==13)),blockFrames((((mode>=4&&mode<=7)||mode==9||mode==10||mode==11||mode==12||mode==13))||(mode==1&&(profile==1||profile==2))?240:480),voiceLimit((mode==7||mode==9||mode==10||mode==11||mode==12||mode==13)?2:(mode>=4&&mode<=6)?3:2),v5Preset(mode),fine(mode==1&&f),queueExperiment(mode==1&&profile!=0),schedule(mode==1?sched:0),tuning(ms*48,((mode>=4&&mode<=7)||mode==9||mode==10||mode==11||mode==12||mode==13),fine){effectiveFrames=targetFrames;if(lan3){tuning.holdMs=5000;}}
    ~NativeAudio(){close();}
    void STDMETHODCALLTYPE OnVoiceProcessingPassStart(UINT32 bytes) override {
        if(lan5){if(v5Preset==5)v5Pass(bytes);else v5ExperimentalPass(bytes);return;}
        if(lan&&bytes){++demandPasses;demandBytes+=bytes;if(wake)SetEvent(wake);}
    }
    void STDMETHODCALLTYPE OnVoiceProcessingPassEnd() override {}
    void STDMETHODCALLTYPE OnStreamEnd() override {}
    void STDMETHODCALLTYPE OnBufferStart(void *p) override {
        if(p){auto *block=static_cast<AudioBlock*>(p);int64_t start=block->submitQpc.load();if(start){uint64_t us=elapsedUs(start,qpcNow());startUs+=us;if(us>startMax.load())startMax=us;++startN;}}
    }
    void STDMETHODCALLTYPE OnLoopEnd(void*) override {}
    void STDMETHODCALLTYPE OnBufferEnd(void *p) override {if(p)static_cast<AudioBlock*>(p)->used=false;markEnd();}
    void STDMETHODCALLTYPE OnVoiceError(void*,HRESULT hr) override {error=hr;state=-1;stop=true;if(wake)SetEvent(wake);}
    void close(){stop=true;if(wake)SetEvent(wake);if(worker.joinable())worker.join();
        if(attached){chiaki_uwp_pcm_wake_detach(wake);attached=false;}
        if(voice){voice->Stop();voice->DestroyVoice();voice=nullptr;}
        if(v5Cookie){chiaki_uwp_lan5_detach(v5Cookie);v5Cookie=0;}
        if(master){master->DestroyVoice();master=nullptr;}
        if(engine){engine->StopEngine();engine.Reset();}
        if(wake){CloseHandle(wake);wake=nullptr;}
    }
    HRESULT init(){
        wake=CreateEventEx(nullptr,nullptr,0,EVENT_MODIFY_STATE|SYNCHRONIZE);if(!wake)return HRESULT_FROM_WIN32(GetLastError());
        HRESULT hr=XAudio2Create(engine.GetAddressOf(),0,XAUDIO2_DEFAULT_PROCESSOR);if(FAILED(hr))return hr;
        hr=engine->CreateMasteringVoice(&master,2,48000,0,nullptr,nullptr,AudioCategory_GameEffects);if(FAILED(hr))return hr;
        WAVEFORMATEX fmt={};fmt.wFormatTag=WAVE_FORMAT_IEEE_FLOAT;fmt.nChannels=2;fmt.nSamplesPerSec=48000;fmt.wBitsPerSample=32;fmt.nBlockAlign=8;fmt.nAvgBytesPerSec=384000;
        hr=engine->CreateSourceVoice(&voice,&fmt,0,1.02f,this);if(FAILED(hr))return hr;
        if(lan5){int cookie=chiaki_uwp_lan5_attach(gen);if(cookie<=0)return E_FAIL;v5Cookie=(uint32_t)cookie;}
        else if(lan3){
            if(chiaki_uwp_pcm_wake_attach(gen,wake)!=0)return E_FAIL;
            attached=true;
        }
        state=1;worker=std::thread([this]{run();});return S_OK;
    }
    void fail(HRESULT hr){error=hr;state=-1;stop=true;}
    void engineStats(uint64_t now){
        if(now<nextPerf)return;nextPerf=now+1000;
        XAUDIO2_PERFORMANCE_DATA p={};engine->GetPerformanceData(&p);
        engineGlitches=p.GlitchesSinceEngineStarted;
        if(!p.CurrentLatencyInSamples||p.CurrentLatencyInSamples>48000){engineLatency=0;++v5InvalidEngine;}
        else{engineLatency=p.CurrentLatencyInSamples;++engineSamples;}
    }
    // Only the LAN v3 worker writes policy and reads the PCM ring.
    // All real-time callbacks remain timestamp/event only.
    void lan3Wait(DWORD ms){
        ++eventWaits;DWORD result=WaitForSingleObjectEx(wake,ms,FALSE);
        if(result==WAIT_TIMEOUT)++waitTimeouts;
        else if(result!=WAIT_OBJECT_0)fail(HRESULT_FROM_WIN32(GetLastError()));
    }
    bool lan3Step(uint64_t now){
        engineStats(now);
        int64_t tick=qpcNow();if(lastWorkerQpc)loopGap.add(elapsedUs(lastWorkerQpc,tick));lastWorkerQpc=tick;
        int64_t end=pendingEnd.exchange(0);if(end)endNotice.add(elapsedUs(end,qpcNow()));
        if(lastWorker)updateMax(workerGapMax,now-lastWorker);lastWorker=now;
        XAUDIO2_VOICE_STATE vs={};voice->GetState(&vs,0);queued=vs.BuffersQueued;
        int budget=voiceLimit*blockFrames;
        bool bad=false;
        uint64_t remaining=Lan3Policy::remaining(submitted.load()*(uint64_t)blockFrames,vs.SamplesPlayed,vs.BuffersQueued,blockFrames,bad);
        if(bad)++lan3CursorFallback;
        uint64_t m[6]={};int64_t begin=qpcNow();
        if(chiaki_uwp_pcm_worker_snapshot(gen,m,6)!=0){fail(E_FAIL);return false;}
        int64_t seen=qpcNow();updateMax(metricMax,elapsedUs(begin,seen));if(m[5])pcmNotice.add(elapsedUs((int64_t)m[5],seen));
        uint64_t total=m[0]+remaining;
        lan3Outstanding=remaining;lan3Total=total;lan3TotalSum+=total;++lan3TotalN;updateMax(lan3TotalPeak,total);
        if(started){
            bool empty=vs.BuffersQueued==0;
            if(empty&&!emptyLatched)++voiceEmpty;
            emptyLatched=empty;
            // An empty voice *with available PCM* indicates scheduling, not PCM jitter.
            // Do not raise the PCM target in that case.
            if(empty&&!buffering&&m[0]<(uint64_t)blockFrames){
                // A normal 10ms engine pass can consume both 5ms buffers. Allow the
                // next PCM-ready event to refill before calling it a real shortage.
                if(!lan3EmptyQpc)lan3EmptyQpc=seen;
                if(elapsedUs(lan3EmptyQpc,seen)>=5000){
                    ++pcmShort;beginRecovery(now);lan3Policy.reset();lan3Fade=true;lastL=lastR=0.f;
                }
            }else lan3EmptyQpc=0;
        }
        if(buffering){
            if(!Lan3Policy::ready(m[0],remaining,targetFrames,budget)){++deferred;return false;}
            finishRecovery(now);lan3Policy.reset();lan3Fade=true;
        }
        // Hard cap both queued blocks and remaining frames. Never fabricate silent buffers.
        if(vs.BuffersQueued>=(UINT32)voiceLimit||remaining+(uint64_t)blockFrames>(uint64_t)budget)return false;
        if(m[0]<(uint64_t)blockFrames){++deferred;return false;}
        AudioBlock *block=nullptr;for(int i=0;i<voiceLimit+1;++i)if(!blocks[i].used.exchange(true)){block=&blocks[i];break;}
        if(!block)return false;
        int goal=budget+targetFrames;
        int trimRequest=lan3Policy.trim(now,total,goal);
        // Leave all queued voice samples intact; preserve at least this much PCM on trim.
        int keep=(std::max)(blockFrames,goal-(int)remaining+480);
        int trimmed=0;int64_t pullBegin=qpcNow();
        int n=chiaki_uwp_pcm_lan3_pull(gen,block->data,blockFrames,trimRequest,keep,&trimmed);
        updateMax(pullMax,elapsedUs(pullBegin,qpcNow()));
        if(n<0){block->used=false;fail(E_FAIL);return false;}
        if(n==0){block->used=false;++deferred;return false;}
        bool discontinuity=lan3Fade||trimmed||m[2]!=lastDropped;
        if(trimmed){trims+=(uint64_t)trimmed;lan3Policy.usedTrim(now);tuning.unstable();}
        // Avoid a second false drop notification from our own bounded trim.
        lastDropped=m[2]+trimmed;
        if(discontinuity){
            for(int i=0;i<48;++i){float a=(i+1)/48.f;block->data[2*i]=lastL*(1-a)+block->data[2*i]*a;block->data[2*i+1]=lastR*(1-a)+block->data[2*i+1]*a;}
        }
        lan3Fade=false;lastL=block->data[2*blockFrames-2];lastR=block->data[2*blockFrames-1];
        if(started&&!discontinuity&&tuning.stable(now)){++lowered;targetFrames=tuning.current;effectiveFrames=targetFrames;}
        // Use combined source queue, not only the PCM ring. No time stretching.
        ratio=lan3Policy.drift(total-(uint64_t)trimmed,goal,ratio);
        ratioPpm=(int)((ratio-1.f)*1000000.f);
        HRESULT hr=voice->SetFrequencyRatio(ratio);if(FAILED(hr)){block->used=false;fail(hr);return false;}
        XAUDIO2_BUFFER b={};b.AudioBytes=blockFrames*2*sizeof(float);b.pAudioData=reinterpret_cast<const BYTE*>(block->data);b.pContext=block;
        block->submitQpc=qpcNow();hr=voice->SubmitSourceBuffer(&b);
        if(FAILED(hr)){block->used=false;fail(hr);return false;}++submitted;queued=vs.BuffersQueued+1;
        if(!started&&queued>=(uint64_t)voiceLimit){hr=voice->Start();if(FAILED(hr)){fail(hr);return false;}started=true;}
        return true;
    }
    // LAN v5 only. Startup worker owns FIFO until v5Active release;
    // after that only the XAudio2 processing-pass callback submits/pulls.
    uint32_t v5Cookie=0;
    std::atomic<bool> v5Active{false};
    std::atomic<uint64_t> v5Passes{0},v5Served{0},v5Unserved{0},v5Ring{0},v5Overflow{0},v5CallbackMax{0},v5DeadlineMiss{0},v5TrimEvents{0},v5InvalidEngine{0};
    std::atomic<int> v5MeasuredPpm{0};
    std::atomic<uint64_t> v5GapMax{0},v5CallbackSlow{0};
    int64_t v5PreviousPass=0;
    uint64_t v5HighSince=0,v5LastTrim=0,v5RateSince=0,v5RatePlayed=0;
    uint32_t v5RateProduced=0,v5LastOverflow=0;
    uint64_t v5RateFaults=0;
    int v5RateSign=0;
    bool v5Fade=true;
    // All blocks are preallocated and remain owned by XAudio2 until OnBufferEnd.
    bool v5Submit(int trim,bool allowPad){
        AudioBlock *block=nullptr;
        for(auto &candidate:blocks)if(!candidate.used.exchange(true)){block=&candidate;break;}
        if(!block)return false;
        int dropped=0,n=chiaki_uwp_lan5_take(v5Cookie,block->data,240,trim,&dropped);
        if(n<0){block->used=false;fail(E_FAIL);return false;}
        if(dropped){trims+=(uint64_t)dropped;++v5TrimEvents;v5Fade=true;}
        // Caller requests padding only to satisfy immediate engine demand.
        if(n<240){
            if(!allowPad&&n==0){block->used=false;return false;}
            ++pcmShort;silenceFrames+=(uint64_t)(240-n);
            for(int i=n;i<240;++i)block->data[2*i]=block->data[2*i+1]=0.f;
        }
        if(v5Fade&&n){
            int width=(std::min)(n,48);
            for(int i=0;i<width;++i){float a=(i+1)/(float)width;block->data[2*i]=lastL*(1-a)+block->data[2*i]*a;block->data[2*i+1]=lastR*(1-a)+block->data[2*i+1]*a;}
        }
        if(n<240){
            if(n){int width=(std::min)(n,48);for(int i=0;i<width;++i){float a=(width-1-i)/(float)width;int j=n-width+i;block->data[2*j]*=a;block->data[2*j+1]*=a;}}
            else for(int i=0;i<48;++i){float a=(47-i)/48.f;block->data[2*i]=lastL*a;block->data[2*i+1]=lastR*a;}
        }
        v5Fade=n<240;lastL=block->data[478];lastR=block->data[479];
        XAUDIO2_BUFFER b={};b.AudioBytes=240*8;b.pAudioData=reinterpret_cast<const BYTE*>(block->data);b.pContext=block;
        block->submitQpc=qpcNow();HRESULT hr=voice->SubmitSourceBuffer(&b);
        if(FAILED(hr)){block->used=false;fail(hr);return false;}
        ++submitted;return true;
    }
    // Refined-only history, audio thread owns these fields.
    unsigned refinedMissingRun=0;
    float refinedTailL=0.f,refinedTailR=0.f;
    bool v5RefinedSubmit(int trim,bool allowPad){
        AudioBlock *block=nullptr;
        for(auto &candidate:blocks)if(!candidate.used.exchange(true)){block=&candidate;break;}
        if(!block)return false;
        // Do not alter startup, shortage recovery, overflow handling or a
        // normal no-trim pass. Only clean, actual trims get overlap-splicing.
        const bool trySplice=trim>0&&!v5Fade;
        int spliced=0,dropped=0,n=trySplice?chiaki_uwp_lan5_take_splice(v5Cookie,block->data,240,trim,&dropped,&spliced)
                              :chiaki_uwp_lan5_take(v5Cookie,block->data,240,trim,&dropped);
        if(n<0){block->used=false;fail(E_FAIL);return false;}
        if(dropped){trims+=(uint64_t)dropped;++v5TrimEvents;if(!spliced)v5Fade=true;}
        // Caller requests padding only to satisfy immediate engine demand.
        if(n<240){
            if(!allowPad&&n==0){block->used=false;return false;}
            ++pcmShort;silenceFrames+=(uint64_t)(240-n);
            // Missing frames remain honestly counted; fill below without deleting real PCM.
        }
        if(v5Fade&&n){
            int width=(std::min)(n,48);
            for(int i=0;i<width;++i){float a=(i+1)/(float)width;block->data[2*i]=lastL*(1-a)+block->data[2*i]*a;block->data[2*i+1]=lastR*(1-a)+block->data[2*i+1]*a;}
        }
        // Preserve real PCM. On a shortage continue the last emitted
        // sample with a bounded smooth decay (max 5ms total, across blocks).
        // No waiting, additional queue, rate change, or speculative reads.
        if(n){refinedMissingRun=0;}
        if(n<240){
            if(!refinedMissingRun){
                refinedTailL=n?block->data[2*(n-1)]:lastL;
                refinedTailR=n?block->data[2*(n-1)+1]:lastR;
            }
            for(int i=n;i<240;++i){
                if(refinedMissingRun<240)++refinedMissingRun;
                const float t=refinedMissingRun/240.f;
                const float gain=1.f-t*t*(3.f-2.f*t);
                block->data[2*i]=refinedTailL*gain;
                block->data[2*i+1]=refinedTailR*gain;
            }
        }
        v5Fade=n<240;lastL=block->data[478];lastR=block->data[479];
        XAUDIO2_BUFFER b={};b.AudioBytes=240*8;b.pAudioData=reinterpret_cast<const BYTE*>(block->data);b.pContext=block;
        block->submitQpc=qpcNow();HRESULT hr=voice->SubmitSourceBuffer(&b);
        if(FAILED(hr)){block->used=false;fail(hr);return false;}
        ++submitted;return true;
    }
    void v5Rate(uint64_t now,uint32_t produced,uint64_t played,uint64_t faults){
        // A clean 20s window, source-vs-played slope; require two consistent
        // windows, +/-500ppm deadband. No short-term queue-driven pitch changes.
        if(!v5RateSince||faults!=v5RateFaults||played<v5RatePlayed){
            v5RateSince=now;v5RateProduced=produced;v5RatePlayed=played;v5RateFaults=faults;v5RateSign=0;return;
        }
        if(now-v5RateSince<20000)return;
        uint64_t consumed=played-v5RatePlayed;uint32_t incoming=produced-v5RateProduced;
        v5RateSince=now;v5RateProduced=produced;v5RatePlayed=played;
        if(consumed<800000||consumed>2000000){v5RateSign=0;return;}
        double ppm=((double)incoming/(double)consumed-1.0)*1000000.0;
        if(ppm>10000||ppm< -10000){v5RateSign=0;return;}
        v5MeasuredPpm=(int)ppm;
        int sign=ppm>500?1:ppm< -500?-1:0;
        if(sign&&sign==v5RateSign){
            int desired=(std::max)(-1000,(std::min)(1000,ratioPpm.load()+sign*100));
            HRESULT hr=voice->SetFrequencyRatio(1.f+desired/1000000.f);if(FAILED(hr)){fail(hr);return;}
            ratioPpm=desired;
        }
        v5RateSign=sign;
    }
    void v5Pass(UINT32 bytes){
        if(!v5Active.load()||stop.load())return;
        int64_t begin=qpcNow();++v5Passes;
        if(v5PreviousPass)updateMax(v5GapMax,elapsedUs(v5PreviousPass,begin));v5PreviousPass=begin;
        uint32_t m[3]={};if(chiaki_uwp_lan5_snapshot(v5Cookie,m)!=0){fail(E_FAIL);return;}
        XAUDIO2_VOICE_STATE vs={};voice->GetState(&vs,0);
        bool bad=false;uint64_t remain=Lan3Policy::remaining(submitted.load()*240,vs.SamplesPlayed,vs.BuffersQueued,240,bad);
        if(bad)++lan3CursorFallback;
        uint64_t total=m[0]+remain,now=GetTickCount64();
        lan3Outstanding=remain;lan3Total=total;lan3TotalSum+=total;++lan3TotalN;updateMax(lan3TotalPeak,total);
        v5Ring=m[0];v5Overflow=m[2];
        if(!vs.BuffersQueued)++voiceEmpty;
        if(bytes){++demandPasses;demandBytes+=bytes;}
        uint64_t needed=((uint64_t)bytes+7)/8,served=0,padBefore=silenceFrames.load();
        // Normal brief packet bursts are harmless. Correct sustained >40ms
        // once; >60ms emergency catch-up. Never discard already submitted audio.
        if(total>1920){if(!v5HighSince)v5HighSince=now;}else v5HighSince=0;
        int trim=0;
        if(total>2880||(v5HighSince&&now-v5HighSince>=250)){
            if(!v5LastTrim||now-v5LastTrim>=1000){
                uint64_t excess=total>1200?total-1200:0;
                trim=(int)(std::min)(excess,(uint64_t)2880);
            }
        }
        if(m[2]!=v5LastOverflow){v5Fade=true;v5LastOverflow=m[2];}
        unsigned blocksQueued=vs.BuffersQueued;
        for(unsigned i=0;i<3&&blocksQueued<3&&!stop.load();++i){
            if(chiaki_uwp_lan5_snapshot(v5Cookie,m)!=0){fail(E_FAIL);break;}
            bool immediate=served<needed;
            // Keep 5ms PCM reserve when filling a speculative third block.
            if(!immediate&&(m[0]<240||(blocksQueued>=2&&m[0]<480)))break;
            if(!v5Submit(trim,immediate))break;
            if(trim){v5LastTrim=now;v5HighSince=0;trim=0;}
            ++blocksQueued;served+=240;
        }
        queued=blocksQueued;
        if(needed){v5Served+=(std::min)(served,needed);if(served<needed){v5Unserved+=needed-served;++v5DeadlineMiss;}}
        if(silenceFrames.load()!=padBefore||served<needed)++underruns;
        v5Rate(now,m[1],vs.SamplesPlayed,trims.load()+v5Overflow.load()+silenceFrames.load()+v5Unserved.load());
        if(chiaki_uwp_lan5_snapshot(v5Cookie,m)==0)v5Ring=m[0];
        uint64_t cost=elapsedUs(begin,qpcNow());updateMax(v5CallbackMax,cost);if(cost>1000)++v5CallbackSlow;
    }
    void v5Run(){
        // Prime with >=25ms decoded PCM (15ms submitted + 10ms reserve).
        while(!stop.load()){
            uint32_t m[3]={};if(chiaki_uwp_lan5_snapshot(v5Cookie,m)!=0){fail(E_FAIL);return;}
            if(m[0]>=1200){
                for(int i=0;i<3;++i)if(!v5Submit(0,false)){fail(E_FAIL);return;}
                queued=3;buffering=false;started=true;state=2;
                v5Active=true;HRESULT hr=voice->Start();if(FAILED(hr)){v5Active=false;fail(hr);return;}
                break;
            }
            lan3Wait(5);
        }
        // No audio processing/PCM lock on worker once playback is started.
        // The render callback does all time-critical delivery.
        while(!stop.load()){engineStats(GetTickCount64());lan3Wait(100);}
    }

    std::atomic<uint64_t> v5RescueBlocks{0};
    bool v5ExperimentalPrime(){
        uint32_t m[3]={};if(chiaki_uwp_lan5_snapshot(v5Cookie,m)!=0){fail(E_FAIL);return false;}
        const unsigned prime=(v5Preset==7||v5Preset==11||v5Preset==12||v5Preset==13)?480:720;
        if(m[0]<prime)return false;
        // Both profiles submit two 5ms blocks. Turbo keeps 5ms extra PCM.
        for(int i=0;i<2;++i)if(!v5Submit(0,false)){fail(E_FAIL);return false;}
        queued=2;buffering=false;started=true;state=2;
        if(v5Preset==11||v5Preset==12)guardStart=GetTickCount64();
        v5Active=true;HRESULT hr=voice->Start();if(FAILED(hr)){v5Active=false;fail(hr);return false;}
        return true;
    }
    void v5ExperimentalRun(){
        while(!stop.load()){
            if(v5ExperimentalPrime())break;
            if(!stop.load())lan3Wait(5);
        }
        while(!stop.load()){engineStats(GetTickCount64());lan3Wait(100);}
    }

    // Balanced Ultra only. Observe the same lock-free ring snapshot as playback.
    // No producer changes, waits, allocation or extra engine calls.
    uint64_t ultraStableSince=0,ultraHoldUntil=0;
    uint32_t ultraProduced=0;
    int64_t ultraArrivalQpc=0;
    bool ultraObserved=false;
    std::atomic<uint64_t> ultraReserve{480},ultraTarget{960},ultraMargin{0},
        ultraGapMax{0},ultraRiskPasses{0},ultraNormalTrims{0},ultraEmergencyTrims{0},
        ultraShortAfterTrim{0},ultraLastShortAge{0},ultraLastShortMargin{0};
    int ultraTrim(uint64_t now,int64_t begin,uint32_t produced,uint64_t depth,
                  uint64_t total,uint64_t needed,uint64_t queued,bool bad,bool overflow){
        // Count sample supply observations, not UDP packets. A pass can observe
        // multiple decoded packets, so this is not a packet interarrival metric.
        bool longGap=false;
        if(!ultraObserved||produced!=ultraProduced){
            if(ultraObserved){uint64_t gap=elapsedUs(ultraArrivalQpc,begin);updateMax(ultraGapMax,gap);longGap=gap>25000;}
            ultraObserved=true;ultraProduced=produced;ultraArrivalQpc=begin;
        }
        uint64_t age=elapsedUs(ultraArrivalQpc,begin);
        uint64_t slots=queued<2?2-queued:0;
        uint64_t demand=(std::max)((std::max)((uint64_t)240,slots*240),((needed+239)/240)*240);
        uint64_t margin=depth>demand?depth-demand:0;
        ultraMargin=margin;
        bool risk=bad||overflow||longGap||age>25000||margin<480;
        // Reduce reserve only after ten clean seconds with >=15ms surplus.
        if(risk){++ultraRiskPasses;ultraStableSince=0;ultraHoldUntil=(std::max)(ultraHoldUntil,now+1000);}
        else if(margin<720)ultraStableSince=0;
        else if(!ultraStableSince)ultraStableSince=now;
        bool low=ultraStableSince&&now-ultraStableSince>=10000&&now>=ultraHoldUntil;
        uint64_t reserve=low?240:480,target=low?840:960,threshold=low?1320:1440;
        ultraReserve=reserve;ultraTarget=target;
        if(bad||now<ultraHoldUntil){v5HighSince=0;return 0;}
        if(total>threshold){if(!v5HighSince)v5HighSince=now;}else v5HighSince=0;
        const bool emergency=total>2880;
        if(!emergency&&(!v5HighSince||now-v5HighSince<1000))return 0;
        if(v5LastTrim&&now-v5LastTrim<1000)return 0;
        // Leave all actual demand plus 10ms when cutting emergency backlog.
        // Normal cuts at most 2.5ms; never trim already submitted buffers.
        uint64_t keep=demand+(emergency?480:reserve);
        uint64_t safe=depth>keep?depth-keep:0;
        uint64_t excess=total>target?total-target:0;
        return (int)(std::min)((std::min)(safe,excess),(uint64_t)(emergency?240:120));
    }
    void ultraShort(uint64_t now,int64_t begin){
        ultraStableSince=0;ultraHoldUntil=now+10000;v5HighSince=0;
        ultraReserve=480;ultraTarget=960;
        ultraLastShortAge=elapsedUs(ultraArrivalQpc,begin);
        ultraLastShortMargin=ultraMargin.load();
        if(v5LastTrim&&now-v5LastTrim<=2000)++ultraShortAfterTrim;
    }
    struct GuardShortEvent {
        std::atomic<uint64_t> sequence{0}, sinceStart{0}, sinceTrim{0}, demand{0}, available{0};
    };
    GuardShortEvent guardHistory[8];
    std::atomic<uint64_t> guardCount{0},guardAfterTrim{0};
    uint64_t guardStart=0,guardHoldUntil=0;
    bool guardDraining=false;
    int64_t guardSupplyQpc=0;
    uint32_t guardProduced=0;

    int guardTrim(uint64_t now,int64_t begin,uint32_t produced,uint32_t depth,
                  uint64_t total,uint64_t needed,unsigned queuedBlocks,bool bad,bool overflow){
        // Observe published PCM at engine passes. This is not a network timestamp.
        const bool gap=guardSupplyQpc&&elapsedUs(guardSupplyQpc,begin)>25000;
        if(!guardSupplyQpc||produced!=guardProduced){
            guardSupplyQpc=begin;
            guardProduced=produced;
        }
        if(gap||overflow||bad)guardHoldUntil=(std::max)(guardHoldUntil,now+1000);
        const bool emergency=total>2880;
        if(bad||(!emergency&&now<guardHoldUntil)||total<=720){
            guardDraining=false;
            v5HighSince=0;
            return 0;
        }
        if(!guardDraining&&!emergency){
            if(total<=1200){v5HighSince=0;return 0;}
            if(!v5HighSince)v5HighSince=now;
            if(now-v5HighSince<250)return 0;
            guardDraining=true;
        }
        if(v5LastTrim&&now-v5LastTrim<1000)return 0;
        // Budget both immediate demand and any optional submit into two voice slots.
        const uint64_t optional=queuedBlocks<2?(2-queuedBlocks)*240u:0u;
        const uint64_t required=(std::max)(optional,((needed+239)/240)*240);
        const uint64_t keep=required+240;
        if(depth<=keep)return 0;
        const uint64_t cap=emergency?2880:240;
        return (int)(std::min)(cap,(std::min)(total-720,(uint64_t)depth-keep));
    }

    void recordGuardShort(uint64_t now,uint64_t needed,uint32_t depth){
        guardHoldUntil=now+2000;
        guardDraining=false;
        v5HighSince=0;
        const uint64_t n=guardCount.load()+1;
        auto &entry=guardHistory[(n-1)%8];
        entry.sequence=0;
        entry.sinceStart=now-guardStart;
        entry.sinceTrim=v5LastTrim?now-v5LastTrim:UINT64_MAX;
        entry.demand=needed;
        entry.available=depth;
        if(v5LastTrim&&now-v5LastTrim<=2000)++guardAfterTrim;
        entry.sequence=n;
        guardCount=n;
    }
    // Frames are 48 kHz stereo sample frames. Only the audio pass owns this state.
    uint64_t trimWindowStart=0, trimWindowBudget=0, previousTrimPass=0;
    bool trimActive=false;
    int extremeTrim(uint64_t now,uint64_t total,uint32_t depth,uint64_t needed,
                    unsigned queuedBlocks,bool invalid){
        constexpr uint64_t block=240, target=3*block;
        const uint64_t demand=((needed+block-1)/block)*block;
        const uint64_t optional=queuedBlocks<2?(2-queuedBlocks)*block:0;
        const uint64_t keep=(std::max)(demand,optional)+block;
        const uint64_t spare=depth>keep?depth-keep:0;
        const bool interrupted=previousTrimPass&&now-previousTrimPass>25;
        previousTrimPass=now;
        if(invalid||interrupted){
            trimWindowStart=0;
            trimActive=false;
            return 0;
        }
        // If more than 60ms is queued, remove only the portion above 40ms,
        // at most 20ms per pass, while protecting this pass and a spare block.
        if(total>12*block&&spare){
            trimWindowStart=0;
            trimActive=false;
            return (int)(std::min)(4*block,(std::min)(spare,total-8*block));
        }
        if(now<guardHoldUntil){
            trimWindowStart=0;
            trimActive=false;
            return 0;
        }
        // Arm only on sustained backlog above 25ms. Once draining, stop
        // as soon as any pass reaches the 15ms floor or exhausts its margin.
        if(total<=target||!spare||(!trimActive&&total<=5*block)){
            trimActive=false;
            trimWindowStart=0;
            return 0;
        }
        const uint64_t budget=(std::min)(spare,total-target);
        if(!trimWindowStart){
            trimWindowStart=now;
            trimWindowBudget=budget;
            return 0;
        }
        trimWindowBudget=(std::min)(trimWindowBudget,budget);
        if(now-trimWindowStart<250)return 0;
        trimWindowStart=0;
        trimActive=true;
        return (int)(std::min)(trimWindowBudget,block);
    }

    void v5ExperimentalPass(UINT32 bytes){
        if(!v5Active.load()||stop.load())return;
        int64_t begin=qpcNow();++v5Passes;
        if(v5PreviousPass)updateMax(v5GapMax,elapsedUs(v5PreviousPass,begin));v5PreviousPass=begin;
        uint32_t m[3]={};if(chiaki_uwp_lan5_snapshot(v5Cookie,m)!=0){fail(E_FAIL);return;}
        XAUDIO2_VOICE_STATE vs={};voice->GetState(&vs,0);
        bool bad=false;uint64_t remain=Lan3Policy::remaining(submitted.load()*240,vs.SamplesPlayed,vs.BuffersQueued,240,bad);
        if(bad)++lan3CursorFallback;
        uint64_t total=m[0]+remain,now=GetTickCount64();
        lan3Outstanding=remain;lan3Total=total;lan3TotalSum+=total;++lan3TotalN;updateMax(lan3TotalPeak,total);
        v5Ring=m[0];v5Overflow=m[2];
        if(!vs.BuffersQueued)++voiceEmpty;
        if(bytes){++demandPasses;demandBytes+=bytes;}
        uint64_t needed=((uint64_t)bytes+7)/8,served=0,padBefore=silenceFrames.load();
        // Experimental presets only: trim unread PCM, never submitted buffers.
        // Targets are combined PCM+voice, not hardware output latency.
        const uint64_t target=(v5Preset==7||v5Preset==13)?720:960,threshold=(v5Preset==7||v5Preset==13)?1200:1440;
        int trim=0;
        const uint32_t entryFrames=m[0];
        if(v5Preset==12){
            trim=extremeTrim(now,total,entryFrames,needed,vs.BuffersQueued,bad||m[2]!=v5LastOverflow);
        }else if(v5Preset==11){
            trim=guardTrim(now,begin,m[1],entryFrames,total,needed,vs.BuffersQueued,bad,m[2]!=v5LastOverflow);
        }else if(v5Preset==10){trim=ultraTrim(now,begin,m[1],m[0],total,needed,vs.BuffersQueued,bad,m[2]!=v5LastOverflow);}
        else {
        if(!bad&&total>threshold){if(!v5HighSince)v5HighSince=now;}else v5HighSince=0;
        if(!bad&&(total>2880||(v5HighSince&&now-v5HighSince>=(v5Preset==9?1000:250)))){
            if(!v5LastTrim||now-v5LastTrim>=1000){
                uint64_t excess=total>target?total-target:0;
                // Leave every currently demanded 5ms block, plus 5ms PCM reserve.
                // If no demand, leave one block for the optional submit plus reserve.
                uint64_t keep=(std::max)((uint64_t)240,((needed+239)/240)*240)+(v5Preset==9?480:240);
                uint64_t safe=m[0]>keep?m[0]-keep:0;
                trim=(int)(std::min)((std::min)(excess,safe),(uint64_t)2880);
            }
        }
        }
        if(m[2]!=v5LastOverflow){v5Fade=true;v5LastOverflow=m[2];}
        unsigned blocksQueued=vs.BuffersQueued;
        for(unsigned i=0;i<3&&blocksQueued<3&&!stop.load();++i){
            if(chiaki_uwp_lan5_snapshot(v5Cookie,m)!=0){fail(E_FAIL);break;}
            bool immediate=served<needed;
            // Nominal queue cap 2 (Extreme) or 3 (Turbo). Demand may need
            // a third block even at 10ms quantum due to partial blocks or SRC.
            // Never deny actual demand solely to keep a nominal 10ms cap.
            if(!immediate&&(blocksQueued>=(unsigned)voiceLimit||m[0]<480))break;
            bool rescue=immediate&&blocksQueued>=(unsigned)voiceLimit;
            uint64_t beforeTrim=v5Preset==10?trims.load():0;
            if(!(v5Preset==13?v5RefinedSubmit(trim,immediate):v5Submit(trim,immediate)))break;
            if(v5Preset==10&&trims.load()!=beforeTrim){if(total>2880)++ultraEmergencyTrims;else ++ultraNormalTrims;}
            if(rescue)++v5RescueBlocks;
            if(trim){v5LastTrim=now;v5HighSince=0;trim=0;}
            ++blocksQueued;served+=240;
        }
        queued=blocksQueued;
        if(needed){v5Served+=(std::min)(served,needed);if(served<needed){v5Unserved+=needed-served;++v5DeadlineMiss;}}
        if(silenceFrames.load()!=padBefore||served<needed){++underruns;if(v5Preset==10)ultraShort(now,begin);
            if(v5Preset==11||v5Preset==12)recordGuardShort(now,needed,entryFrames);}
        v5Rate(now,m[1],vs.SamplesPlayed,trims.load()+v5Overflow.load()+silenceFrames.load()+v5Unserved.load());
        if(chiaki_uwp_lan5_snapshot(v5Cookie,m)==0)v5Ring=m[0];
        uint64_t cost=elapsedUs(begin,qpcNow());updateMax(v5CallbackMax,cost);if(cost>1000)++v5CallbackSlow;
    }
    void lan3Run(){
        while(!stop){
            if(lan3Step(GetTickCount64()))continue;
            if(stop)break;
            // Demand, buffer end and PCM-ready events are primary; bounded watchdog
            // is more frequent only when the voice is low. No spinning.
            lan3Wait(lan3Outstanding.load()<=480?5:20);
        }
    }
    void run(){
        try{
        if(lan5){if(v5Preset==5)v5Run();else v5ExperimentalRun();return;}
        if(lan3){lan3Run();return;}
        while(!stop){
            int64_t tick=adaptive&&!lan?qpcNow():0;
            if(adaptive&&!lan){
                if(lastWorkerQpc)loopGap.add(elapsedUs(lastWorkerQpc,tick));
                lastWorkerQpc=tick;
                int64_t end=pendingEnd.exchange(0);
                if(end){int64_t seen=qpcNow();endNotice.add(elapsedUs(end,seen));}
            }
            uint64_t m[6]={};
            int64_t metricBegin=adaptive&&!lan?qpcNow():0;
            int rc=chiaki_uwp_pcm_metrics(gen,reinterpret_cast<uint8_t*>(m),40);
            if(rc!=0){fail(E_FAIL);break;}
            if(adaptive&&!lan){
                int64_t seen=qpcNow();updateMax(metricMax,elapsedUs(metricBegin,seen));
                if(m[5])pcmNotice.add(elapsedUs((int64_t)m[5],seen));
            }
            XAUDIO2_VOICE_STATE vs={};voice->GetState(&vs,XAUDIO2_VOICE_NOSAMPLESPLAYED);queued=vs.BuffersQueued;
            uint64_t now=GetTickCount64();
            if(lastWorker){uint64_t gap=now-lastWorker;if(gap>workerGapMax)workerGapMax=gap;}lastWorker=now;
            if(started&&!buffering&&!vs.BuffersQueued){++voiceEmpty;tuning.unstable();}
            uint64_t threshold=(uint64_t)targetFrames;
            if(!started&&threshold<(uint64_t)(voiceLimit*blockFrames))threshold=voiceLimit*blockFrames;
            if(buffering&&m[0]>=threshold&&vs.BuffersQueued<(UINT32)voiceLimit)finishRecovery(now);
            if(!started && buffering){waitAudio(5);continue;}
            if(vs.BuffersQueued>=(UINT32)voiceLimit){waitAudio(10);continue;}
            AudioBlock *block=nullptr;for(int i=0;i<voiceLimit+1;++i)if(!blocks[i].used.exchange(true)){block=&blocks[i];break;}
            if(!block){waitAudio(lan?1:5);continue;}
            int trimmed=0,n=0;bool fadeIn=false;
            if(!buffering){
                int64_t pullBegin=adaptive&&!lan?qpcNow():0;
                n=chiaki_uwp_pcm_pull(gen,block->data,blockFrames,targetFrames,&trimmed);
                if(adaptive&&!lan)updateMax(pullMax,elapsedUs(pullBegin,qpcNow()));
                if(n<0){block->used=false;fail(E_FAIL);break;}
                if(n<blockFrames){++pcmShort;
                    beginRecovery(now);
                }else if(adaptive&&started&&!trimmed&&m[2]==lastDropped&&(lan||vs.BuffersQueued||queueExperiment)){
                    if(tuning.stable(now)){++lowered;targetFrames=tuning.current;effectiveFrames=targetFrames;}
                }else if(adaptive)tuning.unstable();
            }else memset(block->data,0,sizeof(block->data));
            silenceFrames+=(uint64_t)(blockFrames-n);
            if(trimmed){trims+=(uint64_t)trimmed;fadeIn=true;}
            if(m[2]!=lastDropped){lastDropped=m[2];fadeIn=true;}
            // Blend discontinuities and fade into silence; normal continuous samples remain untouched.
            if(fadeIn || n==0 || (lastL==0.f && lastR==0.f)){
                int blend=lan?96:32;
                for(int i=0;i<blend;++i){float a=(i+1)/(float)blend;block->data[2*i]=lastL*(1-a)+block->data[2*i]*a;block->data[2*i+1]=lastR*(1-a)+block->data[2*i+1]*a;}
            }
            if(n>0 && n<blockFrames){int width=lan?96:32;int fade=n<width?n:width;for(int i=0;i<fade;++i){float a=(fade-1-i)/(float)fade;int j=n-fade+i;block->data[2*j]*=a;block->data[2*j+1]*=a;}}
            lastL=block->data[2*blockFrames-2];lastR=block->data[2*blockFrames-1];
            // Slow clock-drift correction, not a large time stretch. Ring is measured before pull.
            double err=(double)m[0]-targetFrames;float desired=1.f;
            if(adaptive){double dead=lan?240:480;if(err>dead)err-=dead;else if(err< -dead)err+=dead;else err=0;}
            if(!buffering){double adj=err/(48000.0*2);if(adj>0.005)adj=0.005;if(adj< -0.005)adj=-0.005;desired=(float)(1+adj);}
            if(blockFrames==240)ratio=0.99f*ratio+0.01f*desired;else ratio=0.98f*ratio+0.02f*desired;ratioPpm=(int)((ratio-1.f)*1000000.f);
            HRESULT hr=voice->SetFrequencyRatio(ratio);if(FAILED(hr)){block->used=false;fail(hr);break;}
            XAUDIO2_BUFFER b={};b.AudioBytes=blockFrames*2*sizeof(float);b.pAudioData=reinterpret_cast<const BYTE*>(block->data);b.pContext=block;
            block->submitQpc=qpcNow();hr=voice->SubmitSourceBuffer(&b);if(FAILED(hr)){block->used=false;fail(hr);break;}++submitted;queued=vs.BuffersQueued+1;
            if(!started && queued>=(uint64_t)voiceLimit){hr=voice->Start();if(FAILED(hr)){fail(hr);break;}started=true;}
        }}catch(...){fail(E_FAIL);}
    }
};
std::unique_ptr<NativeAudio> audio;
}
API int __cdecl chiaki_audio_start_sched(uint32_t gen,int targetMs,int adaptiveMode,int profile,int fine,int schedule){
    if(schedule||fine)return E_INVALIDARG;
    if((adaptiveMode>=5&&adaptiveMode<=7)||adaptiveMode==9||adaptiveMode==10||adaptiveMode==11||adaptiveMode==12||adaptiveMode==13){if(targetMs!=0||profile!=1)return E_INVALIDARG;}
    else if(adaptiveMode!=1||profile!=0||(targetMs!=0&&targetMs!=5&&(targetMs<10||targetMs>100)))return E_INVALIDARG;
    try{audio.reset();audio=std::make_unique<NativeAudio>(gen,targetMs,adaptiveMode,profile,fine!=0,schedule);HRESULT hr=audio->init();if(FAILED(hr))audio.reset();return hr;}catch(...){audio.reset();return E_FAIL;}
}
API int __cdecl chiaki_audio_start_ex(uint32_t gen,int targetMs,int adaptiveMode,int profile,int fine){return chiaki_audio_start_sched(gen,targetMs,adaptiveMode,profile,fine,0);}
API int __cdecl chiaki_audio_start(uint32_t gen,int targetMs,int adaptiveMode){return chiaki_audio_start_ex(gen,targetMs,adaptiveMode,0,0);}
API void __cdecl chiaki_audio_stop(){audio.reset();}
API int __cdecl chiaki_audio_stats(uint64_t *out,int count){
    if(!audio||!out||count!=24)return -1;
    out[0]=(uint64_t)(int64_t)audio->state.load();out[1]=(uint64_t)(int64_t)audio->error.load();out[2]=audio->queued;out[3]=(uint64_t)(int64_t)audio->ratioPpm.load();out[4]=audio->underruns;out[5]=audio->rebuffers;out[6]=audio->submitted;out[7]=audio->trims;
    out[8]=audio->lan5?audio->v5Preset:audio->lan3?4:1;out[9]=audio->effectiveFrames;out[10]=audio->pcmShort;out[11]=audio->voiceEmpty;
    out[12]=audio->silenceFrames;out[13]=audio->raised;out[14]=audio->lowered;out[15]=audio->recoveryMs;
    {uint64_t since=audio->recoverySince.load();if(since)out[15]+=GetTickCount64()-since;}
    out[16]=audio->recoveriesDone;out[17]=audio->workerGapMax;out[18]=audio->blockFrames;out[19]=audio->startN;out[20]=audio->startUs;out[21]=audio->startMax;out[22]=audio->lan?audio->demandPasses.load():(audio->adaptive?(uint64_t)audio->voiceLimit:0);out[23]=audio->lan?audio->demandBytes.load():(audio->fine?1:0);return 0;
}


API int __cdecl chiaki_audio_sched_stats(uint64_t *out,int count){
    if(!audio||!out||count!=23||audio->lan5||!audio->adaptive||(audio->lan&&!audio->lan3))return -1;
    out[0]=audio->lan3?5:0;
    audio->loopGap.snapshot(out+1);audio->endNotice.snapshot(out+6);audio->pcmNotice.snapshot(out+11);
    out[16]=audio->metricMax;out[17]=audio->pullMax;out[18]=audio->eventWaits;
    out[19]=audio->waitTimeouts;out[20]=audio->deferred;out[21]=audio->priorityError;out[22]=audio->attached?1:0;
    return 0;
}

API int __cdecl chiaki_audio_engine_stats(uint64_t *out,int count){
    if(!audio||!out||count!=4||!audio->lan3)return -1;
    out[0]=audio->engineLatency;out[1]=audio->engineGlitches;out[2]=audio->engineSamples;out[3]=audio->v5InvalidEngine;return 0;
}
API int __cdecl chiaki_audio_lan5_stats(uint64_t *out,int count){
    if(!audio||!out||count!=12||!audio->lan5)return -1;
    out[0]=audio->v5Passes;out[1]=audio->v5Served;out[2]=audio->v5Unserved;out[3]=audio->v5Ring;
    out[4]=audio->v5Overflow;out[5]=audio->v5CallbackMax;out[6]=audio->v5DeadlineMiss;
    out[7]=audio->v5TrimEvents;out[8]=(uint64_t)(int64_t)audio->v5MeasuredPpm.load();
    out[9]=audio->v5GapMax;out[10]=audio->v5CallbackSlow;out[11]=audio->v5RescueBlocks;return 0;
}
API int __cdecl chiaki_audio_guard_stats(uint64_t *out,int count){
    if(!audio||!out||count!=6||(audio->v5Preset!=11&&audio->v5Preset!=12))return -1;
    uint64_t n=audio->guardCount.load();
    out[0]=n;
    if(!n)return 0;
    const auto &event=audio->guardHistory[(n-1)%8];
    if(event.sequence.load()!=n)return -1;
    out[1]=event.sinceStart.load();out[2]=event.sinceTrim.load();
    out[3]=event.demand.load();out[4]=event.available.load();out[5]=audio->guardAfterTrim.load();
    return event.sequence.load()==n?0:-1;
}
API int __cdecl chiaki_audio_ultra_stats(uint64_t *out,int count){
    if(!audio||!out||count!=10||audio->v5Preset!=10)return -1;
    out[0]=audio->ultraReserve;out[1]=audio->ultraTarget;out[2]=audio->ultraMargin;
    out[3]=audio->ultraGapMax;out[4]=audio->ultraRiskPasses;out[5]=audio->ultraNormalTrims;
    out[6]=audio->ultraEmergencyTrims;out[7]=audio->ultraShortAfterTrim;
    out[8]=audio->ultraLastShortAge;out[9]=audio->ultraLastShortMargin;return 0;
}
API int __cdecl chiaki_audio_lan3_stats(uint64_t *out,int count){
    if(!audio||!out||count!=7||!audio->lan3)return -1;
    out[0]=audio->lan3Outstanding;out[1]=audio->lan3Total;out[2]=audio->lan3TotalSum;out[3]=audio->lan3TotalN;
    out[4]=audio->lan3TotalPeak;out[5]=audio->lan3CursorFallback;out[6]=audio->voiceLimit*audio->blockFrames;return 0;
}

// Explicitly separate from streaming; no PS5, decoder, swapchain or Present.
// Reuses the production shader creation and EASU/sharpen dispatch paths.
// Standalone GPU color test. Uses synthetic R16/R16G16 plane textures,
// not a real P010 decoder surface. No swapchain, HDMI, EASU or sharpening.
static int hdrColorTest(unsigned char *out,int capacity){
    std::ostringstream report;report.setf(std::ios::fixed);report.precision(3);
    report<<"HDR color self-test: synthetic 10-bit plane samples, BT.2020 NCL\nNo decoder/HDMI/EASU/sharpening; R10G10B10A2 GPU readback.\n";
    constexpr UINT w=1032,h=2;
    for(int opt:{0,12,140}){
        Backend b(0,w,h,false,2,0,1,5,opt);
        D3D_FEATURE_LEVEL levels[]={D3D_FEATURE_LEVEL_11_1,D3D_FEATURE_LEVEL_11_0};
        HRESULT hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT|D3D11_CREATE_DEVICE_VIDEO_SUPPORT,levels,2,D3D11_SDK_VERSION,b.device.GetAddressOf(),nullptr,b.context.GetAddressOf());
        if(SUCCEEDED(hr))hr=b.initShaders();
        Backend::PostSurface finalImage,work;
        if(SUCCEEDED(hr))hr=b.ensureSurface(finalImage,w,h,DXGI_FORMAT_R10G10B10A2_UNORM);
        if(SUCCEEDED(hr))hr=b.ensureSurface(work,w,h);
        report<<"Opt "<<opt<<" ("<<(b.lutAvailable?(b.fastRcasUsed?"Fast PQ LUT":"PQ LUT"):"math")<<")\n";
        if(FAILED(hr)){report<<"  unavailable 0x"<<std::hex<<(unsigned)hr<<std::dec<<"\n";continue;}
        if((opt&8)&&(!b.lutAvailable||((opt&128)&&!b.fastRcasUsed))){report<<"  requested shader unavailable; skip (no false PASS)\n";continue;}
        auto ctx=b.context.Get();auto sam=b.sampler.Get();
        ctx->IASetInputLayout(nullptr);ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx->VSSetShader(b.vs.Get(),nullptr,0);ctx->PSSetSamplers(0,1,&sam);
        D3D11_TEXTURE2D_DESC sd={};sd.Width=w;sd.Height=h;sd.MipLevels=1;sd.ArraySize=1;sd.Format=DXGI_FORMAT_R10G10B10A2_UNORM;sd.SampleDesc.Count=1;sd.Usage=D3D11_USAGE_STAGING;sd.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Texture2D> staging;hr=b.device->CreateTexture2D(&sd,nullptr,staging.GetAddressOf());
        if(FAILED(hr)){report<<"  staging unavailable 0x"<<std::hex<<(unsigned)hr<<std::dec<<"\n";continue;}
        auto capture=[&](std::vector<uint32_t>& pixels)->HRESULT{
            ctx->CopyResource(staging.Get(),finalImage.tex.Get());ctx->Flush();
            D3D11_MAPPED_SUBRESOURCE m={};HRESULT r;auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(3);
            do{r=ctx->Map(staging.Get(),0,D3D11_MAP_READ,D3D11_MAP_FLAG_DO_NOT_WAIT,&m);if(r!=DXGI_ERROR_WAS_STILL_DRAWING)break;std::this_thread::sleep_for(std::chrono::milliseconds(1));}while(std::chrono::steady_clock::now()<deadline);
            if(FAILED(r))return r;
            pixels.resize(w*h);for(UINT j=0;j<h;++j)memcpy(pixels.data()+j*w,(const uint8_t*)m.pData+j*m.RowPitch,w*sizeof(uint32_t));ctx->Unmap(staging.Get(),0);return S_OK;
        };
        auto plane=[&](DXGI_FORMAT fmt,const uint16_t* data,UINT pitch,ComPtr<ID3D11ShaderResourceView>& srv)->HRESULT{
            D3D11_TEXTURE2D_DESC d={};d.Width=w;d.Height=h;d.MipLevels=1;d.ArraySize=1;d.Format=fmt;d.SampleDesc.Count=1;d.Usage=D3D11_USAGE_IMMUTABLE;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;
            D3D11_SUBRESOURCE_DATA init={};init.pSysMem=data;init.SysMemPitch=pitch;
            ComPtr<ID3D11Texture2D> tex;HRESULT r=b.device->CreateTexture2D(&d,&init,tex.GetAddressOf());if(FAILED(r))return r;
            D3D11_SHADER_RESOURCE_VIEW_DESC v={};v.Format=fmt;v.ViewDimension=D3D11_SRV_DIMENSION_TEXTURE2DARRAY;v.Texture2DArray.MipLevels=1;v.Texture2DArray.ArraySize=1;
            return b.device->CreateShaderResourceView(tex.Get(),&v,srv.GetAddressOf());
        };
        for(bool full:{false,true}){
            std::vector<uint16_t> ys(w*h),uvs(w*h*2);std::vector<int> expected(w*h*3);
            const double rgb[8][3]={{1,0,0},{0,1,0},{0,0,1},{1,1,0},{0,1,1},{1,0,1},{.75,.25,.5},{.2,.5,.8}};
            auto code=[](double x){return int(std::lround(std::min(1023.0,std::max(0.0,x))));};
            auto quant=[](double x){return int(std::lround(std::min(1.0,std::max(0.0,x))*1023));};
            for(UINT i=0;i<w*h;++i){UINT x=i%w;int y=int(x),u=512,v=512;
                if(x>=1024){auto c=rgb[x-1024];double Y=.2627*c[0]+.6780*c[1]+.0593*c[2];
                    y=code((full?0.:64.)+Y*(full?1023.:876.));u=code(512.+(c[2]-Y)/1.8814*(full?1023.:896.));v=code(512.+(c[0]-Y)/1.4746*(full?1023.:896.));}
                ys[i]=uint16_t(y<<6);uvs[2*i]=uint16_t(u<<6);uvs[2*i+1]=uint16_t(v<<6);
                double Y=(y-(full?0.:64.))/(full?1023.:876.);double R=Y+1.4746*(v-512)/(full?1023.:896.);double B=Y+1.8814*(u-512)/(full?1023.:896.);double G=(Y-.2627*R-.0593*B)/.6780;
                expected[3*i]=quant(R);expected[3*i+1]=quant(G);expected[3*i+2]=quant(B);
            }
            ComPtr<ID3D11ShaderResourceView> y,uv;hr=plane(DXGI_FORMAT_R16_UNORM,ys.data(),w*2,y);
            if(SUCCEEDED(hr))hr=plane(DXGI_FORMAT_R16G16_UNORM,uvs.data(),w*4,uv);
            report<<"  "<<(full?"Full":"Limited")<<" range\n";
            if(FAILED(hr)){report<<"    plane creation failed 0x"<<std::hex<<(unsigned)hr<<std::dec<<"\n";continue;}
            float cb[8];Backend::colorConstants(cb,1.f,1.f,true,full,.2627f,.0593f);
            auto drawPlanes=[&](ID3D11PixelShader* shader,ID3D11RenderTargetView* rt){
                ctx->UpdateSubresource(b.constants.Get(),0,nullptr,cb,0,0);auto c=b.constants.Get();
                D3D11_VIEWPORT vp={0,0,float(w),float(h),0,1};ctx->RSSetViewports(1,&vp);ctx->OMSetRenderTargets(1,&rt,nullptr);ctx->PSSetShader(shader,nullptr,0);
                ID3D11ShaderResourceView* views[]={y.Get(),uv.Get(),b.lutAvailable?b.pqLut.Get():nullptr};ctx->PSSetShaderResources(0,3,views);ctx->PSSetConstantBuffers(0,1,&c);ctx->Draw(3,0);
                ID3D11ShaderResourceView* nil[2]={};ctx->PSSetShaderResources(0,2,nil);ctx->OMSetRenderTargets(0,nullptr,nullptr);
            };
            auto compare=[&](const char* title,const std::vector<uint32_t>& pix){
                unsigned peak=0,nearBlack=0,bright=0,over1=0,over4=0;double sq=0;
                for(UINT i=0;i<w*h;++i)for(unsigned k=0;k<3;++k){int target=expected[i*3+k];int actual=int((pix[i]>>(10*k))&1023);unsigned d=unsigned(std::abs(actual-target));peak=std::max(peak,d);sq+=double(d)*d;if(d>1)++over1;if(d>4)++over4;if(i%w<1024&&target<=128)nearBlack=std::max(nearBlack,d);if(i%w<1024&&target>=769)bright=std::max(bright,d);}
                report<<"    "<<title<<": max "<<peak<<" / RMS "<<std::sqrt(sq/expected.size())<<" code; >1 "<<over1<<" >4 "<<over4<<"\n      near-black max "<<nearBlack<<" / high-code max "<<bright<<"\n";
            };
            drawPlanes(b.ps.Get(),finalImage.rtv.Get());std::vector<uint32_t> pix;
            hr=capture(pix);if(FAILED(hr)){report<<"    direct readback failed 0x"<<std::hex<<(unsigned)hr<<std::dec<<"\n";continue;}compare("Direct YUV->PQ",pix);
            drawPlanes(b.lutAvailable?b.hdrLutPS.Get():b.hdrWorkPS.Get(),work.rtv.Get());
            // Reuse the actual output shader, explicitly bypass RCAS to isolate HDR math.
            float p[24]={};b.fillPost(p,work,w,h,1.f,1.f,false);p[4]=0.f;
            ctx->UpdateSubresource(b.postConstants.Get(),0,nullptr,p,0,0);auto rt=finalImage.rtv.Get();auto c=b.postConstants.Get();auto sr=work.srv.Get();
            ctx->OMSetRenderTargets(1,&rt,nullptr);ctx->PSSetShader(b.rcasPS.Get(),nullptr,0);ctx->PSSetShaderResources(0,1,&sr);ctx->PSSetConstantBuffers(0,1,&c);ctx->Draw(3,0);ID3D11ShaderResourceView* nil=nullptr;ctx->PSSetShaderResources(0,1,&nil);ctx->OMSetRenderTargets(0,nullptr,nullptr);
            hr=capture(pix);if(FAILED(hr)){report<<"    roundtrip readback failed 0x"<<std::hex<<(unsigned)hr<<std::dec<<"\n";continue;}compare("PQ->RGBA16F work->PQ",pix);
            if(!full){report<<"    Neutral PQ anchors (nits: expected/actual RGB R code)";
                for(double n:{0.,0.1,1.,10.,100.,203.,1000.,4000.,10000.}){int ycode=code(64.+876.*Backend::oetf(n/10000.));report<<" "<<n<<":"<<expected[ycode*3]<<"/"<<(pix[ycode]&1023);}
                report<<"\n";}
        }
    }
    auto s=report.str();if(s.size()>=(size_t)capacity)return -2;memcpy(out,s.c_str(),s.size()+1);return 0;
}

API int __cdecl chiaki_gpu_benchmark(int effect,unsigned char *out,int capacity){
    if(!out||capacity<2||(effect!=1&&effect!=3&&effect!=4)||gpu)return -1;
    try{
        if(effect==4)return hdrColorTest(out,capacity);
        std::ostringstream report;report.setf(std::ios::fixed);report.precision(2);
        report<<"1080p -> 4K HDR work RGB; "<<(effect==1?"RCAS":"CAS")<<" 0.5\nOffscreen EASU + sharpen/PQ only; no YUV, decode, HDMI or Present.\n";
        const int modes[]={12,76,140,204};
        for(int opt:modes){
            Backend b(0,3840,2160,false,2,true,effect,5,opt);
            D3D_FEATURE_LEVEL levels[]={D3D_FEATURE_LEVEL_11_1,D3D_FEATURE_LEVEL_11_0};
            HRESULT hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT|D3D11_CREATE_DEVICE_VIDEO_SUPPORT,levels,2,D3D11_SDK_VERSION,b.device.GetAddressOf(),nullptr,b.context.GetAddressOf());
            if(SUCCEEDED(hr))hr=b.initShaders();
            if(SUCCEEDED(hr))hr=b.ensureSurface(b.sourceRGB,1920,1080);
            if(SUCCEEDED(hr))hr=b.prepareScaled(3840,2160);
            Backend::PostSurface finalImage;
            if(SUCCEEDED(hr))hr=b.ensureSurface(finalImage,3840,2160,DXGI_FORMAT_R10G10B10A2_UNORM);
            ComPtr<ID3D11PixelShader> pattern;
            if(SUCCEEDED(hr))hr=b.device->CreatePixelShader(gpu_bench,sizeof(gpu_bench),nullptr,pattern.GetAddressOf());
            if(FAILED(hr)){report<<"Opt "<<opt<<": unavailable 0x"<<std::hex<<(unsigned)hr<<std::dec<<"\n";continue;}
            auto ctx=b.context.Get();auto rt=b.sourceRGB.rtv.Get();auto sam=b.sampler.Get();
            ctx->IASetInputLayout(nullptr);ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);ctx->VSSetShader(b.vs.Get(),nullptr,0);ctx->PSSetSamplers(0,1,&sam);
            D3D11_VIEWPORT vp={0,0,1920.f,1080.f,0,1};ctx->RSSetViewports(1,&vp);ctx->OMSetRenderTargets(1,&rt,nullptr);ctx->PSSetShader(pattern.Get(),nullptr,0);ctx->Draw(3,0);ctx->OMSetRenderTargets(0,nullptr,nullptr);
            bool failed=false;std::vector<double> samples;std::vector<double> easuSamples;
            // Batches of ten, bounded waiting only in offline benchmark (not on live render thread).
            for(int batch=-1;batch<10;++batch){
                ComPtr<ID3D11Query> dj;ComPtr<ID3D11Query> marks[10][3];D3D11_QUERY_DESC q={D3D11_QUERY_TIMESTAMP_DISJOINT,0};
                hr=b.device->CreateQuery(&q,dj.GetAddressOf());q.Query=D3D11_QUERY_TIMESTAMP;
                for(int i=0;i<10&&SUCCEEDED(hr);++i)for(int j=0;j<3&&SUCCEEDED(hr);++j)hr=b.device->CreateQuery(&q,marks[i][j].GetAddressOf());
                if(FAILED(hr)){failed=true;break;}
                ctx->Begin(dj.Get());
                for(int i=0;i<10;++i){ctx->End(marks[i][0].Get());
                    if(b.scaledRGB.uav)b.computePass(b.sourceRGB,b.scaledRGB);
                    else b.postPass(b.halfEasu?b.easuHalfPS.Get():b.easuPS.Get(),b.sourceRGB,b.scaledRGB.rtv.Get(),3840,2160,1.f,0.f);
                    ctx->End(marks[i][1].Get());
                    auto sh=effect==3?b.casPS.Get():(b.halfRcas?b.rcasHalfPS.Get():b.rcasPS.Get());b.postPass(sh,b.scaledRGB,finalImage.rtv.Get(),3840,2160,1.f,1.f);ctx->End(marks[i][2].Get());
                }
                ctx->End(dj.Get());ctx->Flush();
                auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(4);
                auto read=[&](ID3D11Query *query,void *p,UINT n){HRESULT r;do{r=ctx->GetData(query,p,n,D3D11_ASYNC_GETDATA_DONOTFLUSH);if(r!=S_FALSE)return r;std::this_thread::sleep_for(std::chrono::milliseconds(1));}while(std::chrono::steady_clock::now()<deadline);return E_FAIL;};
                D3D11_QUERY_DATA_TIMESTAMP_DISJOINT d={};hr=read(dj.Get(),&d,sizeof(d));if(FAILED(hr)){failed=true;break;}
                if(d.Disjoint||!d.Frequency||batch<0)continue;
                for(int i=0;i<10;++i){UINT64 t[3]={};bool ok=true;for(int j=0;j<3;++j)if(FAILED(read(marks[i][j].Get(),&t[j],sizeof(UINT64)))){ok=false;break;}
                    if(ok&&t[0]<=t[1]&&t[1]<=t[2]){samples.push_back((t[2]-t[0])*1000.0/d.Frequency);easuSamples.push_back((t[1]-t[0])*1000.0/d.Frequency);}else{failed=true;break;}}
                if(failed)break;
            }
            report<<"Opt "<<opt<<" "<<(b.scaledRGB.uav?(b.computeUsed==5?"CS shared tile":b.computeUsed==3?"CS fixed2x 64":b.computeUsed==4?"CS fixed2x 256":b.computeHalf?"CS min16":"CS FP32"):(b.halfEasu?"PS min16":"PS FP32"))<<" / "<<(b.scaledRGB.format==DXGI_FORMAT_R10G10B10A2_UNORM?"RGB10A2":"RGBA16F")<<" / "<<(b.lutAvailable?"LUT":"math")<<" / "<<(effect==3?"CAS FP32":b.fastRcasUsed?"RCAS fast PQ":b.halfRcas?"RCAS min16":"RCAS FP32")<<"\n";
            if(samples.empty()){report<<"  No valid GPU timing\n";continue;}
            double sum=0,es=0;for(double v:samples)sum+=v;for(double v:easuSamples)es+=v;std::sort(samples.begin(),samples.end());
            auto pct=[&](double p){return samples[(size_t)std::ceil(samples.size()*p)-1];};
            report<<"  Avg "<<sum/samples.size()<<" | EASU "<<es/samples.size()<<" | P95 "<<pct(.95)<<" | P99 "<<pct(.99)<<" | Max "<<samples.back()<<" ms (n="<<samples.size()<<")"<<(failed?" partial":"")<<"\n";

            if(opt>=64&&effect==1){
                // Same-device, same input; compare reference vs selected output.
                // Only benchmark uses CPU readback. No extra work on live frames.
                D3D11_TEXTURE2D_DESC sd={};sd.Width=320;sd.Height=64;sd.MipLevels=1;sd.ArraySize=1;sd.Format=DXGI_FORMAT_R10G10B10A2_UNORM;sd.SampleDesc.Count=1;sd.Usage=D3D11_USAGE_STAGING;sd.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
                ComPtr<ID3D11Texture2D> stage;HRESULT cr=b.device->CreateTexture2D(&sd,nullptr,stage.GetAddressOf());
                auto capture=[&](std::vector<uint32_t>& pixels)->bool{
                    const UINT xs[5]={0,3776,0,3776,1888},ys[5]={0,0,2096,2096,1048};
                    for(UINT k=0;k<5;k++){D3D11_BOX box={xs[k],ys[k],0,xs[k]+64,ys[k]+64,1};ctx->CopySubresourceRegion(stage.Get(),0,k*64,0,0,finalImage.tex.Get(),0,&box);}
                    ctx->Flush();D3D11_MAPPED_SUBRESOURCE m={};auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(3);HRESULT r;
                    do{r=ctx->Map(stage.Get(),0,D3D11_MAP_READ,D3D11_MAP_FLAG_DO_NOT_WAIT,&m);if(r==DXGI_ERROR_WAS_STILL_DRAWING)std::this_thread::sleep_for(std::chrono::milliseconds(1));else break;}while(std::chrono::steady_clock::now()<deadline);
                    if(FAILED(r))return false;pixels.resize(320*64);for(UINT y=0;y<64;y++)memcpy(pixels.data()+y*320,(const uint8_t*)m.pData+y*m.RowPitch,320*sizeof(uint32_t));ctx->Unmap(stage.Get(),0);return true;
                };
                std::vector<uint32_t> tested,reference;
                bool actual=b.scaledRGB.uav&&b.computeUsed!=0&&(!(opt&64)||b.computeUsed==5)&&(!(opt&128)||b.fastRcasUsed)&&b.lutAvailable;
                if(actual&&SUCCEEDED(cr)&&capture(tested)){
                    auto savedCS=b.fixedCS;b.fixedCS.Reset();b.computePass(b.sourceRGB,b.scaledRGB);
                    ComPtr<ID3D11PixelShader> ref;cr=b.device->CreatePixelShader(gpu_rcas_lut,sizeof(gpu_rcas_lut),nullptr,ref.GetAddressOf());
                    if(SUCCEEDED(cr)){b.postPass(ref.Get(),b.scaledRGB,finalImage.rtv.Get(),3840,2160,1.f,1.f);if(capture(reference)){
                        unsigned maxDelta=0,changed=0;double squared=0;for(size_t k=0;k<tested.size();k++)for(unsigned shift:{0u,10u,20u}){int d=int((tested[k]>>shift)&1023)-int((reference[k]>>shift)&1023);unsigned ad=unsigned(std::abs(d));maxDelta=std::max(maxDelta,ad);if(ad)++changed;squared+=double(d)*d;}
                        report<<"  Sampled PQ RGB vs Opt12: max "<<maxDelta<<" code | RMS "<<std::sqrt(squared/(tested.size()*3))<<" | changed "<<changed<<"/"<<tested.size()*3<<" | "<<(maxDelta<=1?"PASS (<=1 code)":"CHECK quality")<<"\n";
                    }else report<<"  Quality readback unavailable\n";}else report<<"  Reference shader unavailable\n";
                    b.fixedCS=savedCS;
                }else report<<"  Quality check skipped (fallback or readback unavailable)\n";
            }
        }
        std::string s=report.str();if(s.size()>=(size_t)capacity)return -2;memcpy(out,s.c_str(),s.size()+1);return 0;
    }catch(...){return -3;}
}
'''
shader = 'struct VOut { float4 pos:SV_POSITION; float2 uv:TEXCOORD0; };\nVOut vsMain(uint id:SV_VertexID){VOut v;float2 uv=float2((id<<1)&2,id&2);v.pos=float4(uv*float2(2,-2)+float2(-1,1),0,1);v.uv=uv;return v;}\nTexture2DArray<float> yTex:register(t0);\nTexture2DArray<float2> uvTex:register(t1);\nSamplerState samp:register(s0);\ncbuffer Params:register(b0){float2 scale;float yOffset;float yScale;float cScale;float kr;float kb;float center;};\nfloat3 yuvRGB(VOut v){float3 coord=float3(v.uv*scale,0);float y=(yTex.Sample(samp,coord)-yOffset)*yScale;float2 c=(uvTex.Sample(samp,coord)-center)*cScale;float r=y+2*(1-kr)*c.y;float b=y+2*(1-kb)*c.x;float g=(y-kr*r-kb*b)/(1-kr-kb);return saturate(float3(r,g,b));}\n\nfloat4 psMain(VOut v):SV_TARGET{return float4(yuvRGB(v),1);}\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat4 psHdrWork(VOut v):SV_TARGET{\n    float3 l=fromPQ(yuvRGB(v))*100.0;\n    return float4(sqrt(l/(1.0+max(l.r,max(l.g,l.b)))),1);\n}\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(samp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat4 psHdrWorkLut(VOut v):SV_TARGET{\n    float3 l=lutFromPQ(yuvRGB(v))*100.0;\n    return float4(sqrt(l/(1.0+max(l.r,max(l.g,l.b)))),1);\n}\n// Synthetic bounded perceptual HDR work-space input, not a displayed HDR test chart.\nfloat4 psBench(VOut v):SV_TARGET{\n    float2 q=saturate(v.uv);\n    float checker=(float)(((uint)(q.x*240)^(uint)(q.y*135))&1u);\n    float bars=step(0.5,frac(q.x*23.0+q.y*13.0));\n    return float4(saturate(float3(q.x*.88+checker*.1,q.y*.85+bars*.1,0.08+0.82*abs(q.x-q.y))),1);\n}\n'
cmake = '\nif(MSVC AND CMAKE_SYSTEM_NAME STREQUAL "WindowsStore")\n  add_library(chiaki_uwp_gpu SHARED uwp_gpu.cpp)\n  target_compile_features(chiaki_uwp_gpu PRIVATE cxx_std_17)\n  target_compile_definitions(chiaki_uwp_gpu PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)\n  set(_ffroot "$ENV{VCPKG_INSTALLATION_ROOT}/installed/x64-uwp")\n  find_path(CHIAKI_GPU_AV_INCLUDE libavcodec/avcodec.h PATHS "${_ffroot}/include" NO_DEFAULT_PATH REQUIRED)\n  find_library(CHIAKI_GPU_AVCODEC NAMES avcodec PATHS "${_ffroot}/lib" NO_DEFAULT_PATH REQUIRED)\n  find_library(CHIAKI_GPU_AVUTIL NAMES avutil PATHS "${_ffroot}/lib" NO_DEFAULT_PATH REQUIRED)\n  target_include_directories(chiaki_uwp_gpu PRIVATE "${CHIAKI_GPU_AV_INCLUDE}")\n  target_link_libraries(chiaki_uwp_gpu PRIVATE chiaki_uwp_probe "${CHIAKI_GPU_AVCODEC}" "${CHIAKI_GPU_AVUTIL}" d3d11 dxgi dxguid xaudio2)\nendif()\n\nif(MSVC AND CMAKE_SYSTEM_NAME STREQUAL "WindowsStore")\n  add_library(chiaki_uwp_d3d12_probe SHARED uwp_d3d12_probe.cpp)\n  target_compile_features(chiaki_uwp_d3d12_probe PRIVATE cxx_std_17)\n  target_compile_definitions(chiaki_uwp_d3d12_probe PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)\n  target_include_directories(chiaki_uwp_d3d12_probe PRIVATE "${CHIAKI_GPU_AV_INCLUDE}")\n  target_link_libraries(chiaki_uwp_d3d12_probe PRIVATE "${CHIAKI_GPU_AVCODEC}" "${CHIAKI_GPU_AVUTIL}" d3d11 d3d12 dxgi dxguid)\n  add_dependencies(chiaki_uwp_gpu chiaki_uwp_d3d12_probe)\nendif()\n'

from pathlib import Path
import os, subprocess
root=Path('upstream/lib')
(root/'uwp_gpu.cpp').write_text(gpu,encoding='utf-8')
(root/'gpu.hlsl').write_text(shader,encoding='utf-8')
sdk=Path(os.environ['ProgramFiles(x86)'])/'Windows Kits/10/bin'
fxcs=sorted((p for p in sdk.glob('*/x64/fxc.exe') if p.parent.parent.name[0].isdigit()),key=lambda p:tuple(map(int,p.parent.parent.name.split('.'))))
assert fxcs,'Windows SDK fxc.exe missing'
for entry,profile,header in [('vsMain','vs_5_0','gpu_vs'),('psMain','ps_5_0','gpu_ps'),('psHdrWork','ps_5_0','gpu_hdrwork')]:
    subprocess.run([str(fxcs[-1]),'/nologo','/T',profile,'/E',entry,'/Fh',str(root/(header+'.h')),'/Vn',header,str(root/'gpu.hlsl')],check=True)
    assert (root/(header+'.h')).is_file()
easu = '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nAF4 FsrEasuRF(AF2 p){return sourceImage.GatherRed(linearClamp,p);}\nAF4 FsrEasuGF(AF2 p){return sourceImage.GatherGreen(linearClamp,p);}\nAF4 FsrEasuBF(AF2 p){return sourceImage.GatherBlue(linearClamp,p);}\nfloat4 main(VOut v):SV_TARGET{\n    if(all(inSize==outSize))return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c0=easu0,c1=easu1,c2=easu2,c3=easu3;\n    AF3 rgb;FsrEasuF(rgb,AU2(v.pos.xy),c0,c1,c2,c3);return float4(finishWork(rgb),1);\n}\n'
rcas = '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0));}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c);return float4(finishWork(rgb),1);\n}\n'
cas = '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\nAF3 CasLoad(ASU2 p){\n    float3 c=saturate(sourceImage.Load(int3(clampPixel(p),0)).rgb);\n    if(inputSpace>1.5)return fromPQ(c);\n    if(inputSpace>0.5)return workToLinear(c);\n    return pow(c,2.2);\n}\nvoid CasInput(inout AF1 r,inout AF1 g,inout AF1 b){}\n#include "ffx_cas.h"\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0){\n        float3 c=sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb;\n        return float4(inputSpace>0.5&&inputSpace<1.5?toPQ(workToLinear(c)):saturate(c),1);\n    }\n    AU4 c0,c1;CasSetup(c0,c1,strength,inSize.x,inSize.y,outSize.x,outSize.y);\n    AF3 rgb;CasFilter(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c0,c1,true);return float4(outputPQ>0.5?toPQ(rgb):pow(saturate(rgb),1.0/2.2),1);\n}\n'

# Fetch the two exact release tags, not the moving default branch. Keep notices with the package.
import urllib.request, hashlib, time
notice=[]
for repo,folder,files in [('FidelityFX-FSR','ffx-fsr',['ffx_a.h','ffx_fsr1.h']),('FidelityFX-CAS','ffx-cas',['ffx_a.h','ffx_cas.h'])]:
    dest=root/folder;dest.mkdir(exist_ok=True)
    for name in files:
        url=f'https://raw.githubusercontent.com/GPUOpen-Effects/{repo}/v1.0.2/{folder}/{name}'
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url,timeout=60) as response: data=response.read()
                break
            except Exception:
                if attempt==2:raise
                time.sleep(2**attempt)
        assert b'Permission is hereby granted' in data and len(data)>10000,url
        (dest/name).write_bytes(data)
        notice.append(url+'\nSHA256: '+hashlib.sha256(data).hexdigest()+'\n'+ '\n'.join(data.decode('utf-8-sig').splitlines()[:40]))
        print(url,hashlib.sha256(data).hexdigest())
Path('logs/fidelityfx-notices.txt').write_text('\n\n'.join(notice),encoding='utf-8')
for folder,code,header in [('ffx-fsr',easu,'gpu_easu'),('ffx-fsr',rcas,'gpu_rcas'),('ffx-cas',cas,'gpu_cas')]:
    src=root/folder/(header+'.hlsl');src.write_text(code,encoding='utf-8')
    subprocess.run([str(fxcs[-1]),'/nologo','/T','ps_5_0','/E','main','/I',str(root/folder),'/Fh',str(root/(header+'.h')),'/Vn',header,str(src)],check=True)
    assert (root/(header+'.h')).is_file()

shaders6={'gpu_f6': '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nstatic const uint4 c0x=asuint(float4(.5,.5,-.25,-.25));\nstatic const uint4 c1x=asuint(float4(1.0/1920,1.0/1080,1.0/1920,-1.0/1080));\nstatic const uint4 c2x=asuint(float4(-1.0/1920,2.0/1080,1.0/1920,2.0/1080));\nstatic const uint4 c3x=asuint(float4(0,4.0/1080,0,0));\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nAF4 FsrEasuRF(AF2 p){return sourceImage.GatherRed(linearClamp,p);}\nAF4 FsrEasuGF(AF2 p){return sourceImage.GatherGreen(linearClamp,p);}\nAF4 FsrEasuBF(AF2 p){return sourceImage.GatherBlue(linearClamp,p);}\n\nRWTexture2D<float4> destImage:register(u0);\nfloat3 upscale(uint2 p){\n\n    AF3 rgb; FsrEasuF(rgb,AU2(p),c0x,c1x,c2x,c3x); return rgb;\n}\nvoid writePixel(uint2 p){if(all(p<uint2(outSize)))destImage[p]=float4(saturate(upscale(p)),1);}\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n', 'gpu_fr6': '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0));}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\nfloat4 main(VOut v):SV_TARGET{\n AU4 c; FsrRcasCon(c,0.0);\n AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c);\n return float4(saturate(rgb),1);\n}\n', 'gpu_k6': '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2DArray<float> yPlane6:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\ncbuffer Video6:register(b1){float2 chromaShift;float yOff6;float yGain6;float uvGain6;float kr6;float kb6;float mid6;};\nstatic const uint4 c0x=asuint(float4(.5,.5,-.25,-.25));\nstatic const uint4 c1x=asuint(float4(1.0/1920,1.0/1080,1.0/1920,-1.0/1080));\nstatic const uint4 c2x=asuint(float4(-1.0/1920,2.0/1080,1.0/1920,2.0/1080));\nstatic const uint4 c3x=asuint(float4(0,4.0/1080,0,0));\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nfloat load6(int2 p){return (yPlane6.Load(int4(clamp(p,int2(0,0),int2(1919,1079)),0,0))-yOff6)*yGain6;}\nAF4 FsrEasuRF(AF2 p){\n int2 q=int2(floor(p*float2(1920,1080)-0.5));\n return float4(load6(q+int2(0,1)),load6(q+int2(1,1)),load6(q+int2(1,0)),load6(q));\n}\nAF4 FsrEasuGF(AF2 p){return FsrEasuRF(p);}\nAF4 FsrEasuBF(AF2 p){return FsrEasuRF(p);}\nfloat main(VOut v):SV_TARGET{\n AF3 rgb; FsrEasuF(rgb,AU2(v.pos.xy),c0x,c1x,c2x,c3x);return saturate(rgb.r);\n}\n', 'gpu_kr6': '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0)).xxxx;}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\ncbuffer Video6:register(b1){float2 chromaShift;float yOff6;float yGain6;float uvGain6;float kr6;float kb6;float mid6;};\n\nstatic const float weights6[48]={-0.0000000000,0.0000000000,1.0000000000,0.0000000000,-0.0000000000,0.0000000000,0.0204562592,-0.0849938953,0.9726466050,0.1206501819,-0.0305978023,0.0018386514,0.0301122854,-0.1332746355,0.8927707741,0.2710105683,-0.0679972630,0.0073782709,0.0304584338,-0.1479962933,0.7680063196,0.4398197847,-0.1059618432,0.0156735984,0.0244565217,-0.1358695652,0.6114130435,0.6114130435,-0.1358695652,0.0244565217,0.0156735984,-0.1059618432,0.4398197847,0.7680063196,-0.1479962933,0.0304584338,0.0073782709,-0.0679972630,0.2710105683,0.8927707741,-0.1332746355,0.0301122854,0.0018386514,-0.0305978023,0.1206501819,0.9726466050,-0.0849938953,0.0204562592};\n\nTexture2D<float2> rowTex7:register(t1);\nfloat2 chroma6(float2 xy){\n float v=xy.y*0.25-0.5+chromaShift.y;\n int startY=int(floor(v))-2;\n int offsetY=int(round(frac(v)*8.0))*6;\n float2 sumUV=0;\n [unroll] for(int j=0;j<6;j++){\n   int y=clamp(startY+j,0,539);\n   sumUV+=rowTex7.Load(int3(int(xy.x),y,0))*weights6[offsetY+j];\n }\n return (sumUV-mid6)*uvGain6;\n}\nfloat4 main(VOut v):SV_TARGET{\n AU4 c; FsrRcasCon(c,0.0);\n AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c);\n float y=saturate(rgb.r); float2 uv=chroma6(v.pos.xy);\n float red=y+2*(1-kr6)*uv.y, blue=y+2*(1-kb6)*uv.x;\n return float4(saturate(float3(red,(y-kr6*red-kb6*blue)/(1-kr6-kb6),blue)),1);\n}\n', 'gpu_kh7': 'cbuffer Video6:register(b1){float2 chromaShift;float yOff6;float yGain6;float uvGain6;float kr6;float kb6;float mid6;};\n\nTexture2DArray<float2> uvPlane6:register(t1);\nstatic const float weights6[48]={-0.0000000000,0.0000000000,1.0000000000,0.0000000000,-0.0000000000,0.0000000000,0.0204562592,-0.0849938953,0.9726466050,0.1206501819,-0.0305978023,0.0018386514,0.0301122854,-0.1332746355,0.8927707741,0.2710105683,-0.0679972630,0.0073782709,0.0304584338,-0.1479962933,0.7680063196,0.4398197847,-0.1059618432,0.0156735984,0.0244565217,-0.1358695652,0.6114130435,0.6114130435,-0.1358695652,0.0244565217,0.0156735984,-0.1059618432,0.4398197847,0.7680063196,-0.1479962933,0.0304584338,0.0073782709,-0.0679972630,0.2710105683,0.8927707741,-0.1332746355,0.0301122854,0.0018386514,-0.0305978023,0.1206501819,0.9726466050,-0.0849938953,0.0204562592};\n\nfloat2 main(float4 pixel:SV_POSITION):SV_TARGET{\n float u=pixel.x*0.25-0.5+chromaShift.x;\n int startX=int(floor(u))-2;\n int offsetX=int(round(frac(u)*8.0))*6;\n float2 sumUV=0;\n [unroll] for(int i=0;i<6;i++){\n   int x=clamp(startX+i,0,959);\n   sumUV+=uvPlane6.Load(int4(x,int(pixel.y),0,0))*weights6[offsetX+i];\n }\n return sumUV;\n}\n', 'gpu_mr7': '\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0)).xxxx;}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\ncbuffer Video6:register(b1){float2 chromaShift;float yOff6;float yGain6;float uvGain6;float kr6;float kb6;float mid6;};\n\n\nTexture2DArray<float2> uvPlane6:register(t1);\nfloat2 chroma6(float2 xy){\n uint width7,height7,layers7;\n uvPlane6.GetDimensions(width7,height7,layers7);\n float2 texel=clamp(xy*0.25+chromaShift,float2(0.5,0.5),float2(959.5,539.5));\n float2 uv=uvPlane6.SampleLevel(linearClamp,float3(texel/float2(width7,height7),0),0);\n return (uv-mid6)*uvGain6;\n}\nfloat4 main(VOut v):SV_TARGET{\n AU4 c; FsrRcasCon(c,0.0);\n AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c);\n float y=saturate(rgb.r); float2 uv=chroma6(v.pos.xy);\n float red=y+2*(1-kr6)*uv.y, blue=y+2*(1-kb6)*uv.x;\n return float4(saturate(float3(red,(y-kr6*red-kb6*blue)/(1-kr6-kb6),blue)),1);\n}\n'}
for header,code in shaders6.items():
    folder=root/'ffx-fsr'
    src=folder/(header+'.hlsl')
    src.write_text(code,encoding='utf-8')
    subprocess.run([str(fxcs[-1]),'/nologo','/T','cs_5_0' if header=='gpu_f6' else 'ps_5_0','/E','main','/I',str(folder),'/Fh',str(root/(header+'.h')),'/Vn',header,str(src)],check=True)

easu_half='\n#define A_GPU 1\n#define A_HLSL 1\n#define A_HALF 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_H 1\n#include "ffx_fsr1.h"\nAH4 FsrEasuRH(AF2 p){return AH4(sourceImage.GatherRed(linearClamp,p));}\nAH4 FsrEasuGH(AF2 p){return AH4(sourceImage.GatherGreen(linearClamp,p));}\nAH4 FsrEasuBH(AF2 p){return AH4(sourceImage.GatherBlue(linearClamp,p));}\nfloat4 main(VOut v):SV_TARGET{\n    if(all(inSize==outSize))return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c0=easu0,c1=easu1,c2=easu2,c3=easu3;\n    AH3 rgb;FsrEasuH(rgb,AU2(v.pos.xy),c0,c1,c2,c3);return float4(finishWork(float3(rgb)),1);\n}\n'
rcas_half='\n#define A_GPU 1\n#define A_HLSL 1\n#define A_HALF 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_H 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAH4 FsrRcasLoadH(ASW2 p){return AH4(sourceImage.Load(int3(clampPixel(int2(p)),0)));}\nvoid FsrRcasInputH(inout AH1 r,inout AH1 g,inout AH1 b){}\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AH1 r,g,b; FsrRcasH(r,g,b,AU2(v.pos.xy),c);return float4(finishWork(float3(r,g,b)),1);\n}\n'
probe='\n#include <windows.h>\n#include <d3d11.h>\n#include <d3d12.h>\n#include <d3d12video.h>\n#include <dxgi1_5.h>\n#include <wrl/client.h>\n#include <cstdio>\n#include <cstring>\n#include <sstream>\n#include <initializer_list>\nextern "C" {\n#include <libavcodec/avcodec.h>\n#include <libavutil/hwcontext.h>\n}\nusing Microsoft::WRL::ComPtr;\nstatic void status(std::ostringstream &s,const char *name,HRESULT hr){char b[32];sprintf_s(b,"0x%08lX",(unsigned long)hr);s<<name<<": "<<b<<"\\n";}\nstatic const char *yes(bool b){return b?"yes":"no";}\nstatic void video(std::ostringstream &s, ID3D12VideoDevice *v,const char *name,GUID profile,DXGI_FORMAT format,UINT bitrate){\n    D3D12_FEATURE_DATA_VIDEO_DECODE_SUPPORT q={};q.NodeIndex=0;q.Configuration.DecodeProfile=profile;\n    q.Configuration.BitstreamEncryption=D3D12_BITSTREAM_ENCRYPTION_TYPE_NONE;\n    q.Configuration.InterlaceType=D3D12_VIDEO_FRAME_CODED_INTERLACE_TYPE_NONE;\n    q.Width=1920;q.Height=1080;q.DecodeFormat=format;q.FrameRate={60,1};q.BitRate=bitrate;\n    HRESULT hr=v->CheckFeatureSupport(D3D12_FEATURE_VIDEO_DECODE_SUPPORT,&q,sizeof(q));\n    s<<name<<" "<<bitrate/1000000<<"M: ";\n    if(FAILED(hr)){status(s,"query",hr);return;}\n    s<<yes((q.SupportFlags&D3D12_VIDEO_DECODE_SUPPORT_FLAG_SUPPORTED)!=0)<<" tier "<<(unsigned)q.DecodeTier<<" flags "<<(unsigned)q.ConfigurationFlags<<"\\n";\n}\nstatic void share(std::ostringstream &s,ID3D11Device *d11,ID3D12Device *d12,DXGI_FORMAT format,const char *name){\n    D3D11_TEXTURE2D_DESC td={};td.Width=1920;td.Height=1080;td.MipLevels=1;td.ArraySize=1;td.Format=format;td.SampleDesc.Count=1;td.Usage=D3D11_USAGE_DEFAULT;td.BindFlags=D3D11_BIND_SHADER_RESOURCE;td.MiscFlags=D3D11_RESOURCE_MISC_SHARED_NTHANDLE|D3D11_RESOURCE_MISC_SHARED;\n    ComPtr<ID3D11Texture2D> tex;HRESULT hr=d11->CreateTexture2D(&td,nullptr,tex.GetAddressOf());\n    if(FAILED(hr)){status(s,name,hr);return;}\n    ComPtr<IDXGIResource1> resource;hr=tex.As(&resource);if(FAILED(hr)){status(s,name,hr);return;}\n    HANDLE handle=nullptr;hr=resource->CreateSharedHandle(nullptr,DXGI_SHARED_RESOURCE_READ|DXGI_SHARED_RESOURCE_WRITE,nullptr,&handle);\n    if(FAILED(hr)){status(s,name,hr);return;}\n    ComPtr<ID3D12Resource> dst;hr=d12->OpenSharedHandle(handle,IID_PPV_ARGS(dst.GetAddressOf()));CloseHandle(handle);status(s,name,hr);\n}\nextern "C" __declspec(dllexport) int __cdecl chiaki_d3d12_probe(unsigned char *out,int capacity){\n    if(!out||capacity<2)return -1;\n    try {\n        std::ostringstream s;\n        ComPtr<ID3D11Device> d11;ComPtr<IDXGIDevice> dx;ComPtr<IDXGIAdapter> adapter;\n        HRESULT hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr,0,D3D11_SDK_VERSION,d11.GetAddressOf(),nullptr,nullptr);status(s,"D3D11 device",hr);\n        if(SUCCEEDED(hr)){\n            D3D11_FEATURE_DATA_SHADER_MIN_PRECISION_SUPPORT p={};hr=d11->CheckFeatureSupport(D3D11_FEATURE_SHADER_MIN_PRECISION_SUPPORT,&p,sizeof(p));\n            if(SUCCEEDED(hr))s<<"D3D11 pixel min16: "<<yes((p.PixelShaderMinPrecision&D3D11_SHADER_MIN_PRECISION_16_BIT)!=0)<<"\\n";else status(s,"D3D11 min16 query",hr);\n            if(SUCCEEDED(d11.As(&dx)))dx->GetAdapter(adapter.GetAddressOf());\n        }\n        ComPtr<ID3D12Device> dev;hr=D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(dev.GetAddressOf()));status(s,"D3D12 device",hr);\n        if(SUCCEEDED(hr)){\n            unsigned model=0;for(unsigned m: {0x64u,0x63u,0x62u,0x61u,0x60u,0x51u}){D3D12_FEATURE_DATA_SHADER_MODEL sm={static_cast<D3D_SHADER_MODEL>(m)};if(SUCCEEDED(dev->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm)))){model=(unsigned)sm.HighestShaderModel;break;}}\n            if(model)s<<"Shader model: "<<(model>>4)<<"."<<(model&15)<<" (query up to 6.4)\\n";else s<<"Shader model query unavailable\\n";\n            D3D12_FEATURE_DATA_D3D12_OPTIONS4 o4={};hr=dev->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS4,&o4,sizeof(o4));if(SUCCEEDED(hr))s<<"Native FP16: "<<yes(o4.Native16BitShaderOpsSupported)<<"\\n";else status(s,"Native FP16 query",hr);\n            D3D12_FEATURE_DATA_D3D12_OPTIONS1 o1={};hr=dev->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1,&o1,sizeof(o1));if(SUCCEEDED(hr))s<<"Wave ops: "<<yes(o1.WaveOps)<<" lanes "<<o1.WaveLaneCountMin<<"-"<<o1.WaveLaneCountMax<<"\\n";else status(s,"Wave query",hr);\n            D3D12_FEATURE_DATA_FORMAT_SUPPORT f={};f.Format=DXGI_FORMAT_R10G10B10A2_UNORM;hr=dev->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT,&f,sizeof(f));if(SUCCEEDED(hr))s<<"RGB10A2 typed UAV store: "<<yes((f.Support2&D3D12_FORMAT_SUPPORT2_UAV_TYPED_STORE)!=0)<<"\\n";else status(s,"RGB10A2 query",hr);\n            ComPtr<ID3D12VideoDevice> v;hr=dev.As(&v);status(s,"D3D12 VideoDevice",hr);\n            if(SUCCEEDED(hr)){\n                // Published D3D12 HEVC profile GUIDs; avoid SDK-specific extern GUID linkage.\n                const GUID hevcMain={0x5b11d51b,0x2f4c,0x4452,{0xbc,0xc3,0x09,0xf2,0xa1,0x16,0x0c,0xc0}};\n                const GUID hevcMain10={0x107af0e0,0xef1a,0x4d19,{0xab,0xa8,0x67,0xa1,0x63,0x07,0x3d,0x13}};\n                video(s,v.Get(),"HEVC Main NV12",hevcMain,DXGI_FORMAT_NV12,20000000);\n                video(s,v.Get(),"HEVC Main10 P010",hevcMain10,DXGI_FORMAT_P010,20000000);\n                video(s,v.Get(),"HEVC Main10 P010",hevcMain10,DXGI_FORMAT_P010,100000000);\n            }\n            D3D12_COMMAND_QUEUE_DESC q={};q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;ComPtr<ID3D12CommandQueue> queue;hr=dev->CreateCommandQueue(&q,IID_PPV_ARGS(queue.GetAddressOf()));status(s,"D3D12 graphics queue",hr);\n            if(SUCCEEDED(hr)&&adapter){ComPtr<IDXGIFactory2> factory;hr=adapter->GetParent(IID_PPV_ARGS(factory.GetAddressOf()));\n                if(SUCCEEDED(hr)){DXGI_SWAP_CHAIN_DESC1 d={};d.Width=3840;d.Height=2160;d.Format=DXGI_FORMAT_R10G10B10A2_UNORM;d.SampleDesc.Count=1;d.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;d.BufferCount=2;d.Scaling=DXGI_SCALING_STRETCH;d.SwapEffect=DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;d.AlphaMode=DXGI_ALPHA_MODE_IGNORE;\n                    ComPtr<IDXGISwapChain1> sc;hr=factory->CreateSwapChainForComposition(queue.Get(),&d,nullptr,sc.GetAddressOf());status(s,"D3D12 4K 10-bit swapchain (unattached)",hr);\n                    if(SUCCEEDED(hr)){ComPtr<IDXGISwapChain3> sc3;if(SUCCEEDED(sc.As(&sc3))){UINT support=0;hr=sc3->CheckColorSpaceSupport(DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020,&support);if(SUCCEEDED(hr))s<<"PQ/P2020 present flag (current HDMI mode): "<<yes((support&DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_PRESENT)!=0)<<"\\n";else status(s,"PQ support query",hr);}}\n                }else status(s,"DXGI factory",hr);\n            }\n            if(d11&&adapter){share(s,d11.Get(),dev.Get(),DXGI_FORMAT_R8G8B8A8_UNORM,"D3D11->12 RGBA8 test share");share(s,d11.Get(),dev.Get(),DXGI_FORMAT_P010,"D3D11->12 P010 test share");}\n        }\n        const AVCodec *dec=avcodec_find_decoder(AV_CODEC_ID_HEVC);bool ff=false;\n        if(dec)for(int i=0;;++i){const AVCodecHWConfig *cfg=avcodec_get_hw_config(dec,i);if(!cfg)break;const char *name=av_hwdevice_get_type_name(cfg->device_type);if(name&&strcmp(name,"d3d12va")==0)ff=true;}\n        s<<"Packaged FFmpeg HEVC D3D12VA config: "<<yes(ff)<<"\\n";\n        s<<"Capability checks only; no D3D12 decode, shader or display timing performed.";\n        std::string str=s.str();if(str.size()>=(size_t)capacity)return -2;memcpy(out,str.c_str(),str.size()+1);return 0;\n    }catch(...){return -3;}\n}\n'

# FXC minimum-precision paths are optional. If one fails, build the known FP32 path and report fallback.
for code,header,reference,macro in [(easu_half,'gpu_easu_half','gpu_easu','GPU_EASU_HALF_COMPILED'),(rcas_half,'gpu_rcas_half','gpu_rcas','GPU_RCAS_HALF_COMPILED')]:
    folder=root/'ffx-fsr';src=folder/(header+'.hlsl');src.write_text(code,encoding='utf-8');dest=root/(header+'.h')
    result=subprocess.run([str(fxcs[-1]),'/nologo','/T','ps_5_0','/E','main','/I',str(folder),'/Fh',str(dest),'/Vn',header,str(src)])
    if result.returncode or not dest.is_file():
        print('Optional min16 shader unavailable, FP32 fallback:',header,flush=True)
        dest.write_text('#define '+header+' '+reference+'\n#define '+macro+' 0\n',encoding='utf-8')
    else:
        with dest.open('a',encoding='utf-8') as f:f.write('\n#define '+macro+' 1\n')
(root/'uwp_d3d12_probe.cpp').write_text(probe,encoding='utf-8')

easu_lut='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(linearClamp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat3 fromPQ(float3 v){return lutFromPQ(v);}\nfloat3 toPQ(float3 v){return lutToPQ(v);}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nAF4 FsrEasuRF(AF2 p){return sourceImage.GatherRed(linearClamp,p);}\nAF4 FsrEasuGF(AF2 p){return sourceImage.GatherGreen(linearClamp,p);}\nAF4 FsrEasuBF(AF2 p){return sourceImage.GatherBlue(linearClamp,p);}\nfloat4 main(VOut v):SV_TARGET{\n    if(all(inSize==outSize))return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c0=easu0,c1=easu1,c2=easu2,c3=easu3;\n    AF3 rgb;FsrEasuF(rgb,AU2(v.pos.xy),c0,c1,c2,c3);return float4(finishWork(rgb),1);\n}\n'
easu_half_lut='\n#define A_GPU 1\n#define A_HLSL 1\n#define A_HALF 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(linearClamp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat3 fromPQ(float3 v){return lutFromPQ(v);}\nfloat3 toPQ(float3 v){return lutToPQ(v);}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_H 1\n#include "ffx_fsr1.h"\nAH4 FsrEasuRH(AF2 p){return AH4(sourceImage.GatherRed(linearClamp,p));}\nAH4 FsrEasuGH(AF2 p){return AH4(sourceImage.GatherGreen(linearClamp,p));}\nAH4 FsrEasuBH(AF2 p){return AH4(sourceImage.GatherBlue(linearClamp,p));}\nfloat4 main(VOut v):SV_TARGET{\n    if(all(inSize==outSize))return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c0=easu0,c1=easu1,c2=easu2,c3=easu3;\n    AH3 rgb;FsrEasuH(rgb,AU2(v.pos.xy),c0,c1,c2,c3);return float4(finishWork(float3(rgb)),1);\n}\n'
rcas_lut='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(linearClamp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat3 fromPQ(float3 v){return lutFromPQ(v);}\nfloat3 toPQ(float3 v){return lutToPQ(v);}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0));}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c);return float4(finishWork(rgb),1);\n}\n'
rcas_half_lut='\n#define A_GPU 1\n#define A_HLSL 1\n#define A_HALF 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(linearClamp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat3 fromPQ(float3 v){return lutFromPQ(v);}\nfloat3 toPQ(float3 v){return lutToPQ(v);}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_H 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAH4 FsrRcasLoadH(ASW2 p){return AH4(sourceImage.Load(int3(clampPixel(int2(p)),0)));}\nvoid FsrRcasInputH(inout AH1 r,inout AH1 g,inout AH1 b){}\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AH1 r,g,b; FsrRcasH(r,g,b,AU2(v.pos.xy),c);return float4(finishWork(float3(r,g,b)),1);\n}\n'
cas_lut='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(linearClamp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat3 fromPQ(float3 v){return lutFromPQ(v);}\nfloat3 toPQ(float3 v){return lutToPQ(v);}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\nAF3 CasLoad(ASU2 p){\n    float3 c=saturate(sourceImage.Load(int3(clampPixel(p),0)).rgb);\n    if(inputSpace>1.5)return fromPQ(c);\n    if(inputSpace>0.5)return workToLinear(c);\n    return pow(c,2.2);\n}\nvoid CasInput(inout AF1 r,inout AF1 g,inout AF1 b){}\n#include "ffx_cas.h"\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0){\n        float3 c=sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb;\n        return float4(inputSpace>0.5&&inputSpace<1.5?toPQ(workToLinear(c)):saturate(c),1);\n    }\n    AU4 c0,c1;CasSetup(c0,c1,strength,inSize.x,inSize.y,outSize.x,outSize.y);\n    AF3 rgb;CasFilter(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c0,c1,true);return float4(outputPQ>0.5?toPQ(rgb):pow(saturate(rgb),1.0/2.2),1);\n}\n'
easu_cs='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nAF4 FsrEasuRF(AF2 p){return sourceImage.GatherRed(linearClamp,p);}\nAF4 FsrEasuGF(AF2 p){return sourceImage.GatherGreen(linearClamp,p);}\nAF4 FsrEasuBF(AF2 p){return sourceImage.GatherBlue(linearClamp,p);}\n\nRWTexture2D<float4> destImage:register(u0);\nfloat3 upscale(uint2 p){\n    if(all(inSize==outSize))return sourceImage.Load(int3(clampPixel(int2(p)),0)).rgb;\n    AF3 rgb; FsrEasuF(rgb,AU2(p),easu0,easu1,easu2,easu3); return rgb;\n}\nvoid writePixel(uint2 p){if(all(p<uint2(outSize)))destImage[p]=float4(saturate(upscale(p)),1);}\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n'
easu_cs_half='\n#define A_GPU 1\n#define A_HLSL 1\n#define A_HALF 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_H 1\n#include "ffx_fsr1.h"\nAH4 FsrEasuRH(AF2 p){return AH4(sourceImage.GatherRed(linearClamp,p));}\nAH4 FsrEasuGH(AF2 p){return AH4(sourceImage.GatherGreen(linearClamp,p));}\nAH4 FsrEasuBH(AF2 p){return AH4(sourceImage.GatherBlue(linearClamp,p));}\n\nRWTexture2D<float4> destImage:register(u0);\nfloat3 upscale(uint2 p){\n    if(all(inSize==outSize))return sourceImage.Load(int3(clampPixel(int2(p)),0)).rgb;\n    AH3 rgb; FsrEasuH(rgb,AU2(p),easu0,easu1,easu2,easu3); return float3(rgb);\n}\nvoid writePixel(uint2 p){if(all(p<uint2(outSize)))destImage[p]=float4(saturate(upscale(p)),1);}\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n'

# Optional compute shader compilation: if FXC rejects a variant, keep reference PS path.
for code,header,reference,macro in [(easu_cs,'gpu_easu_cs','gpu_easu','GPU_EASU_CS_COMPILED'),(easu_cs_half,'gpu_easu_cs_half','gpu_easu','GPU_EASU_CS_HALF_COMPILED')]:
    folder=root/'ffx-fsr';src=folder/(header+'.hlsl');src.write_text(code,encoding='utf-8');dest=root/(header+'.h')
    result=subprocess.run([str(fxcs[-1]),'/nologo','/T','cs_5_0','/E','main','/I',str(folder),'/Fh',str(dest),'/Vn',header,str(src)])
    if result.returncode or not dest.is_file():
        print('Optional compute shader unavailable:',header,flush=True)
        dest.write_text('#define '+header+' '+reference+'\n#define '+macro+' 0\n',encoding='utf-8')
    else:
        with dest.open('a',encoding='utf-8') as f:f.write('\n#define '+macro+' 1\n')
easu_fixed64='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nAF4 FsrEasuRF(AF2 p){return sourceImage.GatherRed(linearClamp,p);}\nAF4 FsrEasuGF(AF2 p){return sourceImage.GatherGreen(linearClamp,p);}\nAF4 FsrEasuBF(AF2 p){return sourceImage.GatherBlue(linearClamp,p);}\n\nRWTexture2D<float4> destImage:register(u0);\n\nfloat3 upscale(uint2 p){\n    AF3 rgb;\n    FsrEasuF(rgb,AU2(p),asuint(float4(.5,.5,-.25,-.25)),\n        asuint(float4(1.0/1920.0,1.0/1080.0,1.0/1920.0,-1.0/1080.0)),\n        asuint(float4(-1.0/1920.0,2.0/1080.0,1.0/1920.0,2.0/1080.0)),\n        asuint(float4(0,4.0/1080.0,0,0)));\n    return rgb;\n}\nvoid writePixel(uint2 p){destImage[p]=float4(saturate(upscale(p)),1);}\n\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n'
easu_fixed256='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\nAF4 FsrEasuRF(AF2 p){return sourceImage.GatherRed(linearClamp,p);}\nAF4 FsrEasuGF(AF2 p){return sourceImage.GatherGreen(linearClamp,p);}\nAF4 FsrEasuBF(AF2 p){return sourceImage.GatherBlue(linearClamp,p);}\n\nRWTexture2D<float4> destImage:register(u0);\n\nfloat3 upscale(uint2 p){\n    AF3 rgb;\n    FsrEasuF(rgb,AU2(p),asuint(float4(.5,.5,-.25,-.25)),\n        asuint(float4(1.0/1920.0,1.0/1080.0,1.0/1920.0,-1.0/1080.0)),\n        asuint(float4(-1.0/1920.0,2.0/1080.0,1.0/1920.0,2.0/1080.0)),\n        asuint(float4(0,4.0/1080.0,0,0)));\n    return rgb;\n}\nvoid writePixel(uint2 p){destImage[p]=float4(saturate(upscale(p)),1);}\n\n[numthreads(16,16,1)]\nvoid main(uint3 p:SV_DispatchThreadID){writePixel(p.xy);}\n'

# Optional fixed-scale compute shader variants. A failed variant never replaces baseline CS.
for code,header in [(easu_fixed64,'gpu_easu_fixed64'),(easu_fixed256,'gpu_easu_fixed256')]:
    folder=root/'ffx-fsr';src=folder/(header+'.hlsl');src.write_text(code,encoding='utf-8');dest=root/(header+'.h');macro=header.upper()+'_COMPILED'
    if dest.exists():dest.unlink()
    result=subprocess.run([str(fxcs[-1]),'/nologo','/T','cs_5_0','/E','main','/O3','/I',str(folder),'/Fh',str(dest),'/Vn',header,str(src)])
    if result.returncode or not dest.is_file():
        print('Optional fixed-scale shader unavailable:',header,flush=True)
        dest.write_text('#define '+header+' gpu_easu_cs\n#define '+macro+' 0\n',encoding='utf-8')
    else:
        with dest.open('a',encoding='utf-8') as f:f.write('\n#define '+macro+' 1\n')

easu_shared='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_EASU_F 1\n#include "ffx_fsr1.h"\ngroupshared float4 cachedTile[256];\nstatic int2 tileOrigin;\n// Texture Gather order is bottom-left, bottom-right, top-right, top-left.\nint2 localGather(float2 p){return int2(floor(p*float2(1920.0,1080.0)-0.5))-tileOrigin;}\nfloat4 cacheAt(int2 p){p=clamp(p,int2(0,0),int2(15,15));return cachedTile[p.y*16+p.x];}\nAF4 FsrEasuRF(AF2 p){int2 q=localGather(p);return float4(cacheAt(q+int2(0,1)).r,cacheAt(q+int2(1,1)).r,cacheAt(q+int2(1,0)).r,cacheAt(q).r);}\nAF4 FsrEasuGF(AF2 p){int2 q=localGather(p);return float4(cacheAt(q+int2(0,1)).g,cacheAt(q+int2(1,1)).g,cacheAt(q+int2(1,0)).g,cacheAt(q).g);}\nAF4 FsrEasuBF(AF2 p){int2 q=localGather(p);return float4(cacheAt(q+int2(0,1)).b,cacheAt(q+int2(1,1)).b,cacheAt(q+int2(1,0)).b,cacheAt(q).b);}\n\nRWTexture2D<float4> destImage:register(u0);\n\nfloat3 upscale(uint2 p){\n    AF3 rgb;\n    FsrEasuF(rgb,AU2(p),asuint(float4(.5,.5,-.25,-.25)),\n        asuint(float4(1.0/1920.0,1.0/1080.0,1.0/1920.0,-1.0/1080.0)),\n        asuint(float4(-1.0/1920.0,2.0/1080.0,1.0/1920.0,2.0/1080.0)),\n        asuint(float4(0,4.0/1080.0,0,0)));\n    return rgb;\n}\nvoid writePixel(uint2 p){destImage[p]=float4(saturate(upscale(p)),1);}\n\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    tileOrigin=int2(group.xy*8u)-3;\n    [unroll] for(uint i=0;i<4;i++){\n        uint idx=localIndex+i*64u;\n        int2 pos=tileOrigin+int2(idx%16u,idx/16u);\n        cachedTile[idx]=sourceImage.Load(int3(clamp(pos,int2(0,0),int2(1919,1079)),0));\n    }\n    GroupMemoryBarrierWithGroupSync();\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n'
rcas_fast='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\n\nTexture2D<float> pqLut:register(t2);\nfloat pqLookup(float v,float row){return pqLut.SampleLevel(linearClamp,float2((saturate(v)*8191.0+0.5)/8192.0,row),0);}\nfloat3 lutFromPQ(float3 v){return float3(pqLookup(v.r,0.25),pqLookup(v.g,0.25),pqLookup(v.b,0.25));}\nfloat3 lutToPQ(float3 v){float3 q=sqrt(sqrt(saturate(v)));return float3(pqLookup(q.r,0.75),pqLookup(q.g,0.75),pqLookup(q.b,0.75));}\n\nfloat3 fromPQ(float3 v){return lutFromPQ(v);}\nfloat3 toPQ(float3 v){return lutToPQ(v);}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g);t*=t;\n    float p=peakRGB(t);\n    // Equivalent to the reference ceiling branch for p in [0,1].\n    return saturate(t/max(100.0*(1.0-p),p));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0));}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\nfloat4 main(VOut v):SV_TARGET{\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(v.pos.xy)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(v.pos.xy),c);return float4(finishWork(rgb),1);\n}\n'

# Optional shaders; reference path is never replaced by a compile failure.
for code,header,profile,fallback in [(easu_shared,'gpu_easu_shared','cs_5_0','gpu_easu_cs'),(rcas_fast,'gpu_rcas_fast','ps_5_0','gpu_rcas_lut')]:
    folder=root/'ffx-fsr';src=folder/(header+'.hlsl');src.write_text(code,encoding='utf-8');dest=root/(header+'.h');macro=header.upper()+'_COMPILED'
    if dest.exists():dest.unlink()
    result=subprocess.run([str(fxcs[-1]),'/nologo','/T',profile,'/E','main','/O3','/I',str(folder),'/Fh',str(dest),'/Vn',header,str(src)])
    if result.returncode or not dest.is_file():
        print('Optional shader unavailable:',header,flush=True)
        dest.write_text('#define '+header+' '+fallback+'\n#define '+macro+' 0\n',encoding='utf-8')
    else:
        with dest.open('a',encoding='utf-8') as f:f.write('\n#define '+macro+' 1\n')

# Compile LUT-only variants independently so exact-math shaders retain their old code.
for folder,code,header,reference in [('ffx-fsr',easu_lut,'gpu_easu_lut','gpu_easu'),('ffx-fsr',easu_half_lut,'gpu_easu_half_lut','gpu_easu_half'),('ffx-fsr',rcas_lut,'gpu_rcas_lut','gpu_rcas'),('ffx-fsr',rcas_half_lut,'gpu_rcas_half_lut','gpu_rcas_half'),('ffx-cas',cas_lut,'gpu_cas_lut','gpu_cas')]:
    src=root/folder/(header+'.hlsl');src.write_text(code,encoding='utf-8');dest=root/(header+'.h');macro=header.upper()+'_COMPILED'
    result=subprocess.run([str(fxcs[-1]),'/nologo','/T','ps_5_0','/E','main','/I',str(root/folder),'/Fh',str(dest),'/Vn',header,str(src)])
    if result.returncode or not dest.is_file():
        print('Optional LUT shader unavailable:',header,flush=True)
        dest.write_text('#define '+header+' '+reference+'\n#define '+macro+' 0\n',encoding='utf-8')
    else:
        with dest.open('a',encoding='utf-8') as f:f.write('\n#define '+macro+' 1\n')
# Offscreen benchmark input shader. The reference HDR PS remains available.
for entry,header in [('psHdrWorkLut','gpu_hdr_lut'),('psBench','gpu_bench')]:
    dest=root/(header+'.h')
    result=subprocess.run([str(fxcs[-1]),'/nologo','/T','ps_5_0','/E',entry,'/Fh',str(dest),'/Vn',header,str(root/'gpu.hlsl')])
    if result.returncode or not dest.is_file():
        if entry=='psBench':raise RuntimeError('Benchmark pattern shader compile failed')
        dest.write_text('#define gpu_hdr_lut gpu_hdrwork\n#define GPU_HDR_LUT_COMPILED 0\n',encoding='utf-8')
    elif entry=='psHdrWorkLut':
        with dest.open('a',encoding='utf-8') as f:f.write('\n#define GPU_HDR_LUT_COMPILED 1\n')

rcas12='\n#define A_GPU 1\n#define A_HLSL 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_F 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAF4 FsrRcasLoadF(ASU2 p){return sourceImage.Load(int3(clampPixel(p),0));}\nvoid FsrRcasInputF(inout AF1 r,inout AF1 g,inout AF1 b){}\nfloat4 sharpen(uint2 pixel){\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(pixel)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AF3 rgb; FsrRcasF(rgb.r,rgb.g,rgb.b,AU2(pixel),c);return float4(finishWork(rgb),1);\n}\n\nRWTexture2D<float4> destImage:register(u0);\nvoid writePixel(uint2 p){if(all(p<uint2(outSize)))destImage[p]=saturate(sharpen(p));}\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n'
rcas12_half='\n#define A_GPU 1\n#define A_HLSL 1\n#define A_HALF 1\n#include "ffx_a.h"\nTexture2D<float4> sourceImage:register(t0);\nSamplerState linearClamp:register(s0);\ncbuffer PostParams:register(b0){float2 inSize;float2 outSize;float strength;float inputSpace;float outputPQ;float reserved;uint4 easu0;uint4 easu1;uint4 easu2;uint4 easu3;};\nstruct VOut {float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};\nint2 clampPixel(int2 p){return clamp(p,int2(0,0),int2(inSize)-1);}\n\nfloat3 fromPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),1.0/m2);\n    return pow(max(p-c1,0.0)/max(c2-c3*p,1e-6),1.0/m1);\n}\nfloat3 toPQ(float3 v){\n    const float m1=2610.0/16384.0,m2=2523.0/32.0,c1=3424.0/4096.0,c2=2413.0/128.0,c3=2392.0/128.0;\n    float3 p=pow(saturate(v),m1);\n    return pow((c1+c2*p)/(1.0+c3*p),m2);\n}\nfloat peakRGB(float3 v){return max(v.r,max(v.g,v.b));}\nfloat3 hdrToWork(float3 pq){float3 l=fromPQ(pq)*100.0;return sqrt(l/(1.0+peakRGB(l)));}\nfloat3 workToLinear(float3 g){\n    float3 t=saturate(g)*saturate(g);\n    float p=peakRGB(t);\n    const float ceiling=100.0/101.0;\n    if(p>ceiling)t*=ceiling/p;\n    return saturate(t/(100.0*max(1.0-peakRGB(t),1.0/101.0)));\n}\nfloat3 finishWork(float3 c){return outputPQ>0.5?toPQ(workToLinear(c)):saturate(c);}\n\n\n#define FSR_RCAS_H 1\n#define FSR_RCAS_DENOISE 1\n#include "ffx_fsr1.h"\nAH4 FsrRcasLoadH(ASW2 p){return AH4(sourceImage.Load(int3(clampPixel(int2(p)),0)));}\nvoid FsrRcasInputH(inout AH1 r,inout AH1 g,inout AH1 b){}\nfloat4 sharpen(uint2 pixel){\n    if(strength<=0)return float4(finishWork(sourceImage.Load(int3(clampPixel(int2(pixel)),0)).rgb),1);\n    AU4 c; FsrRcasCon(c,2.0*(1.0-strength));\n    AH1 r,g,b; FsrRcasH(r,g,b,AU2(pixel),c);return float4(finishWork(float3(r,g,b)),1);\n}\n\nRWTexture2D<float4> destImage:register(u0);\nvoid writePixel(uint2 p){if(all(p<uint2(outSize)))destImage[p]=saturate(sharpen(p));}\n[numthreads(64,1,1)]\nvoid main(uint localIndex:SV_GroupIndex,uint3 group:SV_GroupID){\n    uint2 p=ARmp8x8(localIndex)+group.xy*16u;\n    writePixel(p);writePixel(p+uint2(8,0));writePixel(p+uint2(0,8));writePixel(p+uint2(8,8));\n}\n'
pattern12='\nRWTexture2D<float4> destImage:register(u0);\n[numthreads(16,16,1)]\nvoid main(uint3 p:SV_DispatchThreadID){\n    if(p.x>=1920||p.y>=1080)return;\n    float2 q=(float2(p.xy)+.5)/float2(1920,1080);\n    float checker=(float)(((uint)(q.x*240)^(uint)(q.y*135))&1u);\n    float bars=step(0.5,frac(q.x*23.0+q.y*13.0));\n    destImage[p.xy]=float4(saturate(float3(q.x*.88+checker*.1,q.y*.85+bars*.1,0.08+0.82*abs(q.x-q.y))),1);\n}\n'
bench12_cpp='#include <algorithm>\n#include <vector>\n#include <chrono>\n#include <thread>\n#include <cmath>\n#include <stdexcept>\n#include "gpu12_shaders.h"\nnamespace bench12 {\nstruct Failure{HRESULT hr;const char* where;};\nstatic void ck(HRESULT hr,const char* where){if(FAILED(hr))throw Failure{hr,where};}\nstatic D3D12_HEAP_PROPERTIES heap(D3D12_HEAP_TYPE type){D3D12_HEAP_PROPERTIES h={};h.Type=type;h.CreationNodeMask=h.VisibleNodeMask=1;return h;}\nstatic D3D12_RESOURCE_DESC desc(UINT w,UINT h,DXGI_FORMAT f){D3D12_RESOURCE_DESC d={};d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;d.Width=w;d.Height=h;d.DepthOrArraySize=1;d.MipLevels=1;d.Format=f;d.SampleDesc.Count=1;d.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN;d.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;return d;}\nstatic bool fmt(ID3D12Device* d,DXGI_FORMAT f){D3D12_FEATURE_DATA_FORMAT_SUPPORT q={};q.Format=f;return SUCCEEDED(d->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT,&q,sizeof(q)))&&(q.Support1&D3D12_FORMAT_SUPPORT1_SHADER_SAMPLE)&&(q.Support2&D3D12_FORMAT_SUPPORT2_UAV_TYPED_STORE);}\nstatic void transition(ID3D12GraphicsCommandList* l,ID3D12Resource* r,D3D12_RESOURCE_STATES a,D3D12_RESOURCE_STATES b){D3D12_RESOURCE_BARRIER t={};t.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;t.Transition.pResource=r;t.Transition.StateBefore=a;t.Transition.StateAfter=b;t.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;l->ResourceBarrier(1,&t);}\nstatic void uav(ID3D12GraphicsCommandList* l,ID3D12Resource* r){D3D12_RESOURCE_BARRIER t={};t.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;t.UAV.pResource=r;l->ResourceBarrier(1,&t);}\nstruct Runner{\n    ComPtr<ID3D12Device> d;ComPtr<ID3D12CommandQueue> q;ComPtr<ID3D12CommandAllocator> a;ComPtr<ID3D12GraphicsCommandList> l;ComPtr<ID3D12Fence> fence;ComPtr<ID3D12RootSignature> root;UINT64 tick=0,freq=0;\n    Runner(IDXGIAdapter* adapter){\n        ck(D3D12CreateDevice(adapter,D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(d.GetAddressOf())),"device");\n        D3D12_COMMAND_QUEUE_DESC qc={};qc.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;ck(d->CreateCommandQueue(&qc,IID_PPV_ARGS(q.GetAddressOf())),"direct queue");ck(q->GetTimestampFrequency(&freq),"timestamp frequency");if(!freq)throw Failure{E_FAIL,"zero frequency"};\n        ck(d->CreateCommandAllocator(qc.Type,IID_PPV_ARGS(a.GetAddressOf())),"allocator");ck(d->CreateCommandList(0,qc.Type,a.Get(),nullptr,IID_PPV_ARGS(l.GetAddressOf())),"list");ck(l->Close(),"initial close");ck(d->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(fence.GetAddressOf())),"fence");\n        D3D12_DESCRIPTOR_RANGE ranges[2]={};ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;ranges[0].NumDescriptors=1;ranges[0].OffsetInDescriptorsFromTableStart=0;ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;ranges[1].NumDescriptors=1;ranges[1].OffsetInDescriptorsFromTableStart=1;\n        D3D12_ROOT_PARAMETER p[2]={};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[0].DescriptorTable.NumDescriptorRanges=2;p[0].DescriptorTable.pDescriptorRanges=ranges;p[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.Num32BitValues=24;p[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;\n        D3D12_STATIC_SAMPLER_DESC sm={};sm.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;sm.AddressU=sm.AddressV=sm.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;sm.MaxAnisotropy=1;sm.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;sm.MaxLOD=D3D12_FLOAT32_MAX;sm.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;\n        D3D12_ROOT_SIGNATURE_DESC rs={};rs.NumParameters=2;rs.pParameters=p;rs.NumStaticSamplers=1;rs.pStaticSamplers=&sm;ComPtr<ID3DBlob> blob,err;ck(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,blob.GetAddressOf(),err.GetAddressOf()),"serialize root");ck(d->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(root.GetAddressOf())),"root signature");\n    }\n    ComPtr<ID3D12PipelineState> pso(const unsigned char* code,size_t n){if(!n)throw Failure{E_NOTIMPL,"shader not compiled"};D3D12_COMPUTE_PIPELINE_STATE_DESC p={};p.pRootSignature=root.Get();p.CS={code,n};ComPtr<ID3D12PipelineState> r;ck(d->CreateComputePipelineState(&p,IID_PPV_ARGS(r.GetAddressOf())),"compute PSO");return r;}\n    ComPtr<ID3D12Resource> texture(UINT w,UINT h,DXGI_FORMAT f){auto hp=heap(D3D12_HEAP_TYPE_DEFAULT);auto td=desc(w,h,f);ComPtr<ID3D12Resource> r;ck(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&td,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,nullptr,IID_PPV_ARGS(r.GetAddressOf())),"texture");return r;}\n    void reset(){ck(a->Reset(),"allocator reset");ck(l->Reset(a.Get(),nullptr),"list reset");l->SetComputeRootSignature(root.Get());}\n    void submit(){ck(l->Close(),"close");ID3D12CommandList* lists[]={l.Get()};q->ExecuteCommandLists(1,lists);ck(q->Signal(fence.Get(),++tick),"signal");\n        auto start=std::chrono::steady_clock::now();while(fence->GetCompletedValue()<tick){ck(d->GetDeviceRemovedReason(),"device removed");std::this_thread::sleep_for(std::chrono::milliseconds(1));if(std::chrono::steady_clock::now()-start>std::chrono::seconds(10)){// Never reset or free in-flight resources on a merely slow GPU: wait for this bounded-size batch to retire.\n            ck(fence->SetEventOnCompletion(tick,nullptr),"retire batch");break;}}\n        ck(d->GetDeviceRemovedReason(),"device removed");}\n    void run(std::ostringstream& s,const char* label,const unsigned char* ec,size_t en,const unsigned char* rc,size_t rn,DXGI_FORMAT mid,DXGI_FORMAT finalFmt){\n        auto e=pso(ec,en),r=pso(rc,rn),pat=pso(g12_pattern,g12_pattern_size);\n        auto src=texture(1920,1080,DXGI_FORMAT_R16G16B16A16_FLOAT),scaled=texture(3840,2160,mid),dst=texture(3840,2160,finalFmt);\n        D3D12_DESCRIPTOR_HEAP_DESC hd={};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.NumDescriptors=6;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;ComPtr<ID3D12DescriptorHeap> dh;ck(d->CreateDescriptorHeap(&hd,IID_PPV_ARGS(dh.GetAddressOf())),"descriptor heap");UINT inc=d->GetDescriptorHandleIncrementSize(hd.Type);\n        auto cpu=[&](UINT i){auto h=dh->GetCPUDescriptorHandleForHeapStart();h.ptr+=SIZE_T(i)*inc;return h;};auto gpu=[&](UINT i){auto h=dh->GetGPUDescriptorHandleForHeapStart();h.ptr+=UINT64(i)*inc;return h;};\n        auto srv=[&](ID3D12Resource* v,DXGI_FORMAT f,UINT i){D3D12_SHADER_RESOURCE_VIEW_DESC sd={};sd.Format=f;sd.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;sd.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;sd.Texture2D.MipLevels=1;d->CreateShaderResourceView(v,&sd,cpu(i));};\n        auto uv=[&](ID3D12Resource* v,DXGI_FORMAT f,UINT i){D3D12_UNORDERED_ACCESS_VIEW_DESC ud={};ud.Format=f;ud.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;d->CreateUnorderedAccessView(v,nullptr,&ud,cpu(i));};\n        srv(src.Get(),DXGI_FORMAT_R16G16B16A16_FLOAT,0);uv(scaled.Get(),mid,1);srv(scaled.Get(),mid,2);uv(dst.Get(),finalFmt,3);srv(nullptr,DXGI_FORMAT_R16G16B16A16_FLOAT,4);uv(src.Get(),DXGI_FORMAT_R16G16B16A16_FLOAT,5);\n        auto bind=[&](ID3D12PipelineState* ps,UINT slot,const float* p){l->SetPipelineState(ps);l->SetComputeRootDescriptorTable(0,gpu(slot));l->SetComputeRoot32BitConstants(1,24,p,0);};auto tables=[&](){ID3D12DescriptorHeap* heaps[]={dh.Get()};l->SetDescriptorHeaps(1,heaps);};\n        float init[24]={1920,1080,1920,1080};reset();tables();bind(pat.Get(),4,init);l->Dispatch(120,68,1);transition(l.Get(),src.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);submit();\n        float ep[24]={1920,1080,3840,2160,.5f,1,0,0,.5f,.5f,-.25f,-.25f,1.f/1920,1.f/1080,1.f/1920,-1.f/1080,-1.f/1920,2.f/1080,1.f/1920,2.f/1080,0,4.f/1080,0,0};float rp[24]={3840,2160,3840,2160,.5f,1,1,0};\n        constexpr UINT N=10,Q=N*3;D3D12_QUERY_HEAP_DESC qd={};qd.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;qd.Count=Q;ComPtr<ID3D12QueryHeap> queries;ck(d->CreateQueryHeap(&qd,IID_PPV_ARGS(queries.GetAddressOf())),"query heap");\n        auto hp=heap(D3D12_HEAP_TYPE_READBACK);D3D12_RESOURCE_DESC bd={};bd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;bd.Width=Q*sizeof(UINT64);bd.Height=1;bd.DepthOrArraySize=1;bd.MipLevels=1;bd.SampleDesc.Count=1;bd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;ComPtr<ID3D12Resource> rb;ck(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&bd,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(rb.GetAddressOf())),"timestamp readback");\n        std::vector<double> times;double es=0,rs=0;\n        for(int batch=-1;batch<10;++batch){reset();tables();for(UINT i=0;i<N;++i){l->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,i*3);bind(e.Get(),0,ep);l->Dispatch(240,135,1);transition(l.Get(),scaled.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);l->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,i*3+1);bind(r.Get(),2,rp);l->Dispatch(240,135,1);uav(l.Get(),dst.Get());transition(l.Get(),scaled.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);l->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,i*3+2);}\n            l->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,Q,rb.Get(),0);submit();if(batch<0)continue;void* p=nullptr;D3D12_RANGE read={0,Q*sizeof(UINT64)};ck(rb->Map(0,&read,&p),"map timestamps");auto t=static_cast<const UINT64*>(p);for(UINT i=0;i<N;++i){auto x=t[3*i],y=t[3*i+1],z=t[3*i+2];if(x<=y&&y<=z&&z>x){double m=1000.0/double(freq);times.push_back((z-x)*m);es+=(y-x)*m;rs+=(z-y)*m;}}D3D12_RANGE written={0,0};rb->Unmap(0,&written);}\n        if(times.empty())throw Failure{E_FAIL,"no valid timings"};std::sort(times.begin(),times.end());double total=es+rs;auto pct=[&](double p){return times[(size_t)std::ceil(p*times.size())-1];};s<<label<<" / "<<(mid==DXGI_FORMAT_R10G10B10A2_UNORM?"RGB10A2":"RGBA16F")<<"\\n  Avg "<<total/times.size()<<" | EASU "<<es/times.size()<<" | RCAS/PQ "<<rs/times.size()<<" | P95 "<<pct(.95)<<" | P99 "<<pct(.99)<<" | Max "<<times.back()<<" ms n="<<times.size()<<"\\n";\n    }\n};\n}\nextern "C" __declspec(dllexport) int __cdecl chiaki_d3d12_benchmark(unsigned char* out,int capacity){\n    if(!out||capacity<2)return -1;std::ostringstream s;s.setf(std::ios::fixed);s.precision(2);\n    try{ComPtr<ID3D11Device> d11;ComPtr<IDXGIDevice> dx;ComPtr<IDXGIAdapter> adapter;bench12::ck(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,d11.GetAddressOf(),nullptr,nullptr),"D3D11 adapter");bench12::ck(d11.As(&dx),"DXGI device");bench12::ck(dx->GetAdapter(adapter.GetAddressOf()),"adapter");dx.Reset();d11.Reset();bench12::Runner b(adapter.Get());\n        bool packed=bench12::fmt(b.d.Get(),DXGI_FORMAT_R10G10B10A2_UNORM);bool rgba=bench12::fmt(b.d.Get(),DXGI_FORMAT_R16G16B16A16_FLOAT);if(!rgba)throw bench12::Failure{E_NOTIMPL,"RGBA16F UAV"};\n        D3D12_FEATURE_DATA_SHADER_MODEL sm={static_cast<D3D_SHADER_MODEL>(0x62)};bool dxil=SUCCEEDED(b.d->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm)))&&unsigned(sm.HighestShaderModel)>=0x62;\n        D3D12_FEATURE_DATA_D3D12_OPTIONS4 o={};bool half=dxil&&SUCCEEDED(b.d->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS4,&o,sizeof(o)))&&o.Native16BitShaderOpsSupported;\n        s<<"D3D12 direct queue | 1080p -> 4K | RCAS 0.5 | exact PQ\\nSynthetic HDR work RGB, no YUV/decode/Present.\\nFinal UAV: "<<(packed?"RGB10A2":"RGBA16F")<<" | SM6.2 "<<yes(dxil)<<" | native16 "<<yes(half)<<"\\n";\n        auto mode=[&](const char* name,const unsigned char* e,size_t en,const unsigned char* r,size_t rn,bool supported){if(!supported||!en||!rn){s<<name<<": unsupported/not compiled\\n";return;}for(auto f:{DXGI_FORMAT_R16G16B16A16_FLOAT,DXGI_FORMAT_R10G10B10A2_UNORM}){if(f==DXGI_FORMAT_R10G10B10A2_UNORM&&!packed)continue;try{b.run(s,name,e,en,r,rn,f,packed?DXGI_FORMAT_R10G10B10A2_UNORM:DXGI_FORMAT_R16G16B16A16_FLOAT);}catch(const bench12::Failure& x){s<<name<<" "<<x.where<<": 0x"<<std::hex<<(unsigned)x.hr<<std::dec<<"\\n";if(FAILED(b.d->GetDeviceRemovedReason()))throw;}}};\n        mode("DXBC FP32",g12_e32,g12_e32_size,g12_r32,g12_r32_size,true);mode("DXIL FP32",g12_e62,g12_e62_size,g12_r62,g12_r62_size,dxil);mode("DXIL native16",g12_e16,g12_e16_size,g12_r16,g12_r16_size,half);\n    }catch(const bench12::Failure& x){s<<"Stopped at "<<x.where<<": 0x"<<std::hex<<(unsigned)x.hr<<std::dec<<"\\n";}catch(...){s<<"Benchmark exception\\n";}\n    auto str=s.str();if(str.size()>=(size_t)capacity)return -2;memcpy(out,str.c_str(),str.size()+1);return 0;\n}\n'

# Compile on the Windows runner; no DXC runtime dependency on Xbox.
import shutil
from pathlib import Path
candidates=sorted((p for p in sdk.glob('*/x64/dxc.exe') if p.parent.parent.name[0].isdigit()),key=lambda p:tuple(map(int,p.parent.parent.name.split('.'))))
dxc=shutil.which('dxc') or (str(candidates[-1]) if candidates else None)
print('D3D12 benchmark DXC:',dxc or 'not installed (DXBC only)',flush=True)
headers=['#pragma once','#include <cstddef>']
for name,code,profile,half in [('g12_pattern',pattern12,'cs_5_0',False),('g12_e32',easu_cs,'cs_5_0',False),('g12_r32',rcas12,'cs_5_0',False),('g12_e62',easu_cs,'cs_6_2',False),('g12_r62',rcas12,'cs_6_2',False),('g12_e16',easu_cs_half,'cs_6_2',True),('g12_r16',rcas12_half,'cs_6_2',True)]:
    folder=root/'ffx-fsr';src=folder/(name+'.hlsl');src.write_text(code,encoding='utf-8');dest=folder/(name+'.bin');data=b''
    if dest.exists():dest.unlink()
    if profile=='cs_5_0':args=[str(fxcs[-1]),'/nologo','/T',profile,'/E','main','/I',str(folder),'/O3','/Fo',str(dest),str(src)]
    elif dxc:args=[dxc,'-T',profile,'-E','main','-I',str(folder),'-O3','-Fo',str(dest)]+(['-enable-16bit-types'] if half else [])+[str(src)]
    else:args=None
    if args:
        result=subprocess.run(args)
        if result.returncode==0 and dest.is_file():data=dest.read_bytes()
    print(name,profile,'compiled bytes:',len(data),flush=True)
    if name=='g12_pattern' and not data:print('D3D12 benchmark unavailable: input shader not compiled',flush=True)
    headers.append('static const unsigned char '+name+'[] = {'+','.join(str(x) for x in (data or b'\0'))+'};')
    headers.append('static constexpr size_t '+name+'_size = '+str(len(data))+';')
(root/'gpu12_shaders.h').write_text('\n'.join(headers)+'\n',encoding='utf-8')

import zlib,base64
fixture_data={8: ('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', [3754, 550, 640, 439, 481, 575, 711, 537, 618, 413, 655, 503, 820, 475, 616, 493, 459, 476, 674, 562, 868, 494, 567, 413, 749, 574, 553, 470, 598, 384, 880, 517, 625, 481, 553, 481, 544, 520, 592, 471, 748, 425, 725, 465, 593, 578, 440, 547, 737, 464, 789, 539, 531, 500, 588, 552, 512, 512, 467, 309]), 10: ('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', [3793, 572, 603, 441, 487, 552, 703, 532, 618, 409, 649, 502, 880, 495, 586, 490, 478, 486, 671, 549, 850, 460, 546, 424, 744, 564, 556, 482, 601, 394, 905, 521, 609, 512, 552, 516, 576, 541, 592, 447, 784, 431, 732, 505, 574, 603, 434, 556, 736, 464, 807, 527, 492, 473, 589, 572, 510, 528, 505, 334])}
decode_test_cpp='\n// Standalone decode test only. No changes to streaming renderer or protocol.\nextern "C" {\n#include <libavutil/error.h>\n#include <libavutil/pixdesc.h>\n#if __has_include(<libavutil/hwcontext_d3d12va.h>)\n#include <libavutil/hwcontext_d3d12va.h>\n#define CHIAKI_TEST_D3D12_HEADER 1\n#endif\n}\n#include "decode_fixture.h"\nnamespace decode18 {\nstruct Failure { const char* where; int code; };\nstatic void require(int rc,const char* where){if(rc<0)throw Failure{where,rc};}\nstatic const char* pf(int f){const char* n=av_get_pix_fmt_name(static_cast<AVPixelFormat>(f));return n?n:"unknown";}\nstatic AVPixelFormat choose(AVCodecContext* c,const AVPixelFormat* list){\n    auto wanted=*static_cast<AVPixelFormat*>(c->opaque);\n    for(;*list!=AV_PIX_FMT_NONE;++list)if(*list==wanted)return wanted;\n    return AV_PIX_FMT_NONE; // Deliberately reject software fallback.\n}\nstruct Session {\n    AVCodecContext* c=nullptr; AVBufferRef* device=nullptr;\n    AVPacket* packet=av_packet_alloc(); AVFrame* frame=av_frame_alloc(); AVFrame* last=av_frame_alloc(); AVFrame* cpu=av_frame_alloc();\n    ~Session(){av_frame_free(&cpu);av_frame_free(&last);av_frame_free(&frame);av_packet_free(&packet);avcodec_free_context(&c);av_buffer_unref(&device);}\n};\nstatic double ms(std::chrono::steady_clock::time_point t){return std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-t).count();}\nstatic int native12(AVBufferRef** ref,AVHWDeviceType type){\n#ifdef CHIAKI_TEST_D3D12_HEADER\n    ComPtr<ID3D11Device> d11;ComPtr<IDXGIDevice> dx;ComPtr<IDXGIAdapter> adapter;ComPtr<ID3D12Device> d12;\n    if(FAILED(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,d11.GetAddressOf(),nullptr,nullptr)))return AVERROR(EINVAL);\n    if(FAILED(d11.As(&dx))||FAILED(dx->GetAdapter(adapter.GetAddressOf())))return AVERROR(EINVAL);\n    if(FAILED(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(d12.GetAddressOf()))))return AVERROR(EINVAL);\n    *ref=av_hwdevice_ctx_alloc(type);if(!*ref)return AVERROR(ENOMEM);\n    auto* hw=static_cast<AVHWDeviceContext*>((void*)(*ref)->data);\n    auto* d=static_cast<AVD3D12VADeviceContext*>(hw->hwctx);\n    d->device=d12.Detach(); // FFmpeg owns this reference after assignment.\n    int rc=av_hwdevice_ctx_init(*ref);if(rc<0)av_buffer_unref(ref);return rc;\n#else\n    (void)ref;(void)type;return AVERROR(ENOSYS);\n#endif\n}\nstatic void run(std::ostringstream& s,const char* backend,const char* label,const unsigned char* bytes,size_t byteCount,const unsigned int* sizes,size_t count,bool ten){\n    s<<backend<<" | "<<label<<"\\n";\n    try{\n        const AVCodec* codec=avcodec_find_decoder(AV_CODEC_ID_HEVC);if(!codec)throw Failure{"HEVC decoder unavailable",AVERROR(ENOSYS)};\n        AVHWDeviceType type=av_hwdevice_find_type_by_name(backend);if(type==AV_HWDEVICE_TYPE_NONE)throw Failure{"FFmpeg device type unavailable",AVERROR(ENOSYS)};\n        AVPixelFormat wanted=AV_PIX_FMT_NONE;\n        for(int i=0;;i++){auto* cfg=avcodec_get_hw_config(codec,i);if(!cfg)break;if(cfg->device_type==type&&(cfg->methods&AV_CODEC_HW_CONFIG_METHOD_HW_DEVICE_CTX)){wanted=cfg->pix_fmt;break;}}\n        if(wanted==AV_PIX_FMT_NONE)throw Failure{"HEVC hardware config missing in packaged FFmpeg",AVERROR(ENOSYS)};\n        s<<"  config: "<<pf(wanted)<<"\\n";\n        Session st;if(!st.packet||!st.frame||!st.last||!st.cpu)throw Failure{"allocation",AVERROR(ENOMEM)};\n        int rc=AVERROR(ENOSYS);bool explicit12=false;\n        if(strcmp(backend,"d3d12va")==0){rc=native12(&st.device,type);explicit12=rc>=0;if(rc<0)s<<"  native device init: "<<rc<<"; trying FFmpeg default\\n";}\n        if(!explicit12)rc=av_hwdevice_ctx_create(&st.device,type,nullptr,nullptr,0);\n        require(rc,"hardware device init");s<<"  device: "<<(explicit12?"native D3D12 injection":"FFmpeg default")<<"\\n";\n        st.c=avcodec_alloc_context3(codec);if(!st.c)throw Failure{"codec allocation",AVERROR(ENOMEM)};\n        st.c->hw_device_ctx=av_buffer_ref(st.device);if(!st.c->hw_device_ctx)throw Failure{"device ref",AVERROR(ENOMEM)};\n        st.c->opaque=&wanted;st.c->get_format=choose;st.c->thread_count=1;st.c->flags|=AV_CODEC_FLAG_LOW_DELAY;st.c->pkt_timebase={1,60};\n        require(avcodec_open2(st.c,codec,nullptr),"avcodec_open2");\n        unsigned frames=0,bad=0;double first=-1;size_t offset=0;std::string surface;\n        auto start=std::chrono::steady_clock::now();\n        auto receive=[&](){for(;;){int r=avcodec_receive_frame(st.c,st.frame);if(r==AVERROR(EAGAIN)||r==AVERROR_EOF)return r;require(r,"receive frame");\n            if(st.frame->format!=wanted||!st.frame->hw_frames_ctx)throw Failure{"non-hardware frame rejected",AVERROR(EINVAL)};\n            auto* fc=reinterpret_cast<AVHWFramesContext*>(st.frame->hw_frames_ctx->data);\n            auto expected=ten?AV_PIX_FMT_P010LE:AV_PIX_FMT_NV12;\n            if(fc->sw_format!=expected||st.frame->width!=1920||st.frame->height!=1080)throw Failure{"unexpected surface format/dimensions",AVERROR(EINVAL)};\n            surface=pf(fc->sw_format);if(st.frame->flags&AV_FRAME_FLAG_CORRUPT||st.frame->decode_error_flags)bad++;\n            if(!frames)first=ms(start);++frames;av_frame_unref(st.last);av_frame_move_ref(st.last,st.frame);\n        }};\n        for(size_t i=0;i<count;++i){unsigned n=sizes[i];if(n>byteCount-offset)throw Failure{"fixture size",AVERROR(EINVAL)};\n            require(av_new_packet(st.packet,(int)n),"packet allocation");memcpy(st.packet->data,bytes+offset,n);offset+=n;st.packet->pts=st.packet->dts=(int64_t)i;\n            int r=avcodec_send_packet(st.c,st.packet);if(r==AVERROR(EAGAIN)){receive();r=avcodec_send_packet(st.c,st.packet);}require(r,"send packet");av_packet_unref(st.packet);receive();\n        }\n        if(offset!=byteCount)throw Failure{"fixture trailing bytes",AVERROR(EINVAL)};\n        int r=avcodec_send_packet(st.c,nullptr);if(r==AVERROR(EAGAIN)){receive();r=avcodec_send_packet(st.c,nullptr);}require(r,"flush decoder");if(receive()!=AVERROR_EOF)throw Failure{"decoder did not drain",AVERROR(EINVAL)};\n        double wall=ms(start);s<<"  hardware frames: "<<frames<<"/"<<count<<" | "<<surface<<" | corrupt: "<<bad<<"\\n";\n        s<<"  first output: "<<first<<" ms | submit/drain: "<<wall<<" ms (not GPU decode time)\\n";\n        if(frames!=count||bad)throw Failure{"frame count/corruption",AVERROR_INVALIDDATA};\n        // Transfer one output frame to validate actual decoded pixels, after measuring submission/drain.\n        // Readback is diagnostic only and is NOT part of the real-time rendering path.\n        auto readStart=std::chrono::steady_clock::now();rc=av_hwframe_transfer_data(st.cpu,st.last,0);\n        if(rc<0){s<<"  hardware surfaces PASS; pixel readback unavailable: "<<rc<<"\\n";return;}\n        double readMs=ms(readStart);if(st.cpu->format!=(ten?AV_PIX_FMT_P010LE:AV_PIX_FMT_NV12)||!st.cpu->data[0]||st.cpu->linesize[0]<1920*(ten?2:1))throw Failure{"readback format",AVERROR(EINVAL)};\n        unsigned lo=1024,hi=0;unsigned long long sum=0;unsigned samples=0;\n        for(int y=8;y<1080;y+=16)for(int x=8;x<1920;x+=16){const unsigned char* p=st.cpu->data[0]+y*st.cpu->linesize[0]+x*(ten?2:1);unsigned v=ten?((unsigned(p[0])|(unsigned(p[1])<<8))>>6):p[0];lo=std::min(lo,v);hi=std::max(hi,v);sum+=v;++samples;}\n        s<<"  last-frame readback: "<<readMs<<" ms | Y range "<<lo<<".."<<hi<<" | mean "<<(double(sum)/samples)<<"\\n";\n        s<<"  "<<(hi>lo+16?"PASS (hardware frames + non-uniform luma)":"CHECK (unexpected flat luma)")<<"\\n";\n    }catch(const Failure& e){char msg[AV_ERROR_MAX_STRING_SIZE]={};av_strerror(e.code,msg,sizeof(msg));s<<"  FAIL: "<<e.where<<" ("<<e.code<<": "<<msg<<")\\n";}\n    catch(...){s<<"  FAIL: native exception\\n";}\n}\n}\nextern "C" __declspec(dllexport) int __cdecl chiaki_hwdecode_test(unsigned char* out,int capacity){\n    if(!out||capacity<2)return -1;\n    try{std::ostringstream s;s.setf(std::ios::fixed);s.precision(2);s<<"HEVC hardware decode test | FFmpeg "<<avcodec_version()<<"\\n60-frame synthetic 1080p60 clips, no B frames. No software fallback.\\n";\n        for(auto name:{"d3d11va","d3d12va"}){decode18::run(s,name,"Main SDR",fixture8,sizeof(fixture8),sizes8,sizeof(sizes8)/sizeof(sizes8[0]),false);decode18::run(s,name,"Main10 PQ/BT2020",fixture10,sizeof(fixture10),sizes10,sizeof(sizes10)/sizeof(sizes10[0]),true);}\n        s<<"Readback tests last frame only; wall time is not GPU or display latency.\\n";auto str=s.str();if(str.size()>=(size_t)capacity)return -2;memcpy(out,str.c_str(),str.size()+1);return 0;\n    }catch(...){return -3;}\n}\n'

header=['#pragma once']
for depth,(packed,sizes) in fixture_data.items():
    data=zlib.decompress(base64.b64decode(packed))
    assert len(sizes)==60 and sum(sizes)==len(data)
    header.append('static const unsigned char fixture'+str(depth)+'[] = {')
    header.extend(','.join(str(x) for x in data[i:i+32])+',' for i in range(0,len(data),32))
    header.append('};')
    header.append('static const unsigned int sizes'+str(depth)+'[] = {'+','.join(str(x) for x in sizes)+'};')
(root/'decode_fixture.h').write_text('\n'.join(header)+'\n',encoding='utf-8')
print('Embedded two verified 60-frame HEVC clips; FFmpeg port unchanged.',flush=True)

(root/'uwp_d3d12_probe.cpp').write_text(probe+bench12_cpp+decode_test_cpp,encoding='utf-8')

p=root/'CMakeLists.txt'
assert 'add_library(chiaki_uwp_gpu' not in p.read_text(encoding='utf-8')
with p.open('a',encoding='utf-8') as f:f.write('\n'+cmake)
print('D3D11VA source and precompiled shaders prepared.')
