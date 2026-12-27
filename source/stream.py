bridge = '\n#include <chiaki/session.h>\n#include <chiaki/audioreceiver.h>\n#include <chiaki/discovery.h>\n#include <windows.h>\n#include <opus/opus.h>\n#include <stdlib.h>\n#include <string.h>\n\n/* Only one session at a time. Managed UI serializes start/stop.\n   Callbacks update a separate lock; never call Chiaki while holding it. */\nstatic ChiakiSession probe_session;\nstatic ChiakiLog probe_log;\nstatic bool probe_started = false;\nstatic SRWLOCK probe_lock = SRWLOCK_INIT;\n/* state, quit reason, video samples, video bytes, lost frames, recovered,\n   audio frames, audio bytes, audio rate, channels, warnings, errors, stage */\n#define PROBE_FIELDS 13\nstatic uint64_t probe_stats[PROBE_FIELDS];\n\n\n/* Bounded native Annex-B queue; the receiver never waits for the player. */\n#define VIDEO_CAP 32\n#define VIDEO_MAX (4*1024*1024)\n#define HEADER_MAX (64*1024)\ntypedef struct { uint8_t *data; int size; int flags; ULONGLONG queued_at; int64_t arrival_qpc; } VideoPacket;\nstatic VideoPacket video_q[VIDEO_CAP];\nstatic unsigned video_head, video_count;\nstatic bool video_hevc; /* written only before session start */\nstatic unsigned video_header_mask;\nstatic uint64_t video_arrived_idr, video_overflow, video_highwater, video_wait_us, video_wait_max_us;\nstatic uint8_t video_header[HEADER_MAX];\nstatic size_t video_header_len;\nstatic bool video_need_idr = true, video_discontinuity = true;\nstatic uint64_t video_drops, video_idrs, video_headers, video_reads;\nstatic uint32_t video_generation;\nstatic ULONGLONG video_last_request;\nstatic uint64_t video_resyncs, video_requests, video_fec_failures;\nstatic SRWLOCK video_lock = SRWLOCK_INIT;\nstatic CONDITION_VARIABLE video_ready = CONDITION_VARIABLE_INIT;\nstatic int64_t video_cb_prev,video_cb_freq;\nstatic uint64_t video_gap_n,video_gap_sum,video_gap_max,video_gap25,video_gap50;\n/* 0077. Options are set between sessions, after all prior workers join.\n   Only the video producer and FFmpeg references own the packet slots. */\n#define LAB77_SLOTS 11\n#define LAB77_SIZE (256*1024)\n#define LAB77_PAD 64\n__declspec(align(64)) static uint8_t lab77_storage[6][LAB77_SIZE+LAB77_PAD];\n__declspec(align(64)) static uint8_t medium19[3][2*LAB77_SIZE+LAB77_PAD];\n__declspec(align(64)) static uint8_t large19[2][4*LAB77_SIZE+LAB77_PAD];\nstatic uint8_t *slot19(int i){\n    return i<6?lab77_storage[i]:i<9?medium19[i-6]:large19[i-9];\n}\nstatic volatile LONG lab77_held[LAB77_SLOTS];\nstatic int lab77_fast;\nint chiaki77_network, chiaki77_budget_us=16000, chiaki77_measure;\nstatic volatile LONG lab77_hits,lab77_heap,lab77_reuse,lab77_event,lab77_skip;\nstatic volatile LONG lab77_bins[3][401];\nstatic struct { unsigned id; int64_t qpc; } lab77_starts[64];\nstatic int64_t lab77_freq;\n\nEXPORT int __cdecl chiaki_uwp_lab_config(int fast,int net,int ms,int measure) {\n    if(probe_started || (ms!=2 && ms!=4 && ms!=16))return -1;\n    lab77_fast=!!fast; chiaki77_network=!!net; chiaki77_budget_us=ms*1000;\n    LARGE_INTEGER f;lab77_freq=QueryPerformanceFrequency(&f)?f.QuadPart:0;\n    chiaki77_measure=measure&&lab77_freq>0;\n    lab77_hits=lab77_heap=lab77_reuse=lab77_event=lab77_skip=0;\n    memset((void*)lab77_bins,0,sizeof(lab77_bins));\n    memset(lab77_starts,0,sizeof(lab77_starts));\n    /* Do not reset ownership bits. A final AVBufferRef may outlive a reset. */\n    return 0;\n}\nstatic uint8_t *lab77_alloc(size_t n) {\n    if(!lab77_fast)return malloc(n);\n    if(n<=4*LAB77_SIZE){\n        for(int i=n<=LAB77_SIZE?0:n<=2*LAB77_SIZE?6:9;i<LAB77_SLOTS;++i)if(InterlockedCompareExchange(&lab77_held[i],1,0)==0){\n            InterlockedIncrement(&lab77_hits);\n            return slot19(i);\n        }\n    }\n    InterlockedIncrement(&lab77_heap);\n    return malloc(n+LAB77_PAD);\n}\nEXPORT void __cdecl chiaki_uwp_lab_release(uint8_t *p) {\n    for(int i=0;i<LAB77_SLOTS;++i)if(p==slot19(i)){\n        InterlockedExchange(&lab77_held[i],0);return;\n    }\n    free(p);\n}\n/* Single receive thread records the first parsed video unit for each frame.\n   250 us buckets. The last bucket includes all values at or above 100 ms. */\nstatic void lab77_time(unsigned stage,uint64_t us) {\n    uint64_t i=us/250;\n    InterlockedIncrement(&lab77_bins[stage][i<400?i:400]);\n}\nvoid chiaki77_first(unsigned id){\n    unsigned k=id%64;\n    if(lab77_starts[k].id==id && lab77_starts[k].qpc)return;\n    LARGE_INTEGER t;QueryPerformanceCounter(&t);\n    lab77_starts[k].id=id;lab77_starts[k].qpc=t.QuadPart;\n}\nvoid chiaki77_frame(unsigned id){\n    unsigned k=id%64;\n    int64_t start=lab77_starts[k].qpc;\n    if(start<=0 || lab77_starts[k].id!=id || !lab77_freq)return;\n    lab77_starts[k].qpc=0;\n    LARGE_INTEGER t;QueryPerformanceCounter(&t);\n    if(t.QuadPart>=start)lab77_time(0,(uint64_t)((t.QuadPart-start)*1000000.0/lab77_freq));\n}\nvoid chiaki77_gap(int64_t us,unsigned skipped){\n    if(us>=0&&chiaki77_measure)lab77_time(1,(uint64_t)us);\n    if(skipped)InterlockedExchangeAdd(&lab77_skip,(LONG)skipped);\n}\nvoid chiaki77_fec(int64_t us){if(us>=0)lab77_time(2,(uint64_t)us);}\nvoid chiaki77_event(int active){InterlockedExchange(&lab77_event,active);}\nvoid chiaki77_reuse(void){InterlockedIncrement(&lab77_reuse);}\nEXPORT int __cdecl chiaki_uwp_lab_stats(uint64_t *out,int count){\n    if(!out||count!=17)return -1;\n    for(unsigned k=0;k<3;++k){\n        uint64_t sum=0,cum=0,lo=0,hi=0;\n        unsigned bins[401];\n        for(unsigned i=0;i<=400;++i){bins[i]=(unsigned)lab77_bins[k][i];sum+=bins[i];}\n        for(unsigned i=0;i<=400&&sum;++i){\n            cum+=bins[i];\n            if(!lo&&cum*100>=sum*95)lo=(i+1)*250;\n            if(cum*100>=sum*99){hi=(i+1)*250;break;}\n        }\n        out[k*3]=sum;out[k*3+1]=lo;out[k*3+2]=hi;\n    }\n    out[9]=lab77_hits;out[10]=lab77_heap;out[11]=lab77_reuse;out[12]=lab77_event;\n    out[13]=lab77_skip;out[14]=chiaki77_budget_us/1000;out[15]=lab77_fast;out[16]=chiaki77_network;\n    return 0;\n}\n\nstatic void video_clear_locked(void) {\n    while (video_count) {\n        chiaki_uwp_lab_release(video_q[video_head].data);\n        memset(&video_q[video_head], 0, sizeof(VideoPacket));\n        video_head = (video_head+1)%VIDEO_CAP; --video_count;\n    }\n    video_head = 0;\n}\nstatic void video_reset(void) {\n    AcquireSRWLockExclusive(&video_lock);\n    video_clear_locked(); video_header_len = 0; video_header_mask=0;\n    video_arrived_idr=video_overflow=video_highwater=video_wait_us=video_wait_max_us=0;\n    video_need_idr = video_discontinuity = true;\n    video_drops = video_idrs = video_headers = video_reads = 0;\n    video_last_request = 0; video_resyncs=video_requests=video_fec_failures=0; ++video_generation;\n    video_cb_prev=0; LARGE_INTEGER freq; video_cb_freq=QueryPerformanceFrequency(&freq)?freq.QuadPart:0;\n    video_gap_n=video_gap_sum=video_gap_max=video_gap25=video_gap50=0;\n    WakeAllConditionVariable(&video_ready);\n    ReleaseSRWLockExclusive(&video_lock);\n}\n/* Annex B: bit 0 = VCL, bit 1 = random access, bits 2/3/4 = parameter sets.\n   HEVC SDR uses VPS/SPS/PPS, not H.264 SPS/PPS. */\nstatic unsigned video_nals(const uint8_t *b, size_t n) {\n    unsigned flags=0;\n    for (size_t i=0; i+3<n; ++i) {\n        if(lab77_fast){\n            const uint8_t *one=memchr(b+i+2,1,n-i-3);\n            if(!one)break;\n            i=(size_t)(one-b)-2;\n        }\n        if (b[i] || b[i+1] || b[i+2]!=1) continue;\n        unsigned t=video_hevc ? ((b[i+3]>>1)&63) : (b[i+3]&31);\n        if(video_hevc){\n            if(t<=31) flags|=1;\n            if(t>=16 && t<=21) flags|=2;\n            if(t==33) flags|=4;\n            if(t==34) flags|=8;\n            if(t==32) flags|=16;\n            if(t==19 || t==20) flags|=32; /* actual IDR, not CRA */\n        }else{\n            if(t>=1 && t<=5) flags|=1;\n            if(t==5) flags|=2|32;\n            if(t==7) flags|=4;\n            if(t==8) flags|=8;\n        }\n        i+=2;\n    }\n    return flags;\n}\n/* Optional, bounded HEVC Annex-B sample from the decoder input. No disk I/O\n   while streaming, no extra IDR requests, and no codec or queue changes. */\n#define QP_CAP (64*1024*1024)\nstatic SRWLOCK qp_lock=SRWLOCK_INIT;\nstatic uint8_t *qp_data;\nstatic size_t qp_size;\nstatic uint8_t qp_headers[HEADER_MAX];\nstatic size_t qp_header_size;\nstatic LONG qp_requested;\nstatic uint64_t qp_first,qp_start,qp_end,qp_frames;\nstatic LONG qp_on;\n/* state: 0 off, 1 waiting, 2 recording, 3 time limit, 4 size limit,\n   5 discontinuity, 6 no suitable random access, 7 stopped early. */\nstatic unsigned qp_state;\nEXPORT void __cdecl chiaki_uwp_qp_discard(void){\n    InterlockedExchange(&qp_on,0);\n    AcquireSRWLockExclusive(&qp_lock);\n    free(qp_data);qp_data=NULL;qp_size=0;qp_state=0;qp_header_size=0;qp_requested=0;\n    qp_first=qp_start=qp_end=qp_frames=0;\n    ReleaseSRWLockExclusive(&qp_lock);\n}\nEXPORT int __cdecl chiaki_uwp_qp_arm(void){\n    chiaki_uwp_qp_discard();\n    AcquireSRWLockExclusive(&qp_lock);\n    qp_data=(uint8_t*)malloc(QP_CAP);\n    if(qp_data){qp_state=1;InterlockedExchange(&qp_on,1);}\n    int rc=qp_data?0:-1;\n    ReleaseSRWLockExclusive(&qp_lock);return rc;\n}\nstatic void qp_finish(unsigned state){qp_state=state;InterlockedExchange(&qp_on,0);}\n/* Complete parameter-set NALs only; do not cache an old VCL sample. */\nstatic void qp_cache_headers(const uint8_t *data,size_t n){\n    uint8_t temp[HEADER_MAX];size_t used=0;unsigned mask=0;\n    for(size_t i=0;i+3<n;){\n        if(data[i]||data[i+1]||data[i+2]!=1){++i;continue;}\n        size_t start=i;unsigned type=(data[i+3]>>1)&63;size_t end=i+4;\n        while(end+3<n&&(data[end]||data[end+1]||data[end+2]!=1))++end;\n        if(end+3>=n)end=n;\n        if(type>=32&&type<=34){size_t len=end-start;if(len>HEADER_MAX-used)return;memcpy(temp+used,data+start,len);used+=len;mask|=1u<<(type-32);}\n        i=end;\n    }\n    if(mask==7&&used){memcpy(qp_headers,temp,used);qp_header_size=used;}\n    else if(mask)qp_header_size=0; /* do not mix potentially incompatible parameter sets */\n}\nstatic void qp_sample(const uint8_t *data,size_t n,int flags){\n    if(!InterlockedCompareExchange(&qp_on,0,0))return;\n    AcquireSRWLockExclusive(&qp_lock);\n    uint64_t now=GetTickCount64();\n    if(qp_state==1){\n        if(!qp_first)qp_first=now;\n        if(now-qp_first>=45000)qp_finish(6);\n        else {\n            unsigned nal=video_nals(data,n);\n            if(nal&28)qp_cache_headers(data,n);\n            if(now-qp_first>=15000&&(flags&1)&&(nal&2)&&((nal&28)==28||qp_header_size)){\n                if((nal&28)!=28){memcpy(qp_data,qp_headers,qp_header_size);qp_size=qp_header_size;}\n                qp_start=now;qp_state=2;\n            }\n        }\n    }\n    if(qp_state==2){\n        if(qp_frames&&((flags&2)!=0))qp_finish(5);\n        else if(now-qp_start>=5000)qp_finish(3);\n        else if(n>QP_CAP-qp_size)qp_finish(4);\n        else{memcpy(qp_data+qp_size,data,n);qp_size+=n;++qp_frames;qp_end=now;}\n    }\n    ReleaseSRWLockExclusive(&qp_lock);\n}\nEXPORT int __cdecl chiaki_uwp_qp_request(void){\n    if(!probe_started)return 0;\n    AcquireSRWLockShared(&probe_lock);bool connected=probe_stats[0]==2;ReleaseSRWLockShared(&probe_lock);\n    if(!connected)return 0;\n    bool request=false;\n    AcquireSRWLockExclusive(&qp_lock);\n    if(qp_state==1 && qp_first && GetTickCount64()-qp_first>=15500 && !qp_requested){qp_requested=1;request=true;}\n    ReleaseSRWLockExclusive(&qp_lock);\n    if(!request)return 0;\n    (void)stream_connection_send_idr_request(&probe_session.stream_connection);\n    return 1; /* attempted, not an ACK */\n}\nEXPORT int __cdecl chiaki_uwp_qp_stats(uint64_t *out,int count){\n    if(!out||count!=4)return -1;\n    AcquireSRWLockShared(&qp_lock);\n    out[0]=qp_state;out[1]=qp_size;out[2]=qp_frames;out[3]=qp_frames?qp_end-qp_start:0;\n    ReleaseSRWLockShared(&qp_lock);return 0;\n}\n/* Called only after the managed decoder has stopped. */\nEXPORT int __cdecl chiaki_uwp_qp_copy(uint8_t *out,int size){\n    AcquireSRWLockExclusive(&qp_lock);\n    if(qp_state==1||qp_state==2)qp_finish(7);\n    int rc=-1;\n    if(out&&qp_data&&size>0&&(size_t)size==qp_size){memcpy(out,qp_data,qp_size);rc=size;}\n    ReleaseSRWLockExclusive(&qp_lock);return rc;\n}\n\nstatic void video_queue(const uint8_t *b, size_t n, int32_t lost, bool recovered, unsigned f) {\n    LARGE_INTEGER cbtime; QueryPerformanceCounter(&cbtime);\n\n    bool request=false;\n    AcquireSRWLockExclusive(&video_lock);\n    unsigned required=video_hevc?28:12;\n    if(f&32) ++video_arrived_idr;\n    if (!(f&1)) {\n        if ((f&required) && n<=HEADER_MAX) {\n            if ((f&required)==required) {\n                if (video_header_len != n || memcmp(video_header,b,n)) {\n                    video_drops+=video_count; video_clear_locked();\n                    video_need_idr=video_discontinuity=true;\n                }\n                memcpy(video_header,b,n); video_header_len=n; video_header_mask=required; ++video_headers;\n            } else {\n                /* Support separate VPS/SPS/PPS callbacks without growing indefinitely. */\n                if((video_header_mask&required)==required || (video_header_mask & f & required) || n>HEADER_MAX-video_header_len){\n                    video_header_len=0; video_header_mask=0;\n                    video_drops+=video_count;video_clear_locked();video_need_idr=video_discontinuity=true;\n                }\n                memcpy(video_header+video_header_len,b,n);video_header_len+=n;video_header_mask|=f&required;++video_headers;\n            }\n        }\n        ReleaseSRWLockExclusive(&video_lock); return;\n    }\n    /* Complete VCL sample callback cadence, not raw UDP arrival or server encode time. */\n    if(video_cb_prev>0 && cbtime.QuadPart>=video_cb_prev && video_cb_freq>0){\n        uint64_t gap=(uint64_t)((cbtime.QuadPart-video_cb_prev)*1000000.0/video_cb_freq);\n        ++video_gap_n;video_gap_sum+=gap;if(gap>video_gap_max)video_gap_max=gap;\n        if(gap>25000)++video_gap25;if(gap>50000)++video_gap50;\n    }\n    video_cb_prev=cbtime.QuadPart;\n    /* A recovered reference can still have visible artifacts. Rebuild reference chain. */\n    if ((lost>0 || recovered) && !video_need_idr) {\n        video_drops+=video_count; video_clear_locked();\n        video_need_idr=video_discontinuity=true; ++video_resyncs;\n    }\n    if (video_count==VIDEO_CAP) {\n        ++video_overflow;\n        video_drops+=video_count; video_clear_locked();\n        video_need_idr=video_discontinuity=true;\n    }\n    if ((f&2) && ((f&required)==required || (video_header_mask&required)==required)) {\n        video_need_idr=false;\n    }\n    if (!video_need_idr) {\n        size_t prefix=(f&2) && (f&required)!=required && (video_header_mask&required)==required ? video_header_len : 0;\n        if (n<=VIDEO_MAX && prefix<=VIDEO_MAX-n) {\n            uint8_t *copy=lab77_alloc(n+prefix);\n            if(copy) {\n                if(prefix) memcpy(copy,video_header,prefix);\n                memcpy(copy+prefix,b,n);\n                if(lab77_fast)memset(copy+prefix+n,0,LAB77_PAD);\n                unsigned slot=(video_head+video_count)%VIDEO_CAP;\n                video_q[slot].data=copy; video_q[slot].size=(int)(n+prefix);\n                video_q[slot].flags=((f&2)?1:0)|(video_discontinuity?2:0);\n                LARGE_INTEGER arrival; QueryPerformanceCounter(&arrival); video_q[slot].arrival_qpc=arrival.QuadPart; video_q[slot].queued_at=GetTickCount64(); video_discontinuity=false; ++video_count;\n                if(video_count>video_highwater)video_highwater=video_count;\n                if(f&2) ++video_idrs;\n                WakeConditionVariable(&video_ready);\n                ReleaseSRWLockExclusive(&video_lock); return;\n            }\n        }\n        video_drops+=video_count; video_clear_locked();\n        video_need_idr=video_discontinuity=true;\n    }\n    ++video_drops;\n    ULONGLONG now=GetTickCount64();\n    if (!video_last_request || now-video_last_request>=1000) {\n        video_last_request=now; request=true; ++video_requests;\n    }\n    ReleaseSRWLockExclusive(&video_lock);\n    /* Never call back into Chiaki while holding the queue lock. */\n    if(request) (void)stream_connection_send_idr_request(&probe_session.stream_connection);\n}\nEXPORT int __cdecl chiaki_uwp_video_recover(uint32_t gen) {\n    AcquireSRWLockExclusive(&video_lock);\n    if(gen!=video_generation){ReleaseSRWLockExclusive(&video_lock);return -1;}\n    if(!video_need_idr){video_drops+=video_count;video_clear_locked();video_need_idr=video_discontinuity=true;++video_resyncs;}\n    ReleaseSRWLockExclusive(&video_lock);return 0;\n}\nEXPORT uint32_t __cdecl chiaki_uwp_video_generation(void) {\n    AcquireSRWLockShared(&video_lock); uint32_t g=video_generation;\n    ReleaseSRWLockShared(&video_lock); return g;\n}\n/* Returns length, 0 for empty, -1 for invalid generation, -2 for small buffer. */\nEXPORT int __cdecl chiaki_uwp_video_read(uint32_t gen, uint8_t *out, int cap, int *flags, int64_t *arrival, int wait_ms) {\n    if(!out || cap<=0 || !flags || !arrival) return -2;\n    AcquireSRWLockExclusive(&video_lock);\n    int rc=0;\n    /* Bounded sleep atomically releases the lock. Recheck the predicate even on timeout/spurious wake.\n       One wait only: empty returns to the decoder loop, which checks its stop flag. */\n    if(gen==video_generation && !video_count && wait_ms>0){\n        DWORD timeout=(DWORD)(wait_ms>8?8:wait_ms);\n        (void)SleepConditionVariableSRW(&video_ready,&video_lock,timeout,0);\n    }\n    if(gen!=video_generation) rc=-1;\n    else if(video_count) {\n        VideoPacket *p=&video_q[video_head];\n        if(p->size>cap) rc=-2;\n        else {\n            rc=p->size; *flags=p->flags; *arrival=p->arrival_qpc; memcpy(out,p->data,rc);\n            uint64_t age=(GetTickCount64()-p->queued_at)*1000; video_wait_us+=age; if(age>video_wait_max_us)video_wait_max_us=age;\n            chiaki_uwp_lab_release(p->data); memset(p,0,sizeof(*p));\n            video_head=(video_head+1)%VIDEO_CAP; --video_count; ++video_reads;\n        }\n    }\n    ReleaseSRWLockExclusive(&video_lock);\n    if(rc>0)qp_sample(out,(size_t)rc,*flags);\n    return rc;\n}\n/* Ownership transfer. The FFmpeg free callback returns storage to this DLL. */\nEXPORT int __cdecl chiaki_uwp_video_take(uint32_t gen,uint8_t **out,int *flags,int64_t *arrival) {\n    if(!out||!flags||!arrival||!lab77_fast)return -2;\n    *out=NULL;\n    int rc=0;\n    AcquireSRWLockExclusive(&video_lock);\n    if(gen==video_generation&&!video_count)\n        (void)SleepConditionVariableSRW(&video_ready,&video_lock,8,0);\n    if(gen!=video_generation)rc=-1;\n    else if(video_count){\n        VideoPacket *p=&video_q[video_head];\n        *out=p->data;rc=p->size;*flags=p->flags;*arrival=p->arrival_qpc;\n        uint64_t age=(GetTickCount64()-p->queued_at)*1000;\n        video_wait_us+=age;if(age>video_wait_max_us)video_wait_max_us=age;\n        memset(p,0,sizeof(*p));video_head=(video_head+1)%VIDEO_CAP;--video_count;++video_reads;\n    }\n    ReleaseSRWLockExclusive(&video_lock);\n    if(rc>0)qp_sample(*out,(size_t)rc,*flags);\n    return rc;\n}\n\nEXPORT int __cdecl chiaki_uwp_video_metrics(uint32_t gen, uint8_t *out, int len) {\n    if(!out || (len!=104 && len!=144)) return -2;\n    AcquireSRWLockShared(&video_lock);\n    if(gen!=video_generation) { ReleaseSRWLockShared(&video_lock); return -1; }\n    uint64_t v[13]={video_count,video_drops,video_idrs,video_headers,video_reads,video_resyncs,video_requests,video_fec_failures,video_arrived_idr,video_overflow,video_highwater,video_wait_us,video_wait_max_us};\n    for(unsigned i=0;i<13;++i) for(unsigned j=0;j<8;++j) out[8*i+j]=(uint8_t)(v[i]>>(8*j));\n    if(len==144){uint64_t gaps[5]={video_gap_n,video_gap_sum,video_gap_max,video_gap25,video_gap50};\n        for(unsigned i=0;i<5;++i)for(unsigned j=0;j<8;++j)out[104+8*i+j]=(uint8_t)(gaps[i]>>(8*j));}\n    ReleaseSRWLockShared(&video_lock); return 0;\n}\n\n\n/* 200 ms capacity; playback uses a smaller configurable target. */\n#define PCM_CAP 19200\nstatic SRWLOCK pcm_lock = SRWLOCK_INIT;\nstatic OpusDecoder *pcm_decoder;\nstatic float pcm_ring[PCM_CAP], pcm_tmp[11520];\nstatic unsigned pcm_head, pcm_count;\nstatic uint32_t pcm_generation;\nstatic uint64_t pcm_decoded, pcm_dropped, pcm_silence, pcm_errors, pad_updates;\nstatic uint64_t pcm_packets, pcm_gaps, pcm_gap_sum, pcm_gap_max, pcm_late_max, pcm_late5;\nstatic int64_t pcm_prev_qpc, pcm_qpc_freq;\nstatic unsigned pcm_prev_frames;\n/* Audio Lab 62: borrowed wake event, lifetime protected by pcm_lock.\n   The consumer unregisters before closing the event; generation prevents stale sessions. */\nstatic HANDLE pcm_wake_event;\nstatic uint32_t pcm_wake_gen;\nstatic int64_t pcm_wake_pending;\nEXPORT int __cdecl chiaki_uwp_pcm_wake_attach(uint32_t gen,HANDLE event) {\n    if(!event)return -2;\n    AcquireSRWLockExclusive(&pcm_lock);\n    int rc=-1;\n    if(gen==pcm_generation && !pcm_wake_event){\n        pcm_wake_event=event;pcm_wake_gen=gen;pcm_wake_pending=0;rc=0;\n        if(pcm_count)SetEvent(event);\n    }\n    ReleaseSRWLockExclusive(&pcm_lock);return rc;\n}\nEXPORT void __cdecl chiaki_uwp_pcm_wake_detach(HANDLE event) {\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(pcm_wake_event==event){pcm_wake_event=NULL;pcm_wake_pending=0;}\n    ReleaseSRWLockExclusive(&pcm_lock);\n}\n\n/* LAN v5 ONLY: single producer under existing PCM lock, single consumer\n   (startup worker before Start; XAudio2 pass callback after Start).\n   All real-time accesses are nonblocking; attach/detach serialize with producer.\n   Physical capacity 85.3ms; normal cap is controlled by the consumer. */\n#define L5_CAP 4096u\nstatic float l5_ring[L5_CAP*2];\nstatic volatile LONG l5_write,l5_read,l5_enabled,l5_cookie,l5_overflow,l5_produced;\nstatic uint32_t l5_gen;\nstatic unsigned l5_load(volatile LONG *p){return (unsigned)InterlockedCompareExchange(p,0,0);}\nstatic void l5_store(volatile LONG *p,unsigned v){InterlockedExchange(p,(LONG)v);}\nstatic bool l5_valid(uint32_t cookie){return l5_load(&l5_enabled)&&l5_load(&l5_cookie)==cookie;}\nstatic void l5_push(const float *in,unsigned frames){\n    unsigned w=l5_load(&l5_write),r=l5_load(&l5_read);\n    unsigned free_frames=L5_CAP-(w-r),take=frames<free_frames?frames:free_frames;\n    for(unsigned i=0;i<take;++i){unsigned j=((w+i)&(L5_CAP-1))*2;l5_ring[j]=in[2*i];l5_ring[j+1]=in[2*i+1];}\n    if(take<frames)InterlockedExchangeAdd(&l5_overflow,(LONG)(frames-take));\n    InterlockedExchangeAdd(&l5_produced,(LONG)frames);\n    l5_store(&l5_write,w+take);\n}\nEXPORT int __cdecl chiaki_uwp_lan5_attach(uint32_t gen){\n    AcquireSRWLockExclusive(&pcm_lock);int rc=-1;\n    if(gen==pcm_generation&&!l5_load(&l5_enabled)&&!pcm_wake_event){\n        l5_gen=gen;l5_store(&l5_read,0);l5_store(&l5_write,0);l5_store(&l5_overflow,0);l5_store(&l5_produced,0);\n        unsigned depth=pcm_count/2,keep=depth<1200?depth:1200,skip=depth-keep;\n        for(unsigned i=0;i<keep*2;++i)l5_ring[i]=pcm_ring[(pcm_head+skip*2+i)%PCM_CAP];\n        l5_store(&l5_write,keep);pcm_head=pcm_count=0;pcm_dropped+=skip;\n        unsigned cookie=(l5_load(&l5_cookie)+1)&0x7fffffffu;if(!cookie)cookie=1;\n        l5_store(&l5_cookie,cookie);l5_store(&l5_enabled,1);rc=(int)cookie;\n    }\n    ReleaseSRWLockExclusive(&pcm_lock);return rc;\n}\n/* Only after DestroyVoice and worker join. */\nEXPORT void __cdecl chiaki_uwp_lan5_detach(uint32_t cookie){\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(l5_load(&l5_cookie)==cookie)l5_store(&l5_enabled,0);\n    ReleaseSRWLockExclusive(&pcm_lock);\n}\nEXPORT int __cdecl chiaki_uwp_lan5_snapshot(uint32_t cookie,uint32_t *out){\n    if(!out||!l5_valid(cookie))return -1;\n    unsigned r=l5_load(&l5_read),w=l5_load(&l5_write),d=w-r;\n    if(d>L5_CAP)return -2;\n    out[0]=d;out[1]=l5_load(&l5_produced);out[2]=l5_load(&l5_overflow);return 0;\n}\n/* Only the current consumer advances read. Return real frames, never pad here. */\nEXPORT int __cdecl chiaki_uwp_lan5_take(uint32_t cookie,float *out,int frames,int trim,int *dropped){\n    if(!out||!dropped||frames!=240||trim<0||trim>2880||!l5_valid(cookie))return -1;\n    unsigned r=l5_load(&l5_read),w=l5_load(&l5_write),depth=w-r;if(depth>L5_CAP)return -2;\n    unsigned max_drop=depth>240?depth-240:0,drop=(unsigned)trim<max_drop?(unsigned)trim:max_drop;\n    r+=drop;depth-=drop;unsigned n=depth<240?depth:240;\n    for(unsigned i=0;i<n;++i){unsigned j=((r+i)&(L5_CAP-1))*2;out[2*i]=l5_ring[j];out[2*i+1]=l5_ring[j+1];}\n    *dropped=(int)drop;l5_store(&l5_read,r+n);return (int)n;\n}\n\n/* Refined only. Keep the exact same read advance and output count as lan5_take.\n   A bounded overlap within this already-required 5ms block moves the audible\n   seam (not the total trim) toward a low-energy, stereo-compatible position.\n   The producer cannot overwrite these unread frames until read is published. */\nEXPORT int __cdecl chiaki_uwp_lan5_take_splice(uint32_t cookie,float *out,int frames,int trim,int *dropped,int *spliced){\n    if(!out||!dropped||!spliced||frames!=240||trim<0||trim>2880||!l5_valid(cookie))return -1;\n    unsigned r=l5_load(&l5_read),w=l5_load(&l5_write),depth=w-r;if(depth>L5_CAP)return -2;\n    unsigned max_drop=depth>240?depth-240:0,drop=(unsigned)trim<max_drop?(unsigned)trim:max_drop;\n    unsigned n=depth-drop<240?depth-drop:240;\n    *spliced=0;\n    if(!drop){\n        for(unsigned i=0;i<n;++i){unsigned j=((r+i)&(L5_CAP-1))*2;out[2*i]=l5_ring[j];out[2*i+1]=l5_ring[j+1];}\n    }else{\n        /* Search offsets 0..32, 16-frame overlap: all work inside 1ms.\n           Use both channels and a single offset, preserving stereo alignment.\n           Waveform similarity dominates; low amplitude is a tie preference. */\n        unsigned best=0;\n        float best_cost=0.f;\n        bool found=false;\n        for(unsigned k=0;k<=32;++k){\n            float cost=0.f;\n            bool compatible=true;\n            for(unsigned i=0;i<16;++i){\n                unsigned a=((r+k+i)&(L5_CAP-1))*2,b=((r+drop+k+i)&(L5_CAP-1))*2;\n                for(unsigned ch=0;ch<2;++ch){\n                    float x=l5_ring[a+ch],y=l5_ring[b+ch],d=x-y;\n                    // Do not use a short overlap on opposing loud waveforms.\n                    if(d>0.125f||d< -0.125f)compatible=false;\n                    cost+=d*d+0.05f*(x*x+y*y);\n                }\n            }\n            if(compatible&&(!found||cost<best_cost)){best=k;best_cost=cost;found=true;}\n        }\n        *spliced=found?1:0;\n        // No good stereo match: return exactly the old trimmed samples,\n        // leaving the existing 1ms fade to the caller.\n        for(unsigned i=0;i<n;++i){\n            unsigned a=((r+i)&(L5_CAP-1))*2,b=((r+drop+i)&(L5_CAP-1))*2;\n            if(!found){out[2*i]=l5_ring[b];out[2*i+1]=l5_ring[b+1];}\n            else if(i<best){out[2*i]=l5_ring[a];out[2*i+1]=l5_ring[a+1];}\n            else if(i<best+16){\n                float t=(i-best)/15.f,g=t*t*(3.f-2.f*t);\n                out[2*i]=l5_ring[a]*(1.f-g)+l5_ring[b]*g;\n                out[2*i+1]=l5_ring[a+1]*(1.f-g)+l5_ring[b+1]*g;\n            }else{out[2*i]=l5_ring[b];out[2*i+1]=l5_ring[b+1];}\n        }\n    }\n    *dropped=(int)drop;l5_store(&l5_read,r+drop+n);return (int)n;\n}\n\nstatic char last_warning[256], last_error[256];\nstatic void pcm_reset(void) {\n    uint32_t gen=chiaki_uwp_video_generation();\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(pcm_decoder) opus_decoder_destroy(pcm_decoder);\n    l5_store(&l5_enabled,0);\n    pcm_decoder=NULL; pcm_head=pcm_count=0; pcm_generation=gen;\n    pcm_wake_pending=0;\n    if(pcm_wake_event && pcm_wake_gen!=gen){SetEvent(pcm_wake_event);pcm_wake_event=NULL;}\n    pcm_decoded=pcm_dropped=pcm_silence=pcm_errors=0;\n    pcm_packets=pcm_gaps=pcm_gap_sum=pcm_gap_max=pcm_late_max=pcm_late5=0;\n    pcm_prev_qpc=0;pcm_prev_frames=0;\n    LARGE_INTEGER freq;pcm_qpc_freq=QueryPerformanceFrequency(&freq)?freq.QuadPart:0;\n    ReleaseSRWLockExclusive(&pcm_lock);\n}\nstatic void pcm_header(ChiakiAudioHeader *h) {\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(pcm_decoder&&l5_load(&l5_enabled))l5_store(&l5_enabled,0);\n    if(pcm_decoder) opus_decoder_destroy(pcm_decoder);\n    pcm_decoder=NULL; pcm_head=pcm_count=0;pcm_prev_qpc=0;pcm_prev_frames=0;pcm_wake_pending=0;\n    if(h->rate==48000 && h->channels==2) {\n        int e=0; pcm_decoder=opus_decoder_create(48000,2,&e);\n        if(e!=OPUS_OK || !pcm_decoder) ++pcm_errors;\n    } else ++pcm_errors;\n    ReleaseSRWLockExclusive(&pcm_lock);\n}\nstatic void pcm_decode(const uint8_t *b,size_t n) {\n    LARGE_INTEGER arrived;arrived.QuadPart=0;QueryPerformanceCounter(&arrived);\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(pcm_decoder && n<=INT32_MAX) {\n        int frames=opus_decode_float(pcm_decoder,b,(opus_int32)n,pcm_tmp,5760,0);\n        if(frames>0) {\n            unsigned count=(unsigned)frames*2;\n            pcm_decoded+=(unsigned)frames;++pcm_packets;\n            /* Decoded audio callback cadence, NOT raw UDP packet jitter. */\n            if(pcm_prev_qpc>0 && arrived.QuadPart>=pcm_prev_qpc && pcm_qpc_freq>0){\n                uint64_t gap=(uint64_t)((arrived.QuadPart-pcm_prev_qpc)*1000000.0/pcm_qpc_freq);\n                uint64_t expected=(uint64_t)pcm_prev_frames*1000000/48000;\n                uint64_t late=gap>expected?gap-expected:0;\n                ++pcm_gaps;pcm_gap_sum+=gap;if(gap>pcm_gap_max)pcm_gap_max=gap;\n                if(late>pcm_late_max)pcm_late_max=late;if(late>5000)++pcm_late5;\n            }\n            pcm_prev_qpc=arrived.QuadPart;pcm_prev_frames=(unsigned)frames;\n            if(l5_load(&l5_enabled)&&l5_gen==pcm_generation){\n                l5_push(pcm_tmp,(unsigned)frames);\n            }else{\n            if(pcm_count+count>PCM_CAP) {\n                unsigned drop=pcm_count+count-PCM_CAP;\n                pcm_head=(pcm_head+drop)%PCM_CAP; pcm_count-=drop; pcm_dropped+=drop/2;\n            }\n            for(unsigned i=0;i<count;++i) pcm_ring[(pcm_head+pcm_count+i)%PCM_CAP]=pcm_tmp[i];\n            pcm_count+=count;\n            if(pcm_wake_event && pcm_wake_gen==pcm_generation){\n                if(!pcm_wake_pending){LARGE_INTEGER q;if(QueryPerformanceCounter(&q))pcm_wake_pending=q.QuadPart;}\n                SetEvent(pcm_wake_event);\n            }\n            }\n        } else ++pcm_errors;\n    } else ++pcm_errors;\n    ReleaseSRWLockExclusive(&pcm_lock);\n}\nEXPORT int __cdecl chiaki_uwp_pcm_read(uint32_t gen,float *out,int frames) {\n    if(!out || frames<=0 || frames>5760) return -2;\n    unsigned count=(unsigned)frames*2;\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(gen!=pcm_generation) { ReleaseSRWLockExclusive(&pcm_lock); return -1; }\n    unsigned take=pcm_count<count?pcm_count:count;\n    for(unsigned i=0;i<take;++i) out[i]=pcm_ring[(pcm_head+i)%PCM_CAP];\n    for(unsigned i=take;i<count;++i) out[i]=0.0f;\n    pcm_head=(pcm_head+take)%PCM_CAP; pcm_count-=take; pcm_silence+=(count-take)/2;\n    ReleaseSRWLockExclusive(&pcm_lock); return (int)(take/2);\n}\nEXPORT int __cdecl chiaki_uwp_pcm_pull(uint32_t gen,float *out,int frames,int target_frames,int *trimmed) {\n    if(!out || !trimmed || frames<=0 || frames>5760 || (target_frames<480 && target_frames!=0 && target_frames!=240) || target_frames>4800)return -2;\n    unsigned count=(unsigned)frames*2;\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(gen!=pcm_generation){ReleaseSRWLockExclusive(&pcm_lock);return -1;}\n    *trimmed=0;\n    unsigned ceiling=(unsigned)(target_frames+1920)*2;\n    if(pcm_count>ceiling){\n        unsigned drop=pcm_count-(unsigned)(target_frames+480)*2;\n        pcm_head=(pcm_head+drop)%PCM_CAP;pcm_count-=drop;pcm_dropped+=drop/2;*trimmed=(int)(drop/2);\n    }\n    unsigned take=pcm_count<count?pcm_count:count;\n    for(unsigned i=0;i<take;++i)out[i]=pcm_ring[(pcm_head+i)%PCM_CAP];\n    for(unsigned i=take;i<count;++i)out[i]=0.f;\n    pcm_head=(pcm_head+take)%PCM_CAP;pcm_count-=take;pcm_silence+=(count-take)/2;\n    ReleaseSRWLockExclusive(&pcm_lock);return (int)(take/2);\n}\n/* LAN v3 worker only: consume complete real-audio blocks, never pad.\n   Recheck depth and bounded trim under the same lock. No callback calls this. */\nEXPORT int __cdecl chiaki_uwp_pcm_lan3_pull(uint32_t gen,float *out,int frames,int trim_request,int keep_frames,int *trimmed) {\n    if(!out||!trimmed||frames!=240||trim_request<0||trim_request>120||keep_frames<frames||keep_frames>9600)return -2;\n    *trimmed=0;\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(gen!=pcm_generation){ReleaseSRWLockExclusive(&pcm_lock);return -1;}\n    unsigned available=pcm_count/2;\n    if(available<(unsigned)frames){ReleaseSRWLockExclusive(&pcm_lock);return 0;}\n    unsigned drop=available>(unsigned)keep_frames?available-(unsigned)keep_frames:0;\n    if(drop>(unsigned)trim_request)drop=(unsigned)trim_request;\n    if(drop){pcm_head=(pcm_head+drop*2)%PCM_CAP;pcm_count-=drop*2;pcm_dropped+=drop;*trimmed=(int)drop;}\n    for(unsigned i=0;i<(unsigned)frames*2;++i)out[i]=pcm_ring[(pcm_head+i)%PCM_CAP];\n    pcm_head=(pcm_head+(unsigned)frames*2)%PCM_CAP;pcm_count-=(unsigned)frames*2;\n    ReleaseSRWLockExclusive(&pcm_lock);return frames;\n}\nEXPORT int __cdecl chiaki_uwp_pcm_metrics(uint32_t gen,uint8_t *out,int len) {\n    if(!out || (len!=40 && len!=88)) return -2;\n    AcquireSRWLockShared(&pcm_lock);\n    if(gen!=pcm_generation) { ReleaseSRWLockShared(&pcm_lock); return -1; }\n    uint64_t v[11]={pcm_count/2,pcm_decoded,pcm_dropped,pcm_silence,pcm_errors,pcm_packets,pcm_gaps,pcm_gap_sum,pcm_gap_max,pcm_late_max,pcm_late5};\n    for(unsigned i=0;i<(unsigned)len/8;++i) for(unsigned j=0;j<8;++j) out[8*i+j]=(uint8_t)(v[i]>>(8*j));\n    ReleaseSRWLockShared(&pcm_lock); return 0;\n}\n/* Returns the same five metrics plus the oldest unobserved producer notification.\n   This is only called by the opt-in event worker. */\nEXPORT int __cdecl chiaki_uwp_pcm_worker_snapshot(uint32_t gen,uint64_t *out,int count) {\n    if(!out||count!=6)return -2;\n    AcquireSRWLockExclusive(&pcm_lock);\n    if(gen!=pcm_generation){ReleaseSRWLockExclusive(&pcm_lock);return -1;}\n    out[0]=pcm_count/2;out[1]=pcm_decoded;out[2]=pcm_dropped;out[3]=pcm_silence;out[4]=pcm_errors;\n    out[5]=(uint64_t)pcm_wake_pending;pcm_wake_pending=0;\n    ReleaseSRWLockExclusive(&pcm_lock);return 0;\n}\n/* UI owns session start/stop and controller calls; no controller calls during cleanup. */\nEXPORT int __cdecl chiaki_uwp_pad(uint32_t buttons,int lx,int ly,int rx,int ry,int lt,int rt) {\n    AcquireSRWLockShared(&probe_lock);\n    bool connected=probe_stats[0]==2;\n    ReleaseSRWLockShared(&probe_lock);\n    if(!probe_started || !connected) return -1;\n    ChiakiControllerState s;\n    chiaki_controller_state_set_idle(&s);\n    s.buttons=buttons&0xffffu; s.left_x=(int16_t)lx; s.left_y=(int16_t)ly;\n    s.right_x=(int16_t)rx; s.right_y=(int16_t)ry;\n    s.l2_state=(uint8_t)lt; s.r2_state=(uint8_t)rt;\n    int rc=(int)chiaki_session_set_controller_state(&probe_session,&s);\n    if(!rc) ++pad_updates;\n    return rc;\n}\nEXPORT uint64_t __cdecl chiaki_uwp_pad_count(void) { return pad_updates; }\n/* Only on-device diagnostic text; omit likely credentials and dumps. */\nstatic void copy_diagnostic(char *dst,const char *msg) {\n    if(!msg) return;\n    char lower[256]; unsigned i=0;\n    for(;i<255 && msg[i];++i) { unsigned char c=(unsigned char)msg[i]; lower[i]=(char)((c>=\'A\'&&c<=\'Z\')?c+32:c); }\n    lower[i]=0;\n    if(strstr(lower,"key")||strstr(lower,"token")||strstr(lower,"auth")||strstr(lower,"nonce")||strstr(lower,"account")||strstr(lower,"pin")||strstr(lower,"secret")||strstr(lower,"hex")||strstr(lower,"cookie")) {\n        memcpy(dst,"[sensitive diagnostic omitted]",sizeof("[sensitive diagnostic omitted]")); return;\n    }\n    for(unsigned j=0;j<i;++j) { unsigned char c=(unsigned char)msg[j]; dst[j]=(c>=32&&c<127)?(char)c:\' \'; }\n    dst[i]=0;\n}\nEXPORT int __cdecl chiaki_uwp_last_logs(uint8_t *out,int len) {\n    if(!out||len!=512) return -2;\n    AcquireSRWLockShared(&probe_lock);\n    memcpy(out,last_warning,256); memcpy(out+256,last_error,256);\n    ReleaseSRWLockShared(&probe_lock); return 0;\n}\n\n/* Xbox haptics: separate lock, latest envelope only, no video/PCM waits. */\n#include <math.h>\nstatic SRWLOCK hap_lock=SRWLOCK_INIT;\nstatic struct {\n    int mode, live;\n    float lp[2], dc[2], low[2], high[2], prev[2], rumble[2], intensity, trigger_intensity;\n    float pcm_ms;\n    float precision_upper[2],precision_level[2];\n    uint8_t type[2], data[2][10];\n    uint64_t last_pcm, last_rumble, packets, rumble_events, trigger_events, bad_packets;\n} hap;\nstatic float hap_clamp(float v){return v<0?0:v>1?1:v;}\nstatic float hap_max(float a,float b){return a>b?a:b;}\nstatic float hap_intensity(ChiakiDualSenseEffectIntensity v){\n    switch(v){case Off:return 0;case Weak:return .33f;case Medium:return .5f;case Strong:return 1;default:return 1;}\n}\nstatic void hap_reset(int mode){\n    AcquireSRWLockExclusive(&hap_lock);memset(&hap,0,sizeof(hap));hap.mode=mode;hap.intensity=hap.trigger_intensity=1;ReleaseSRWLockExclusive(&hap_lock);\n}\nstatic void hap_event(ChiakiEvent *event){\n    AcquireSRWLockExclusive(&hap_lock);\n    switch(event->type){\n    case CHIAKI_EVENT_CONNECTED:hap.live=1;break;\n    case CHIAKI_EVENT_QUIT:hap.live=0;break;\n    case CHIAKI_EVENT_RUMBLE:\n        hap.rumble[0]=event->rumble.left/255.0f;hap.rumble[1]=event->rumble.right/255.0f;\n        hap.last_rumble=GetTickCount64();++hap.rumble_events;break;\n    case CHIAKI_EVENT_TRIGGER_EFFECTS:\n        hap.type[0]=event->trigger_effects.type_left;hap.type[1]=event->trigger_effects.type_right;\n        memcpy(hap.data[0],event->trigger_effects.left,10);memcpy(hap.data[1],event->trigger_effects.right,10);++hap.trigger_events;break;\n    case CHIAKI_EVENT_HAPTIC_INTENSITY:hap.intensity=hap_intensity(event->intensity);break;\n    case CHIAKI_EVENT_TRIGGER_INTENSITY:hap.trigger_intensity=hap_intensity(event->intensity);break;\n    default:break;\n    }\n    ReleaseSRWLockExclusive(&hap_lock);\n}\n/* Enhanced Precision: three overlapping bands at the existing 3 kHz PCM rate.\n   This produces motor amplitude commands, not an emulation of actuator frequency. */\nstatic float hap_precision_shape(float energy,float gate,float gain,float cap){\n    float x=hap_max(energy-gate,0.f);\n    float y=gain*x/(1.f+1.2f*x);\n    return y<cap?y:cap;\n}\nstatic void hap_precision_clear(unsigned c){\n    hap.dc[c]=hap.lp[c]=hap.precision_upper[c]=hap.precision_level[c]=0.f;\n    hap.low[c]=hap.high[c]=0.f;\n}\nstatic void hap_precision_frame(const uint8_t *buf,size_t count,uint64_t now){\n    if(!hap.last_pcm||now-hap.last_pcm>80){hap_precision_clear(0);hap_precision_clear(1);}\n    float lo[2]={0},mid[2]={0},hi[2]={0},sum[2]={0},peak[2]={0},raw[2]={0};\n    for(size_t i=0;i<count;i++)for(unsigned c=0;c<2;c++){\n        int16_t sample;memcpy(&sample,buf+4*i+2*c,2);\n        float x=sample/32768.f;raw[c]=hap_max(raw[c],fabsf(x));\n        hap.dc[c]+=.025f*(x-hap.dc[c]);x-=hap.dc[c];\n        hap.lp[c]+=.105f*(x-hap.lp[c]);\n        hap.precision_upper[c]+=.38f*(x-hap.precision_upper[c]);\n        float l=hap.lp[c],m=hap.precision_upper[c]-l,h=x-hap.precision_upper[c];\n        lo[c]+=l*l;mid[c]+=m*m;hi[c]+=h*h;sum[c]+=x*x;peak[c]=hap_max(peak[c],fabsf(x));\n    }\n    hap.pcm_ms=(float)count/3.f;\n    float releaseL=expf(-hap.pcm_ms/3.f),releaseR=expf(-hap.pcm_ms/2.f);\n    for(unsigned c=0;c<2;c++){\n        if(raw[c]<.0035f){hap_precision_clear(c);continue;}\n        float norm=1.f/(float)count;\n        float l=sqrtf(lo[c]*norm),m=sqrtf(mid[c]*norm),h=sqrtf(hi[c]*norm),level=sqrtf(sum[c]*norm);\n        /* Soft knee with useful low-amplitude resolution, and separate caps for the motors. */\n        float bass=hap_precision_shape(l,.006f,2.0f,.59f);\n        float body=hap_precision_shape(m,.005f,2.2f,.64f);\n        float texture=hap_precision_shape(h,.005f,2.8f,.78f);\n        float left=.94f*bass+.17f*body;\n        float right=.23f*body+.90f*texture;\n        /* Accentuate a real high-crest onset only; sustained tones do not retrigger it.\n           Suppress the slow motor on brief impacts to reduce mechanical tail. */\n        float rise=level-hap.precision_level[c];\n        if(level>.016f&&rise>.018f&&peak[c]>2.25f*level&&h>.009f){\n            float accent=hap_precision_shape(rise,.018f,1.8f,.12f);\n            left*=.72f;right+=accent;\n        }\n        hap.precision_level[c]=level>=hap.precision_level[c]?level:level+(hap.precision_level[c]-level)*.3f;\n        if(left>.62f)left=.62f;\n        if(right>.80f)right=.80f;\n        hap.low[c]=left<.007f?0.f:(left>=hap.low[c]?left:left+(hap.low[c]-left)*releaseL);\n        hap.high[c]=right<.007f?0.f:(right>=hap.high[c]?right:right+(hap.high[c]-right)*releaseR);\n    }\n    hap.last_pcm=now;++hap.packets;\n}\n\nstatic void hap_frame(uint8_t *buf,size_t size,void *user){\n    (void)user;\n    AcquireSRWLockExclusive(&hap_lock);\n    if(hap.mode<2){ReleaseSRWLockExclusive(&hap_lock);return;}\n    if(!buf||!size||size%4||size>4096){++hap.bad_packets;ReleaseSRWLockExclusive(&hap_lock);return;}\n    uint64_t now=GetTickCount64();\n    if(hap.mode==4){hap_precision_frame(buf,size/4,now);ReleaseSRWLockExclusive(&hap_lock);return;}\n    if(!hap.last_pcm||now-hap.last_pcm>80){memset(hap.lp,0,sizeof(hap.lp));memset(hap.dc,0,sizeof(hap.dc));memset(hap.low,0,sizeof(hap.low));memset(hap.high,0,sizeof(hap.high));memset(hap.prev,0,sizeof(hap.prev));}\n    float lo[2]={0},hi[2]={0},peak[2]={0},rawPeak[2]={0};size_t count=size/4;\n    for(size_t i=0;i<count;i++)for(unsigned c=0;c<2;c++){\n        int16_t pcm;memcpy(&pcm,buf+i*4+c*2,2);float x=pcm/32768.0f;rawPeak[c]=hap_max(rawPeak[c],fabsf(x));\n        hap.dc[c]+=.025f*(x-hap.dc[c]);x-=hap.dc[c];\n        hap.lp[c]+=.19f*(x-hap.lp[c]);float l=hap.lp[c],h=x-l;\n        lo[c]+=l*l;hi[c]+=h*h;peak[c]=hap_max(peak[c],fabsf(x-hap.prev[c]));hap.prev[c]=x;\n    }\n    hap.pcm_ms=(float)count/3.0f;\n    for(unsigned c=0;c<2;c++){\n        float l=sqrtf(lo[c]/(float)count),h=sqrtf(hi[c]/(float)count);\n        if(hap.mode==2){\n            /* A silent source packet must not prolong previous filter energy. */\n            if(rawPeak[c]<.003f){hap.low[c]=hap.high[c]=hap.lp[c]=hap.dc[c]=hap.prev[c]=0.f;continue;}\n            /* Less gain on tiny signals, asymmetric peak caps, no artificial impact hold. */\n            float x=hap_max(l-.007f,0.f),y=hap_max(h-.009f,0.f);\n            l=.68f*x/(x+.24f); h=.82f*y/(y+.18f);\n            /* A real transient may accent the high motor, but never prolong it. */\n            if(y>0.015f)h=hap_clamp(h+0.06f*hap_clamp(peak[c]-h));\n            if(h>.82f)h=.82f;\n            float releaseL=expf(-hap.pcm_ms/5.0f),releaseH=expf(-hap.pcm_ms/3.0f);\n            hap.low[c]=x==0.f?0.f:(l>=hap.low[c]?l:l+(hap.low[c]-l)*releaseL);\n            hap.high[c]=y==0.f?0.f:(h>=hap.high[c]?h:h+(hap.high[c]-h)*releaseH);\n            continue;\n        }\n        /* Soft compression with dead zone; transient accent on high band. */\n        l=l>.0025f?hap_clamp(sqrtf(l-.0025f)*1.65f):0;\n        h=h>.0025f?hap_clamp(sqrtf(h-.0025f)*1.45f+peak[c]*.18f):0;\n        hap.low[c]=l>hap.low[c]?l:hap.low[c]*.58f+l*.42f;\n        hap.high[c]=h>hap.high[c]?h:hap.high[c]*.40f+h*.60f;\n    }\n    hap.last_pcm=now;++hap.packets;ReleaseSRWLockExclusive(&hap_lock);\n}\n\n/* Resistance/weapon effects are NOT vibration. Xbox cannot reproduce force.\n   Only documented vibration modes are eligible; unknown modes are silent. */\nstatic float hap_trigger(unsigned c,float p,uint64_t now){\n    const uint8_t *d=hap.data[c];unsigned t=hap.type[c];(void)now;\n    if(p<.035f||hap.trigger_intensity<=0)return 0;\n    if(t==0x26){\n        unsigned zone=(unsigned)(hap_clamp(p)*10);if(zone>9)zone=9;\n        unsigned mask=d[0]|((unsigned)d[1]<<8);if(!(mask&(1u<<zone))||!d[8])return 0;\n        uint32_t packed=d[2]|((uint32_t)d[3]<<8)|((uint32_t)d[4]<<16)|((uint32_t)d[5]<<24);\n        return (((packed>>(3*zone))&7)+1)/8.0f*.85f;\n    }\n    /* Legacy/unknown effects are deliberately skipped until verified. */\n    return 0;\n}\n\n/* Result: four levels 0..1000, counts, source, effect modes, freshness. */\nEXPORT int __cdecl chiaki_uwp_haptics_read(uint64_t *out,int count,int lt,int rt,int strength,int detail,int triggers){\n    if(!out||count!=12)return -1;\n    AcquireSRWLockShared(&hap_lock);\n    memset(out,0,12*sizeof(uint64_t));uint64_t now=GetTickCount64();\n    out[4]=hap.rumble_events;out[5]=hap.packets;out[6]=hap.trigger_events;out[7]=hap.bad_packets;\n    out[9]=hap.type[0];out[10]=hap.type[1];out[11]=hap.last_pcm?now-hap.last_pcm:999999;\n    if(hap.live&&hap.mode){\n        float a[4]={0},gain=hap_clamp(strength/200.0f)*2,det=hap_clamp(detail/100.0f),tg=hap_clamp(triggers/100.0f);\n        float tightHold=hap_max(12.f,hap.pcm_ms+4.f);if(tightHold>32.f)tightHold=32.f;\n        float precisionHold=hap_max(10.f,hap.pcm_ms+3.f);if(precisionHold>32.f)precisionHold=32.f;\n        float timeout=hap.mode==4?precisionHold+8.f:hap.mode==2?tightHold+12.f:75.f;\n        int pcm=hap.mode>=2&&hap.last_pcm&&now-hap.last_pcm<=timeout;\n        int classic=hap.last_rumble&&now-hap.last_rumble<=5000;\n        if(classic){a[0]=hap.rumble[0];a[1]=hap.rumble[1];out[8]=1;}\n        if(pcm){\n            float hold=hap.mode==4?precisionHold:hap.mode==2?tightHold:20.f;\n            float fade=hap_clamp((timeout-(float)(now-hap.last_pcm))/(timeout-hold));\n            /* Do not double the transient or resurrect stale classic commands while PCM is active. */\n            if(hap.mode==2||hap.mode==4){a[0]=a[1]=0;classic=0;}\n            float low=hap_max(hap.low[0],hap.low[1]),high=hap_max(hap.high[0],hap.high[1]);\n            float l=fade*hap.intensity*(low*.83f+high*.17f),r=fade*hap.intensity*(high*.80f+low*.20f)*det;\n            if(hap.mode==2){l=fade*hap.intensity*(low*.90f+high*.10f);r=fade*hap.intensity*(high*.93f+low*.07f)*det;}\n            if(hap.mode==4){\n                // Preserve independent band envelopes. Do not add two channels or double-count classic rumble.\n                l=fade*hap.intensity*low;r=fade*hap.intensity*high*det;\n            }\n            /* max rather than sum avoids doubling games that send both signals. */\n            a[0]=hap_max(a[0],l);a[1]=hap_max(a[1],r);out[8]=classic?3:2;\n            // Haptic PCM is grip feedback; never synthesize trigger vibration from it.\n        }\n        if(hap.mode>=2){\n            if(hap.intensity<=0)a[0]=a[1]=0;\n            a[2]=hap_max(a[2],hap_trigger(0,hap_clamp(lt/255.0f),now))*tg*hap.trigger_intensity;\n            a[3]=hap_max(a[3],hap_trigger(1,hap_clamp(rt/255.0f),now))*tg*hap.trigger_intensity;\n        }\n        if(hap.mode==2){\n            /* PCM recently seen but now missing: do not restart a stale classic effect. */\n            if(!pcm&&hap.last_pcm&&hap.last_rumble<=hap.last_pcm){a[0]=a[1]=0;out[8]=0;}\n            a[2]*=.55f;a[3]*=.55f;\n            /* Avoid sending extremely weak residual motor values. */\n            for(unsigned i=0;i<4;i++)if(a[i]*gain<.025f)a[i]=0;\n        }\n        if(hap.mode==4){\n            if(!pcm){\n                // Only accept a newer explicit classic event; never resurrect an old effect on PCM timeout.\n                if(hap.last_pcm&&hap.last_rumble<=hap.last_pcm){a[0]=a[1]=0;out[8]=0;}\n                else {a[0]*=.65f;a[1]*=.75f;}\n            }\n            a[2]*=.45f;a[3]*=.45f;\n            for(unsigned i=0;i<4;i++)if(a[i]*gain<.014f)a[i]=0;\n        }\n        for(unsigned i=0;i<4;i++)out[i]=(uint64_t)(hap_clamp(a[i]*gain)*1000.0f+.5f);\n    }\n    ReleaseSRWLockShared(&hap_lock);return 0;\n}\n\nstatic void stream_event(ChiakiEvent *event, void *user) {\n    (void)user;\n    hap_event(event);\n    if(event->type==CHIAKI_EVENT_VIDEO_FEC_FAILURE){\n        AcquireSRWLockExclusive(&video_lock);++video_fec_failures;ReleaseSRWLockExclusive(&video_lock);\n    }\n    AcquireSRWLockExclusive(&probe_lock);\n    if (event->type == CHIAKI_EVENT_CONNECTED) probe_stats[0] = 2;\n    else if (event->type == CHIAKI_EVENT_LOGIN_PIN_REQUEST) probe_stats[0] = 3;\n    else if (event->type == CHIAKI_EVENT_QUIT) {\n        probe_stats[0] = 4;\n        probe_stats[1] = (uint64_t)event->quit.reason;\n    }\n    ReleaseSRWLockExclusive(&probe_lock);\n}\n/* v039: byte counters only; no packet content is stored or logged. */\n#define UWP_METER_FLAGS 0\n#define UWP_METER_FIELDS 12\nstatic SRWLOCK uwp_meter_lock=SRWLOCK_INIT;\nstatic uint64_t uwp_meter[UWP_METER_FIELDS];\nstatic uint64_t uwp_meter_start;\nstatic bool uwp_meter_active;\nstatic volatile LONG hud78;\nEXPORT void __cdecl chiaki78_hud(int on){\n    InterlockedExchange(&hud78,on?1:0);\n}\nstatic bool meter78(void){return InterlockedCompareExchange(&hud78,0,0)!=0;}\nstatic void uwp_meter_reset(void){\n    AcquireSRWLockExclusive(&uwp_meter_lock);\n    memset(uwp_meter,0,sizeof(uwp_meter));uwp_meter_start=0;uwp_meter_active=false;\n    ReleaseSRWLockExclusive(&uwp_meter_lock);\n}\nstatic void uwp_meter_begin(void){\n    AcquireSRWLockExclusive(&uwp_meter_lock);\n    if(!uwp_meter_active){uwp_meter_start=GetTickCount64();uwp_meter_active=true;}\n    ReleaseSRWLockExclusive(&uwp_meter_lock);\n}\n/* Preserve the original Winsock result and last error on failed reads. */\nint chiaki_uwp_meter_datagram(int result){\n    if(result<=0 || !meter78())return result;\n    AcquireSRWLockExclusive(&uwp_meter_lock);\n    if(uwp_meter_active){uwp_meter[2]+=(uint64_t)result;++uwp_meter[3];}\n    ReleaseSRWLockExclusive(&uwp_meter_lock);return result;\n}\nvoid chiaki_uwp_meter_video(uint64_t bytes,unsigned unit,unsigned total,unsigned fec){\n    if(!meter78())return;\n    AcquireSRWLockExclusive(&uwp_meter_lock);\n    if(uwp_meter_active){\n        if(!total||fec>total||unit>=total){uwp_meter[6]+=bytes;++uwp_meter[9];}\n        else if(unit>=total-fec){uwp_meter[5]+=bytes;++uwp_meter[8];}\n        else {uwp_meter[4]+=bytes;++uwp_meter[7];}\n    }\n    ReleaseSRWLockExclusive(&uwp_meter_lock);\n}\nvoid chiaki_uwp_meter_audio(uint64_t bytes){\n    if(!meter78())return;\n    AcquireSRWLockExclusive(&uwp_meter_lock);\n    if(uwp_meter_active){uwp_meter[10]+=bytes;++uwp_meter[11];}\n    ReleaseSRWLockExclusive(&uwp_meter_lock);\n}\nEXPORT int __cdecl chiaki_uwp_traffic_stats(uint64_t *out,int count){\n    if(!out||count!=UWP_METER_FIELDS)return -1;\n    AcquireSRWLockShared(&uwp_meter_lock);\n    memcpy(out,uwp_meter,sizeof(uwp_meter));out[0]=UWP_METER_FLAGS;\n    out[1]=uwp_meter_active?GetTickCount64()-uwp_meter_start:0;\n    ReleaseSRWLockShared(&uwp_meter_lock);return 0;\n}\n\nstatic uint64_t video_first_tick, video_first_size;\nstatic bool stream_video(uint8_t *buf, size_t size, int32_t lost, bool recovered, void *user) {\n    (void)user;\n    if (!buf || !size) return false;\n    const unsigned nal78=video_nals(buf,size);\n    if(!(nal78&1)){\n        video_queue(buf,size,lost,recovered,nal78);\n        return true;\n    }\n    AcquireSRWLockExclusive(&probe_lock);\n    if(!probe_stats[2]) { video_first_tick=GetTickCount64(); video_first_size=(uint64_t)size; uwp_meter_begin(); }\n    ++probe_stats[2]; probe_stats[3] += size;\n    if (lost > 0) probe_stats[4] += (uint64_t)lost;\n    if (recovered) ++probe_stats[5];\n    ReleaseSRWLockExclusive(&probe_lock);\n    video_queue(buf,size,lost,recovered,nal78);\n    return true;\n}\nstatic void stream_audio_header(ChiakiAudioHeader *header, void *user) {\n    (void)user;\n    AcquireSRWLockExclusive(&probe_lock);\n    probe_stats[8] = header->rate; probe_stats[9] = header->channels;\n    ReleaseSRWLockExclusive(&probe_lock);\n    pcm_header(header);\n}\nstatic void stream_audio(uint8_t *buf, size_t size, void *user) {\n    (void)user;\n    if (!buf || !size) return;\n    AcquireSRWLockExclusive(&probe_lock);\n    ++probe_stats[6]; probe_stats[7] += size;\n    ReleaseSRWLockExclusive(&probe_lock);\n    pcm_decode(buf,size);\n}\n/* Numeric-only network diagnostics; no raw protocol data or credentials exported. */\n#define NET_FIELDS 36\nstatic uint64_t net_stats[NET_FIELDS];\nstatic bool ack78, want20;\nbool chiaki78_want20(void){return want20;}\nvoid chiaki78_negotiation(unsigned status){\n    AcquireSRWLockExclusive(&probe_lock);\n    net_stats[34]=status;\n    ReleaseSRWLockExclusive(&probe_lock);\n}\nbool chiaki78_ack_enabled(void){ return ack78; }\nvoid chiaki78_launch(unsigned version,unsigned kbps){\n    AcquireSRWLockExclusive(&probe_lock);\n    net_stats[28]=version; net_stats[29]=kbps;\n    ReleaseSRWLockExclusive(&probe_lock);\n}\nvoid chiaki78_ack(unsigned kbps,unsigned bytes,unsigned status){\n    AcquireSRWLockExclusive(&probe_lock);\n    net_stats[30]=kbps; net_stats[31]=bytes; net_stats[32]=status;\n    ReleaseSRWLockExclusive(&probe_lock);\n}\nvoid chiaki78_quality(bool has_target,uint32_t target,bool has_rtt,double rtt){\n    AcquireSRWLockExclusive(&probe_lock);\n    net_stats[33]=has_target ? 1u : 2u;\n    if(has_target){\n        if(!net_stats[1]) net_stats[3]=net_stats[4]=target;\n        else {\n            if(target<net_stats[3])net_stats[3]=target;\n            if(target>net_stats[4])net_stats[4]=target;\n            if(target!=net_stats[2])++net_stats[13];\n        }\n        net_stats[2]=target; ++net_stats[1]; net_stats[14]=GetTickCount64();\n    }\n    net_stats[5]=has_rtt && rtt>=0 && rtt<1000000;\n    net_stats[6]=net_stats[5]?(uint64_t)(rtt*1000.0+0.5):0;\n    ReleaseSRWLockExclusive(&probe_lock);\n}\n\n/* 0=requested kbps, 1=target reports, 2=last raw target, 3=min, 4=max,\n   5=RTT field valid, 6=RTT field *1000, 7=raw windows, 8=raw received,\n   9=raw lost, 10=send log windows, 11=reported received, 12=reported lost,\n   13=target change count, 14=last quality tick. Counts are cumulative. */\nstatic bool net_uint(const char *msg,const char *key,uint64_t *v){\n    const char *p=strstr(msg,key);if(!p)return false;p+=strlen(key);while(*p==\' \')++p;\n    if(*p<\'0\'||*p>\'9\')return false;\n    char *end=NULL;unsigned long long x=strtoull(p,&end,10);if(end==p)return false;*v=(uint64_t)x;return true;\n}\nstatic bool net_log_locked(const char *msg){\n    uint64_t a,b;\n    if(!msg)return false;\n    if(strstr(msg,"UWP_V045_TRANSPORT ")){\n        uint64_t x,y;if(net_uint(msg,"socket=",&x)&&net_uint(msg,"window=",&y)){net_stats[20]=1;net_stats[21]=x;net_stats[22]=y;}return true;\n    }\n    if(strstr(msg,"UWP_V045_PROBE ")){\n        uint64_t x,y,z;if(net_uint(msg,"mtu_in=",&x)&&net_uint(msg,"mtu_out=",&y)&&net_uint(msg,"rtt_us=",&z)){net_stats[23]=1;net_stats[24]=x;net_stats[25]=y;net_stats[26]=z;}return true;\n    }\n    if(strstr(msg,"UWP_START_HINT raw=")){if(net_uint(msg,"raw=",&a)){net_stats[18]=a;++net_stats[19];}return true;}\n    if(strstr(msg,"UWP_NET_RAW received=")){\n        if(net_uint(msg,"received=",&a)&&net_uint(msg,"lost=",&b)){++net_stats[7];net_stats[8]+=a;net_stats[9]+=b;}return true;\n    }\n    if(strstr(msg,"Sending Congestion Control Packet")){\n        if(net_uint(msg,"received:",&a)&&net_uint(msg,"lost:",&b)){++net_stats[10];net_stats[11]+=a;net_stats[12]+=b;}return true;\n    }\n    return false;\n}\nEXPORT int __cdecl chiaki_uwp_network_stats(uint64_t *out,int count){\n    if(!out||count!=NET_FIELDS)return -1;\n    AcquireSRWLockShared(&probe_lock);memcpy(out,net_stats,sizeof(net_stats));\n    uint64_t now=GetTickCount64();\n    out[14]=out[1]?now-out[14]:0;\n    out[15]=probe_stats[2]?now-video_first_tick:0;out[16]=probe_stats[3];out[17]=probe_stats[2]?video_first_size:0;\n    ReleaseSRWLockShared(&probe_lock);return 0;\n}\n\nstatic void stream_log(ChiakiLogLevel level, const char *msg, void *user) {\n    (void)user;\n    /* No raw network messages, key material, or hexdumps are exported. */\n    AcquireSRWLockExclusive(&probe_lock);\n    if(net_log_locked(msg)){ReleaseSRWLockExclusive(&probe_lock);return;}\n    if (level == CHIAKI_LOG_WARNING) { ++probe_stats[10]; copy_diagnostic(last_warning,msg); }\n    if (level == CHIAKI_LOG_ERROR) { ++probe_stats[11]; copy_diagnostic(last_error,msg); }\n    if (msg) {\n        if (strstr(msg, "Senkusha") && probe_stats[12] < 3) probe_stats[12] = 3;\n        else if (!strncmp(msg, "StreamConnection", 16)) probe_stats[12] = 4;\n        else if (!strncmp(msg, "Ctrl", 4) && probe_stats[12] < 2) probe_stats[12] = 2;\n    }\n    ReleaseSRWLockExclusive(&probe_lock);\n}\n\n/* Wake only: a bounded local unicast discovery send, no streaming session. */\nEXPORT int __cdecl chiaki_uwp_wake(const char *host,const uint8_t *record,int len){\n    if(probe_started||!host||!record||len!=PAIR_BYTES)return 2401;\n    if((uint32_t)(record[0]|((uint32_t)record[1]<<8)|((uint32_t)record[2]<<16)|((uint32_t)record[3]<<24))!=CHIAKI_TARGET_PS5_1)return 2402;\n    uint64_t key=0;unsigned n=0;\n    /* Registration stores the ASCII hexadecimal key in a 16-byte field. */\n    for(;n<16&&record[8+n];++n){\n        unsigned ch=record[8+n],v;\n        if(ch>=\'0\'&&ch<=\'9\')v=ch-\'0\';else if(ch>=\'a\'&&ch<=\'f\')v=ch-\'a\'+10;else if(ch>=\'A\'&&ch<=\'F\')v=ch-\'A\'+10;else return 2403;\n        key=(key<<4)|v;\n    }\n    if(!n)return 2403;\n    ChiakiLog log;chiaki_log_init(&log,0,NULL,NULL);\n    ChiakiErrorCode err=chiaki_discovery_wakeup(&log,NULL,host,key,true);\n    SecureZeroMemory(&key,sizeof(key));\n    return err==CHIAKI_ERR_SUCCESS?0:2500+(int)err;\n}\n\nextern void chiaki_uwp_set_start_bitrate_hint(uint32_t value);\nextern void chiaki_uwp_set_min_bandwidth_hint(unsigned value);\nEXPORT int __cdecl chiaki_uwp_stream_start(const char *host, const uint8_t *record, int len, int bitrate_kbps, int codec_mode, int hap_mode, int fixed_target) {\n    /* Internal control session only. The UI never offers this as a video preset. */\n    const bool rest79 = fixed_target==128 && bitrate_kbps==5000 && codec_mode==0 && hap_mode==0;\n    if(rest79)fixed_target=0;\n    if(codec_mode<0 || codec_mode>2)return 2004;\n    if(fixed_target<0||fixed_target>127||((fixed_target&7)&&bitrate_kbps==0)||((fixed_target&4)&&bitrate_kbps<50000))return 2005;\n    bool version20=(fixed_target&64)!=0;\n    bool use_ack=(fixed_target&32)!=0;\n    if(!rest79 && (!use_ack || bitrate_kbps<=0))return 2005;\n    bool wide_window=(fixed_target&8)!=0;\n    bool encoder5=(fixed_target&16)!=0 && codec_mode==2;\n    unsigned min_bw=(fixed_target&4)?50000u:0u;fixed_target&=3;\n    if (probe_started || !host || !record || len != PAIR_BYTES) return 2001;\n    if (!rest79 && (bitrate_kbps < 100000 || bitrate_kbps > 250000 || bitrate_kbps % 50000 != 0)) return 2003;\n    if ((uint32_t)(record[0] | ((uint32_t)record[1]<<8) | ((uint32_t)record[2]<<16) | ((uint32_t)record[3]<<24)) != CHIAKI_TARGET_PS5_1) return 2002;\n    AcquireSRWLockExclusive(&probe_lock);\n    memset(probe_stats, 0, sizeof(probe_stats));\n    ack78=use_ack;want20=version20;\n    memset(net_stats,0,sizeof(net_stats));\n    net_stats[35]=(version20?2:0)+(use_ack?1:0);\n    video_first_tick=video_first_size=0;\n    memset(last_warning,0,sizeof(last_warning)); memset(last_error,0,sizeof(last_error)); pad_updates=0;\n    probe_stats[0] = 1; probe_stats[12] = 1;\n    ReleaseSRWLockExclusive(&probe_lock);\n    uwp_meter_reset(); hap_reset(hap_mode>=0&&hap_mode<=4?hap_mode:0);\n    video_reset(); pcm_reset(); video_hevc=codec_mode!=0;\n    ChiakiConnectInfo info = {0};\n    info.ps5 = true; info.host = host;\n    info.enable_dualsense=hap_mode>=2;\n    memcpy(info.regist_key, record + 8, 16);\n    memcpy(info.morning, record + 24, 16);\n    chiaki_connect_video_profile_preset(&info.video_profile, CHIAKI_VIDEO_RESOLUTION_PRESET_1080p, CHIAKI_VIDEO_FPS_PRESET_60);\n    info.video_profile.codec = codec_mode==2 ? CHIAKI_CODEC_H265_HDR : (video_hevc ? CHIAKI_CODEC_H265 : CHIAKI_CODEC_H264);\n    /* 0 uses upstream\'s standard 1080p60 preset; manual is a launch target, not CBR. */\n    if (bitrate_kbps) info.video_profile.bitrate = (unsigned)bitrate_kbps;\n    AcquireSRWLockExclusive(&probe_lock);net_stats[0]=info.video_profile.bitrate;net_stats[27]=encoder5?1:2;ReleaseSRWLockExclusive(&probe_lock);\n    info.video_profile_auto_downgrade = false;\n    /* Existing Chiaki loss-report ceiling; fixed target does NOT force encoder CBR.\n       Do not disable periodic congestion reports, FEC, IDR or local frame statistics. */\n    info.packet_loss_max = (fixed_target==1||fixed_target==2) ? 0.0f : 0.05f;\n    info.enable_idr_on_fec_failure = true;\n    chiaki_log_init(&probe_log, CHIAKI_LOG_INFO | CHIAKI_LOG_WARNING | CHIAKI_LOG_ERROR, stream_log, NULL);\n    ChiakiErrorCode err = chiaki_session_init(&probe_session, &info, &probe_log);\n    SecureZeroMemory(&info, sizeof(info));\n    if (err != CHIAKI_ERR_SUCCESS) return 2100 + (int)err;\n    chiaki_session_set_event_cb(&probe_session, stream_event, NULL);\n    chiaki_session_set_video_sample_cb(&probe_session, stream_video, NULL);\n    ChiakiAudioSink sink = {0};\n    sink.header_cb = stream_audio_header; sink.frame_cb = stream_audio;\n    chiaki_session_set_audio_sink(&probe_session, &sink);\n    if(hap_mode>=2){ChiakiAudioSink hs={0};hs.frame_cb=hap_frame;chiaki_session_set_haptics_sink(&probe_session,&hs);}\n    chiaki_uwp_set_start_bitrate_hint((fixed_target==2||fixed_target==3)?(uint32_t)bitrate_kbps:0u);\n    chiaki_uwp_set_min_bandwidth_hint(min_bw);\n    extern void chiaki_uwp_set_wide_window(int enabled);\n    chiaki_uwp_set_wide_window(wide_window?1:0);\n    extern void chiaki_uwp_set_encoder_profile5(int enabled);\n    chiaki_uwp_set_encoder_profile5(encoder5?1:0);\n    err = chiaki_session_start(&probe_session);\n    if (err != CHIAKI_ERR_SUCCESS) {\n        chiaki_session_fini(&probe_session);\n        SecureZeroMemory(&probe_session, sizeof(probe_session));\n        return 2200 + (int)err;\n    }\n    probe_started = true;\n    return 0;\n}\n/* Managed UI owns the session lifecycle, and calls this only before stop. */\nEXPORT int __cdecl chiaki_uwp_stream_sleep(void) {\n    if (!probe_started) return -1;\n    AcquireSRWLockShared(&probe_lock);\n    bool connected = probe_stats[0] == 2;\n    ReleaseSRWLockShared(&probe_lock);\n    if (!connected) return -2;\n    return (int)chiaki_session_goto_bed(&probe_session);\n}\n\nEXPORT int __cdecl chiaki_uwp_stream_stop(void) {\n    if (!probe_started) return 0;\n    AcquireSRWLockShared(&probe_lock);\n    bool ended = probe_stats[0] == 4;\n    ReleaseSRWLockShared(&probe_lock);\n    if (!ended) {\n        ChiakiErrorCode err = chiaki_session_stop(&probe_session);\n        if (err != CHIAKI_ERR_SUCCESS) return 2300 + (int)err;\n    }\n    ChiakiErrorCode err = chiaki_session_join(&probe_session);\n    if (err != CHIAKI_ERR_SUCCESS) return 2400 + (int)err;\n    chiaki_session_fini(&probe_session);\n    SecureZeroMemory(&probe_session, sizeof(probe_session));\n    probe_started = false;\n    hap_reset(0);\n    video_reset(); pcm_reset();\n    return 0;\n}\nEXPORT int __cdecl chiaki_uwp_stream_stats(uint8_t *out, int len) {\n    if (!out || len != PROBE_FIELDS * 8) return 2003;\n    AcquireSRWLockShared(&probe_lock);\n    for (unsigned i=0; i<PROBE_FIELDS; ++i)\n        for (unsigned j=0; j<8; ++j) out[i*8+j] = (uint8_t)(probe_stats[i] >> (j*8));\n    ReleaseSRWLockShared(&probe_lock);\n    return 0;\n}\n'

from pathlib import Path
p=Path('upstream/lib/uwp_link_probe.c')
s=p.read_text(encoding='utf-8')
assert 'chiaki_uwp_pair(' in s and 'chiaki_uwp_stream_start(' not in s
p.write_text(s+'\n'+bridge,encoding='utf-8')
print('Video queue and stream lifecycle prepared.')


print('Fixed bitrate source audit (pinned upstream, no protocol modifications):',flush=True)
for rel in ('session.c','streamconnection.c','congestioncontrol.c'):
    source=Path('upstream/lib/src')/rel
    lines=source.read_text(encoding='utf-8').splitlines()
    selected=set()
    for i,line in enumerate(lines):
        if any(x in line for x in ('packet_loss_max','chiaki_takion_send_congestion','chiaki_packet_stats_get','target_bitrate')):
            selected.update(range(max(0,i-2),min(len(lines),i+4)))
    for i in sorted(selected):print(f'{rel}:{i+1}: {lines[i]}',flush=True)
    if rel=='congestioncontrol.c' and not any('packet_loss_max' in line for line in lines):
        raise RuntimeError('Expected existing congestion loss cap was not found; review source before proceeding.')


# Instrument only the existing numeric log sites on the exact pinned CI checkout.
import re
from pathlib import Path
src=Path('upstream/lib/src')
def promote_numeric_log(path,marker):
    s=path.read_text(encoding='utf-8')
    # The first argument is a simple existing logger expression; do not alter arguments.
    pat=re.compile(r'\bCHIAKI_LOG([VDI])(?=\s*\(\s*[^,;]+,\s*"'+re.escape(marker)+r')')
    matches=list(pat.finditer(s))
    if len(matches)!=1:return False
    m=matches[0];s=s[:m.start()]+'CHIAKI_LOGI'+s[m.end():]
    path.write_text(s,encoding='utf-8');print('Numeric log enabled:',path.name,marker,flush=True);return True
quality=promote_numeric_log(src/'streamconnection.c','StreamConnection received connection quality:')
report=False
for rel in ('congestioncontrol.c','takion.c'):
    report=promote_numeric_log(src/rel,'Sending Congestion Control Packet') or report
# Raw packet counts: instrument the existing stats read before any loss cap.
# Only insert if a unique standalone call exposes both counters, and the logger
# can be derived from the existing Takion send call plus the declared Takion log field.
p=src/'congestioncontrol.c';s=p.read_text(encoding='utf-8')
reads=list(re.finditer(r'(?m)^(?P<indent>[ \t]*)chiaki_packet_stats_get\((?P<args>[^;{}]+)\);',s))
sends=list(re.finditer(r'\bchiaki_takion_send_congestion\(\s*(?P<tak>[A-Za-z_]\w*(?:(?:->|\.)[A-Za-z_]\w*)*)\s*,',s))
raw=False
if len(reads)==1 and len(sends)==1:
    m=reads[0];args=m['args'];tak=sends[0]['tak']
    received=re.findall(r'&\s*([A-Za-z_]\w*receiv\w*|received\w*)\b',args,re.I)
    lost=re.findall(r'&\s*([A-Za-z_]\w*lost\w*|lost\w*|[A-Za-z_]\w*loss\w*|loss\w*)\b',args,re.I)
    header=Path('upstream/lib/include/chiaki/takion.h').read_text(encoding='utf-8')
    if len(received)==len(lost)==1 and re.search(r'\bChiakiLog\s*\*\s*log\s*;',header) and m.start()<sends[0].start():
        # preserve a possible unbraced conditional by wrapping the call and log together
        text=m['indent']+'do { '+m.group(0).strip()+' CHIAKI_LOGI(('+tak+')->log, "UWP_NET_RAW received=%llu lost=%llu", (unsigned long long)'+received[0]+', (unsigned long long)'+lost[0]+'); } while(0);'
        s=s[:m.start()]+text+s[m.end():];p.write_text(s,encoding='utf-8');raw=True
print('Network diagnostic hooks: quality=',quality,'send counts=',report,'raw counts=',raw,flush=True)
if not quality:print('WARNING: quality log marker not found; PS5 target will display unavailable.',flush=True)
# Record actual launch specification / cap implementation without printing any runtime credentials.
for rel in ('launchspec.c','session.c','streamconnection.c','congestioncontrol.c','takion.c'):
    lines=(src/rel).read_text(encoding='utf-8').splitlines();indices=set()
    for i,line in enumerate(lines):
        if any(k in line for k in ('target_bitrate','bwKbps','adaptiveStreamMode','packet_loss_max','chiaki_packet_stats_get','Sending Congestion Control Packet','UWP_NET_RAW','chiaki_takion_send_congestion')):
            indices.update(range(max(0,i-2),min(len(lines),i+4)))
    for i in sorted(indices):print(f'net-audit {rel}:{i+1}: {lines[i]}',flush=True)



# Run on the actual pinned checkout, before CMake. Refuse to guess if the
# control header plaintext/encryption layout differs from the audited source.
def patch_ctrl(s):
    if s.count('RP-StartBitrate: ')!=1:
        raise RuntimeError('v037: expected exactly one RP-StartBitrate header')
    pat=re.compile(r'(?m)^(?P<i>[ \t]*)uint8_t\s+bitrate\[4\]\s*=\s*\{\s*0\s*\}\s*;\s*\n[ \t]*uint8_t\s+bitrate_enc\[4\]\s*=\s*\{\s*0\s*\}\s*;\s*\n[ \t]*err\s*=\s*chiaki_rpcrypt_encrypt\(\s*&session->rpcrypt\s*,\s*ctrl->crypt_counter_local\+\+\s*,\s*\(const uint8_t \*\)bitrate\s*,\s*bitrate_enc\s*,\s*4\s*\)\s*;')
    hits=list(pat.finditer(s))
    if len(hits)!=1:raise RuntimeError('v037: pinned ctrl.c bitrate plaintext/encryption shape differs; refusing unsafe patch')
    h=hits[0];i=h['i']; original=h.group(0)
    # The profile is in kbps. Header units are not independently confirmed;
    # this is an explicit little-endian raw-value experiment, not a CBR switch.
    extra='\n'.join([i+'uint32_t hint = chiaki_target_is_ps5(session->target) ? uwp_start_bitrate_hint : 0;',i+'bitrate[0] = (uint8_t)(hint & 0xffu);',i+'bitrate[1] = (uint8_t)((hint >> 8) & 0xffu);',i+'bitrate[2] = (uint8_t)((hint >> 16) & 0xffu);',i+'bitrate[3] = (uint8_t)((hint >> 24) & 0xffu);',i+'CHIAKI_LOGI(session->log, "UWP_START_HINT raw=%u", (unsigned)hint);'])
    split=original.index('\n'); s=s[:h.start()]+original[:split]+'\n'+extra+original[split:]+s[h.end():]
    # A single native session is serialized by the existing UWP bridge. Setter
    # is called after successful init and before creating the session thread.
    anchor=re.compile(r'(?m)^static ChiakiErrorCode ctrl_connect\(ChiakiCtrl \*ctrl\)\s*\n\{')
    matches=list(anchor.finditer(s))
    if len(matches)!=1:raise RuntimeError('v037: ctrl_connect definition not uniquely identified')
    pos=matches[0].start()
    s=s[:pos]+('/* UWP experiment: write only before the session thread starts. */\n'
               'static uint32_t uwp_start_bitrate_hint = 0;\n'
               'void chiaki_uwp_set_start_bitrate_hint(uint32_t value) { uwp_start_bitrate_hint = value; }\n\n')+s[pos:]
    return s

from pathlib import Path
import re
p=Path("upstream/lib/src/ctrl.c")
p.write_text(patch_ctrl(p.read_text(encoding="utf-8")),encoding="utf-8")
print("v037: verified RP-StartBitrate plaintext site patched; encryption/counter preserved",flush=True)


# v039: instrument only existing successful socket reads and receiver entries.
# Keep all protocol arguments, return values, validation and FEC logic intact.
# Missing/ambiguous hooks produce an explicit unavailable bit, never zero-as-data.
def code_mask(s):
    return re.sub(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',lambda m:''.join('\n' if c=='\n' else ' ' for c in m.group()),s)

def patch_udp(s):
    mask=code_mask(s)
    # direct Winsock calls only; no pointer calls, macro definitions or comments
    hits=[m for m in re.finditer(r'(?<![\w.>])\b(recvfrom|recv)\s*(?=\()',mask) if not mask[mask.rfind('\n',0,m.start())+1:m.start()].lstrip().startswith('#')]
    if not hits:return s,0
    # A prototype/definition would not be a call; reject it conservatively.
    for m in hits:
        line=mask[mask.rfind('\n',0,m.start())+1:m.start()].strip()
        if re.fullmatch(r'(?:extern\s+)?(?:int|ssize_t|long|SOCKET_ERROR)\s*(?:WSAAPI)?',line):return s,0
    for m in reversed(hits):
        name=m.group(1);s=s[:m.start()]+('UWP_METER_RECVFROM' if name=='recvfrom' else 'UWP_METER_RECV')+s[m.start()+len(name):]
    prefix='''/* v039 Windows socket accounting: result evaluated exactly once. */
extern int chiaki_uwp_meter_datagram(int result);
#define UWP_METER_RECV(...) chiaki_uwp_meter_datagram(recv(__VA_ARGS__))
#define UWP_METER_RECVFROM(...) chiaki_uwp_meter_datagram(recvfrom(__VA_ARGS__))
'''
    return prefix+s,len(hits)

def patch_receiver(s,name,video):
    mask=code_mask(s)
    pattern=r'\b'+re.escape(name)+r'\s*\((?P<args>[^;{}]*)\)\s*\{'
    hits=list(re.finditer(pattern,mask))
    if len(hits)!=1:return s,False
    h=hits[0];args=h['args'];p=re.findall(r'\b(?:const\s+)?ChiakiTakionAVPacket\s*\*\s*([A-Za-z_]\w*)',args)
    if len(p)!=1:return s,False
    p=p[0];body=s[h.end():]
    if video:
        decl='extern void chiaki_uwp_meter_video(uint64_t,unsigned,unsigned,unsigned);'
        # uint64_t is available at function scope through existing headers.
        stmt='if ('+p+') chiaki_uwp_meter_video((uint64_t)'+p+'->data_size,(unsigned)'+p+'->unit_index,(unsigned)'+p+'->units_in_frame_total,(unsigned)'+p+'->units_in_frame_fec);'
    else:
        decl='extern void chiaki_uwp_meter_audio(uint64_t);'
        stmt='if ('+p+') chiaki_uwp_meter_audio((uint64_t)'+p+'->data_size);'
    return s[:h.end()]+'\n    '+decl+'\n    '+stmt+'\n'+body,True

def install_traffic_hooks(root):
    src=root/'lib/src';hdr=(root/'lib/include/chiaki/takion.h').read_text(encoding='utf-8')
    flags=0
    p=src/'takion.c';s,n=patch_udp(p.read_text(encoding='utf-8'))
    if n:p.write_text(s,encoding='utf-8');flags|=1
    print('v039 Takion direct recv/recvfrom call sites:',n,flush=True)
    for rel,name,video,bit in [('videoreceiver.c','chiaki_video_receiver_av_packet',True,2),('audioreceiver.c','chiaki_audio_receiver_av_packet',False,4)]:
        fields=['data_size']+(['unit_index','units_in_frame_total','units_in_frame_fec'] if video else [])
        p=src/rel;ok=False
        if p.exists() and all(re.search(r'\b'+f+r'\b',hdr) for f in fields):
            s,ok=patch_receiver(p.read_text(encoding='utf-8'),name,video)
            if ok:p.write_text(s,encoding='utf-8');flags|=bit
        print('v039',rel,'hook available:',ok,flush=True)
    p=root/'lib/uwp_link_probe.c';s=p.read_text(encoding='utf-8')
    if s.count('#define UWP_METER_FLAGS 0')!=1:raise RuntimeError('Unexpected traffic meter flag declaration')
    p.write_text(s.replace('#define UWP_METER_FLAGS 0','#define UWP_METER_FLAGS '+str(flags),1),encoding='utf-8')
    print('v039 compiled traffic hook mask:',flags,flush=True)

install_traffic_hooks(Path('upstream'))


# v042: optional minBandwidth hint. Upstream meaning/units not established.
# Format is source-checked; default produces identical JSON bytes.
p=Path('upstream/lib/src/launchspec.c'); s=p.read_text(encoding='utf-8')
old=r'\"minBandwidth\":0,'; new=r'\"minBandwidth\":%u,'
args='launch_spec->bw_kbps_sent, launch_spec->mtu, launch_spec->rtt,'
assert s.count(old)==1 and s.count(args)==1 and s.count('static const char launchspec_fmt[]')==1,'v042: unexpected launchspec format; refusing patch'
s=s.replace(old,new,1).replace(args,args+'\n        uwp_min_bandwidth,',1)
s=s.replace('static const char launchspec_fmt[]','static unsigned uwp_min_bandwidth=0;\nvoid chiaki_uwp_set_min_bandwidth_hint(unsigned value){uwp_min_bandwidth=value;}\nstatic const char launchspec_fmt[]',1)
p.write_text(s,encoding='utf-8')
# Audit only compile-time source, never runtime handshake keys. Compare available tag without modifying checkout.
import subprocess
paths=['lib/src/launchspec.c','lib/src/streamconnection.c','lib/src/session.c','lib/src/congestioncontrol.c','lib/src/takion.c','lib/src/frameprocessor.c']
report=[]
for f in paths:
    source=Path('upstream')/f
    if source.is_file():
        report.append(f+'\n'+'\n'.join(line for line in source.read_text(encoding='utf-8').splitlines() if any(key in line for key in ('minBandwidth','bwKbpsSent','bwLoss','videoEncoderProfile','adaptiveStreamMode','SO_RCVBUF','UNIT_SLOTS_MAX','packet_loss_max','target_bitrate'))))
try:
    r=subprocess.run(['git','-C','upstream','fetch','--depth=1','origin','refs/tags/v1.10.1:refs/tags/v1.10.1'],capture_output=True,text=True,timeout=30)
    if r.returncode==0:
        d=subprocess.run(['git','-C','upstream','diff','HEAD','v1.10.1','--',*paths],capture_output=True,text=True,check=True,timeout=15)
        report.append('Pinned vs v1.10.1 tracked source differences:\n'+d.stdout)
    else:report.append('v1.10.1 tag fetch unavailable; no comparison inferred.')
except Exception as ex:report.append('v1.10.1 comparison unavailable: '+type(ex).__name__)
Path('logs/v042-bitrate-source-audit.txt').write_text('\n\n'.join(report),encoding='utf-8')

# v044: exact two callsites observed in the v042 pinned-source audit.
# Keep wire protocol and original socket option error/fallback behavior.
import re, subprocess
p=Path('upstream/lib/src/takion.c'); src=p.read_text(encoding='utf-8')
pattern=r'(?m)^(?P<indent>[ \t]*)int r = setsockopt\(takion->sock, SOL_SOCKET, SO_RCVBUF, \(const CHIAKI_SOCKET_BUF_TYPE\)&rcvbuf_val, sizeof\(rcvbuf_val\)\);[ \t]*$'
matched=list(re.finditer(pattern,src))
if len(matched)!=2:
    raise RuntimeError('v044: expected 2 audited SO_RCVBUF callsites, found '+str(len(matched)))
def rx_replace(m):
    i=m.group('indent')
    lines=['int uwp_rxbuf_v044 = 2 * 1024 * 1024;',
           'int r;',
           'if(rcvbuf_val < uwp_rxbuf_v044)',
           '{',
           '    r = setsockopt(takion->sock, SOL_SOCKET, SO_RCVBUF, (const CHIAKI_SOCKET_BUF_TYPE)&uwp_rxbuf_v044, sizeof(uwp_rxbuf_v044));',
           '    if(r != 0)',
           '        r = setsockopt(takion->sock, SOL_SOCKET, SO_RCVBUF, (const CHIAKI_SOCKET_BUF_TYPE)&rcvbuf_val, sizeof(rcvbuf_val));',
           '}',
           'else',
           '    r = setsockopt(takion->sock, SOL_SOCKET, SO_RCVBUF, (const CHIAKI_SOCKET_BUF_TYPE)&rcvbuf_val, sizeof(rcvbuf_val));',
           '#ifdef _WIN32',
           'if(r == 0)',
           '{',
           '    int uwp_actual = 0, uwp_actual_len = sizeof(uwp_actual);',
           '    if(getsockopt(takion->sock, SOL_SOCKET, SO_RCVBUF, (char *)&uwp_actual, &uwp_actual_len) == 0)',
           '        CHIAKI_LOGI(takion->log, "UWP v044 SO_RCVBUF actual bytes: %d", uwp_actual);',
           '}',
           '#endif']
    return '\n'.join(i+line for line in lines)
patched=re.sub(pattern,rx_replace,src)
p.write_text(patched,encoding='utf-8')
assert patched.count('int uwp_rxbuf_v044 = 2 * 1024 * 1024;')==2
print('v044: both audited receive buffer sites patched; runtime getsockopt logs actual capacity.',flush=True)
# Collect compile-time sources only, no session keys, host details or runtime logs.
paths=['lib/src/launchspec.c','lib/src/streamconnection.c','lib/src/session.c','lib/src/congestioncontrol.c','lib/src/takion.c','lib/src/frameprocessor.c','lib/src/ctrl.c','lib/src/senkusha.c','lib/src/videoreceiver.c','lib/protobuf/takion.proto','lib/include/chiaki/launchspec.h','lib/include/chiaki/session.h','lib/include/chiaki/streamconnection.h','lib/include/chiaki/takion.h','gui/src/streamsession.cpp','gui/src/settings.cpp','gui/src/mainwindow.cpp']
def git(*args):
    return subprocess.run(['git','-C','upstream',*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30,check=True).stdout
head=git('rev-parse','HEAD').strip()
if head!='43728af2e639fecb8a7af1cd68c29820a40de973':raise RuntimeError('Unexpected pinned source: '+head)
report=['Pinned HEAD: '+head,'RX sites patched: 2. Original option retained if larger or on failure. Effective capacity logged at runtime only.','No changes to encoder, FEC or wire protocol in v044.','=== ALL LOCAL CORE PATCHES (tracked files only) ===',git('diff','HEAD','--','lib/src','lib/include','lib/protobuf')]
tracked=set(git('ls-files').splitlines())
for path in paths:
    if path in tracked:report.extend(['=== ORIGINAL '+path+' ===',git('show','HEAD:'+path)])
    else:report.append('Unavailable: '+path)
for path in ('lib/uwp_probe.c','lib/uwp_stream.c','lib/uwp_stream_probe.c'):
    f=Path('upstream')/path
    if f.is_file():report.extend(['=== GENERATED '+path+' ===',f.read_text(encoding='utf-8')])
# Also enumerate actual generated bridge filename(s) without scanning binaries.
for f in sorted(Path('upstream/lib').glob('uwp*.c')):
    if f.relative_to(Path('upstream')).as_posix() not in ('lib/uwp_probe.c','lib/uwp_stream.c','lib/uwp_stream_probe.c'):
        report.extend(['=== GENERATED '+f.name+' ===',f.read_text(encoding='utf-8')])
Path('logs/v044-protocol-audit.txt').write_text('\n\n'.join(report),encoding='utf-8')


# v045: opt-in 512 KiB advertised Takion window, only PS5 stream protocol v12.
# This is a flow-control experiment, not a proven encoder control.
p=Path('upstream/lib/src/takion.c');src=p.read_text(encoding='utf-8')
def once45(s,a,b):
    if s.count(a)!=1:raise RuntimeError('v045: source shape changed: '+a[:100])
    return s.replace(a,b,1)
src=once45(src,'#define TAKION_A_RWND 0x19000','#define TAKION_A_RWND 0x19000\nstatic int uwp_wide_window=0;\nvoid chiaki_uwp_set_wide_window(int enabled){uwp_wide_window=enabled!=0;}')
src=once45(src,'init_payload.a_rwnd = TAKION_A_RWND;','init_payload.a_rwnd = takion->a_rwnd;')
old='if(getsockopt(takion->sock, SOL_SOCKET, SO_RCVBUF, (char *)&uwp_actual, &uwp_actual_len) == 0)'
# Existing v044 exact two-site code and indent are verified. Add a second query
# only on the real stream if capacity query fails: default window stays intact.
import re
pattern=r'(?m)^(?P<i>[ \t]*)'+re.escape(old)+r'\n[ \t]*CHIAKI_LOGI\(takion->log, "UWP v044 SO_RCVBUF actual bytes: %d", uwp_actual\);'
if len(list(re.finditer(pattern,src)))!=2:raise RuntimeError('v045: missing audited v044 capacity checks')
def replace45(m):
    i=m.group('i')
    lines=[old,'{','    if(takion->version==12 && uwp_wide_window && uwp_actual>=512*1024)','        takion->a_rwnd=512*1024;','}', 'else uwp_actual=0;', 'if(takion->version==12)', '    CHIAKI_LOGI(takion->log,"UWP_V045_TRANSPORT socket=%u window=%u",(unsigned)(uwp_actual>0?uwp_actual:0),(unsigned)takion->a_rwnd);']
    return '\n'.join(i+x for x in lines)
src=re.sub(pattern,replace45,src);p.write_text(src,encoding='utf-8')
p=Path('upstream/lib/src/streamconnection.c');src=p.read_text(encoding='utf-8')
src=once45(src,'launch_spec.rtt = session->rtt_us / 1000;','launch_spec.rtt = session->rtt_us / 1000;\n\tCHIAKI_LOGI(stream_connection->log,"UWP_V045_PROBE mtu_in=%u mtu_out=%u rtt_us=%llu",(unsigned)session->mtu_in,(unsigned)session->mtu_out,(unsigned long long)session->rtt_us);')
p.write_text(src,encoding='utf-8')
print('v045: optional wire window and startup numeric telemetry installed',flush=True)


# v046: one opt-in LaunchSpec field only; no protocol-version or device identity changes.
p=Path('upstream/lib/src/launchspec.c');src=p.read_text(encoding='utf-8')
def once46(s,a,b):
    if s.count(a)!=1:raise RuntimeError('v046: source shape changed: '+a[:120])
    return s.replace(a,b,1)
src=once46(src,'static const char launchspec_fmt[] =','static int uwp_encoder_profile5=0;\nvoid chiaki_uwp_set_encoder_profile5(int enabled){uwp_encoder_profile5=enabled!=0;}\nstatic const char launchspec_fmt[] =')
src=once46(src,r'"\"videoEncoderProfile\":\"hw4.1\","',r'"\"videoEncoderProfile\":\"%s\","')
src=once46(src,'extras[0], extras[1], extras[2], handshake_key_b64);','(uwp_encoder_profile5 && chiaki_target_is_ps5(launch_spec->target) && chiaki_codec_is_h265(launch_spec->codec) && chiaki_codec_is_hdr(launch_spec->codec)) ? "hw5.0" : "hw4.1",\n\t\t\textras[0], extras[1], extras[2], handshake_key_b64);')
p.write_text(src,encoding='utf-8')
Path('logs/v046-encoder-audit.txt').write_text('Default hw4.1; opt-in hw5.0 only on PS5 HEVC HDR. Actual server acceptance/encoder behavior unverified. Capture: 64 MiB cap, wait at least 15 seconds, bounded five-second sample. No credential material.\n',encoding='utf-8')
print('v046: encoder profile request only; runtime acceptance not inferred',flush=True)

# 0077 video-only reordering, receive-cache experiment, and numeric metrics.
# One socket owner. Reuse one pair only AFTER the original AV callback returns.
# Entries in the reorder queue and postponed packets still own their buffers.
def lab77(s, a, b):
    if s.count(a)!=1:raise RuntimeError('0077 upstream mismatch: '+a[:100])
    return s.replace(a,b,1)

h=Path('upstream/lib/include/chiaki/takion.h')
h.write_text(lab77(h.read_text(encoding='utf-8'),'bool video_queue_initialized;', '''bool video_queue_initialized;
    uint8_t *video_spare77;
    void *video_entry77;'''),encoding='utf-8')
p=Path('upstream/lib/src/takion.c')
s=p.read_text(encoding='utf-8')
anchor='#define TAKION_AV_REORDER_TIMEOUT_US 16000'
s=lab77(s,anchor,'''extern int chiaki77_network, chiaki77_budget_us, chiaki77_measure;
extern void chiaki77_first(unsigned id);
extern void chiaki77_gap(int64_t us,unsigned skipped);
extern void chiaki77_event(int active);
extern void chiaki77_reuse(void);
#define LAB77_STREAM (takion->version==12 || takion->version==20)
#define LAB77_REUSE (LAB77_STREAM && chiaki77_network)
#define LAB77_BUDGET (LAB77_STREAM ? chiaki77_budget_us : TAKION_AV_REORDER_TIMEOUT_US)
'''+anchor)
s=lab77(s,'*head_wait_start_us <= TAKION_AV_REORDER_TIMEOUT_US','*head_wait_start_us <= LAB77_BUDGET')
s=lab77(s,'remaining_us = TAKION_AV_REORDER_TIMEOUT_US','remaining_us = LAB77_BUDGET')
s=lab77(s,'\t\tif(made_progress)\n\t\t\t*head_wait_start_us = 0;', '''        if(made_progress){
            if(*head_wait_start_us && LAB77_STREAM && chiaki77_measure)
                chiaki77_gap(now-*head_wait_start_us,0);
            *head_wait_start_us=0;
        }''')
s=lab77(s,'queue->count -= skipped;', '''queue->count -= skipped;
        if(LAB77_STREAM)chiaki77_gap(now-*head_wait_start_us,(unsigned)skipped);''')
s=lab77(s,'\t\t\tfree(entry->buf);\n\t\t\tfree(entry);','''            if(LAB77_REUSE && !takion->video_spare77){
                takion->video_spare77=entry->buf;
            }else free(entry->buf);
            if(LAB77_REUSE && !takion->video_entry77){
                takion->video_entry77=entry;
            }else free(entry);''')
s=lab77(s,'TakionAVPacketEntry *entry = malloc(sizeof(TakionAVPacketEntry));','''TakionAVPacketEntry *entry=takion->video_entry77;
    if(entry)takion->video_entry77=NULL;
    else entry=malloc(sizeof(TakionAVPacketEntry));''')
s=lab77(s,'ChiakiReorderQueue *queue = &takion->video_queue;', '''if(LAB77_STREAM && chiaki77_measure)chiaki77_first(packet.frame_index);
    ChiakiReorderQueue *queue = &takion->video_queue;''')
anchor='static void *takion_thread_func(void *user)\n{'
# The existing metering wrapper is also used for the persistent event.
assert 'UWP_METER_RECV(takion->sock, buf, *buf_size, 0)' in s
s=lab77(s,anchor,r'''static void lab77_disconnect_event(ChiakiTakion *takion, WSAEVENT *evt)
{
    if(*evt!=WSA_INVALID_EVENT){
        WSAEventSelect(takion->sock,NULL,0);
        WSACloseEvent(*evt);
        *evt=WSA_INVALID_EVENT;
        chiaki77_event(0);
    }
}
static ChiakiErrorCode lab77_recv(ChiakiTakion *takion, WSAEVENT *evt, uint8_t *buf,size_t *size,uint64_t timeout_ms)
{
    WSAEVENT events[2]={takion->stop_pipe.event,*evt};
    DWORD wr=WSAWaitForMultipleEvents(2,events,FALSE,timeout_ms==UINT64_MAX?WSA_INFINITE:(DWORD)timeout_ms,FALSE);
    if(wr==WSA_WAIT_EVENT_0)return CHIAKI_ERR_CANCELED;
    if(wr==WSA_WAIT_TIMEOUT)return CHIAKI_ERR_TIMEOUT;
    WSANETWORKEVENTS net={0};
    if(wr!=WSA_WAIT_EVENT_0+1 || WSAEnumNetworkEvents(takion->sock,*evt,&net)==SOCKET_ERROR){
        lab77_disconnect_event(takion,evt);
        return CHIAKI_ERR_TIMEOUT; /* recheck the gap deadline, then resume stock receive */
    }
    if(!(net.lNetworkEvents&FD_READ))return CHIAKI_ERR_TIMEOUT;
    if(net.iErrorCode[FD_READ_BIT])return CHIAKI_ERR_NETWORK;
    int n=UWP_METER_RECV(takion->sock,(char*)buf,(int)*size,0);
    if(n==SOCKET_ERROR && WSAGetLastError()==WSAEWOULDBLOCK)return CHIAKI_ERR_TIMEOUT;
    if(n<=0)return CHIAKI_ERR_NETWORK;
    *size=(size_t)n;
    return CHIAKI_ERR_SUCCESS;
}
'''+anchor)
anchor='bool crypt_available = takion->gkcrypt_remote ? true : false;'
s=lab77(s,anchor,'''takion->video_spare77=NULL;
    takion->video_entry77=NULL;
    WSAEVENT read77=WSA_INVALID_EVENT;
    if(LAB77_REUSE){
        read77=WSACreateEvent();
        if(read77!=WSA_INVALID_EVENT){
            if(WSAEventSelect(takion->sock,read77,FD_READ)==SOCKET_ERROR)
                lab77_disconnect_event(takion,&read77);
            else chiaki77_event(1);
        }
    }
    '''+anchor)
s=lab77(s,'uint8_t *buf = malloc(received_size); // TODO: no malloc?', '''uint8_t *buf=takion->video_spare77;
        if(buf){takion->video_spare77=NULL;chiaki77_reuse();}
        else buf=malloc(received_size);''')
s=lab77(s,'err = takion_recv(takion, buf, &received_size, recv_timeout_ms);', '''err = read77==WSA_INVALID_EVENT ?
            takion_recv(takion, buf, &received_size, recv_timeout_ms) :
            lab77_recv(takion,&read77,buf,&received_size,recv_timeout_ms);''')
s=lab77(s,'uint8_t *resized_buf = realloc(buf, received_size);', '''/* All cached datagrams retain exactly the original 1500-byte capacity. */
        uint8_t *resized_buf = LAB77_REUSE ? buf : realloc(buf, received_size);''')
s=lab77(s,'// Other threads (e.g. the heartbeat', '''lab77_disconnect_event(takion,&read77);
    free(takion->video_spare77);takion->video_spare77=NULL;
    free(takion->video_entry77);takion->video_entry77=NULL;
    // Other threads (e.g. the heartbeat''')
p.write_text(s,encoding='utf-8')
p=Path('upstream/lib/src/videoreceiver.c')
s=lab77(p.read_text(encoding='utf-8'),'bool cb_succ = video_receiver->session->video_sample_cb(frame,', '''extern int chiaki77_measure;
        extern void chiaki77_frame(unsigned id);
        if(chiaki77_measure)chiaki77_frame((uint16_t)video_receiver->frame_index_cur);
        bool cb_succ = video_receiver->session->video_sample_cb(frame,''')
p.write_text(s,encoding='utf-8')
p=Path('upstream/lib/src/frameprocessor.c')
s=lab77(p.read_text(encoding='utf-8'),'#include <chiaki/frameprocessor.h>', '''#include <chiaki/frameprocessor.h>
#include <chiaki/time.h>
extern int chiaki77_measure;
extern void chiaki77_fec(int64_t us);''')
s=lab77(s,'ChiakiErrorCode err = chiaki_frame_processor_fec(frame_processor);', '''int64_t before77=chiaki77_measure?chiaki_time_now_monotonic_us():0;
        ChiakiErrorCode err = chiaki_frame_processor_fec(frame_processor);
        if(chiaki77_measure)chiaki77_fec(chiaki_time_now_monotonic_us()-before77);''')
p.write_text(s,encoding='utf-8')
print('0077: video reorder, FEC timing and optional PS5 stream receive cache verified.')

# 0078: same LaunchSpec limit across protocol and ACK modes.
# Single session, configuration frozen before the worker runs.
schema = Path('upstream/lib/protobuf/takion.proto')
proto = schema.read_text(encoding='utf-8')
assert 'StreamInfoAckPayload' not in proto
proto = lab77(proto, '    optional TakionProtocolRequestAckPayload takion_protocol_request_ack = 32;',
'''    optional TakionProtocolRequestAckPayload takion_protocol_request_ack = 32;
    optional StreamInfoAckPayload stream_info_ack_payload = 35;''')
proto += '''
message StreamInfoAckPayload {
    optional uint32 bandwidth = 1;
    optional double loss = 2;
}
'''
sc = Path('upstream/lib/src/streamconnection.c')
body = sc.read_text(encoding='utf-8')
body = lab77(body, '#define STREAM_CONNECTION_PORT 9296',r'''#define STREAM_CONNECTION_PORT 9296
extern bool chiaki78_ack_enabled(void);
extern void chiaki78_launch(unsigned version, unsigned kbps);
extern void chiaki78_ack(unsigned kbps, unsigned bytes, unsigned status);
extern void chiaki78_quality(bool has_target, uint32_t target, bool has_rtt, double rtt);
static unsigned chiaki78_limit(unsigned fps)
{
    return fps == 60 ? 250000u : (fps == 30 ? 120000u : 0u);
}
static uint32_t chiaki78_launch_kbps(uint32_t kbps)
{
    /* Same launch ceiling for all four arms. */
    return kbps > 100000u ? 100000u : kbps;
}''')
body = lab77(body,'launch_spec.bw_kbps_sent = session->connect_info.video_profile.bitrate;',
'''if(!chiaki78_limit(launch_spec.max_fps))
        return CHIAKI_ERR_INVALID_DATA;
    launch_spec.bw_kbps_sent = chiaki78_launch_kbps(session->connect_info.video_profile.bitrate);
    chiaki78_launch(stream_connection->takion.version, launch_spec.bw_kbps_sent);''')
body = lab77(body, 'stream_connection_send_streaminfo_ack(stream_connection);',
'''if(stream_connection_send_streaminfo_ack(stream_connection) != CHIAKI_ERR_SUCCESS)
    {
        CHIAKI_LOGE(stream_connection->log, "STREAMINFOACK failed");
        goto error;
    }''')
begin = body.index('static ChiakiErrorCode stream_connection_send_streaminfo_ack(ChiakiStreamConnection *stream_connection)\n{')
end = body.index('static ChiakiErrorCode stream_connection_send_disconnect(',begin)
ack = body[begin:end]
ack = lab77(ack,'uint8_t buf[3];','''uint32_t bandwidth = 0;
    ChiakiSession *session = stream_connection->session;
    if(chiaki78_ack_enabled() && chiaki_target_is_ps5(session->target))
    {
        const uint32_t cap = chiaki78_limit(session->connect_info.video_profile.max_fps);
        bandwidth = session->connect_info.video_profile.bitrate;
        if(!cap || !bandwidth)
        {
            chiaki78_ack(0, 0, 4);
            return CHIAKI_ERR_INVALID_DATA;
        }
        if(bandwidth > cap) bandwidth = cap;
        msg.has_stream_info_ack_payload = true;
        msg.stream_info_ack_payload.has_bandwidth = true;
        msg.stream_info_ack_payload.bandwidth = bandwidth;
    }
    uint8_t buf[32];''')
ack = lab77(ack,'return CHIAKI_ERR_UNKNOWN;','chiaki78_ack(bandwidth, 0, 2);\n        return CHIAKI_ERR_UNKNOWN;')
ack = lab77(ack,'return chiaki_takion_send_message_data(&stream_connection->takion, 1, 9, buf, buf_size, NULL);',
'''ChiakiErrorCode sent = chiaki_takion_send_message_data(&stream_connection->takion, 1, 9, buf, buf_size, NULL);
    chiaki78_ack(bandwidth, (unsigned)buf_size, sent == CHIAKI_ERR_SUCCESS ? 1u : 3u);
    return sent;''')
body=body[:begin]+ack+body[end:]
body=lab77(body,'tkproto_ConnectionQualityPayload q = msg.connection_quality_payload;',
'''tkproto_ConnectionQualityPayload q = msg.connection_quality_payload;
        chiaki78_quality(msg.has_connection_quality_payload && q.has_target_bitrate, q.target_bitrate,
            msg.has_connection_quality_payload && q.has_rtt, q.rtt);''')
# The bridge reads the protobuf directly. Restore the original verbosity.
body=lab77(body,'CHIAKI_LOGI(\n\t\t\tstream_connection->log,\n\t\t\t"StreamConnection received connection quality:',
    'CHIAKI_LOGV(\n\t\t\tstream_connection->log,\n\t\t\t"StreamConnection received connection quality:')
schema.write_text(proto, encoding='utf-8')
sc.write_text(body, encoding='utf-8')
print('0078: PS5 V12/V20 LaunchSpec + optional bandwidth ACK and typed quality hook ready.')
