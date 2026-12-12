# PD-02 共享阵列供数与写回仿真

2026-12-12 · WUJIE14 · 本地 develop · [接口规格](../../../docs/spec/implementation/M8_SHARED_OVERLAP_V02.md) `63ee032` · RTL `c1db0df` · `deployable=false`

**W0 双投影从 182,900 拍降到 106,304 拍，吞吐为原来的 1.721 倍。** 这是同一 MMIO 行为台架的实测周期，窗口包含两次寄存器编程、读入、计算、私有写回及末写状态，不含两次作业之间的主机时间。验证在首次观察到各自 job_done 时停止计数，另检查 IRQ 和 ACK。固定工作量为 Zipformer Small CTC INT8 的 OUT 与 FFN3，共 18,874,368 个有效 MAC。按 100 MHz 假设，吞吐从 10.320 提至 17.755 GMAC/s，16×16 阵列利用率从 40.31% 提至 69.36%。这比 [65% 探索目标](../20261212-pl-throughput/summary.md) 的 113,427 拍上限少 7,123 拍。读命令内每两拍才供一个字时，利用率降到 41.02%。

本轮只做 RTL 和仿真。W0 回放实例化 MMIO、读控制、M7、原 M8 和私有 C 写回，外部数据搬运采用行为模型。共享 PD 是独立的本地流入口，未给固定 M=32 的 W0 增加单行描述符。两条路径的周期不直接相除。未跑综合、布局布线、物理时序、真实 DDR、完整音频系统或板级测试。没有修改 PS、寄存器、模型、DMA 所有权、数值规则或生产默认配置。

## 1　实现和开关

- [W0 顶层](../../../pl/rtl/integration/navigator_audio_mic_top.v)在 `NAVIGATOR_W0_EXPERIMENT` 构建下，将 `PREFETCH_B` 和 `QUEUE_C` 传给 [矩阵引擎](../../../pl/rtl/integration/navigator_matrix_w0_engine.sv)，再经过 MMIO 和 projection。两位均为静态参数，默认 0。开关只涉及单时钟域内的并行状态机。
- [B 预取](../../../pl/rtl/dataflow/matrix_raw_loader.sv)分开维护读入序号与当前计算 tag。A 常驻。B 在两组 bank 之间轮换，每组最多 38,912 B。完整字节数及读状态都成功后才准供数。两个行块退休前不能覆盖。额外净存储最大为 38,912 B。
- [C 队列](../../../pl/rtl/dataflow/matrix_private_c_writer.sv)以两个 64 B 行槽解耦结果收集和 S2MM。队满时反压，末分段状态成功才腾出行槽。默认命令顺序、跨页规则、单在途和真实写退休条件均保留。新路径多一行净数据存储。收集与写回在同一时钟内独立推进。
- [共享 PD 原型](../../../pl/rtl/compute/m8_prefill_decode_top.sv)显式选 `ENABLE_PD=1, DECODE_IMPL=0, ENABLE_PD2=1`。prefill 在已到达的权重前缀上计算，并预取下一 panel。decode 将 B 存储的前 64 个向量位置复用为跨 panel 环形队列。两个半字配齐即可转发或缓存，有积压时每拍最多发一对。局部 prefill 比原来多用一组 38,912 B 的权重存储。打包后增加 16 个含 keep/last 的结果槽，共 16×73 bit。最终输出被接收前不报成功。沿用单一 OS 阵列。两条入口的额外容量分别估算，实际资源映射未测。
- [读拒绝](../../../pl/rtl/control/matrix_w0_panel_read.sv)与[并发保护](../../../pl/rtl/integration/matrix_w0_projection.sv)在错误发生的边沿抑制另一方向新建事务。已拉高 VALID 的命令或数据继续保持到握手。出错作业的私有 C 保持隔离。取消后外部 mover 可能仍有未完成的固定长度传输，不能据本地复位或隔离推断 DDR 已停写。

## 2　W0 双投影单因素仿真

每组使用相同真实 A、B，跨页位置不变，写端每 7 拍暂停一拍，末状态延迟 32 拍。列出的周期均到私有写完成。[逐项结果](w0.csv) · [汇总](totals.json) · [测试判据](criteria.md)

| B 预取 / C 队列 | OUT 拍数 | FFN3 拍数 | 合计 | 读和 MAC 同拍 | M8 结果反压拍 | GMAC/s，按 100 MHz |
|---|---:|---:|---:|---:|---:|---:|
| 00 默认 | 138,139 | 44,761 | 182,900 | 0 | 8,690 | 10.320 |
| 10 仅预取 | 84,393 | 30,593 | 114,986 | 57,285 | 8,684 | 16.414 |
| 01 仅队列 | 133,796 | 40,416 | 174,212 | 0 | 0 | 10.834 |
| 11 两项启用 | 80,053 | 26,251 | 106,304 | 61,244 | 0 | 17.755 |

- B 预取单独少用 67,914 拍，达到 64.12% 利用率。加入 C 队列再少 8,682 拍。11 配置有 5,760 拍在写上一行的同时接收下一行，原 M8 结果反压消失。写端仍有外部反压，已由队列吸收。
- 每种配置中，OUT 和 FFN3 各有 13 个读请求，分别拆为 146 和 48 个读命令。每投影写 24,576 B，390 条命令均收到状态，其中 12 条为短命令。73,728 个向量与冻结回放逐字节相同，12,288 个 INT32 通过参考重算和私有地址检查。
- 额外在 11 相同快照的读命令内每两拍供一个字，插入 85,822 个空拍，OUT/FFN3 用 141,895/37,861 拍，合计 179,756 拍，约 10.500 GMAC/s。与[相同节流的旧路径](../20261212-pl-throughput/evidence/w0-read2.log) 268,734 拍相比约 1.495 倍。有效供数速率仍然决定可获得的收益。

**剩余开销**　配置 11 的 106,304 拍中，73,728 拍接受 MAC 向量，另有 24,772 拍有读数据握手但无 MAC，7,804 拍两者都没有。后两项包含首块装载、阵列排空、收集、写回及控制等可能并行的活动，不能全部归为 DDR 等待。若要达到 80% 利用率，同一工作量仍须缩短 14,144 拍。建议下一轮先在这个台架上分开扫描读返回间隔和命令间延迟，记录有效输入速率。当前双投影合计接收 688,128 B，按整个窗口和 100 MHz 折算为 0.647 GB/s，属于仿真负载要求。

## 3　局部 PD 描述符提交至 DONE

同一套 XSim 测试台直接对照 PD2=0、1，输入哈希和期望结果哈希逐项匹配。M=1、16、17 为相同真实 A 的前缀，M=32 为完整投影，N=192。FFN3 的 K=640，OUT 的 K=2432。M=1 表示 GEMV 工作形状，没有推断真实自回归模型的 token/s。

| M | FFN3 改前 → 改后 | OUT 改前 → 改后 |
|---:|---:|---:|
| 1 | 16,041 → 15,490 | 59,273 → 58,722 |
| 16 | 20,121 → 16,930 | 66,713 → 63,522 |
| 17 | 28,481 → 21,417 | 96,801 → 70,025 |
| 32 | 32,561 → 25,497 | 104,241 → 77,465 |

M=1 的两个投影在 A 末拍之后立即接收 B，15,360/58,368 个 B 拍都没有间隙。两者各消除 551 拍等待，首个结果分别从 1,395/5,203 提前至 1,394/5,202 拍。主要收益来自消除 panel 之间的停顿。8 B/拍的权重供应仍将稳态单行吞吐限制在 8 个有效 MAC/拍。M=32 两作业合计从 136,802 降至 102,962 拍。

[完整局部结果](pd.csv)还包含 9 个 FFN3 压力用例。M=32 仅施加 13/17 的输出 ready 时，25,497 拍不变。每四拍仅放行一拍时，队列达到满状态，30,146 拍完成，旧路径用 38,658 拍。M=1 和 M=32 的源节流条件相同，输入每 13 拍的前 9 拍可提供新字，已挂起字保持到握手。

## 4　保护与验证范围

- 共享路径共 8 个改前、8 个改后、9 个吞吐压力、43 个边界和恢复、1 个原通用 FFN3、3 个默认关闭优先级用例。验证低高半字、尾部、数值、队列回绕、末结果、复位、坏帧与切换。通用 FFN3 M=32 保持 40,241 拍。
- [队列故障台架](../../../pl/tb/dataflow/tb_matrix_overlap_faults.sv)和[并发拒绝台架](../../../pl/tb/dataflow/tb_matrix_overlap_reject.sv)均以 Icarus 和 XSim 通过。检查队满与同拍回收、坏坐标、坏写状态、代次丢失、未封存 B、读错及提前 committed。第二个台架模拟 M8 输出时机，以区分错误当拍阻止新命令与保持旧命令。Icarus 的 -Wall 报告部分 RTL 未显式指定时间单位，两个测试台均指定 1 ns / 1 ps，XSim 显式覆盖时间单位。
- [引擎参数检查](evidence/engine-switches.log)单独用 XSim 同时展开两份 `navigator_matrix_w0_engine`。读写模块的参数分别为 00 和 11。检查仅在零时刻读取静态参数，外部端口悬空产生预期告警。音频顶层带 `NAVIGATOR_W0_EXPERIMENT` 通过 Verilog 语法编译。功能回放从 MMIO 入口开始。
- 结果来自固定输入、固定种子随机测试和定向仿真。未覆盖任意 AXI 仲裁、所有异常排列、完整 CDC/形式验证、真实 DataMover 在中止后的排空及整机性能。开发结果待独立验收。

## 5　复现与核对

在包含 `acfcb88` 历史的隔离副本根目录运行。需要 Python、NumPy、项目原始 fixture、XSim 2025.2 和 Icarus Verilog（含 vvp），工具可从 PATH 调用。重新仿真请选 `build/pd01/verify` 下没有使用过的目录。默认逐项运行，以下命令使用四个并行任务。

```powershell
$r = 'build/pd01/verify/pd02-replay'
python -B scripts/verification/run_m8_shared_overlap.py --jobs 4 --out $r
if ($LASTEXITCODE) { throw 'PD-02 regression' }
foreach ($f in @('w0.csv', 'pd.csv', 'totals.json')) {
    $old = Get-FileHash "reports/P4-001/20261212-pd02/$f"
    $new = Get-FileHash "$r/summary/$f"
    if ($old.Hash -ne $new.Hash) { throw $f }
}
```

[复跑入口](../../../scripts/verification/run_m8_shared_overlap.py)为每次仿真分配独立目录。它调用已有的 PD、禁用优先级及 W0 MMIO 测试入口，以 11 的同一展开快照运行 `W0_READ_HALF`，并用两个模拟器运行异常测试。[对照脚本](../../../scripts/benchmark/m8_shared_overlap.py)核对输入、Golden、源文件、事件计数、旧周期、故障测试和向量摘要后输出三张结果表。已有本机原始输出时，以下命令只需几秒，均不重新仿真。

```powershell
python -B scripts/benchmark/pl_throughput.py
python -B scripts/benchmark/m8_shared_overlap.py --w0-root build/pd01/verify/pd02-final --out build/pd01/verify/pd02-check
```

[证据清单](manifest.json)绑定规格、RTL、验证入口、[独立判据原文](criteria.md)、[初始对照](evidence/w0-00.log)、[两项开启](evidence/w0-11.log)、[半速读](evidence/w0-half.log)、[共享路径](evidence/pipe-a.log)和[异常注入](evidence/reject.log)。判据在实现前冻结，计时起点实际是测试台置 start 且尚未写入描述符的时刻，详见[测试台](../../../pl/tb/dataflow/tb_matrix_raw_loader.sv)。归档日志只保留测试事件行。原始日志和逐次运行的 result.json 在本地验证包内。各次长仿真在本地提交测试代码前运行，源码以逐文件摘要绑定。

独立运行后，记录 W0 的脚本增加仅在 XSim 下采集本组证据的条件。最终脚本重新执行四种配置，逐个比较 metrics.csv 和 vectors.txt，均与独立运行逐字节相同。一键复跑在独立新目录再次核对所有功能用例，输出的 pd.csv、w0.csv 和 totals.json 与归档逐字节相同。旧[吞吐审计](../20261212-pl-throughput/summary.md)默认依照其冻结提交检查历史源码，新传入的原始结果仍检查工作副本。
