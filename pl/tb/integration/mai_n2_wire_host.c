/* XSim-only transport for the unmodified Bienenstock N2 wire C. No device,
 * kernel, user API or address mapping. Read values always come from RTL.
 * The SV endpoints represent a simulated PS DDR sink and level observer. */
#include "n2_wire.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#define CHECK(x) do { if (!(x)) { \
    fprintf(stderr,"wire stop at %d: %s\n",__LINE__,#x); exit(2); \
} } while (0)
typedef bee2_u32 u32;
typedef bee2_u64 u64;
static unsigned serial, seen, phase;
static FILE *door;
static int complete;
static void notify_exit(void)
{
    if(door) {
        if(!complete) fputc('!',door);
        fclose(door);
    }
}
enum { RD=1, WR, FRAME, ID_BOUND, STAGE, DDR_CLOSED, IRQ_HIGH, RELEASE, END, NEUTRAL };
static u32 exchange(unsigned code, u32 a, u32 b)
{
    char path[40],tmp[40];
    FILE *f;
    unsigned reply=0,token=0,i;
    CHECK(++serial<=2048);
    snprintf(path,sizeof(path),"q%u.req",serial);
    snprintf(tmp,sizeof(tmp),"q%u.tmp",serial);
    f=fopen(tmp,"wb");
    CHECK(f && fprintf(f,"%u %08x %08x %u\n",code,(unsigned)a,(unsigned)b,serial)>0);
    CHECK(!fclose(f) && !rename(tmp,path));
    CHECK(fputc('X',door)!=EOF && !fflush(door));
    snprintf(path,sizeof(path),"q%u.rsp",serial);
    ULONGLONG start=GetTickCount64();
    for(i=0;GetTickCount64()-start<90000;++i) {
        f=fopen(path,"rb");
        if(f) {
            char line[80];
            int ok=fgets(line,sizeof(line),f) && strchr(line,'\n') &&
                sscanf(line,"%x %u",&reply,&token)==2;
            fclose(f);
            if(ok) {
                CHECK(token==serial);
                printf("TX %u %u %u %08x %08x %08x\n",serial,phase,code,
                       (unsigned)a,(unsigned)b,reply);
                return reply;
            }
        }
        Sleep((i & 127u)==127u);
    }
    fprintf(stderr,"no XSim reply %u\n",serial);
    exit(3);
}
static int read32(void *ctx,u32 a,u32 *v) { (void)ctx; *v=exchange(RD,a,0); return 0; }
static int write32(void *ctx,u32 a,u32 v) { (void)ctx; CHECK(!exchange(WR,a,v)); return 0; }
static const struct bee2_n2_mmio bus={NULL,read32,write32};
static void expect(u32 reg,u32 v) { CHECK(exchange(RD,reg,0)==v); }
static void check64(u32 lo,u32 hi,u64 v) {
    expect(lo,(u32)v); expect(hi,(u32)(v>>32));
}
static void frame(u32 op,u32 value)
{
    const u32 flags=BEE2_N2_EMIO_AUTH|BEE2_N2_EMIO_HP0|BEE2_N2_EMIO_HP2;
    struct bee2_n2_emio_state s;
    u32 word;
    for(unsigned edge=0;edge<2;edge++) {
        CHECK(!bee2_n2_emio_pack(flags,seen^edge,op,value,&word));
        bee2_n2_emio_decode((u64)exchange(FRAME,word,0)<<32,&s);
        CHECK(!s.failed && !s.isolated && !s.first_reason && s.neutral);
        CHECK(s.seen==(seen^edge) && s.captured_op==op && s.captured_payload==value);
        if(!edge) CHECK(s.prepared);
        if(phase && !(op==9 && edge)) CHECK(s.vis_req && s.online && !s.irq);
    }
    seen^=1;
}
static void bundle(u64 ep,u64 gen,u32 op)
{
    for(u32 j=0;j<8;j++) frame(j,(u32)((j<4 ? ep:gen)>>(16*(j&3)))&65535u);
    frame(op,0);
}
static void counts(u32 base,u32 len,int is_panel,u32 bytes[2],u32 cmds[2])
{
    for(u32 pos=0;pos<len;) {
        u32 step=len-pos, page=4096-((base+pos)&4095u),stripe=512-(pos&511u);
        u32 lane=is_panel ? 1-((pos/512)&1u) : 0;
        if(step>page) step=page;
        if(is_panel && step>stripe) step=stripe;
        cmds[lane]++; bytes[lane]+=step; pos+=step;
    }
}
int main(void)
{
    struct bee2_n2_identity id;
    struct bee2_n2_emio_state s;
    const u64 epoch=0x100000001ull,floor_gen=0xfffffffdull;
    setbuf(stdout,NULL);
    door=fopen("request.ready","wb");
    CHECK(door && atexit(notify_exit)==0);
    bee2_n2_emio_decode((u64)exchange(NEUTRAL,0,0)<<32,&s);
    CHECK(s.neutral && !s.failed && !s.isolated && !s.online && !s.irq && !s.seen);
    bundle(epoch,floor_gen,8);
    CHECK(!bee2_n2_check_identity(&bus,PAIRED_BUILD_ID,&id));
    CHECK(!exchange(ID_BOUND,id.build_id,0));
    expect(MAI_REG_STATE,MAI_STATE_DISARMED);
    CHECK(!bee2_n2_arm(&bus,epoch,floor_gen));
    expect(MAI_REG_CONTROL_RC,0); expect(MAI_REG_STATE,MAI_STATE_READY);
    check64(MAI_REG_EPOCH_LO,MAI_REG_EPOCH_HI,epoch);
    check64(MAI_REG_HWM_LO,MAI_REG_HWM_HI,floor_gen);
    for(phase=1;phase<=6;phase++) {
        char name[32]; unsigned ep,tag,op,m,k,n,za,last,fail;
        snprintf(name,sizeof(name),"t%u.command",phase);
        FILE *f=fopen(name,"rb");
        CHECK(f && fscanf(f,"%u %u %u %u %u %u %u %u %u",
                          &ep,&tag,&op,&m,&k,&n,&za,&last,&fail)==9);
        fclose(f);
        CHECK(ep==1 && tag==phase && !fail && last==(phase==6));
        struct bee2_n2_wire_key key={epoch,floor_gen+phase};
        struct bee2_n2_descriptor d={epoch,key.generation,op,m,k,n,za,
            TEST_A,m*((k+7)&~7u),TEST_B,((n+15)/16)*16*k,TEST_C,m*((4*n+7)&~7u),0};
        struct bee2_n2_terminal t;
        u32 bytes[2]={0},cmds[2]={0};
        counts(d.a_iova,d.a_bytes,0,bytes,cmds); counts(d.b_iova,d.b_bytes,1,bytes,cmds);
        expect(MAI_REG_STATE,MAI_STATE_READY); expect(MAI_REG_IRQ_LEVEL,0);
        CHECK(!exchange(STAGE,phase,0));
        CHECK(!bee2_n2_submit(&bus,&d));
        expect(MAI_REG_CONTROL_RC,0);
        check64(MAI_REG_EPOCH_LO,MAI_REG_EPOCH_HI,epoch);
        check64(MAI_REG_HWM_LO,MAI_REG_HWM_HI,key.generation);
        /* Special testbench event, unreachable on the real device. Only the
         * DDR sink can complete it after exact coverage and queue closure. */
        CHECK(exchange(DDR_CLOSED,phase,d.c_bytes)==d.c_bytes);
        expect(MAI_REG_T_VALID,0); expect(MAI_REG_IRQ_LEVEL,0);
        bundle(epoch,key.generation,9);
        CHECK(exchange(IRQ_HIGH,phase,0)==1);
        expect(MAI_REG_IRQ_LEVEL,1); expect(MAI_REG_STATE,MAI_STATE_COMPLETE);
        CHECK(!bee2_n2_read_terminal_stable(&bus,&key,&t));
        CHECK(t.valid==1 && t.epoch==epoch && t.generation==key.generation &&
              t.error==MAI_ERR_OK && t.proof==MAI_SUCCESS_MASK);
        CHECK(t.rd0_bytes==bytes[0] && t.rd2_bytes==bytes[1] && t.wr_bytes==d.c_bytes);
        CHECK(t.rd0_issued==cmds[0] && t.rd0_retired==cmds[0] &&
              t.rd2_issued==cmds[1] && t.rd2_retired==cmds[1] &&
              t.wr_issued==d.c_bytes/8 && t.wr_retired==t.wr_issued);
        CHECK(!bee2_n2_ack(&bus,&key));
        expect(MAI_REG_CONTROL_RC,0);
        check64(MAI_REG_HWM_LO,MAI_REG_HWM_HI,key.generation);
        CHECK(exchange(RELEASE,phase,0)==d.c_bytes);
        printf("WIRE %u %llu %llu %u %u %u %u %u %u %u %u %u %u\n",phase,
            (unsigned long long)epoch,(unsigned long long)key.generation,
            (unsigned)t.rd0_bytes,(unsigned)t.rd2_bytes,(unsigned)t.wr_bytes,
            (unsigned)t.rd0_issued,(unsigned)t.rd0_retired,(unsigned)t.rd2_issued,
            (unsigned)t.rd2_retired,(unsigned)t.wr_issued,(unsigned)t.wr_retired,(unsigned)t.proof);
    }
    CHECK(exchange(END,6,0)==6);
    complete=1;
    puts("N2_WIRE_C_OK");
    return 0;
}
