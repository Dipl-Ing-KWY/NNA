/* Single-user, volatile, uncached A9 diagnostic. No direct GP0 accesses. */
typedef unsigned int u32;
typedef unsigned char u8;
typedef u32 uint32_t;
_Static_assert(sizeof(u32)==4 && sizeof(void*)==4,"ARM32 required");
extern void w3_gap(void);
extern u32 g_precommit(u32);
extern u32 g_setup(void), g_arm(u32), g_unmask(u32), g_wait(u32), g_eoi(u32), g_restore(void);
#include "samples.h"
#include "guards.h"
volatile u32 report[512] __attribute__((section(".report"),used));
volatile u32 audit[2048];
static u32 tag;
#define MM(a) (*(volatile u32 *)(a))
#define DATA 0xe000a048u
#define REPLY 0xe000a06cu
#define CHECK(f) do {u32 ret_=(f); if(ret_)return ret_;} while(0)
static inline void fence(void){__asm__ volatile("dsb sy" :::"memory");}
static inline u32 flags(void){u32 x;__asm__ volatile("mrs %0,cpsr":"=r"(x));return x;}
static u32 neq(u32 code,u32 want,u32 got){
    if(want==got)return 0;
    report[9]=want;report[10]=got;
    return code;
}
static u32 ps_state(void) {
    for(u32 i=0;i<sizeof(samples)/sizeof(samples[0]);i++){
        const u32 got=MM(samples[i].pa);
        report[32+i]=got;
        CHECK(neq(0x100+i,samples[i].value,got&samples[i].mask));
    }
    report[61]=MM(0xf800012cu);
    if(!(report[61] & (1u<<22)))return 0x11d;
    CHECK(neq(0x120,~0u,MM(0xe000a284u)));
    CHECK(neq(0x121,~0u,MM(0xe000a288u)));
    CHECK(neq(0x122,0,MM(0xe000a2c4u)));
    CHECK(neq(0x123,0,MM(0xe000a2c8u)));
    return neq(0x124,0,MM(DATA));
}
/* Counter is shared by the two A9s. CPU1 is in reset. No comparator,
 * interrupt, prescaler or counter write is allowed. All elapsed times use
 * unsigned subtraction. The 64-bit envelope must be shorter than one lap. */
#define GT_LO 0xf8f00200u
#define GT_HI 0xf8f00204u
#define GT_CTL 0xf8f00208u
#define GAP_NONJOB 350000u
#define GAP_JOB 700u
static u32 fast, owned, current;
static volatile u32 *job_report;
static u32 op_count, frame_count, scan_active, scan_region, scan_offset, scan_words;
static u32 scan_overlapped, scan_total, scan_error, scan_compared, scan_pass, job_active;
static u32 scan_job;
static u32 run_mode;
static u32 scan_chunk(u32 limit);
static inline u32 stamp(void){fence();u32 t=MM(GT_LO);fence();return t;}
static u32 mode_guard(void){
    if(run_mode>2u || report[448]!=0x4d4f4445u || report[449]!=run_mode ||
       report[450]!=~run_mode)return 0x804;
    return 0;
}
static u32 snap(volatile u32 *r){
    for(u32 n=0;n<8;n++){
        u32 a=MM(GT_HI),b=MM(GT_LO),c=MM(GT_HI);
        if(a==c){r[0]=a;r[1]=b;return 0;}
    }
    return 0x901;
}
static u32 enter_timer(void){
    u32 ctl=MM(GT_CTL);
    report[416]=ctl;
    if(ctl&~9u)return 0x902;
    if(!(ctl&1u)){MM(GT_CTL)=ctl|1;fence();}
    owned=1;
    report[417]=MM(GT_CTL);
    if(report[417]!=(ctl|1))return 0x903;
    CHECK(snap(report+419));
    for(u32 i=0;i<10000;i++)
        if(MM(GT_LO)!=report[420])return 0;
    return 0x904;
}
static u32 leave_timer(void){
    if(!owned)return 0;
    u32 rc=snap(report+421);
    fence();
    if(MM(GT_CTL)!=report[417])return 0x905;
    if(!(report[416]&1u)){MM(GT_CTL)=report[416];fence();}
    report[418]=MM(GT_CTL);
    if(report[418]!=report[416])return 0x906;
    if(rc)return rc;
    if(report[421]-report[419]!=(u32)(report[422]<report[420]) ||
       report[422]==report[420])return 0x907;
    return 0;
}
static u32 frame_gap(void){
    if(MM(GT_CTL)!=report[417] || report[417]!=(report[416]|1))return 0x908;
    if(!fast){w3_gap();return 0;}
    u32 start=stamp();
    u32 limit=job_active?GAP_JOB:GAP_NONJOB;
    for(u32 i=0;i<1000000;i++){
        u32 dt=MM(GT_LO)-start;
        if(scan_active && scan_region<9u && dt<limit){
            u32 work_start=stamp();
            CHECK(scan_chunk(256));
            u32 work_end=stamp();
            job_report[65]+=work_end-work_start;
            if(scan_pass==0u)job_report[62]+=scan_words;
            else job_report[63]+=scan_words;
            scan_overlapped+=scan_words;
        }
        if(dt>=limit){
            dt=MM(GT_LO)-start;
            if(dt>50000000u || MM(GT_CTL)!=report[417])return 0x909;
            if(job_active){
                job_report[64]+=dt;
                if(!job_report[72] || dt<job_report[72])job_report[72]=dt;
            }else{
                if(!report[461] || dt<report[461])report[461]=dt;
                report[463]++;
            }
            if(job_active)report[462]++;
            if(!report[424] || dt<report[423])report[423]=dt;
            report[424]++;
            return 0;
        }
    }
    return 0x90a;
}
static u32 frame(u32 op,u32 *value) {
    if(op>127 || MM(DATA)!=0)return 0x201;
    fence();CHECK(frame_gap());
    u32 t=tag==255?1:tag+1;
    u32 cmd=(t<<24)|((255-t)<<16)|((255-op)<<8)|op;
    report[11]=cmd;
    if(op==81){
        CHECK(g_precommit(current));
        if((flags()&0x80) || report[96+32*current])return 0x613;
    }
    /* Adjacent timestamp load and request store. Same code for calibration
     * and START. The high half is a separate, later EMIO transaction. */
    u32 before;
    fence();
    __asm__ volatile("ldr %0,[%1]\n\tstr %2,[%3]\n\tdsb sy"
        :"=&r"(before):"r"(GT_LO),"r"(cmd),"r"(DATA):"memory");
    if(op==81){report[14]++;report[160+128*current+48]=before;}
    if(op==34)report[428+3*report[425]]=before;
    u32 last=0;
    for(u32 i=0;i<100000u;i++){
        u32 v=MM(REPLY);
        if((v>>24)==t && last==v){
            u32 seen=stamp();
            if(op==81)report[160+128*current+49]=seen;
            if(op==34)report[429+3*report[425]]=seen;
            report[12]=t;
            if(((v>>16)&255)!=op){report[10]=v;return 0x202;}
            tag=t;
            MM(DATA)=0;fence();
            *value=v & 0xffff;
            frame_count++;
            return 0;
        }
        last=v;
    }
    report[10]=last;
    return 0x203;
}
static u32 reg32(u32 op,u32 *v) {
    u32 a,b,pos=report[30];
    if(pos>=1024)return 0x204;
    report[8]=op;
    CHECK(frame(op,&a));CHECK(frame(127,&b));
    *v=a|(b<<16);
    audit[2*pos]=op;audit[2*pos+1]=*v;
    report[30]=pos+1;
    op_count++;
    return 0;
}
static u32 calibrate(void){
    for(u32 i=0;i<2;i++){
        u32 p;
        CHECK(reg32(34,&p));
        report[430+3*i]=p;
        report[425]++;
    }
    /* 3.30 to 3.37 GT ticks per FCLK tick, including read uncertainty. */
    u32 dp=report[433]-report[430];
    u32 low=report[431]-report[429],high=report[432]-report[428];
    if(dp<100000 || dp>100000000 || low>high ||
       (unsigned long long)low*100u < (unsigned long long)dp*330u ||
       (unsigned long long)high*100u > (unsigned long long)dp*337u)return 0x90b;
    fast=1;
    return 0;
}
static u32 check(u32 op,u32 want) {
    u32 got;
    CHECK(reg32(op,&got));
    return neq(0x300+op,want,got);
}
static u32 write_op(u32 op){return check(op,0xacce0000u|op);}
static u32 identify(void){
    CHECK(check(32,0x57443331u));CHECK(check(0,0x4d4a5631u));
    CHECK(check(1,0xf6060003u));CHECK(check(2,0xf6064301u));return check(3,1);
}
static u32 ready(void){
    CHECK(check(5,0));CHECK(check(6,0));CHECK(check(18,0));CHECK(check(19,0));
    CHECK(check(24,0x10000));return check(47,7);
}
static u32 measured(void) {
    u32 prev,count=0;
    CHECK(reg32(36,&prev));
    for(u32 i=0;i<96 && count<3;i++){
        u32 a,b,p;
        CHECK(reg32(36,&a));CHECK(reg32(35,&p));CHECK(reg32(36,&b));
        if(a<prev || b<a || p<9950000 || p>10050000 || b-a>10)return 0x410;
        if(a>prev && a>=3){
            report[16+3*count]=a;report[17+3*count]=p;report[18+3*count]=b;
            count++;prev=b;
        }
    }
    report[25]=count;
    return count==3?0:0x411;
}
static const u32 ref[2][3]={
 {0x08002710,0x08007710,0x08025710},
 {0x0802b710,0x0803e710,0x080b0710}
};
static const u32 length[2][3]={{20480,122880,24576},{77824,466944,24576}};
static u32 base(u32 j,u32 n){return 0x08401000u+(j<<22)+(n<<20);}
static u32 equal(u32 phys, u32 want,u32 code){
    u32 got=MM(phys);
    if(got!=want){report[26]=phys;report[27]=want;report[28]=got;return code;}
    return 0;
}
static u32 verify_mem(u32 j,u32 poison) {
    fence();
    for(u32 n=0;n<3;n++){
        const u32 start=base(j,n), size=length[j][n], idx=2*(3*j+n);
        for(u32 i=0;i<1024;i++){
            CHECK(equal(start-4096+4*i,guards[idx][i],0x500+n));
            CHECK(equal(start+size+4*i,guards[idx+1][i],0x504+n));
        }
        const u32 invert=(n==2 && poison)?~0u:0;
        for(u32 i=0;i<size;i+=4)
            CHECK(equal(start+i,MM(ref[j][n]+i)^invert,0x508+n));
    }
    fence();
    return 0;
}
static u32 scan_begin(u32 j,u32 pass){
    scan_job=j;scan_region=0;scan_offset=0;scan_words=0;
    scan_overlapped=0;scan_error=0;scan_compared=0;
    scan_pass=pass;scan_active=1;
    scan_total=(j?148480u:48128u);
    if(scan_pass==0u)job_report[60]=scan_total;
    else job_report[61]=scan_total;
    job_report[67]=job_report[68]=0;
    return 0;
}
/* Fixed-size, sequential blocks. Each invocation compares at most 256 words;
 * no per-word modulus or dynamic address arithmetic is used. */
static u32 scan_chunk(u32 limit){
    u32 done=0;
    scan_words=0;
    if(limit<128u || limit>512u)return 0x920;
    while(done<limit && scan_region<9u){
        u32 n=scan_region/3u, kind=scan_region%3u;
        u32 count=kind==1u?length[scan_job][n]/4u:1024u;
        u32 left=count-scan_offset, take=limit-done;
        if(take>left)take=left;
        u32 phys=kind==0u?base(scan_job,n)-4096u+4u*scan_offset:
                 kind==1u?base(scan_job,n)+4u*scan_offset:
                           base(scan_job,n)+length[scan_job][n]+4u*scan_offset;
        u32 guard_index=2u*(3u*scan_job+n)+(kind==2u?1u:0u);
        const u32 ref_base=ref[scan_job][n]+4u*scan_offset;
        for(u32 i=0;i<take;i++){
            u32 want=kind==1u?MM(ref_base+4u*i):guards[guard_index][scan_offset+i];
            u32 got=MM(phys+4u*i);
            if(got!=want){
                report[26]=phys+4u*i;report[27]=want;report[28]=got;
                scan_error=0x920u+kind;
                job_report[67]=scan_region;job_report[68]=scan_offset+i;
                return scan_error;
            }
        }
        done+=take;scan_offset+=take;scan_words+=take;
        scan_compared+=take;
        if(scan_offset==count){scan_region++;scan_offset=0;}
    }
    job_report[67]=scan_region;job_report[68]=scan_offset;
    return 0;
}
static u32 scan_finish(void){
    while(scan_region<9u){CHECK(scan_chunk(256u));}
    scan_active=0;
    if(scan_compared!=scan_total)return 0x924;
    job_report[scan_pass==0u?69u:70u]=scan_compared;
    return 0;
}
static u32 sample_check(u32 j,u32 poison){
    for(u32 n=0;n<3u;n++){
        const u32 start=base(j,n), words=length[j][n]/4u;
        const u32 inv=(n==2u && poison)?~0u:0u;
        for(u32 i=0;i<32u;i++){
            u32 idx=(u32)(((unsigned long long)i*(words-1u))/31u);
            CHECK(equal(start+4u*idx,MM(ref[j][n]+4u*idx)^inv,0x930u+n));
        }
        CHECK(equal(start-4096u,guards[2u*(3u*j+n)][0],0x934u+n));
        CHECK(equal(start-4096u+4092u,guards[2u*(3u*j+n)][1023u],0x934u+n));
        CHECK(equal(start+length[j][n],guards[2u*(3u*j+n)+1u][0],0x938u+n));
        CHECK(equal(start+length[j][n]+4092u,guards[2u*(3u*j+n)+1u][1023u],0x938u+n));
    }
    return 0;
}
static void poison_output(u32 j){
    for(u32 i=0;i<24576;i+=4)MM(base(j,2)+i)=~MM(ref[j][2]+i);
    fence();
}
static u32 desc_read(u32 j,volatile u32 *r){
    const u32 want[7]={2-j,1+j,0,base(j,0),base(j,1),base(j,2),j?114:1};
    for(u32 i=0;i<7;i++){
        CHECK(check(7+i,want[i]));r[36+i]=want[i];
    }
    return 0;
}
static u32 job(u32 j){
    volatile u32 *r=report+160+128*j;
    const u32 phase=32*j, k=j?2432:640;
    const u32 cmds0=j?80:27, cmds2=j?70:25;
    const u32 exp[9]={15*k,13*k,3072,15*k/16,13*k/16,384,cmds0,cmds2,384};
    const u32 counters[7]={cmds0+cmds2,384,k*224,24576,0,0,k*24};
    const u32 stage=0x100+0x100*j;
    current=j;job_report=r;op_count=0;frame_count=0;job_active=1;
    r[72]=0; r[73]=GAP_JOB;
    CHECK(mode_guard());
    r[60]=r[61]=r[62]=r[63]=r[64]=r[65]=r[69]=r[70]=0;r[44]=stamp();
    report[7]=stage+1;
    CHECK(ps_state());
    if(run_mode==0u)CHECK(scan_begin(j,0u));
    CHECK(identify());
    if(run_mode==2u)CHECK(check(47,7u));else CHECK(ready());
    CHECK(check(33,0xf006+phase));r[0]=0xf006+phase;
    if(run_mode==0u){CHECK(scan_finish());r[62]=scan_overlapped;}
    else if(run_mode==1u){CHECK(sample_check(j,1u));r[60]=108u;r[69]=108u;}
    if(op_count!=(run_mode==2u?7u:12u) || frame_count!=(run_mode==2u?14u:24u))return 0x921;
    r[1]=1;
    report[7]=stage+2;
    if(run_mode==0u){poison_output(j);CHECK(verify_mem(j,1));}
    r[2]=run_mode==0u?6144u:0u;
    r[45]=stamp();
    report[7]=stage+3;
    r[46]=stamp();
    for(u32 i=0;i<7;i++)CHECK(write_op(64+i));
    CHECK(desc_read(j,r));CHECK(ready());
    CHECK(check(33,0xfef706+phase));r[3]=0xfef706+phase;
    u32 p;
    CHECK(reg32(35,&p));r[4]=p;
    if(p<9950000 || p>10050000)return 0x412;
    report[7]=stage+4;
    CHECK(g_arm(j));
    CHECK(g_unmask(j));
    r[47]=stamp();
    r[5]=flags();
    if(((r[5]>>7)&1u)!=0)return 0x610;
    if(report[96+32*j]!=0)return 0x611;
    report[7]=stage+5;
    fence();
    CHECK(mode_guard());
    CHECK(write_op(81));r[6]=1;r[50]=stamp();
    report[7]=stage+6;
    CHECK(g_wait(j));r[51]=stamp();
    fence();
    if(!(flags()&0x80))return 0x612;
    report[7]=stage+7;
    CHECK(check(33,0xfef717+phase));r[7]=0xfef717+phase;
    CHECK(check(5,2));r[8]=2;
    CHECK(check(6,0));r[9]=0;
    CHECK(check(24,0x10001));r[10]=0x10001;
    CHECK(check(47,7));r[11]=7;
    r[52]=stamp();
    report[7]=stage+8;
    if(run_mode==0u){
        for(u32 i=0;i<10;i++){
            if(i==0u)CHECK(scan_begin(j,1u));
            u32 v;CHECK(reg32(14+i,&v));r[16+i]=v;
            if(i<7)CHECK(neq(0x700+i,counters[i],v));
        }
        for(u32 i=0;i<10;i++){
            u32 v;CHECK(reg32(37+i,&v));r[26+i]=v;
            if(i)CHECK(neq(0x720+i,exp[i-1],v));
        }
        CHECK(scan_finish());r[63]=scan_overlapped;
    }else if(run_mode==1u){
        for(u32 i=0;i<6u;i++){
            u32 v;CHECK(reg32(14u+i,&v));r[16u+i]=v;
            CHECK(neq(0x700u+i,counters[i],v));
        }
        {u32 v;CHECK(reg32(21u,&v));r[23]=v;}
        for(u32 i=0;i<4u;i++){
            u32 v;CHECK(reg32(37u+i,&v));r[26u+i]=v;
            if(i)CHECK(neq(0x720u+i,exp[i-1u],v));
        }
        CHECK(sample_check(j,0u));r[61]=108u;r[70]=108u;
    }else{
        for(u32 i=0;i<4u;i++){
            u32 v;CHECK(reg32(16u+i,&v));r[18u+i]=v;
            CHECK(neq(0x700u+i,counters[2u+i],v));
        }
        {u32 v;CHECK(reg32(37u,&v));r[26]=v;
         if(v<24u*k || v>=8000000u)return 0x740;}
    }
    if(run_mode!=2u && (r[23]<24*k || r[23]+2!=r[26] || r[26]>=8000000 || r[24]>2*r[23] || r[25]>r[23]))return 0x740;
    report[7]=stage+9;
    r[12]=run_mode==0u?6144u:(run_mode==1u?32u:0u);r[53]=stamp();
    if(run_mode==2u){CHECK(check(33,0xfef717u+phase));CHECK(check(47,7));}
    else{
        CHECK(check(5,2));CHECK(check(6,0));CHECK(check(24,0x10001));
        CHECK(check(33,0xfef717+phase));CHECK(check(47,7));
    }
    if(report[96+32*j]!=1 || report[97+32*j]!=63)return 0x750;
    if((run_mode==0u && (op_count!=65u || frame_count!=130u)) ||
       (run_mode==1u && (op_count!=56u || frame_count!=112u)) ||
       (run_mode==2u && (op_count!=42u || frame_count!=84u)))return 0x922;
    report[7]=stage+10;
    fence();report[15]++;r[54]=stamp();
    CHECK(write_op(82));r[13]=1;
    CHECK(ready());CHECK(check(33,0x26+phase));r[14]=0x10000;r[55]=stamp();
    fence();
    report[7]=stage+11;
    CHECK(g_eoi(j));r[15]=1;r[56]=stamp();
    if(run_mode==0u){CHECK(verify_mem(j,0));r[43]=6144u;}
    r[57]=stamp();r[58]=op_count;r[59]=frame_count;r[66]=0x42415433u;r[71]=run_mode;
    if((run_mode==0u && (r[58]!=73u || r[59]!=146u)) ||
       (run_mode==1u && (r[58]!=64u || r[59]!=128u)) ||
       (run_mode==2u && (r[58]!=50u || r[59]!=100u)))return 0x923;
    job_active=0;
    report[13]++;
    return 0;
}
static u32 run(void){
    report[7]=1;
    report[423]=0; report[424]=0; report[458]=0x47415031u;
    report[459]=GAP_JOB; report[460]=GAP_NONJOB;
    report[461]=0; report[462]=0; report[463]=0;
    CHECK(neq(0x800,0x35514749u,report[0]));
    if(run_mode>2u || report[448]!=0x4d4f4445u || report[449]!=run_mode ||
       report[450]!=~run_mode)return 0x804;
    report[31]=(u32)audit;
    report[29]=flags();
    if((report[29]&0x3ff)!=0x1df)return 0x801;
    CHECK(ps_state());
    CHECK(neq(0x802,0,MM(REPLY)));
    CHECK(enter_timer());CHECK(calibrate());
    report[7]=2;
    CHECK(check(32,0x57443331u));CHECK(check(33,6));
    CHECK(identify());CHECK(ready());CHECK(measured());
    report[7]=3;
    CHECK(verify_mem(0,0));CHECK(verify_mem(1,0));
    if(run_mode!=0u){
        report[456]=stamp();
        poison_output(0);poison_output(1);
        CHECK(verify_mem(0,1));CHECK(verify_mem(1,1));
        report[457]=stamp();report[451]=3u;
    }
    report[7]=4;
    CHECK(g_setup());
    CHECK(job(0));
    if(run_mode!=0u){CHECK(mode_guard());report[454]=stamp();CHECK(verify_mem(0,0));report[455]=stamp();report[453]=1u;}
    CHECK(mode_guard());
    CHECK(job(1));
    report[7]=0x300;
    CHECK(g_restore());
    report[7]=0x301;
    CHECK(ps_state());CHECK(check(33,0x46));CHECK(ready());
    CHECK(verify_mem(0,0));CHECK(verify_mem(1,0));
    report[452]=3u;
    if(report[13]!=2 || report[14]!=2 || report[15]!=2)return 0x803;
    report[7]=0x302;
    return 0;
}
void w3_ps_main(void){
    u32 rc;
    run_mode=report[449];
    if(report[448]!=0x4d4f4445u || run_mode>2u || report[450]!=~run_mode){
        report[5]=0x804u;report[6]=report[7];report[1]=4u;fence();return;
    }
    rc=run();
    if(report[448]!=0x4d4f4445u || report[449]!=run_mode || report[450]!=~run_mode)
        if(!rc)rc=0x804u;
    __asm__ volatile("cpsid aif" :::"memory");
    u32 tc=leave_timer();report[426]=tc;if(!rc)rc=tc;
    report[5]=rc;
    if(rc)report[6]=report[7];
    report[62]=MM(DATA);
    report[63]=MM(REPLY);
    fence();report[1]=rc?4:2;fence();
}
