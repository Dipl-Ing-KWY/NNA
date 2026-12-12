# Navigator W3 离线复跑与首测交接

适用于 [W3 P1 v0.4](../../../docs/spec/implementation/NAVIGATOR_W3_P1.md) 的固定 OUT 和 FFN3。所有命令只在主机上运行。根目录使用本地开发副本，PowerShell 会话可找到 Vivado 2025.2、XSim、Python 3 和 NumPy。使用未占用的输出目录，任一进程失败或检查缺项即停止。沿用经过校验的 HP0 输入文件 `matrix_mover.xci`，SHA-256 为 `6737f63d335455875062b01c5d5f47ebb4e955fb55204311dad88ae7120589ce`。本地核验包内保留该输入。

## 工程与检查点

```powershell
$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$xci = (Resolve-Path build/pd04/input/matrix_mover.xci).Path
$out = "$root/build/pd04/replay"
$check = "$root/build/pd04/check-replay"
$export = "$root/build/pd04/bit-replay"
$tools = "$root/scripts/build"
New-Item -ItemType Directory -Path build/pd04/run-replay | Out-Null
Push-Location build/pd04/run-replay
try {
    vivado -mode batch -notrace -log build.log -journal build.jou -source "$tools/build_navigator_w0.tcl" -tclargs W3_ROUTE_ONLY $out $xci
    if ($LASTEXITCODE) {throw 'route failed'}
    python -B "$root/scripts/verification/check_navigator_w3.py" "$out/w3_100mhz.xsa" --out "$out/handoff.json"
    if ($LASTEXITCODE) {throw 'XSA failed'}
    $dcp = "$out/w3_routed.dcp"
    $sha = (Get-FileHash -Algorithm SHA256 $dcp).Hash
    vivado -mode batch -notrace -log check.log -journal check.jou -source "$tools/export_navigator_w3_bit.tcl" -tclargs CHECK $dcp $sha $check
    if ($LASTEXITCODE) {throw 'review implementation reports'}
} finally { Pop-Location }
```

复核 `$check` 下的时序、布线、时钟、CDC、DRC、偏斜、外部 I/O 和实际管脚报告。CHECK 将 DCP 与脚本的 SHA-256 写入同一记录。保留单独的导出步骤以便检查报告。工程文件名 `w3_100mhz.xsa` 描述综合前的硬件平台，不内含 bitstream。Vivado 时间戳、种子及实现环境可能改变文件哈希，复跑结果须单独记录。

```powershell
Push-Location build/pd04/run-replay
try {
    vivado -mode batch -notrace -log bit.log -journal bit.jou -source "$tools/export_navigator_w3_bit.tcl" -tclargs BIT $dcp $sha $export "$check/checked.txt"
    if ($LASTEXITCODE) {throw 'bitstream failed'}
} finally { Pop-Location }
```

## 仿真

完整 MMIO 测试按 32 行、192 列、K 为 2432 或 640 的两个投影回放。仿真存储器的返回节奏分别为每通道每拍一拍数据和隔拍一拍数据。驱动器核对身份、源文件稳定性、周期和两个投影的 INT32 Golden。HP2 小测另接真实生成的 VHDL IP，区别于完整 MMIO 测试中的流接口模型。

```powershell
$sim = 'build/pd03/replay-w3'
foreach ($cfg in 'single','p0','p1') {
    python -B scripts/verification/run_matrix_w3_engine.py --config $cfg --out "$sim/$cfg-fast-final"
    if ($LASTEXITCODE) {throw $cfg}
}
python -B scripts/verification/run_matrix_w3_engine.py --config p1 --board-p1 --out "$sim/board-p1-fast-final"
if ($LASTEXITCODE) {throw 'board fast'}
python -B scripts/verification/run_matrix_w3_engine.py --config p1 --board-p1 --half --out "$sim/board-p1-half-final"
if ($LASTEXITCODE) {throw 'board half'}
python -B scripts/benchmark/m8_dual_hp.py --root $sim --guards
if ($LASTEXITCODE) {throw 'fault guards'}
python -B scripts/verification/run_navigator_w3_hp2.py --build $out --out build/pd04/ip-test-replay
if ($LASTEXITCODE) {throw 'generated HP2'}
python -B scripts/verification/run_navigator_w3_hp2.py --build $out --out build/pd04/ip-test-replay-error --slverr
if ($LASTEXITCODE) {throw 'generated HP2 SLVERR'}
python -B scripts/verification/run_navigator_w3_hp2.py --build $out --with-bridge --out build/pd04/ip-test-replay-bridge
if ($LASTEXITCODE) {throw 'generated HP2 bridge'}
python -B scripts/verification/run_navigator_w3_hp2.py --build $out --with-bridge --slverr --out build/pd04/ip-test-replay-bridge-error
if ($LASTEXITCODE) {throw 'generated HP2 bridge SLVERR'}
python -B scripts/verification/run_navigator_w3_hp2.py --build $out --with-bridge --require-rstall --out build/pd04/ip-test-replay-bridge-strict
if ($LASTEXITCODE) {throw 'AXI3 RREADY coverage'}
New-Item -ItemType Directory -Path build/pd04/replay-count | Out-Null
Push-Location build/pd04/replay-count
try {
    xvlog --sv ../../../pl/rtl/control/matrix_w0_panel_read.sv ../../../pl/tb/control/tb_matrix_panel_predecode.sv
    if ($LASTEXITCODE) {throw 'xvlog'}
    xelab --mt 2 --timescale 1ns/1ps --override_timeunit --override_timeprecision tb_matrix_panel_predecode -s count
    if ($LASTEXITCODE) {throw 'xelab'}
    xsim count --runall --onerror quit
    if ($LASTEXITCODE -or !(Select-String -Quiet -Path xsim.log -Pattern '^PREDECODE_PASS ')) {throw 'reader comparison'}
} finally { Pop-Location }
```

生成 IP 小测保留各库声明的时间单位。`--timescale 1ns/1ps` 仅作未声明时的默认值。上方纯 RTL 读侧比较不含生成 IP。带 `--with-bridge` 的严格 R 通道探针在转换器外侧通过。另保留不接转换器的直接对照，搬运器在上述停顿下暂停发新地址，因此直接对照的严格探针返回 FAIL，日志中 `wstall=0`。独立运行以下命令可以区分这项覆盖缺口和数据错序、丢失等功能故障。

```powershell
python -B scripts/verification/run_navigator_w3_hp2.py --build $out --out build/pd04/ip-test-replay-strict --require-rstall
```

## 上板前的边界

1. 核对领航者目标型号、硬件版本、供电状态和独占恢复方案。为首次实验另行确认冷启动、无 SD 的 JTAG 诊断窗口。旧 [W0 操作记录](../20261204-v06-08-ffn3-board-handoff/cold-pl.md) 和脚本绑定了旧图像及特定会话，不可用于本次下载。保留旧版可回退的产物。
2. 从本次提交选择可信的 [清单](manifest.json)。将 `w3_100mhz.xsa`、`w3_routed.dcp` 和 `navigator_w3_p1.bit` 放在同一目录，将 `$package` 设为该目录，用以下离线命令核对原始交付。不要将同名的复跑文件混入原始包。

```powershell
python -B scripts/verification/check_navigator_w3.py "$package/w3_100mhz.xsa" --manifest reports/P7-003/20261212-w3-p1/manifest.json
```

3. PS 侧需单独确认实际 FCLK0、复位、隔离及 HP2 使能，不能根据 Vivado 配置推定这些状态。必须由后续独立操作确认器件状态和本次实际加载的 bit 哈希。先做只读身份和空闲态核对。以下是期望值，未采集板端读数。不要读写 CTRL 或向任何 DMA 提交任务。

| GP0 物理地址 | 含义 | 冷启动预期 |
|---|---|---|
| 0x43c40000 | MAGIC | 0x4d4a5631 |
| 0x43c40004 | BUILD | 0xf6060003 |
| 0x43c40008 | CONFIG | 0xf6064301 |
| 0x43c4000c | ABI | 0x00000001 |
| 0x43c40014 | READY | 0x00000000 |
| 0x43c40018 | ERROR | 0x00000000 |
| 0x43c40060 | IRQ_SOURCE 空闲 | 0x00010000 |

4. 将另行获得的七个 32 位观察值按每行 `0xAAAAAAAA 0xVVVVVVVV` 存成 ASCII 文本。检查命令追加 `--cold-readback <实测文件>` 可比对文字。检查器不访问设备，无法验证采集来源。拒绝原 W0 标识、缺项、重复地址及非空闲状态。
5. 旧 W0 驱动按设计拒绝 W3。后续独立验证需先审查匹配此身份的 M5 测试入口、HP0/HP2 共用的受控内存租约、缓存同步、IRQ 与故障后双路排空或复位。1 GiB 是地址译码窗口，不能据此分配内存。仅在这些条件核实后，下一阶段可先跑单个 FFN3，再跑 OUT，各比较 6,144 个 INT32、护栏、错误计数和 START 到 IRQ。记录音频负载、实际时钟与两路停顿。任一读写超时或错误都应隔离，禁止复用未排空的缓冲区。系统冷启动风险参见 [#20](https://github.com/Dipl-Ing-KWY/NNA/issues/20)、[#26](https://github.com/Dipl-Ing-KWY/NNA/issues/26)，在途恢复和 HP2 复位复核参见 [#3](https://github.com/Dipl-Ing-KWY/NNA/issues/3) 与 [#27](https://github.com/Dipl-Ing-KWY/NNA/issues/27)。
