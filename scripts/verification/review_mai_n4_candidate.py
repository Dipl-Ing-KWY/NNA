#!/usr/bin/env python3
"""NNA read-only COLD1 pairing. No extraction to disk and no hardware access."""
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_mai_n4_fit as fit
from check_mai_n4_route import REPORT, PIN, need, read, sha, digest

BEE=fit.common.side.PEER
N4=BEE/"build/n4"
CAND=N4/"candidate-02"
PAIR="afd4a343cd77839f2a201464041932840b064110d4dd9f2792daae54ea25ee1b"
ARCHIVE="f9a01161d53498b02be9bdf395c32845e6d6a286ca12305cdf643bd4a612d62c"
FIT_RECEIPT="c4fc93614c287891b25b07b8e99e8904cd0e7381365cfd28e2c9bbacfbc75634"
RECOVERY=BEE.parent/"Bienenstock-J4-G0/build/j4/cold-final-02/geps-recovery-evidence.zip"


def zip_members(pair):
    zpath=CAND/"Bienenstock-N4-COLD1.zip"
    need(zpath==BEE/pair["archive"] and sha(zpath)==pair["sha256"]==ARCHIVE and
         zpath.stat().st_size==pair["archive_bytes"],"COLD1 archive")
    with zipfile.ZipFile(zpath) as z:
        names=sorted(z.namelist())
        need(names==sorted(pair["files"])==["BOOT.BIN","boot.scr","image.ub"],"three exact filenames")
        for file in names:
            record=pair["files"][file]
            data=z.read(file)
            need(len(data)==record["bytes"] and digest(data)==record["sha256"] and
                 data==(BEE/record["path"]).read_bytes(),file)
    need(sha(RECOVERY)==pair["rollback_sha256"],"rollback archive")
    with zipfile.ZipFile(RECOVERY) as z:
        need(len(z.namelist())==3,"rollback count")
        for role,h in pair["rollback"].items():
            need(digest(z.read("recovery-evidence/"+role+".evidence"))==h,role)
    return {f:pair["files"][f]["sha256"] for f in names}


def match(pair):
    c=read(REPORT/"platform-contract.json")
    need(c["id"]==pair["platform"] and sha(REPORT/"platform-contract.json")==pair["contract_sha256"]==PIN
         and c["candidate_build_id"]==pair["build"] and pair["hardware"]==c["hardware"]
         and c["base_commit"]==pair["base"]["nna_head"] and
         pair["hardware"]["bee_n3_final_sha256"]==pair["base"]["n3_final_sha256"]
         and not pair["production_build_allowlist"] and
         all(pair[k] is False for k in ("deployable","deployment_authorized","hardware_executed","user_accepted")),
         "unrecognized authority")
    need(pair["versions"]==dict(archive="02",driver="05",fit="03",worker="03"),"mixed candidate")
    for p,h in pair["receipts"].items():
        need(sha(BEE/p)==h,p)
    need(len(pair["receipts"])==9 and sha(REPORT/"n4-review.json")==pair["peer_review"] and
         read(REPORT/"n4-review.json")==fit.common.review(),"peer input pins")
    for p,h in pair["peer_session"].items():
        need(sha(REPORT/p)==h,p)
    need(pair["peer_session"]["n4-session.json"]==fit.common.RESULT,"previous control session")
    report=REPORT/"n4-boot-03-fit-03.json"
    need(sha(report)==FIT_RECEIPT,"FIT record")
    f=fit.check(N4/"fit-03",N4/"boot-03",N4/"module-driver-05")
    need(f==read(report),"replay mismatch")
    boot=read(N4/"boot-03/boot-review.json")
    arm=read(N4/"arm-driver-05/arm-object.json")
    mod=read(N4/"module-driver-05/module.json")
    loader=read(N4/"loader-03/loader.json")
    worker=read(N4/"worker-03/worker.json")
    files=zip_members(pair)
    need(files=={"BOOT.BIN":boot["sha256"]["BOOT.BIN"],"image.ub":f["fit"],"boot.scr":f["script"]["script"]},
         "installed file inputs")
    p=f["paired"]
    parts=p["parts"]
    comp=dict(control_dtb=parts[3]["file_sha256"],fsbl=parts[0]["file_sha256"],
              uboot=parts[2]["file_sha256"],kernel=f["component"]["kernel"],
              ramdisk=f["component"]["ramdisk"],selected_dtb=f["component"]["fdt"],
              module=f["rootfs"]["bee_matrix2_n3.ko"],worker=f["rootfs"]["bee-matrix-worker"],
              manual_entry=f["rootfs"]["n4-run"])
    need(comp==pair["components"] and mod["vermagic"]==pair["kernel_version"] and
         len(mod["symbol_crc"])==pair["crc_count"] and
         sha(N4/"worker-03/bee-matrix-worker")==worker["sha256"]==comp["worker"] and
         worker["contract"]==PIN and worker["expected_build"]==pair["build"],"components")
    need(loader["boot_scr"]==files["boot.scr"] and loader["fit"]==files["image.ub"] and
         loader["script"]==comp["manual_entry"] and loader["worker_unarmed_rejected"] and
         not loader["hardware_executed"] and not loader["deployable"],"shell test scope")
    # Read live sources only when they still exactly match the specified build.
    # A later working copy cannot turn this receipt into approval of another build.
    sources={}
    for group in (arm["bound_source"],worker["source"],
                  {"ports/zynq/mai2_n3/"+k:h for k,h in arm["source"].items()}):
        for name,h in group.items():
            need(sha(BEE/name)==h, "source changed since package: "+name)
            sources[name]=h
    new=read(REPORT/"n4-peer-session.json")
    need(p["xsim_new_transport"]==fit.NEW_SHA and
         all(sources["ports/zynq/mai2_n3/"+k]==v for k,v in new["peer"].items()),"XSim transport")
    return dict(status="NNA_COLD1_CANDIDATE_02_OFFLINE_REVIEW_ONLY", deployable=False,
                deployment_authorized=False,user_accepted=False,hardware_executed=False,
                pair=PAIR,archive=ARCHIVE,archive_path=pair["archive"],artifact_sha256=files,
                contract=PIN,build=pair["build"],bit=c["hardware"]["bit_sha256"],
                xsa=c["hardware"]["xsa_sha256"],dt=f["dt"],component_sha256=comp,
                versions=pair["versions"],receipts=pair["receipts"],fit_review=FIT_RECEIPT,
                transport_session=fit.NEW_SHA,transport_source=new["peer"],
                prior_session_bound_in_pair=fit.common.RESULT,
                cross_reference="pair.json references session 05. This receipt binds session 06 via the three exact arm-driver-05 wire sources.",
                checked_live_source_files=len(sources),live_source_sha256=sources,
                loader_scope=loader["scope"],loader_cases=sorted(loader["checks"]),
                rollback_archive=pair["rollback_sha256"],rollback_3_files=pair["rollback"],
                checker=sha(Path(__file__)), real_provider_executed=False,
                unresolved=["boot selection and PS settings on target","actual shared DDR bus addresses and exclusivity",
                            "running FCLK/reset and GPIO","kernel IRQ/GIC, DMA barriers and CPU ownership",
                            "actual close ordering and retained terminal stop","short ASR not supported by this entry"])


if __name__=="__main__":
    need(sha(CAND/"pair.json")==PAIR,"candidate-02 pair changed")
    print(json.dumps(match(read(CAND/"pair.json")),sort_keys=True,indent=2))
