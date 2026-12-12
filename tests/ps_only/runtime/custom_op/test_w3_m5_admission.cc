#include "asr_w3_admission.h"

#include <cstdint>
#include <iostream>
#include <limits>

namespace {
bool check(bool value, const char* message) {
    if (!value) std::cerr << "FAIL W3 M5 admission: " << message << '\n';
    return value;
}
asr_w3_mapping_proof good_proof() {
    constexpr asr_w3_u64 ddr = ASR_W3_DDR_WINDOW_BYTES;
    asr_w3_mapping_proof p{};
    p.ddr_start = 0; p.ddr_bytes = ddr;
    p.pool_phys = 0x20000000; p.pool_dma = 0x20000000; p.pool_bytes = 0x00100000;
    p.hp0_dma_start = 0; p.hp0_dma_bytes = ddr;
    p.hp0_map_phys = 0; p.hp0_map_dma = 0; p.hp0_map_bytes = ddr;
    p.hp2_dma_start = 0; p.hp2_dma_bytes = ddr;
    p.hp2_map_phys = 0; p.hp2_map_dma = 0; p.hp2_map_bytes = ddr;
    return p;
}
}

int main() {
    bool ok = true;
    ok &= check(asr_w3_gp0_window_ok(ASR_W3_GP0_BASE, ASR_W3_GP0_BYTES), "pinned GP0 window rejected");
    ok &= check(!asr_w3_gp0_window_ok(0, 0), "missing GP0 window accepted");
    ok &= check(!asr_w3_gp0_window_ok(ASR_W3_GP0_BASE + 4, ASR_W3_GP0_BYTES), "wrong GP0 base accepted");
    ok &= check(!asr_w3_gp0_window_ok(ASR_W3_GP0_BASE, ASR_W3_GP0_BYTES - 4), "short GP0 window accepted");
    ok &= check(!asr_w3_gp0_window_ok(ASR_W3_GP0_BASE, ASR_W3_GP0_BYTES + 4), "oversized GP0 window accepted");

    auto p = good_proof();
    ok &= check(asr_w3_hp_maps_same_pool(&p), "same-pool HP0/HP2 mapping rejected");
    p = good_proof(); p.hp2_dma_bytes = 0;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "missing HP2 mapping accepted");
    p = good_proof(); p.hp0_dma_start = 8;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "wrong HP0 device window accepted");
    p = good_proof(); p.hp2_dma_start = 8;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "wrong HP2 device window accepted");
    p = good_proof(); p.hp2_map_phys += 8;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "wrong HP2 physical translation accepted");
    p = good_proof(); p.hp2_map_dma += 8;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "wrong HP2 device translation accepted");
    p = good_proof(); p.hp2_map_dma += 8; p.hp2_map_phys += 8;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "different HP2 address view accepted for shared B pool");
    p = good_proof(); p.hp2_map_bytes -= 4096;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "truncated HP2 translation aperture accepted");
    p = good_proof(); p.pool_bytes = 0;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "zero pool span accepted");
    p = good_proof(); p.pool_phys |= 1;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "unaligned pool physical span accepted");
    p = good_proof(); p.pool_dma |= 1;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "unaligned pool device span accepted");
    p = good_proof(); p.pool_phys = std::numeric_limits<asr_w3_u64>::max() - 0xfff; p.pool_bytes = 0x2000;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "physical address end overflow accepted");
    p = good_proof(); p.pool_dma = ASR_W3_DMA32_LIMIT - 0x1000; p.pool_bytes = 0x2000;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "32-bit device address end overflow accepted");
    p = good_proof(); p.hp2_map_dma = std::numeric_limits<asr_w3_u64>::max() - 0xfff;
    ok &= check(!asr_w3_hp_maps_same_pool(&p), "HP2 map aperture end overflow accepted");

    ok &= check(asr_w3_completion_bound_ok(1, 1000000), "attested finite GP0 bound rejected");
    ok &= check(!asr_w3_completion_bound_ok(0, 1000000), "unattested GP0 bound accepted");
    ok &= check(!asr_w3_completion_bound_ok(1, 0), "zero GP0 bound accepted");
    if (ok) std::cout << "PASS W3 M5 GP0/HP admission pure predicates\n";
    return ok ? 0 : 1;
}
