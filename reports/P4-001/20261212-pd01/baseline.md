# PD-01 的 W0 与真实输入对照

2026-12-12，WUJIE14，Windows，基线 `4759826ce45eed69122ed3d3dec9eb1292aab926`。使用独立本地 develop 副本。原目录的 main 为 `67d6fb4`，本地 `5348513` 交接分支未并入。以下均为开发证据，`deployable=false`。

## 输入身份与实际入口

[固定模型投影](../../../configs/model_preparation/matrix_job_v1_candidate.json)使用 Zipformer Small CTC INT8。`/feed_forward3/out_proj/MatMul_quant` 的输入为 [32,1,640]，`/out/MatMul_quant` 的输入为 [1,32,2432]。两者各有 32 个向量，N=192。[原始抓取与形状](../../P1-005/20261123-dual-projection/contracts/ffn3.json) · [本次输入与工具哈希](legacy/inputs.json)

- `python -B scripts/benchmark/matrix_job_baseline.py --out build/pd01/reference` 返回 0。两个真实投影共 12,288 个 INT32 与历史 Golden 一致，逻辑 K 向量 73,728 个。历史 Golden 次序为 M tile、N panel、行、列。新流按 N panel、M tile、行、列输出，需按坐标比对。
- [已有 ORT 复跑入口](../../../scripts/verification/run_ffn3_runtime_replay.py)返回 0。第一次使用归档 A，第二次用校验过的模型和原始 `1.wav` 首个流式块重新提取 A。两次 Za 分别为 1 和 2。两次共 12,288 个 INT32 一致，B 安装一次，CPU fallback 为 0，成功发布两次。50 MHz 与身份不符的合成输入被 HOST 拒绝，错误 ACK 未发布，迟到代次被隔离。两个计数各自属于其测试，不应相加作为不同模型的覆盖率。
- [运行日志](legacy/ort.log) · [结果](legacy/result.json) · [逐输入哈希](legacy/replay.manifest)。XSim 报告 `run_job` 任务参数敏感性告警，两次仿真均实际到达终态和拒绝过时代次的检查。

在独立副本根目录复跑，给 `--out` 传新的目录。以下原目录路径只用于读取本机已核验工具及模型。SDK 使用本机包含完整 DLL 的 `p1_003_downloads` 副本。

```powershell
$base = 'D:/Github_Project/ASR_Accelerator'
$h = "$base/build/host"
& "$h/m3_pc_venv/Scripts/python.exe" -B scripts/verification/run_ffn3_runtime_replay.py `
  --assets "$base/model/original/sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01" `
  --ort-sdk "$h/p1_003_downloads/onnxruntime-win-x64-MD-Release-1.24.4" `
  --cxx "$h/llvm-mingw-20260616/llvm-mingw-20260616-ucrt-x86_64/bin/clang++.exe" `
  --out build/pd01/ort-repeat
```

## W0 测量边界

原 [TB](../../../pl/tb/dataflow/tb_matrix_raw_loader.sv) 复接实际 AXI-Lite、W0 M6/M7、私有 C writer 和原 M8，使用行为传输模型。ORT 的 Custom Op 通过注入的测试端口重放 XSim 结果。没有为本次实验修改生产软件或寄存器。两个仿真分别启动，不能据此推导跨任务切换延迟。

| 每个 FFN3 作业 | 实际记录 |
|---|---:|
| 输入 / 输出有效字节 | 143,360 / 24,576 |
| 读 / 写命令（跨页哨兵地址） | 48 / 390 |
| 读 / MAC / 写握手拍 | 17,920 / 15,360 / 3,072 |
| 读与 MAC 同拍 | 0 |
| MAC 与写同拍 / 读与写同拍 | 72 / 56 |
| 读 / MAC / 写阻塞拍 | 0 / 26 / 388 |
| 写状态等待拍（含特意推迟的最终响应） | 420 |
| TB start 至首次 job_done 采样 | 44,757 |

该窗口起点在七个描述符写和 CONTROL.START 之前，终点早于主机回收。计数器在 [TB start](../../../pl/tb/dataflow/matrix_private_c_transport.svh) 清零。每七拍暂停一次写接收，最后写响应额外延迟 32 拍。此数值与新模块的局部 E0 窗口、[早期非 MMIO 基准](../../P4-003/20261202-v06-06-w0-events/summary.md)分别列出，不计算跨窗口加速比。

## 板测边界

[旧 T5/U6 板测](../../P7-003/20261201-u8-int8-100mhz/summary.md)读得 99,999,999 Hz，同一段音频 CPU 28.193 s，最快测试组合 28.594 s。该实验的 30 次 ASR Decode 调用不能当作 M=1 GEMV 轨迹。[W0 身份检查](../../P7-003/20261202-v06-w0-route-inputs/identity-board.md)只在原有 50 MHz 配置下读取八个寄存器。[后续 SMP 记录](../../P7-003/20261204-v06-08-ffn3-board-handoff/summary.md)中的名义 99,999,999 Hz 来自 PS 寄存器观察，该次未执行 PL 作业。[历史 W0 整机布线](../../P7-003/20261204-v06-08-w0-playback-reset-pipe/summary.md)为另一快照，10 ns 下 WNS +0.065 ns、WHS +0.062 ns、192 DSP。三类记录都不证明本轮候选已达到板级频率或加速目标。
