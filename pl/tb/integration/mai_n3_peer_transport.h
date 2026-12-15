/* This file is a simulation transport only. No kernel grants are created.
 * The peer source is copied byte-for-byte, with host-width type headers.
 * Its private per-word functions exercise actual query and normal frames.
 * Only the external simulated memory sink supplies the closure event. */
#include "board/bee_board.c"
static unsigned obs_stage, obs_active, peer_writes, peer_reads;
static unsigned peer_t, page_serial;
static u32 returned[24];

static int gpio_send(void *ctx,u32 word)
{
    (void)ctx;
    u32 resp=exchange(obs_active ? 11 : FRAME,word,obs_active?obs_stage:0);
    if(obs_active && (word&255u)<96) {
        unsigned i=word&255u;
        returned[i>>2] |= (resp&255u) << (8*(i&3));
    }
    peer_writes++;
    return 0;
}
static int gpio_sample(void *ctx,u32 *value)
{
    (void)ctx;
    *value=exchange(12,0,0);
    peer_reads++;
    return 0;
}
static u64 poll_count(void *ctx)
{
    (void)ctx;
    return ++peer_t;
}
static const struct bee3_emio_transport emio_cb={
    .ctx=NULL,.sample_hi32=gpio_sample,.write_lo32=gpio_send,.now_ns=poll_count,
    .output_flags=BEE3_EMIO_AUTH_FLAGS
};
static void frame(u32 op,u32 value)
{
    unsigned prior=peer_writes;
    u32 response=0;
    CHECK(!obs_active);
    /* Unit-level serializer only. No Linux pre_arm/verify_op9_poc override. */
    CHECK(!legacy_transfer(&emio_cb,seen,!!phase,!!phase,op,value,peer_t+256,&response));
    seen^=1;
    CHECK(peer_writes==prior+2 && (response>>31)==seen && (response&(1u<<21)));
    if(op==8) CHECK(!legacy_wait_online(&emio_cb,seen,peer_t+256));
}
static void observe(u32 stage,u64 ep,u64 gen,u32 cbase,u32 cbytes,u32 bytes0,u32 bytes2)
{
    struct bee3_obs1 v;
    unsigned prior=peer_writes;
    memset(returned,0,sizeof(returned));
    CHECK(!bee3_board_get(NULL));
    obs_active=1;
    obs_stage=stage;
    CHECK(!bee3_obs1_capture(&emio_cb,seen,(page_serial+1)&1,page_serial,
                             stage!=0,peer_t+1024,PAIRED_BUILD_ID,&v));
    obs_active=0;
    CHECK(peer_writes==prior+97 && v.serial==++page_serial);
    CHECK(v.flags==(stage==0?1u:stage==1?11u:stage==2?19u:3u));
    CHECK(v.irq_rise_count==(stage==1?phase-1:phase));
    CHECK(!v.hp0_queues && !v.hp2_queues);
    if(stage) {
        CHECK(v.vis_epoch==ep && v.vis_generation==gen && v.vis_base==cbase && v.vis_bytes==cbytes);
        CHECK(v.r0*8==bytes0 && v.r2*8==bytes2 && v.aw*8==cbytes && v.aw==v.w && v.w==v.b);
    }
    printf("OBS %u %u",phase,(unsigned)stage);
    for(unsigned i=0;i<24;i++) printf(" %08x",(unsigned)returned[i]);
    puts("");
}
