"""Compile generated C and SV constants, read the very same binary fixtures."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
C = r"""
#include <stdint.h>
#include <stdio.h>
#include "mai_v2.h"

static uint32_t le(const unsigned char *p, unsigned i) {
    p += 4*i;
    return (uint32_t)p[0] | (uint32_t)p[1]<<8 |
           (uint32_t)p[2]<<16 | (uint32_t)p[3]<<24;
}
static int read_file(const char *name, unsigned char *dst, size_t n) {
    FILE *f = fopen(name, "rb");
    if (!f) return 0;
    int ok = fread(dst, 1, n, f) == n && fgetc(f) == EOF && !ferror(f);
    fclose(f);
    return ok;
}
int main(void) {
    unsigned char d[MAI_DESC_BYTES], u[MAI_USER_BYTES];
    if (!read_file("d.bin", d, sizeof d) || !read_file("u.bin", u, sizeof u)) return 1;
    if (le(u, MAI_UW_ABI) != MAI_ABI_VERSION || le(d, MAI_DW_OP) != MAI_OP_GEMV ||
        le(u, MAI_UW_M) != 1 || le(d, MAI_DW_K) != 9 || le(u, MAI_UW_N) != 17 ||
        le(u, MAI_UW_B_HANDLE_HI) != 9 || le(d, MAI_DW_GEN_HI) != 2 ||
        le(d, MAI_DW_GEN_LO) != 0 || le(u, MAI_UW_A_BYTES) != 9 ||
        le(d, MAI_DW_A_BYTES) != 16 || le(d, MAI_DW_B_BYTES) != 288 ||
        le(u, MAI_UW_C_BYTES) != 68 || le(d, MAI_DW_C_BYTES) != 72) return 2;
    printf("C_OK %s\n", MAI_SCHEMA_SHA256);
    return 0;
}
"""

SV = r"""
module review;
  import mai_v2_pkg::*;
  reg [7:0] bytes [0:MAI_DESC_BYTES-1];
  integer fd, n;
  function automatic [31:0] word_at(input integer idx);
    word_at = {bytes[4*idx+3],bytes[4*idx+2],bytes[4*idx+1],bytes[4*idx]};
  endfunction
  initial begin
    fd = $fopen("d.bin", "rb");
    if (!fd) $fatal(1, "open");
    n = $fread(bytes, fd);
    $fclose(fd);
    if (n != MAI_DESC_BYTES ||
        MAI_REG_D_FLAGS - MAI_REG_D_EPOCH_LO + MAI_WORD_BYTES != MAI_DESC_BYTES ||
        word_at(MAI_DW_OP) !== MAI_OP_GEMV ||
        word_at(MAI_DW_GEN_LO) !== 0 || word_at(MAI_DW_GEN_HI) !== 2 ||
        word_at(MAI_DW_ZA) !== 113 || word_at(MAI_DW_FLAGS) !== 0 ||
        word_at(MAI_DW_A_BYTES) !== 16 || word_at(MAI_DW_B_BYTES) !== 288 ||
        word_at(MAI_DW_C_BYTES) !== 72) $fatal(1, "descriptor");
    $display("SV_OK %064h", MAI_SCHEMA_SHA256);
    $finish;
  end
endmodule
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "contracts/mai_v2")
    bundle = parser.parse_args().bundle.resolve()
    target = ROOT / "build/j1"
    target.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=target, prefix="consumers-"))
    env = dict(os.environ, TMP=str(work), TEMP=str(work), TMPDIR=str(work))
    generated = bundle / "generated"
    digest = hashlib.sha256((bundle / "schema.json").read_bytes()).hexdigest()
    for prefix,kind in (("u","user"),("d","descriptor")):
        shutil.copyfile(bundle / f"golden/controls/{kind}_valid.bin", work / (prefix+".bin"))
    (work / "review.c").write_text(C, encoding="ascii", newline="\n")
    (work / "review.sv").write_text(SV, encoding="ascii", newline="\n")
    tools = {}
    def run(tool, *args):
        program = shutil.which(tool)
        if not program:
            raise SystemExit(f"missing {tool}")
        tools[tool] = Path(program).name
        p = subprocess.run([program,*args], cwd=work, env=env, timeout=60, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if p.returncode:
            raise SystemExit(f"{tool} exited {p.returncode}: {p.stdout}")
        return p.stdout

    run("gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", generated,
        "review.c", "-o", "review.exe")
    c = subprocess.check_output([work/"review.exe"], cwd=work, timeout=15, text=True).strip()
    run("iverilog", "-g2012", "-s", "review", "-o", "review.vvp",
        generated/"mai_v2_pkg.sv", "review.sv")
    sv = run("vvp","review.vvp").splitlines()[0]
    if c != "C_OK " + digest or sv != "SV_OK " + digest:
        raise SystemExit(f"digest mismatch: {c} / {sv}")
    print(json.dumps(dict(c=c, sv=sv, tools=tools, interface_only=True),indent=2))


if __name__ == "__main__":
    main()
