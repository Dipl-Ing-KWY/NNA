# PD-03　HP0 与 HP2 并行供数的 RTL 仿真对照

2026-12-12 · XSim 2025.2 · 开发验证，待独立验收 · deployable=false

连续供数时，双路加提前预取使 decode 两个投影的吞吐提升 **86.8%**。prefill 的收益随行数变化，M=16 的局部入口提升 **61.0%**，M=32 的完整 MMIO 入口提升 **6.2%**。每口隔拍供数时，M=32 的 MMIO 收益增至 **60.0%**。两路都使用行为响应器，尚未测量物理 HP、共享 DDR 或板上吞吐。

对照基线为 `57325ab`，规格 `37e6419`，RTL `b1cddbf`，测试与核算 `de765e9`。[规格与接口](../../../docs/spec/implementation/M8_DUAL_HP_V03.md) · [W3 初始判据](criteria.md) · [验证者对判据来源的澄清](criteria-note.md) · [逐投影周期](projections.csv) · [双投影吞吐](pairs.csv) · [来源、快照和日志摘要](manifest.json)

## 1　同一阵列上的三种配置

两条实验入口共用原 16×16 OS 实现，各自只实例化一个阵列。Bpanel-v1、INT8 权重、A 零点与 INT32 结果格式不变。W3 以开启 B 双缓冲和 C 队列的单口作为基线，PD 使用已有共享调度。只调整读通道、向量组装和预取时机。

| 配置 | DUAL_HP | OVERLAP_A | 固定 M=32 的 W3 | 可变 M 的 PD |
|---|---:|---:|---|---|
| 单口 | 0 | 0 | HP0 先 A 后 B，PREFETCH_B 与 QUEUE_C 均为 1 | HP0 先 A 后 B，原 64 位输入 |
| P0 | 1 | 0 | A 完成后各读半个 B panel，按 K 连续切分 | A 完成后按 512 B 交错读权重，两路独立缓存，重组为 128 位 |
| P1 | 1 | 1 | HP0 读 A 时 HP2 读完整 B0，其余 11 块按 P0 | HP2 在 A 期间提前填入有限条带，A 退休后按序送 B |

P1 列包含 P0。两个新增参数默认都为 0。W3 的 C 写回仍由 HP0 单路承担。PD 每路缓存 64 个 128 位向量，合计 2 KiB 数据容量，外加半字与控制状态。两路读各自最多一个在途分页分段，独立反压，按段核对末数据和状态。采用同一时钟，未引入跨时钟桥。

## 2　实测周期与条件换算

采用[原始 ASR 输入和权重](../../P7-001/20261201-u2-t5-byte-02)，选取前 M 行激活。OUT 的 K=2432，FFN3 的 K=640，N 都为 192。每行对应两个独立投影共 589,824 个有效 MAC。表内每项相加两个投影的周期，不计作业之间的重新编程或 ACK 时间，不代表完整模型或端到端 token 速率。

- PD 从本地描述符握手到 DONE。首 C 指输出端首次数据握手。正常性能用例的 C 始终就绪。M=1 只在此入口运行，未扩大固定作业白名单。
- W3 经过真实 AXI-Lite 寄存器、阵列和私有 C 写回，按控制器接受 START 的边沿到首次 IRQ。首 C 指第一拍写数据握手。每 7 拍阻塞写数据 1 拍，末笔写状态延迟 32 拍。日志另存编程开始、START 发起、末读状态、末写状态及 DONE。
- 连续与隔拍分别表示每个读口在一条命令内最快每 1 或 2 拍返回一个 64 位字。命令、分页、读状态、重排和停顿均已计入。两路各自独立，未限制合并后的 DDR 总带宽。
- 吞吐增幅等于单口周期除以对应配置周期再减 1。下列 GMAC/s 按 100 MHz 换算，计算式为 `589824 × M / (10 × 两投影周期)`。CSV 的 `array_pct` 用有效 MAC 除以 `256 × 周期`，包括填充、空行和等待。

| 供数 | 入口与工作量 | 单口周期 | P0 周期 | P1 周期 | P0 增幅 | P1 增幅 | GMAC/s 单口 → P0 → P1 |
|---|---|---:|---:|---:|---:|---:|---|
| 连续 | PD decode M=1 | 74,516 | 40,059 | 39,882 | 86.0% | 86.8% | 0.792 → 1.472 → 1.479 |
| 连续 | PD prefill M=16 | 80,778 | 50,260 | 50,170 | 60.7% | 61.0% | 11.683 → 18.777 → 18.810 |
| 连续 | PD prefill M=17 | 91,508 | 88,686 | 88,596 | 3.2% | 3.3% | 10.958 → 11.306 → 11.318 |
| 连续 | PD prefill M=32 | 103,048 | 100,226 | 100,136 | 2.8% | 2.9% | 18.316 → 18.832 → 18.849 |
| 连续 | W3 prefill M=32 | 106,243 | 103,157 | 100,063 | 3.0% | 6.2% | 17.765 → 18.297 → 18.862 |
| 隔拍 | PD decode M=1 | 148,478 | 76,538 | 76,330 | 94.0% | 94.5% | 0.397 → 0.771 → 0.773 |
| 隔拍 | PD prefill M=32 | 176,438 | 115,499 | 115,422 | 52.8% | 52.9% | 10.697 → 16.342 → 16.352 |
| 隔拍 | W3 prefill M=32 | 179,698 | 118,481 | 112,324 | 51.7% | 60.0% | 10.503 → 15.930 → 16.804 |

## 3　节省的周期在哪里

下表给出连续供数时距各自起点的周期。W3 的单口和 P1 在首 C 后的剩余周期几乎相同。

| 入口与投影 | 首 C 单口 → P0 → P1 | 结束 单口 → P0 → P1 |
|---|---|---|
| PD M=1 OUT | 5,230 → 2,979 → 2,927 | 58,958 → 31,627 → 31,488 |
| PD M=1 FFN3 | 1,408 → 837 → 799 | 15,558 → 8,432 → 8,394 |
| W3 M=32 OUT | 17,143 → 14,700 → 12,255 | 80,022 → 77,579 → 75,133 |
| W3 M=32 FFN3 | 4,557 → 3,914 → 3,266 | 26,221 → 25,578 → 24,930 |

**Decode 的主要收益来自 P0。** P0 省下 34,457 拍，P1 另省 177 拍。M=1 两个投影只需 3,072 B 激活，却要读 589,824 B 权重。HP2 与 A 同拍读的次数为 OUT 126、FFN3 74。512 B 条带加上靠近页尾的起始地址将合计读命令从 150 条增加到 1,300 条。两路各自的状态周转、拼接和填充仍有开销。按 100 MHz 换算，两个投影合计从 745.16 µs 降至 398.82 µs。

**Prefill 的关键是每块权重的复用次数。** M=16 只做一次 16 行计算。M=17 和 M=32 都需第二次计算，M=17 的第二块仅一行有效。连续供数时，已有双缓冲能将后续大部分权重读取隐藏在两次计算期间。W3 的 P0 和 P1 分别再省 3,086 和 3,094 拍。P1 的两个投影合计出现 39,768 个双路同拍读，其中 6,118 拍为 A 与 B0 同时读。双投影读命令合计 194 → 218 → 216，读量始终为 688,128 B。首 C 后到 IRQ 共 84,543 → 84,543 → 84,542 拍。连续供数下，进一步增加读口对这段时间的作用预计有限。隔拍条件下权重读取重新进入关键路径。

## 4　验证范围

W3 的预期地址、流量、数值和调度判据在首次仿真前确定，台架接线参考了 RTL。初始判据首段的时间表述以验证者的补充说明为准。

- [局部 PD 台架](../../../pl/tb/compute/tb_m8_pd_hp.sv)每配置 24 例，共 72 例。每组 12 个真实形状任务及 12 个随机数据、边界和故障任务。独立 INT64 参考计算后逐拍检查 data、keep、last。核对跨 4 KiB 页拆开的向量、奇数尾块、FIFO 回绕、符号极值、非对称节流、状态早到与迟到、复位、非法地址、错误隔离及 ACK。三组真实任务与加严故障判据前的逐项性能记录相同。
- [W3 独立台架](../../../pl/tb/dataflow/tb_matrix_w3_engine.sv)共 3 配置 × 2 速率 × 2 投影，逐投影比对 6,144 个 INT32，合计 73,728 个。核对读地址覆盖、分口归属、命令与状态、私有写回地址、每投影 390 个写状态、MMIO 计数、DONE、IRQ 与 ACK。W3 未穷举所有 X/Z、端口时延排列或并发故障。日志的 `lane_short` 为短分段次数。
- [5 项定向检查](evidence/guards.log)采用真实 MMIO 和双路读写控制，注入模拟 M8 输出。两路读状态先到后，依次送末数据，核对 pending 从 2 降至 1 再到 0。覆盖两口错误互锁、已发命令保持、坏写状态和坏 keep。另有修复前的反例能触发 `unstable stalled output`，修复后受阻 C 保持到故障采样边沿。故障整单作废，隔离后 pending 仅作诊断，重新使用前需外部排空或联合复位。
- 原 PD 共享入口的 8 个 pipeline 和 43 个 boundaries 任务依次复跑，160 条事件与 PD-02 逐条一致。原 W0 默认及双缓冲加写回队列两种配置的事件和向量 SHA-256 均与 PD-02 一致。旧台架分别记录 182,900、106,304 拍，起止点与注入的暂停不同，未用作上表分母。
- Windows Icarus 在整阵列展开时异常退出，未作为通过证据。以上均采用 XSim 2025.2。未运行综合、布局布线、时序或资源评估，未改动 PS、BD、镜像或板卡。物理带宽、共享 DDR 争用和频率达成情况均待验证。

## 5　复跑

在本版仓库根目录配置好 XSim 2025.2 与 Python、NumPy，选择 `build/pd03` 下未使用的子目录。核算脚本会检查输入及参考哈希、源码快照、时间顺序、读写计数、并发与结果标记。记录中 `pace=0` 为连续，`pace=1` 为隔拍。

```powershell
$r = 'build/pd03/replay'
foreach ($c in @('single','p0','p1')) {
    python -B scripts/verification/run_m8_pd_hp.py --config $c --suite full --out "$r/pd-$c-b"
    if ($LASTEXITCODE) {throw "PD $c"}
    python -B scripts/verification/run_matrix_w3_engine.py --config $c --out "$r/w3-$c-fast"
    if ($LASTEXITCODE) {throw "W3 $c"}
    python -B scripts/verification/run_matrix_w3_engine.py --config $c --half --out "$r/w3-$c-half"
    if ($LASTEXITCODE) {throw "W3 half $c"}
}
python -B scripts/benchmark/m8_dual_hp.py --root $r --guards
if ($LASTEXITCODE) {throw 'guards'}
python -B scripts/benchmark/m8_dual_hp.py --root $r --out "$r/summary"
if ($LASTEXITCODE) {throw 'compare'}
```

旧入口回归另选 `build/pd01/verify` 下的新目录。

```powershell
$v = 'build/pd01/verify/pd03-replay'
foreach ($s in @('pipeline','boundaries')) {
    python -B scripts/verification/run_m8_prefill_decode.py --sim xsim --variant shared --overlap --suite $s --out "$v/$s"
    if ($LASTEXITCODE) {throw $s}
}
python -B scripts/verification/run_m8_prefill_decode_w0_baseline.py --sim xsim --private-c --mmio --out "$v/00"
if ($LASTEXITCODE) {throw 'W0 default'}
python -B scripts/verification/run_m8_prefill_decode_w0_baseline.py --sim xsim --private-c --mmio --prefetch-b --queue-c --out "$v/11"
if ($LASTEXITCODE) {throw 'W0 overlap'}
```

建议下一轮先在仿真里给两个读口和写口加共享总带宽限制，扫描返回延迟、仲裁偏斜及 512 B 条带的命令开销，优先确认 decode 的收益能保留多少。
