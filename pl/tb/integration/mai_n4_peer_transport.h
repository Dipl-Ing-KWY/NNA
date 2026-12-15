/* N4 simulation-only peer transport. It exercises the pinned Bee ARM/op9
 * protocol; OBS1 is evidence checked inside the op9 PoC callback. */
#include "board/bee_board.c"
static unsigned obs_stage,obs_active,peer_writes,peer_reads,peer_t,page_serial;
static u32 returned[24], n4_cbase,n4_cbytes,n4_b0,n4_b2;
static struct bee3_obs1 n4_last_obs;
static u32 n4_a,n4_asz,n4_b,n4_bsz;
static int n4_range(u32 base,u32 bytes) { return bytes && base>=0x18000000u && base<0x18400000u && bytes<=0x18400000u-base; }
static void n4_set_pool(u32 a,u32 asz,u32 b,u32 bsz,u32 c,u32 csz) {
    CHECK(n4_range(a,asz)&&n4_range(b,bsz)&&n4_range(c,csz));
    CHECK((a&63u)==0 && (b&63u)==0 && (c&63u)==0);
    CHECK(!(a< b+bsz && b<a+asz) && !(a<c+csz && c<a+asz) && !(b<c+csz && c<b+bsz));
    n4_a=a;n4_asz=asz;n4_b=b;n4_bsz=bsz;n4_cbase=c;n4_cbytes=csz;
}
static u32 n4_axi_bursts(u32 base,u32 bytes) {
    u32 count=0;
    while(bytes) { u32 boundary=4096u-(base&4095u); u32 chunk=bytes<boundary?bytes:boundary; count+=(chunk+127u)/128u; base+=chunk; bytes-=chunk; }
    return count;
}

static int gpio_send(void *ctx,u32 word) {
    (void)ctx; u32 resp=exchange(obs_active?11:FRAME,word,obs_active?obs_stage:0);
    if(obs_active && (word&255u)<96) { unsigned i=word&255u; returned[i>>2]|=(resp&255u)<<(8*(i&3)); }
    peer_writes++; return 0;
}
static int gpio_sample(void *ctx,u32 *value) { (void)ctx; *value=exchange(12,0,0); peer_reads++; return 0; }
static u64 poll_count(void *ctx) { (void)ctx; return ++peer_t; }
static const struct bee3_emio_transport emio_cb={
    .ctx=NULL,.sample_hi32=gpio_sample,.write_lo32=gpio_send,
    .now_ns=poll_count,.output_flags=BEE3_EMIO_AUTH_FLAGS
};

static void observe(u32 stage,u64 ep,u64 gen,u32 cbase,u32 cbytes,u32 bytes0,u32 bytes2) {
    struct bee3_obs1 v; unsigned prior=peer_writes;
    memset(returned,0,sizeof(returned)); CHECK(!bee3_board_get(NULL));
    obs_active=1; obs_stage=stage;
    CHECK(!bee3_obs1_capture(&emio_cb,seen,(page_serial+1)&1,page_serial,stage!=0,peer_t+1024,PAIRED_BUILD_ID,&v));
    obs_active=0; CHECK(peer_writes==prior+97 && v.serial==++page_serial);
    CHECK(v.flags==(stage==0?1u:stage==1?11u:stage==2?19u:3u));
    CHECK(v.irq_rise_count==(stage==1?phase-1:phase) && !v.hp0_queues && !v.hp2_queues);
    if(stage) {
        CHECK(v.vis_epoch==ep && v.vis_generation==gen && v.vis_base==cbase && v.vis_bytes==cbytes);
        CHECK(v.r0*8==bytes0 && v.r2*8==bytes2 && v.aw*8==cbytes && v.aw==v.w && v.w==v.b);
        CHECK(cbase==n4_cbase && cbytes==n4_cbytes);
        u32 bursts[2]={n4_axi_bursts(n4_a,n4_asz),0};
        for(u32 pos=0;pos<n4_bsz;pos+=512) {
            u32 step=n4_bsz-pos;
            if(step>512) step=512;
            bursts[1-((pos/512)&1u)]+=n4_axi_bursts(n4_b+pos,step);
        }
        CHECK(v.ar0==bursts[0] && v.ar2==bursts[1]);
    }
    CHECK(v.tick>n4_last_obs.tick);
    n4_last_obs=v;
    printf("OBS %u %u",phase,(unsigned)stage); for(unsigned i=0;i<24;i++) printf(" %08x",returned[i]); puts("");
}
static int n4_pre_arm(void *ctx,u64 epoch,u64 floor) {
    (void)ctx; CHECK(epoch==1 && floor==0);
    u64 tick=n4_last_obs.tick; unsigned serial=page_serial;
    observe(0,0,0,0,0,0,0);
    CHECK(page_serial==serial+1 && n4_last_obs.flags==1 && n4_last_obs.tick>tick);
    return 0;
}
static int n4_verify_op9(void *ctx,const struct bee2_core_key *key,const struct bee2_n2_descriptor *d) {
    (void)ctx;
    CHECK(key && d && key->epoch==d->epoch && key->generation==d->generation);
    CHECK(phase==d->generation && d->epoch==1 && d->c_iova==n4_cbase && d->c_bytes==n4_cbytes);
    CHECK(d->a_iova==n4_a && d->b_iova==n4_b && d->a_bytes==n4_asz && d->b_bytes==n4_bsz);
    unsigned before=page_serial;
    observe(1,key->epoch,key->generation,n4_cbase,n4_cbytes,n4_b0,n4_b2);
    struct bee3_obs1 first=n4_last_obs;
    observe(1,key->epoch,key->generation,n4_cbase,n4_cbytes,n4_b0,n4_b2);
    CHECK(page_serial==before+2 && n4_last_obs.tick>first.tick);
    CHECK(!bee3_obs1_same_job(&first,&n4_last_obs,key->epoch,key->generation,n4_cbase,n4_cbytes));
    CHECK(n4_last_obs.aw==first.aw && n4_last_obs.w==first.w && n4_last_obs.b==first.b);
    printf("N4_VIS gen=%u serial=%u,%u tick=%llu,%llu\n",phase,before+1,before+2,
           (unsigned long long)first.tick,(unsigned long long)n4_last_obs.tick);
    return 0;
}
static const struct bee3_external_grants n4_grants={NULL,n4_pre_arm,n4_verify_op9};

static void n4_arm(u64 ep,u64 floor) {
    unsigned before=page_serial;
    CHECK(before==1 && peer_writes==97);
    CHECK(n4_last_obs.flags==1 && n4_last_obs.tick>0);
    CHECK(!bee3_legacy_arm(&emio_cb,&n4_grants,seen,ep,floor,peer_t+100000));
    CHECK(page_serial==before+1 && peer_writes==2*97+18);
    seen^=1u;
}
static void n4_op9(const struct bee2_core_key *key,const struct bee2_n2_descriptor *d,u32 bytes0,u32 bytes2) {
    CHECK(key&&d&&key->epoch&&key->generation);
    n4_b0=bytes0; n4_b2=bytes2;
    CHECK(n4_range(n4_a,n4_asz)&&n4_range(n4_b,n4_bsz)&&n4_range(n4_cbase,n4_cbytes));
    CHECK(!bee3_legacy_op9(&emio_cb,&n4_grants,seen,key,d,peer_t+100000));
    seen^=1u;
}
