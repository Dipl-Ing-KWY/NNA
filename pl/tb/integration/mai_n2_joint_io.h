/* Joint N2 worker/wire exchange helpers. Include in the isolated host copy
 * after its exchange(), enums, aliases and CHECK macro; never use on hardware. */
#ifndef MAI_N2_JOINT_IO_H
#define MAI_N2_JOINT_IO_H

static void joint_wait(unsigned joint_phase) {
    char go_path[40];
    ULONGLONG start = GetTickCount64();
    CHECK(joint_phase >= 1 && joint_phase <= 6);
    snprintf(go_path, sizeof(go_path), "t%u.go", joint_phase);
    for (;;) {
        FILE *f = fopen(go_path, "rb");
        if (f) {
            int marker = fgetc(f);
            CHECK(fclose(f) == 0);
            if (marker == 'X') return;
        }
        CHECK(GetTickCount64() - start < 170000u);
        Sleep(5);
    }
}

static u32 joint_read(u32 reg) { return exchange(RD, reg, 0); }

static void joint_return(unsigned joint_phase, const struct bee2_n2_terminal *t) {
    char status_path[40], status_tmp[40], done_path[40], done_tmp[40];
    u32 ep_lo, ep_hi, state, irq, valid, control_rc, hwm_lo, hwm_hi;
    FILE *f;
    CHECK(joint_phase >= 1 && joint_phase <= 6 && t && t->valid == 1);
    snprintf(status_path, sizeof(status_path), "t%u.status", joint_phase);
    snprintf(status_tmp, sizeof(status_tmp), "t%u.status.tmp", joint_phase);
    snprintf(done_path, sizeof(done_path), "t%u.done", joint_phase);
    snprintf(done_tmp, sizeof(done_tmp), "t%u.done.tmp", joint_phase);

    /* Called only after the caller received a successful RELEASE response.
     * t supplies the valid pre-ACK snapshot; status and HWM below are post-ACK observations. */
    valid = joint_read(MAI_REG_T_VALID);
    state = joint_read(MAI_REG_STATE); irq = joint_read(MAI_REG_IRQ_LEVEL);
    control_rc = joint_read(MAI_REG_CONTROL_RC);
    ep_hi = joint_read(MAI_REG_EPOCH_HI); ep_lo = joint_read(MAI_REG_EPOCH_LO);
    hwm_lo = joint_read(MAI_REG_HWM_LO); hwm_hi = joint_read(MAI_REG_HWM_HI);

    CHECK(valid == 0 && state == MAI_STATE_READY && irq == 0 && control_rc == MAI_ERR_OK);
    CHECK(ep_lo == 1 && ep_hi == 0 && hwm_lo == joint_phase && hwm_hi == 0);
    CHECK(t->epoch == 1 && t->generation == joint_phase);

    f = fopen(status_tmp, "wb");
    CHECK(f && fprintf(f, "%u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u\n",
                       (unsigned)t->epoch, (unsigned)t->generation,
                       (unsigned)t->error, (unsigned)t->proof,
                       (unsigned)t->rd0_bytes, (unsigned)t->rd2_bytes, (unsigned)t->wr_bytes,
                       (unsigned)t->rd0_issued, (unsigned)t->rd0_retired,
                       (unsigned)t->rd2_issued, (unsigned)t->rd2_retired,
                       (unsigned)t->wr_issued, (unsigned)t->wr_retired, state, irq, (unsigned)ep_lo,
                       hwm_lo) > 0);
    CHECK(!ferror(f) && fclose(f) == 0 && !rename(status_tmp, status_path));
    f = fopen(done_tmp, "wb");
    CHECK(f && fputc('X', f) == 'X' && fclose(f) == 0 && !rename(done_tmp, done_path));
}

#endif
