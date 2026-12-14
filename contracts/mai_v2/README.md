# MAI v2 · NNA × Bienenstock 联合评审

**候选 2.0.0-j1.2，待双方对齐和用户验收，`deployable=false`。** 本目录只定义通用矩阵作业。模型、层名、固定节点编号均留在调度端。J1 没有分配设备地址或 ioctl 号，没有改变 W0/W3 的 ABI 和默认后端。硬件接入结论、已有证据和复现步骤见[核查记录](../../reports/J1/20261214-mai-v2-candidate/summary.md)。

## 只读核对

唯一编辑源为 [schema.json](schema.json)。NNA 维护并一次生成[寄存器与描述符 C 常量](generated/mai_v2.h)、[SV 包](generated/mai_v2_pkg.sv)、[算术样例](golden/index.json)、[控制与故障样例](golden/protocol.json)和[逐文件清单](manifest.json)。双方核对同一份原始字节。请在评审回复里带上版本和下面的 schema 摘要，另列兼容意见。任何变动都要新版本、双方重新计算摘要并重验。

| 对象 | SHA-256 |
| --- | --- |
| `schema.json`，UTF-8 无 BOM，含末尾 LF | `0d9af9717a1dda8f95576d53a1ab289d64a137c766fa86fb0d516dbf79fcd4be` |
| `manifest.json`，覆盖其余 479 个机器文件 | `88eb88a582cc4f36f4dbef8b4298e61591f2a9cec66c036f238a7187cb9a1331` |
| `MAI-v2-2.0.0-j1.2-0d9af971.zip`，1,245,326 字节 | `a44c269b91a71cd6d5b0d5899c1f54f746e7d769e648ee50c9bdde47b39f1c94` |

本机工作树 `D:\Github_Project\NNA-J1`。ZIP 在 `artifacts/local/MAI-v2-J1-0d9af971/MAI-v2-2.0.0-j1.2-0d9af971.zip`，内含 480 个机器文件。README、脚本和评审差异不进入包。先和上表对照，再运行本地可信的检查程序。解压到独立目录时可将下面三个测试命令中的 `contracts/mai_v2` 替换成解压目录。测试程序仍从 NNA 工作树读取旧投影参考，不能只拷走测试脚本。

```powershell
Set-Location 'D:\Github_Project\NNA-J1'
Get-FileHash contracts/mai_v2/schema.json,contracts/mai_v2/manifest.json -Algorithm SHA256
D:/Python/python.exe -I -B scripts/model_preparation/generate_mai_v2.py --check
D:/Python/python.exe -I -B tests/mai_v2/verify.py --bundle contracts/mai_v2 --self-test
D:/Python/python.exe -I -B tests/mai_v2/protocol_model.py --bundle contracts/mai_v2
D:/Python/python.exe -I -B tests/mai_v2/consumers.py --bundle contracts/mai_v2
```

每条命令须返回 0。重新打包可在生成命令上追加 `--zip build/j1/fresh.zip`，目标文件必须不存在。也可用 `--out build/j1/fresh` 代替 `--check` 生成到空目录。已验证 Python 3.12.3 和 zlib 1.3.1。消费者试编译另需 GCC、Icarus Verilog 和 vvp。跨工具链先对照解包文件和清单，压缩实现差异可能影响归档字节。

## 矩阵和缓冲区

`C[r,n] = Σk (uint8(A[r,k]) − Za) × int8(B[k,n])`。Za 是 0 至 255 的单个整数，B 零点为 0。无偏置、缩放、饱和或转置。C 按行、小端、二补码 INT32。单次硬件请求允许 M 为 1 至 32，K 为 1 至 2432，N 为 1 至 192。GEMV 只许 M=1，GEMM 的 M=1 同值同布局。若沿用 PD，二者的单行请求均须由适配层选择 mode 2。

逻辑维度为正 u32，受长度和平台容量约束。按 M、N、K 顺序分块并在块内重排，每次物理提交占用独立 generation。单块绝对和上界为 79,380,480。所有 K 片用相同 Za，逐坐标做有符号 INT64 精确求和，所有片结束后才检查最终 INT32 范围。有一项溢出就丢弃整份逻辑 C 并报告 `ERR_OVERFLOW`。中间和可以超出 INT32。物理分片归并者的信任边界待下节确认，物理块交付与逻辑请求发布的限制仍待澄清。

| 对象 | 用户长度及含义 | 物理传输长度，单位字节 |
| --- | --- | --- |
| A | `M*K` 紧凑行主序 | `M*align8(K)`，各行补零 |
| B | 原始 `K*N` INT8，以已绑定的 Bpanel-v1 长度提交 | `ceil(N/16)*K*16`，尾列补零，K 不补齐 |
| C | `4*M*N` 紧凑行主序 | `M*align8(4*N)`，奇数 N 每行末拍高 32 位写零 |

B 的零基字节偏移为 `((n//16)*K+k)*16+n%16`。全长乘法、向上取整、范围及步长先做宽整数检查。私有总线地址宽 32 位，起点和保留大小至少按 64 字节对齐，平台还须保证缓存行独占，无别名，尾后地址可等于 2³²。传输按有效填充跨度计算，不传保留余量。W0 数据拍为 8 字节，无 DRE，逐段不跨 4 KiB。HP0 读 A、部分 B 并写 C，HP2 只读另一部分 B。两个端口须分别证明地址授权和映射，合并后每段恰好覆盖一次。

## 接口分层

- 用户记录和硬件描述符各 64 字节，均为 16 个小端 u32，64 位低字在前。`user_record.words` 仅为单片解析样例。三个不透明的非零 u64 句柄受独占租约、设备实例、epoch、权限和绑定约束。禁止用户提交地址、指针、寄存器、generation 或模型选择值。B 只读且绑定内容、布局和 K/N，换绑撤销旧句柄。
- 设备发现先检查可信映射、加载身份链、实际时钟与复位、GP0 故障访问上界。条件不足时只返回软件可知信息、缺失证明和 `NO_PROOF`，不得试读 ID。具备前提后才校验 `MAI2`、ABI `0x00020000`、完整摘要、BUILD 白名单、必需能力 `0x1ff` 和全部硬件限制。对外给有效限制、对齐、容量和可否接单，不暴露地址。100 MHz 是目标。
- 窗口按 4 KiB 对齐。下表均为相对字节偏移。每项的读写属性、控制键和错误优先级以 `registers` 与 `mmio` 为准。HASH0 为摘要最前四个字节按小端 u32 解释，SV 的 256 位十六进制值按摘要字符串顺序表示。

| 区间 | 含义 |
| --- | --- |
| `0x000–0x06c` | 身份、能力、构建号、摘要、限制 |
| `0x070–0x08c` | 状态、中断电平、epoch、高水位、控制结果、写入有效位 |
| `0x090–0x0bc` | 分别提交 ARM、带标签 ACK、SUBMIT，读取首次失败阶段 |
| `0x0c0–0x0fc` | D 影子字。epoch 与 generation 各两字，然后 OP、M、K、N、Za、A/B/C 各自的总线地址和字节数、FLAGS=0 |
| `0x100–0x13c` | T 终态快照。标签、首错、完成证明、各通路字节数与命令计数、T_VALID |

### 从接收到交付

1. 设备只允许一个独占提交者、一个逻辑序列、一个物理槽位。PL 复位默认 DISARMED。外部可信持有者先保留新 epoch 和设备级 generation 高水位，完成恢复证明再 ARM。64 位 generation 严格递增且不得回绕，失败或提交结果不明也消耗已预留的编号。
2. 锁住映射，A、B 按设备读方向交接，C 按设备写方向交接。B 仅在同一 epoch、绑定未变且始终由设备持有时允许复用。写全影子字，核对 DIRTY，完成顺序屏障后写 SUBMIT。合法门铃的 AW/W 配对只提交一次。读取 CONTROL_RC、高水位和状态，确认接受或明确拒绝。
3. 成功需要计算结束、逐段数据和状态退休、无遗留 VALID 或队列，以及写地址、数据、B 响应和可见性均有证明。先封存不可变的 T 再拉高中断。读取前后复核实例、epoch、generation、高水位和有效位。汇总字节计数只能辅助核对。
4. 屏蔽并以匹配的 epoch 和 generation 应答成功终态，回读清源，处理控制器挂起和活动状态，等待中断处理与延后工作退出。重开时和新提交后再次采样。完成 CPU 缓存同步、私有归并和数值检查后才发布。未消费或显式丢弃结果前保留软件槽位。
5. 发生已受理故障、超时、复位、丢失租约或不确定提交，进入隔离，拒绝新作业，保留所有 A/B/C 映射和页，关闭文件也不得复用。除非证明 GP0 旧事务和回调均已消除，且所有 DMA 已退休或已从两条 HP 到下游 DDR 全程隔离，否则持续停用。禁止根据超时、IDLE、复位或本地计数自行重发。正常恢复还须交还缓存、撤销旧句柄、复查平台并更换 epoch。

## 需要 Bienenstock 和 NNA 对齐的事项

蜂巢 BS-J1-LINUX r0.1 已按同一摘要提出意见。[NNA 逐项回复与拟议轨迹](../../reports/J1/20261214-mai-v2-candidate/j13-review.md)单独存放，尚未修改机器源。以下事项在双方对齐前保持开放。

1. **谁可以读 K 片的结果？** 蜂巢建议由受信工蜂的计算库归并。NNA 建议在每片完成退休、IRQ 同步和 CPU 所有权交还后，仅对原租约可信执行者开放该片 UNREAD。消费后继续下一片，完整 INT64 归并和最终 INT32 检查成功后才向模型调用者发布一次。请确认可信执行者如何限制其他代码访问 FD、分片和归并区，如何避免重查时重复归并。
2. **发现和绑定能否落地？** 请确认从 WR4.5 的两种固定几何和 u32 权重令牌切换到三类 u64 句柄的版本隔离、实际池容量、缓存对齐、重绑和只读查询语义。当前没有分配 Bienenstock 的 ioctl/compatible。
3. **谁持久保存状态？** 请给出跨关闭、卸载、暖重启的 epoch、高水位和隔离页持有者。丢失账本后需要完整隔离及新设备实例。明确 GP0 上界、双 HP 授权与退休、真实时钟、缓存和 Linux IRQ 证明的负责人。
4. **复位竞争如何应答？** 当前约定复位或终态优先。仍需联合明确仅 AW 或仅 W 已收到、B 尚未返回、终态与写同拍时的响应和 CONTROL_RC，以及软件如何区分可证拒绝与不确定提交。

[补充的精度与分片可见性提案](../../reports/J1/20261214-mai-v2-candidate/summary.md#j13-待审差异)仅供讨论。两端对齐后再统一更新版本和摘要。J2 仍待用户验收 J1。
