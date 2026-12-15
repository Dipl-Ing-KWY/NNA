/* XSim-only privileged observer. Same held GPIO words expected at the PS.
 * The DDR sink event is still separate; no observation below is a proof. */
static u32 captures;
static u64 prev_ticks;
static u32 obs_byte(u32 nonce,u32 index,u32 stage)
{
    u32 query=0xae7d0000u|(seen<<23)|(nonce<<8)|index;
    u32 reply=exchange(11,query,stage);
    /* Actual returned GPIO_I[63:32].  All high live fields must match. */
    u32 live=(seen<<31)|(stage?1u<<30:0u)|(stage==1?1u<<28:0u)|
             (stage==2?1u<<27:0u)|(1u<<21);
    CHECK((reply&0xffffff00u)==(live|(14u<<17)|(nonce<<16)|(index<<8)));
    return reply&255u;
}

static void observe(u32 stage,u64 ep,u64 gen,u32 cbase,u32 cbytes,u32 bytes0,u32 bytes2)
{
    u32 w[24]={0}, nonce=(captures+1)&1u;
    CHECK(obs_byte(nonce,255,stage)==0xc3);
    for(u32 j=0;j<96;j++)
        w[j/4] |= obs_byte(nonce,j,stage) << ((j&3)*8);
    printf("OBS %u %u",phase,(unsigned)stage);
    for(u32 j=0;j<24;j++) printf(" %08x",(unsigned)w[j]);
    puts("");
    u64 ticks=((u64)w[23]<<32)|w[3];
    CHECK(w[0]==0x33414e4eu && w[1]==PAIRED_BUILD_ID && w[2]==++captures);
    CHECK(ticks>prev_ticks && !w[20] && !w[21]);
    prev_ticks=ticks;
    CHECK(w[4]==(stage==0?1u:stage==1?11u:stage==2?19u:3u));
    CHECK(w[22]==(stage==1?phase-1:phase));
    if(stage) {
        CHECK((((u64)w[6]<<32)|w[5])==ep && (((u64)w[8]<<32)|w[7])==gen);
        CHECK(w[9]==cbase && w[10]==cbytes);
        CHECK(w[13]*8==bytes0 && w[14]*8==bytes2);
        CHECK(w[15]==cbytes/8 && w[16]==w[15] && w[17]==w[15]);
        CHECK(w[18]>0 && w[19]<=w[18]);
    }
}
