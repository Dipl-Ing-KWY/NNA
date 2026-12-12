# PD-01 RTL 和 XSim 复跑

本次只运行 RTL 和仿真验证。以 [v0.1 规格](../../../docs/spec/implementation/M8_PREFILL_DECODE_V01.md) 为准，在独立仓库根目录运行。需要 Python 3.11、NumPy 和 PATH 中的 Vivado 2025.2，XSim 用到 `xvlog`、`xelab` 和 `xsim`。所有输出使用新目录。以下入口不更改 W0 或接入开发板。目录中若有旧的试验记录，使用新的 `$run`。

## 真实矩阵和局部数据流

```powershell
$run = 'rerun-01'
$work = "build/pd01/verify/$run"
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
python -B scripts/benchmark/matrix_job_baseline.py --out "$work/reference"
if ($LASTEXITCODE) {throw "Golden comparison failed"}
python -B scripts/benchmark/m8_prefill_decode.py --out "$work/traffic.json"
if ($LASTEXITCODE) {throw "Workload identity check failed"}
python -B scripts/verification/run_m8_prefill_decode_oracle.py --out "$work/oracle.json"
if ($LASTEXITCODE) {throw "Reference mismatch"}
python -B scripts/verification/run_m8_prefill_decode_w0_baseline.py --out "$work/w0" --sim xsim --private-c --mmio
if ($LASTEXITCODE) {throw "Legacy W0 regression failed"}
foreach ($v in 'generic','shared','gemv') {
    python -B scripts/verification/run_m8_prefill_decode.py --sim xsim --variant $v --suite all --out "$work/$v"
    if ($LASTEXITCODE) {throw "Simulation failed for $v"}
}
python -B scripts/verification/run_m8_prefill_decode_default_priority.py --out "$work/disabled"
if ($LASTEXITCODE) {throw "Disabled-mode priority test failed"}
python -B scripts/benchmark/summarize_m8_prefill_decode.py --out "$work/cycles.csv" `
    "$work/generic/xsim.log" "$work/shared/xsim.log" "$work/gemv/xsim.log"
if ($LASTEXITCODE) {throw "Invalid simulation records"}
if ((Get-FileHash "$work/cycles.csv").Hash -ne (Get-FileHash "reports/P4-001/20261212-pd01/cycles.csv").Hash) {
    throw "Cycle report changed"
}
```

初次核心回归绑定 `aef9b3b` 中的测试台及 runner，参数为 `--suite core`。协议专项使用 `da6ee85` 中强化的测试台及 `--suite boundaries`。在交付树上使用上面的 `--suite all` 一起复跑，优先级短测单独运行。旧 W0 回归使用独立输出目录，原有 RTL 和传输模型保持不变。

`cycles.csv` 只从已通过的完整日志和其同目录 `result.json` 提取真实投影。脚本要求三组规格、源文件和测试入口的哈希一致，比较同形输入流和独立参考字节，核对 A/B/C 拍数及提交、ACK 和完成时标。首个任务，或两任务间发生错误、复位或专项测试时，切换栏留空。`pacing=0` 为无外加停顿，`pacing=1` 为相同周期门控。`delta_vs_budget` 包含控制、同步 RAM 和实际停顿，不能全归给算术阵列。

[旧 FFN3 的 ONNX Runtime / XSim 回放](baseline.md)需要本机原模型、软件依赖和 SDK。新顶层以局部描述符锁存为起点，不接收 AXI 地址。通用模式复用原 OS 计算实例和单 panel 装载顺序。原 W0 全链另用真实 MMIO 回归，不能把其中的总线等待加到新顶层后当作实测值。
