#include "asr_w3_ffn3_profile.h"

#include <cstdint>
#include <cstring>
#include <iostream>

namespace {
bool check(bool value, const char* message) {
    if (!value) std::cerr << "FAIL M5 profile predicate: " << message << '\n';
    return value;
}
}

int main() {
    static_assert(sizeof(struct asr_profile_ffn3_caps_v1) == 60, "profile caps ABI");
    static_assert(sizeof(struct asr_profile_ffn3_handles_v1) == 12, "profile handles ABI");
    static_assert(sizeof(struct asr_profile_ffn3_completion_v1) == 72, "profile completion ABI");
#ifdef ASR_W3_P1_LINUX
    constexpr __u32 id = 0x4d4a5631u, build = 0xf6060003u, config = 0xf6064301u, abi = 1u;
    bool ok = check(asr_matrix_profile_identity_ok(id, build, config, abi), "W3 accepted own identity") &&
        check(!asr_matrix_profile_identity_ok(id, 0xf6060002u, 0xf6064001u, 1u), "W3 accepted W0 identity") &&
        check(std::strcmp(ASR_MATRIX_PROFILE_COMPATIBLE, "asr,matrix-w3-p1-v1") == 0, "W3 compatible") &&
        check(std::strcmp(ASR_MATRIX_PROFILE_DEVICE, "/dev/asr-w3-ffn3") == 0, "W3 device basename");
    ok = ok && check(!asr_matrix_profile_identity_ok(id + 1, build, config, abi), "W3 accepted changed ID") &&
        check(!asr_matrix_profile_identity_ok(id, build + 1, config, abi), "W3 accepted changed build") &&
        check(!asr_matrix_profile_identity_ok(id, build, config + 1, abi), "W3 accepted changed config") &&
        check(!asr_matrix_profile_identity_ok(id, build, config, abi + 1), "W3 accepted changed ABI");
    if (ok) std::cout << "PASS compiled W3 M5 profile identity predicate\n";
#else
    constexpr __u32 id = 0x4d4a5631u, build = 0xf6060002u, config = 0xf6064001u, abi = 1u;
    bool ok = check(asr_matrix_profile_identity_ok(id, build, config, abi), "W0 accepted own identity") &&
        check(!asr_matrix_profile_identity_ok(id, 0xf6060003u, 0xf6064301u, 1u), "W0 accepted W3 identity") &&
        check(std::strcmp(ASR_MATRIX_PROFILE_COMPATIBLE, "asr,matrix-job-v1") == 0, "W0 compatible") &&
        check(std::strcmp(ASR_MATRIX_PROFILE_DEVICE, "/dev/asr-w0-ffn3") == 0, "W0 device basename");
    ok = ok && check(!asr_matrix_profile_identity_ok(id + 1, build, config, abi), "W0 accepted changed ID") &&
        check(!asr_matrix_profile_identity_ok(id, build + 1, config, abi), "W0 accepted changed build") &&
        check(!asr_matrix_profile_identity_ok(id, build, config + 1, abi), "W0 accepted changed config") &&
        check(!asr_matrix_profile_identity_ok(id, build, config, abi + 1), "W0 accepted changed ABI");
    if (ok) std::cout << "PASS compiled W0 M5 profile identity predicate\n";
#endif
    return ok ? 0 : 1;
}
