# J2 共同时钟下的物理作业保护与工蜂联跑

2026-12-14，基线为 `814f00b`（RTL `b365db5`）。[冻结输入](../../../reports/J2/20261214-pd03-rtl/freeze.json)与 [J1.3](../../../contracts/mai_v2_j13/schema.json) 的 `mmio`、`lifecycle`、`delivery` 及 [E1](../../../reports/J1/20261214-j13-errata/MAI-v2-J1.3-E1.md) 原字节继续生效。[设备描述](../../../reports/J2/20261214-platform-guard/device-profile.json)只选择仿真实例。所有偏移、字段、字节布局、能力和错误值来自冻结生成物。生产物理地址、兼容串、IRQ 和允许的 build 列表仍为空。`deployable=false`。未提供外部证明时，生产软件须在首次 MMIO 前返回 NO_PROOF。

## 接入及安全边界

[原始入口](MAI_V2_J2_RTL.md) `mai_j2_top` 仍用仿真 build `0x4a320001`。新入口 [mai_j2_fenced_top](../../../pl/rtl/integration/mai_j2_fenced_top.sv) 选用同一 `mai_j2_engine` 的保护分支，仿真 build `0x4a320002`。没有替换板级顶层。PD-03 的 A、Bpanel-v1、C 顺序与动态 GEMM/GEMV 路径不变，M=1 两种 OP 均保留真实 OP。无模型标识。W3-P1、WR4.5、CPU 回退均独立保留。

| 端口 | 产生者与使用方式 |
| --- | --- |
| `clk, rstn` | 上升沿单域，目标时钟来自冻结常量。同步低只用于测试系统的共同复位，包含所有互连响应。单独复位一条 HP 或 PL 会丢失证据，不能解除隔离。 |
| `fence_valid, fence_epoch, fence_floor` | 外部平台先提供一拍低，再用上升沿提交新非零 epoch 与持久化 generation 下界。空闲时一次接收。线缆或寄存器状态无法证明跨复位单调性。平台要先隔离旧 GP0、双 HP、DDR、IRQ 与回调。 |
| `arm_proven, hp0_up, hp2_up` | 在准入前已受信且同步，之后持续有效。上游负责时钟、复位、两端 FIFO 恢复、设备身份、独占池、页属主和旧事务证据。掉线与平台撤销均抢在成功确认前生效。 |
| `online, isolated, isolate_cause` | 复位均为 0。online 表示本次已接收 fence，保持到共同复位。isolated 为优先级更高的首错锁存，可与 online 同为 1。必须同时核对准入、隔离、平台实时状态及稳定代号。隔离后已准入实例仅保留诊断读，所有写拒绝，既有响应保持。 |
| `platform_trip` | 外部作业截止、主机失联、软复位请求或独立监测器失信。撤销后不自动恢复。软件 WAIT 结束或用户取消本身不触发该输入。 |
| `vis_req, vis_epoch, vis_gen, vis_base, vis_bytes` | 输出本代封存的设备内 C 范围和身份，仅请求有效时采信。外部提供者须把同一物理设备及该范围的全部写入绑定至 CPU 一致性点。 |
| `vis_ack, vis_ack_epoch, vis_ack_gen` | 在该请求有效时先采低，随后仅接收同键的新高沿。错键高耗掉这次边沿，保持高只更换键无效。未响应时保持等待，截止前不能证明则隔离。模拟 DDR 回应不解决 DDR 一致性、CPU cache 或时钟跨域。 |
| `obs_ar0/2, obs_r0/2, obs_aw, obs_w, obs_b` | 在 start 清零，分别按实际握手计突发、读拍、写地址、写拍、写响应。单片几何限制保证 32 位容纳。隔离当沿仍记账，后续排空不计，失败计数不可证明回收安全。 |
| `obs_cycles, obs_wait` | 32 位饱和计数，从 start 后首沿至终态或隔离采样沿，后者仅计请求为真的拍。无 DDR、AXI 或 CPU 阻塞时间的隐含上界。 |

以上新增端口均为集成边界信号。它们没有新 MMIO 地址。最终平台必须能向驱动提供独立、可信、与提交及交接有确定先后关系的隔离状态，否则禁止发布。离线适配器检查该状态。Linux 没有因此获得新的硬件寄存器。`isolate_cause` 的模拟侧带编码与同沿优先级按设备描述中数组的非零下标，独立于硬件 `T_ERROR/FAULT_STAGE`。同拍真实硬件故障依然锁存原首错和 IRQ，纯外部停机不制造终态，BUSY 可长期保留。历史 T 和待置位 IRQ 可在隔离后留作取证。

## 总线与完成判据

1. GP0 从端串行，32 位低字节优先，已接受 AR 后最多 1 个本地时钟拉高 RVALID，接受两半 AW/W 后最多 2 个本地时钟拉高 BVALID。前提是时钟继续、无共同复位。收到单半写的第一沿计入阻塞。缺另一半或已有 B/R 被背压连续 16 沿，触发本地隔离。在第 16 沿已配齐或已有响应被接收就不算连续 16 沿。禁止撤回已持有的响应，也不凭空生成另一半。缺半写可阻断后续诊断读。准入前的访问返回 SLVERR 与零读数据，半写不跨准入生效。该计数不约束 GP0 发起端、互连、posted 写、停钟或 CPU 访问。完整 GP0 保护需有独立超时响应和迟到事务隔离。
2. 计算核的 W0 命令、数据、状态和 C 计数先闭合。另由 [总线观察器](../../../pl/rtl/dataflow/mai_j2_bus_watch.sv) 从封存描述符按 8 字节拍重建每条 AR 的地址、路由、最大 16 拍和 4 KiB 拆分。HP0 先 A，B 整体按 512 字节条纹从 HP2 交替。每条 AR 只允许一笔在途，逐拍核对 ID、RRESP 和 RLAST。C 重建 panel、行和列对地址。AW、W、B 单独记账，AXI3 允许 WLAST 后 B 先于 AW，必须等地址也被接收才闭合。时间线可重叠。此旁路监测不拦截同沿已呈现的访问，不能充当地址防火墙。
3. 同一代计算、读写全退休且无线端债务后才给外部请求，见证通过才允许成功 T。失联或错误保留已呈现的 VALID 和数据，阻止新发。隔离沿停止逻辑运行以免后续合法 RLAST 被当作新故障。旧事务排空不改变首错，也不能解除隔离。固定 ID 0 区分不了恰好落入下一笔预期窗口的旧响应，外部 fence 必须排除这种重叠。
4. 单一所有者按冻结 `mmio.discovery` 验证身份、所有摘要字、能力、限制和外部证据。持久化分配未用代号，核对 ARM 的 epoch 与下界。只允许驱动编程 IOVA。验证租约、权限、容量、无别名和页归属。按 DMA API 准备 A、B 和输出 C，只有同一绑定且始终归设备的 B 可复用。写齐 D，回读 DIRTY，下内存与设备屏障，在提交前建立独立期限，SUBMIT 后读取 CONTROL_RC、HWM 和状态。不确定的提交占用代号并隔离，不重试。
5. IRQ 仅通知。核验实例、epoch、HWM、T 前后稳定且匹配本次，检查全部证明、字节、各角色 issued/retired 和错误。屏蔽控制器侧 IRQ，仅正常 COMPLETE 可精确带键 ACK，回读电平、T_VALID 清除与 READY。无锁等待中断和延后工作同步，处理旧 pending/active，安装新 owner 后再启用并复查。CPU 同步并在严格截止之前有全部证据才允许 TILE_CPU_READY。迟到、同刻或先后不明均隔离。过期 IRQ 不授权读 C。
6. 工蜂只读本片并持有已核验私本，再 CONSUME、同键幂等 CONFIRM_HANDOFF，末片也需要。回复不明按原键查询，期间禁止下一片、B 重绑及槽复用。完整私有 INT64 归并并检查 INT32 范围后才能发布。取消赢在发布前时不再发后续片，已受理片正常退休后按 E1 丢弃，已有故障或未知状态先隔离。末片安全交接之后的独立设备故障仍隔离设备，已安全脱离的私本可继续数值裁决。PL 不裁决逻辑作业。
7. 任一证据失效，保留缓冲且拒绝新作业。先隔离 GP0 旧请求和后效，再证双 HP、互连、DDR 均不可迟到，清 IRQ 和回调、恢复缓存归属、作废旧令牌、核对身份和时钟、增加 epoch。缺任何一项则保持离线。#27 涉及的异步复位、独立停钟保护与 FIFO 两端释放不在此同步模型内。

## 离线复现

仓库根执行，每次选择新目录。使用原冻结 ZIP 和原 Icarus、Vivado XSim 工具，联跑还读取同级 `Bienenstock-J2` 的 C 源及历史收据、`Bienenstock-J2-Link` 的工作负载收据与本机输入。只在本副本 build 下写入交互数据。工蜂 CLI 链接离线驱动适配器，`--backend sim` 的数值来自 XSim。PC 编译使用已有 D 盘 MinGW 和 ARM Linux 头。该入口不修改蜂巢既有运行器对 `814f00b` 的锁定。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --out build/j2-verify/compat-replay
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_fenced.py --out build/j2-verify/fence-replay
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --out build/j2-verify/link-replay
```

`--edges-only` 仅运行保护引脚子集。联跑可用 `--cases out ffn3 seam split_all last_hp2` 选择场景。用例名称只在离线测试层解析。见[本轮记录](../../../reports/J2/20261214-platform-guard/summary.md)。
