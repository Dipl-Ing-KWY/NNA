# 在隔离副本中复现本次交付

使用 D 盘 Windows 和同版本的 Vivado 2025.2 Bootgen、ARM GNU、CMake、Ninja、LLVM-MinGW、Git for Windows、Python 3 与 NumPy。所有命令从隔离仓库根运行。原树的 build、模型、12 月 11 日 v0.6 留档以及 W3-P1-9eddeb9 本地工件只读。没有下载动作。模型、已打补丁的供应商依赖缓存和历史卡片回执未入 Git。若原始输入缺失，停止复建，仍可对既存交付独立查验。

在同一份交付的源码快照和新的空 build/w3-asr 目录中运行。使用 Git 的 LF 源文件内容读取冻结规格、独立判据和平台 manifest，避免 Windows 工作区自动换行改变原始摘要。脚本的运行标识和输出目录必须是新建的。独立判据在 tests/ps_only/runtime/custom_op/w3_verification_criteria.md，若存在此前 build/w3-asr/verify/criteria.md 也必须与其一致。

```powershell
$ErrorActionPreference = 'Stop'
$root = 'D:/Github_Project/ASR_Accelerator'
$arc = 'D:/Github_Project/ASR-v06-audit-exec-20261211'
$tools = "$root/build/host/llvm-mingw-20260616/llvm-mingw-20260616-ucrt-x86_64/bin"
$arm = 'D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-linux-gnueabi/bin/arm-linux-gnueabihf-gcc.exe'
$model = "$root/model/original/sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01"
function Invoke-W3OfflineCheck {
    & python -B @args
    if ($LASTEXITCODE) { throw 'offline check failed' }
}
Invoke-W3OfflineCheck scripts/verification/stage_w3_asr_sd.py --archive $arc --name sd-w3
Invoke-W3OfflineCheck scripts/verification/stage_w3_asr_inputs.py --model $model --archive $arc
foreach ($target in 'host','w0','w3') {
    Invoke-W3OfflineCheck scripts/build/build_w3_asr_offline.py $target --cache "$root/build" --jobs 6
}
$env:TEMP = (Resolve-Path build/w3-asr/host/tmp).Path
$env:TMP = $env:TEMP
Invoke-W3OfflineCheck scripts/verification/check_w3_asr_cmake.py
Invoke-W3OfflineCheck scripts/verification/run_w3_ffn3_fd_port.py --cxx "$tools/clang++.exe" --run-id host-fd-011
Invoke-W3OfflineCheck scripts/verification/run_w3_asr_entry.py --cxx "$tools/clang++.exe" --archive $arc --name entry-bound
foreach ($mode in 'core','linux-session','backing','registers') {
    $extra = @()
    if ($mode -ne 'core') { $extra += "--$mode" }
    Invoke-W3OfflineCheck scripts/verification/run_ffn3_submit_core.py --cc "$tools/clang.exe" --arm-cc $arm --out "build/w3-asr/legacy-r3-$mode" @extra
}
Invoke-W3OfflineCheck scripts/verification/stage_w3_asr_arm.py
Invoke-W3OfflineCheck scripts/verification/test_w3_asr_capture.py
```

[独立判据](independent/criteria.md)从冻结规格先行编写。host-fd-009 是独立实现的初次完整负例记录，host-fd-011 对同一判据补齐正常退休与精确事件序列并重新绑定。check_w3_asr_cmake 使用只有目标声明的 CMake 工程，在读取真实构建模块后主动截停并检查预期消息。真正的三份程序分别由正式目标全量编译。W0 的 C 核独立编译采用原检查脚本的软浮点对象，板端用户态程序使用 ARMv7 硬浮点。主机端测试使用注入 FD，生产 ARM 程序没有该替身入口。无任何内核或上板成功声明。

## 可复核的版本与限制

- 构建用开发快照记录在 snapshot.json。各阶段核验摘要的对象有原始文件字节和 Git blob 两种，行尾可不同。板端文件一律按真实字节复核。Windows 主机 EXE 可能含时间戳，二次编译不承诺二进制完全相同。
- 交付脚本 `python -B scripts/verification/package_w3_asr.py` 仅用于干净、输入摘要完全一致且无同名输出的发布前副本。它从 9eddeb9 生成 Git 二进制补丁，在单独索引从该基线回放，并核对树对象；归档时复读压缩包全部成员。生成的目录含校验清单和独立恢复三件，外层归档散列另存于 DELIVERY.SHA256SUMS。再次交付不同输入时必须新建相应证据，不能覆盖旧的核验记录。
- 二次核对现成交付无需交叉编译，在解包根先验证外部摘要及 `python -B host/verify_bundle.py`。板侧不依赖 Python。运行前核对 boot_id、硬件与所有权细节，步骤见 [board-guide.md](board-guide.md)。
