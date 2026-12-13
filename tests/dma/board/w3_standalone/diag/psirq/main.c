/* Single-user, volatile, uncached A9 diagnostic. No direct GP0 accesses. */
typedef unsigned int u32;
typedef unsigned char u8;
typedef u32 uint32_t;
_Static_assert(sizeof(u32)==4 && sizeof(void*)==4,"ARM32 required");
extern void w3_gap(void);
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
static u32 frame(u32 op,u32 *value) {
    if(op>127 || MM(DATA)!=0)return 0x201;
    fence(); w3_gap();
    u32 t=tag==255?1:tag+1;
    u32 cmd=(t<<24)|((255-t)<<16)|((255-op)<<8)|op;
    report[11]=cmd;
    fence();MM(DATA)=cmd;fence();
    u32 last=0;
    for(u32 i=0;i<100000u;i++){
        u32 v=MM(REPLY);
        if((v>>24)==t && last==v){
            report[12]=t;
            if(((v>>16)&255)!=op){report[10]=v;return 0x202;}
            tag=t;
            MM(DATA)=0;fence();
            *value=v & 0xffff;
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
    report[7]=stage+1;
    CHECK(ps_state());CHECK(identify());CHECK(ready());
    CHECK(check(33,0xf006+phase));r[0]=0xf006+phase;
    CHECK(verify_mem(j,0));r[1]=1;
    report[7]=stage+2;
    poison_output(j);
    CHECK(verify_mem(j,1));r[2]=6144;
    report[7]=stage+3;
    CHECK(identify());CHECK(ready());
    for(u32 i=0;i<7;i++)CHECK(write_op(64+i));
    CHECK(desc_read(j,r));CHECK(identify());CHECK(ready());
    CHECK(check(33,0xfef706+phase));r[3]=0xfef706+phase;
    u32 p;
    CHECK(reg32(35,&p));r[4]=p;
    if(p<9950000 || p>10050000)return 0x412;
    report[7]=stage+4;
    CHECK(g_arm(j));
    if(j==1)CHECK(g_unmask(j));
    r[5]=flags();
    if(((r[5]>>7)&1u)!=1-j)return 0x610;
    if(report[96+32*j]!=0)return 0x611;
    report[7]=stage+5;
    report[14]++;
    fence();
    CHECK(write_op(81));r[6]=1;
    report[7]=stage+6;
    if(j==0)CHECK(g_unmask(j));
    CHECK(g_wait(j));
    fence();
    if(!(flags()&0x80))return 0x612;
    report[7]=stage+7;
    CHECK(check(33,0xfef717+phase));r[7]=0xfef717+phase;
    CHECK(check(5,2));r[8]=2;
    CHECK(check(6,0));r[9]=0;
    CHECK(check(24,0x10001));r[10]=0x10001;
    CHECK(check(47,7));r[11]=7;
    CHECK(identify());CHECK(desc_read(j,r));
    report[7]=stage+8;
    for(u32 i=0;i<10;i++){
        u32 v;
        CHECK(reg32(14+i,&v));r[16+i]=v;
        if(i<7)CHECK(neq(0x700+i,counters[i],v));
    }
    for(u32 i=0;i<10;i++){
        u32 v;
        CHECK(reg32(37+i,&v));r[26+i]=v;
        if(i)CHECK(neq(0x720+i,exp[i-1],v));
    }
    if(r[23]<24*k || r[23]+2!=r[26] || r[26]>=8000000 || r[24]>2*r[23] || r[25]>r[23])return 0x740;
    report[7]=stage+9;
    CHECK(verify_mem(j,0));r[12]=6144;
    CHECK(check(5,2));CHECK(check(6,0));CHECK(check(24,0x10001));
    CHECK(check(33,0xfef717+phase));CHECK(check(47,7));
    if(report[96+32*j]!=1 || report[97+32*j]!=63)return 0x750;
    report[7]=stage+10;
    fence();report[15]++;
    CHECK(write_op(82));r[13]=1;
    CHECK(ready());CHECK(check(33,0x26+phase));r[14]=0x10000;
    fence();
    report[7]=stage+11;
    CHECK(g_eoi(j));r[15]=1;
    CHECK(verify_mem(j,0));r[43]=6144;
    report[13]++;
    return 0;
}
static u32 run(void){
    report[7]=1;
    report[31]=(u32)audit;
    report[29]=flags();
    if((report[29]&0x3ff)!=0x1df)return 0x801;
    CHECK(ps_state());
    CHECK(neq(0x802,0,MM(REPLY)));
    report[7]=2;
    CHECK(check(32,0x57443331u));CHECK(check(33,6));
    CHECK(identify());CHECK(ready());CHECK(measured());
    report[7]=3;
    CHECK(verify_mem(0,0));CHECK(verify_mem(1,0));
    report[7]=4;
    CHECK(g_setup());
    CHECK(job(0));
    CHECK(job(1));
    report[7]=0x300;
    CHECK(g_restore());
    report[7]=0x301;
    CHECK(ps_state());CHECK(check(33,0x46));CHECK(ready());
    CHECK(verify_mem(0,0));CHECK(verify_mem(1,0));
    if(report[13]!=2 || report[14]!=2 || report[15]!=2)return 0x803;
    report[7]=0x302;
    return 0;
}
void w3_ps_main(void){
    u32 rc=run();
    __asm__ volatile("cpsid aif" :::"memory");
    report[5]=rc;
    if(rc)report[6]=report[7];
    report[62]=MM(DATA);
    report[63]=MM(REPLY);
    fence();report[1]=rc?4:2;fence();
}
