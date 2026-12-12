/* SPDX-License-Identifier: GPL-2.0 */
#ifndef ASR_W0_FFN3_SESSION_H
#define ASR_W0_FFN3_SESSION_H

#include "asr_w3_ffn3_profile.h"

/* Accessed only under the single endpoint's process-context mutex. */
struct asr_w0_ffn3_session_state {
	int opened;
	int handles_issued;
	int b_sealed;
	int a_staged;
	int offline;
};

static inline int asr_w0_ffn3_can_open(const struct asr_w0_ffn3_session_state *s)
{
	return !s->opened && !s->handles_issued && !s->offline;
}

static inline unsigned int asr_w0_ffn3_write_slot(
	const struct asr_w0_ffn3_session_state *s, int core_idle,
	int c_unread, unsigned long bytes)
{
	if (!s->opened || !s->handles_issued || s->offline || !core_idle ||
	    c_unread || s->a_staged)
		return 0;
	if (!s->b_sealed && bytes == ASR_MATRIX_PROFILE_B_SIZE)
		return ASR_MATRIX_PROFILE_B_HANDLE;
	if (s->b_sealed && bytes == ASR_MATRIX_PROFILE_A_SIZE)
		return ASR_MATRIX_PROFILE_A_HANDLE;
	return 0;
}

static inline int asr_w0_ffn3_can_submit(const struct asr_w0_ffn3_session_state *s)
{
	return s->opened && !s->offline && s->handles_issued && s->b_sealed &&
		s->a_staged;
}

static inline int asr_w0_ffn3_can_read(const struct asr_w0_ffn3_session_state *s,
				      int core_idle, int c_unread, unsigned long bytes)
{
	return s->opened && !s->offline && core_idle && c_unread &&
		bytes == ASR_MATRIX_PROFILE_C_SIZE;
}

#endif
