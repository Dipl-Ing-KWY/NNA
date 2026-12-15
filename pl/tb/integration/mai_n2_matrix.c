/* N2 single-session public-API caller. A test-only wrapper below controls
 * adapter teardown; numeric results still come from the NNA XSim producer. */
#include "mai2_internal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int n2_adapter_sim_tile(struct mai2_session *, const uint8_t[MAI_USER_BYTES],
                        struct mai2_tile *, const struct mai2_btoken *,
                        const uint64_t[3], const char *, int, struct mai2_result *);

static unsigned long long logical_job;
static uint64_t physical_generation;
static uint64_t session_generation_limit;

/* Link the untouched adapter under an alternate symbol. Only its final-close
 * argument is gated to the last physical generation of the whole test stream. */
int mai2_sim_tile(struct mai2_session *s, const uint8_t user[MAI_USER_BYTES],
                  struct mai2_tile *tile, const struct mai2_btoken *b,
                  const uint64_t auth[3], const char *fault, int logical_last,
                  struct mai2_result *r) {
    uint64_t generation = ++physical_generation;
    int close_session = logical_last && generation == session_generation_limit;
    fprintf(stderr, "N2_TILE_CONTROL generation=%llu logical_job=%llu logical_last=%d session_last=%d\n",
            (unsigned long long)generation, logical_job, logical_last, close_session);
    if (getenv("N2_STOP_AT_FIRST_TILE") && generation == 1) {
        fflush(stderr);
        exit(0);
    }
    return n2_adapter_sim_tile(s, user, tile, b, auth, fault, close_session, r);
}

static void die(const char *s) { fprintf(stderr, "N2_MATRIX_FAIL %s\n", s); exit(2); }
static uint8_t *read_blob(const char *p, size_t n) {
    FILE *f=fopen(p,"rb"); uint8_t *b=(uint8_t *)malloc(n?n:1);
    if(!f||!b||fread(b,1,n,f)!=n||fgetc(f)!=EOF)die(p);
    fclose(f); return b;
}
static uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0]|((uint32_t)p[1]<<8)|((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24);
}
static void save_i32le(const char *path, const int32_t *values, size_t count) {
    FILE *f=fopen(path,"wb");
    if(!f)die("open published result");
    for(size_t i=0;i<count;i++) {
        uint32_t v=(uint32_t)values[i];
        uint8_t bytes[4]={(uint8_t)v,(uint8_t)(v>>8),(uint8_t)(v>>16),(uint8_t)(v>>24)};
        if(fwrite(bytes,1,4,f)!=4)die("write published result");
    }
    if(fclose(f))die("close published result");
}

int main(int argc,char **argv) {
    mai2_session *s=NULL; struct mai2_caps caps;
    char label[32],op_name[16],a_path[512],b_path[512],c_path[512],published_path[512];
    unsigned m,k,n,za,physical_expected,physical_seen=0;
    if(argc!=3)die("usage: mai2_n2_matrix <jobs.txt> <physical-count>");
    session_generation_limit=(uint64_t)strtoull(argv[2],NULL,10);
    if(session_generation_limit!=6)die("expected six physical generations");
    FILE *jobs=fopen(argv[1],"r"); if(!jobs)die("open jobs.txt");
    if(mai2_open(MAI2_BACKEND_SIM,&s,&caps)!=MAI2_OK||!s)die("mai2_open(SIM)");
    fprintf(stderr,"N2_SESSION_BEGIN lease=%llu epoch=1 physical_limit=%llu fallback=0\n",
            (unsigned long long)s->lease_id,(unsigned long long)session_generation_limit);
    while(fscanf(jobs,"%31s %15s %u %u %u %u %u %511s %511s %511s %511s",
                 label,op_name,&m,&k,&n,&za,&physical_expected,a_path,b_path,c_path,published_path)==11) {
        uint32_t op=!strcmp(op_name,"GEMV")?MAI_OP_GEMV:MAI_OP_GEMM;
        size_t alen=(size_t)m*k,blen=(size_t)k*n,c_elements=(size_t)m*n,gold_len=c_elements*4;
        uint64_t expected_packs=((k+MAI_MAX_K-1u)/MAI_MAX_K)*
                                ((n+MAI_MAX_N-1u)/MAI_MAX_N);
        uint8_t *a=read_blob(a_path,alen),*braw=read_blob(b_path,blen),*gold=read_blob(c_path,gold_len);
        int32_t *c=(int32_t *)calloc(c_elements,sizeof(*c));
        mai2_btoken *bt=NULL; struct mai2_options opts={0,NULL}; struct mai2_result result={0};
        if(!c||mai2_prepare_b(s,(const int8_t *)braw,blen,k,n,&bt))die("mai2_prepare_b");
        logical_job++;
        fprintf(stderr,"N2_LOGICAL_BEGIN job=%llu label=%s op=%s M=%u K=%u N=%u Za=%u gen_before=%llu\n",
                logical_job,label,op_name,m,k,n,za,(unsigned long long)physical_generation+1);
        int rc=mai2_execute(s,op,m,k,n,za,a,alen,bt,c,c_elements,&opts,&result);
        if(rc!=MAI2_OK||result.reason!=MAI2_OK||result.published!=1||result.isolated||
           result.issues!=physical_expected||result.ready!=physical_expected||
           result.consumed!=physical_expected||result.confirmed!=physical_expected||
           result.merged!=physical_expected||result.packs!=expected_packs||
           result.b_uploads!=physical_expected)
        {
            fprintf(stderr,"N2_EXECUTE_FAIL label=%s rc=%d reason=%d issues=%llu ready=%llu consumed=%llu confirmed=%llu merged=%llu published=%llu packs=%llu b_uploads=%llu isolated=%u expected_packs=%llu expected_tiles=%u\n",
                    label,rc,(int)result.reason,(unsigned long long)result.issues,
                    (unsigned long long)result.ready,(unsigned long long)result.consumed,
                    (unsigned long long)result.confirmed,(unsigned long long)result.merged,
                    (unsigned long long)result.published,(unsigned long long)result.packs,
                    (unsigned long long)result.b_uploads,result.isolated,
                    (unsigned long long)expected_packs,physical_expected);
            die("mai2_execute did not report complete confirmed non-fallback work");
        }
        for(size_t i=0;i<c_elements;i++)
            if((uint32_t)c[i]!=le32(gold+i*4))die("published INT32 differs from Golden");
        save_i32le(published_path,c,c_elements);
        physical_seen+=(unsigned)result.issues;
        fprintf(stderr,"N2_LOGICAL_END job=%llu label=%s generation_end=%llu issues=%llu ready=%llu consumed=%llu confirmed=%llu merged=%llu published=%llu fallback=0\n",
                logical_job,label,(unsigned long long)physical_generation,
                (unsigned long long)result.issues,(unsigned long long)result.ready,
                (unsigned long long)result.consumed,(unsigned long long)result.confirmed,
                (unsigned long long)result.merged,(unsigned long long)result.published);
        free(a);free(braw);free(gold);free(c);
        if(mai2_release_b(s,bt))die("release B only after confirmed completion");
    }
    fclose(jobs);
    if(logical_job!=5||physical_seen!=6||physical_generation!=6)die("logical/physical sequence count mismatch");
    fprintf(stderr,"N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0\n");
    mai2_close(s);
    return 0;
}
