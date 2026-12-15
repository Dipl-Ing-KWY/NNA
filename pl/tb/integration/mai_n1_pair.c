/* Host-only N1 sequence caller. The surrounding XSim testbench supplies the
 * only numeric tile producer; this caller exercises the real adapter/core. */
#include "mai2_internal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void die(const char *what) { fprintf(stderr, "N1_PAIR_FAIL %s\n", what); exit(2); }
static uint8_t *load(const char *path, size_t expected) {
    FILE *f = fopen(path, "rb");
    uint8_t *p = (uint8_t *)malloc(expected ? expected : 1);
    if (!f || !p || fread(p, 1, expected, f) != expected || fgetc(f) != EOF) die(path);
    fclose(f); return p;
}
static size_t round_up(size_t n, size_t a) { return (n + a - 1) & ~(a - 1); }
static int run_one(mai2_session *s, const char *dir, const char *label,
                   uint32_t m, uint32_t k, uint32_t n, uint32_t za,
                   unsigned generation, int is_last) {
    char path[512];
    size_t alen=(size_t)m*k, blen=(size_t)k*n, clen=(size_t)m*n*4;
    struct mai2_btoken *b=NULL;
    struct mai2_tile tile={0};
    struct mai2_result result={0};
    uint8_t *a_raw, *b_raw, *gold, user[MAI_USER_BYTES]={0};
    uint64_t auth[3]={UINT64_C(0x100)+generation*4,UINT64_C(0x101)+generation*4,UINT64_C(0x102)+generation*4};
    snprintf(path,sizeof(path),"%s/A.bin",dir); a_raw=load(path,alen);
    snprintf(path,sizeof(path),"%s/B.bin",dir); b_raw=load(path,blen);
    snprintf(path,sizeof(path),"%s/C.bin",dir); gold=load(path,clen);
    if (mai2_prepare_b(s,(const int8_t *)b_raw,blen,k,n,&b)) die("prepare_b");
    tile.m=m; tile.k=k; tile.n=n; tile.physical_op=MAI_OP_GEMM;
    tile.a_stride=round_up(k,MAI_BEAT_BYTES); tile.c_stride=round_up((size_t)n*4,MAI_BEAT_BYTES);
    tile.a_len=(size_t)m*tile.a_stride; tile.b=b->packed; tile.b_len=b->packed_len;
    tile.a=(uint8_t *)calloc(1,tile.a_len); tile.c=(int32_t *)calloc(1,(size_t)m*tile.c_stride);
    if(!tile.a||!tile.c)die("tile allocation");
    for(uint32_t r=0;r<m;r++)memcpy(tile.a+(size_t)r*tile.a_stride,a_raw+(size_t)r*k,k);
    mai2_put_le32(user+MAI_UW_ABI*4,MAI_ABI_VERSION);
    mai2_put_le32(user+MAI_UW_OP*4,MAI_OP_GEMM);
    mai2_put_le32(user+MAI_UW_M*4,m); mai2_put_le32(user+MAI_UW_K*4,k);
    mai2_put_le32(user+MAI_UW_N*4,n); mai2_put_le32(user+MAI_UW_ZA*4,za);
    mai2_put_le32(user+MAI_UW_A_BYTES*4,(uint32_t)alen);
    mai2_put_le32(user+MAI_UW_B_BYTES*4,(uint32_t)b->packed_len);
    mai2_put_le32(user+MAI_UW_C_BYTES*4,(uint32_t)clen);
    for(unsigned j=0;j<3;j++){
      mai2_put_le32(user+(MAI_UW_A_HANDLE_LO+j*2)*4,(uint32_t)auth[j]);
      mai2_put_le32(user+(MAI_UW_A_HANDLE_HI+j*2)*4,(uint32_t)(auth[j]>>32));
    }
    s->active_a_handle=auth[0];s->active_b_handle=auth[1];s->active_c_handle=auth[2];
    s->bound_b_id=b->token_id;
    fprintf(stderr,"N1_PAIR_SUBMIT label=%s generation=%u lease=%llu\n",
           label,generation,(unsigned long long)s->lease_id);
    if(mai2_sim_tile(s,user,&tile,b,auth,NULL,is_last,&result)!=MAI2_OK ||
       result.confirmed!=1 || !tile.private_c)die("tile failed before confirmed handoff");
    for(size_t i=0;i<(size_t)m*n;i++){
      uint32_t expected=(uint32_t)gold[i*4]|((uint32_t)gold[i*4+1]<<8)|
                        ((uint32_t)gold[i*4+2]<<16)|((uint32_t)gold[i*4+3]<<24);
      if((uint32_t)tile.private_c[i]!=expected)die("INT32 golden mismatch");
    }
    fprintf(stderr,"N1_PAIR_RESULT label=%s generation=%u lease=%llu confirmed=1 elements=%u is_last=%d\n",
           label,generation,(unsigned long long)s->lease_id,m*n,is_last);
    free(a_raw);free(b_raw);free(gold);free(tile.a);free(tile.c);free(tile.private_c);
    if(mai2_release_b(s,b))die("release B after confirmed handoff");
    return 0;
}
int main(int argc,char **argv){
    mai2_session *s=NULL; struct mai2_caps caps;
    if(setvbuf(stderr,NULL,_IONBF,0))die("log setup");
    if(argc!=3)die("usage: mai_n1_pair <ffn3-dir> <out-dir>");
    if(mai2_open(MAI2_BACKEND_SIM,&s,&caps)!=MAI2_OK || !s)die("open simulated session");
    fprintf(stderr,"N1_PAIR_BEGIN lease=%llu epoch=1 cases=ffn3,out\n",(unsigned long long)s->lease_id);
    run_one(s,argv[1],"ffn3",32,640,192,1,1,0);
    run_one(s,argv[2],"out",32,2432,192,76,2,1);
    fprintf(stderr,"N1_PAIR_PASS same_lease=1 generations=1,2 confirmed_before_rebind=1 final_close=1\n");
    mai2_close(s);
    return 0;
}
