# MAI v2 · J1.3 联合评审入口

**`2.0.0-j1.3` 是本地候选。** 状态 `J1_CANDIDATE`，`deployable=false`。本轮在 [J1.2](../mai_v2/README.md) 的提交 `79e33d2d05c1956fb5d36f802d020742c3aed700` 上增设独立目录。原包保留用于回查，不可与 J1.3 混用。没有冻结接口、分配 ioctl 或放行硬件。

[唯一源](schema.json) · [C 常量](generated/mai_v2.h) · [SV 常量](generated/mai_v2_pkg.sv) · [整数 Golden](golden/index.json) · [控制记录及交付轨迹](golden/protocol.json) · [逐文件清单](manifest.json) · [复核报告](../../reports/J1/20261214-mai-v2-j13/summary.md)

## 交给蜂巢的冷读入口

工作树为 `D:\Github_Project\NNA-J1`。ZIP 为 `artifacts/local/MAI-v2-J1-6e51f022/MAI-v2-2.0.0-j1.3-6e51f022.zip`，共 1,254,557 字节。489 个文件中，清单覆盖 488 个载荷。摘要按完整字节计算，schema 使用 UTF-8 无 BOM 和 LF，含末尾换行。请从交接记录取得三项期望值，认证通过后再消费。

| 对象 | SHA-256 |
| --- | --- |
| schema | `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e` |
| manifest | `cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016` |
| ZIP | `6b3ab0fbd9c9feed673ddfb4d514321b452eabffc9cbcbc531c16848f6cfac4e` |

在本地已核对的 NNA 工作树运行。下面的入口只从指定 ZIP 读取 J1.3 候选，在 `build/` 里解包，核对清单和单文件摘要，独立重算算术，执行两层协议检查，再编译 C 和 SV 消费者。它不调用生成器，不接触硬件或 Bee 仓库。

```powershell
Set-Location 'D:\Github_Project\NNA-J1'
D:/Python/python.exe -I -B tests/mai_v2_j13/cold_read.py `
  --zip 'artifacts/local/MAI-v2-J1-6e51f022/MAI-v2-2.0.0-j1.3-6e51f022.zip' `
  --sha256 '6b3ab0fbd9c9feed673ddfb4d514321b452eabffc9cbcbc531c16848f6cfac4e' `
  --schema '6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e' `
  --manifest 'cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016'
if ($LASTEXITCODE) { throw 'MAI J1.3 review failed' }
```

验证用 Python 3.12.3、GCC、Icarus Verilog 和 vvp。ZIP 只含机器文件。冷读还依赖本提交的验证代码、J1.2 字段基线及 P7 历史原始输入和输出摘要。蜂巢可独立实现只读检查，提交同版比对结果，勿维护另一套寄存器数值。单独复查时运行下列命令，任一非零退出均需排查。

```powershell
D:/Python/python.exe -I -B scripts/model_preparation/generate_mai_v2_j13.py --check
D:/Python/python.exe -I -B tests/mai_v2_j13/verify.py --bundle contracts/mai_v2_j13 --self-test
D:/Python/python.exe -I -B tests/mai_v2_j13/protocol_model.py --bundle contracts/mai_v2_j13
D:/Python/python.exe -I -B tests/mai_v2/consumers.py --bundle contracts/mai_v2_j13
```

复建到新目录时将第一条的 `--check` 改为 `--out build/j13/fresh --zip build/j13/fresh.zip`。目标目录须为空，归档不得已存在。新入口只从本目录读取源。旧版的 `--out` 仅改变目标目录，不能用来选择 J1.3。

## 两次交付由不同主体负责

| | TILE_CPU_READY | LOGICAL_PUBLISHED |
| --- | --- | --- |
| 产生方 | 内核驱动，每个物理块一次 | 受信工蜂，每个逻辑请求至多一次 |
| 谁能读 | 仅该租约下拥有本次请求的可信执行者 | 模型调用者只能读取整份紧凑 C |
| 先决条件 | 本块接纳和标签已核实，计算结束，双 HP 读和 HP0 写全部退休，ACK 回读和中断同步结束，已完成 CPU 缓存同步及屏障，全部证据严格早于设备期限 | 每片都成功消费，坐标完整且无重复，按 K 顺序私有 INT64 归并，所有最终元素通过 INT32 范围检查，无已胜出的取消或故障 |
| 生效点 | 驱动在同一裁决中记下最后证明和期限结果，首次进入 UNREAD | 工蜂原子发布完整逻辑结果，失败或溢出时发布次数为 0 |

这两个名称只描述软件事件。驱动处理权限、物理描述符、映射、缓存、IRQ 和隔离，PL 处理单片计算与传输。逻辑请求、坐标、模型和 ONNX 信息只由运行时持有。硬件寄存器、USER/D 的 64 字节布局与 J1.2 一致，摘要变更会改变生成物中的身份校验值。

**单槽交接。** 每片预留新的单次 C 句柄和单调 generation。读取仅复制。读引用未退出不得交接。读取失败丢弃不完整副本，原 UNREAD 可重读。完整私本验证后按原键执行一次 CONSUME，或安全 DISCARD 并终止逻辑结果。若消费回执丢失，先以原租约和 C 查询。仍为 UNREAD 只重试该次消费，已消费且持有完整私本才允许归并和推进。状态不明则保留并隔离，禁止换绑、复用、重发和二次释放。驱动记账、工蜂确认交接及硬件 READY 是三个不同条件。

**取消和故障。** 在发出前取消不触发设备。门铃发出后按原操作核实，确证拒绝则停止，已接纳则按原期限排空并丢弃，无法确认则隔离。发布后取消返回 TOO_LATE。单次 WAIT 超预算只结束本次观察。设备期限到达、同刻竞争无法判序、标签或归属不明均从严隔离。旧 IRQ 不能应答新片。风险页须在关闭、解绑和重启后保持不可分配，最晚在最早分配器启动前保留。恢复需要旧 GP0 事务及副作用消除、HP0/HP2 至 DDR 全链路退休或隔离、中断和延后工作退出、缓存交还、撤销旧句柄、新 epoch、可信代号高水位及平台复核，缺证持续禁用。

**算术。** A 为 uint8，Za 为 0 至 255，B 为 int8 且零点为 0。GEMM 允许 M=1，GEMV 只允许 M=1。逻辑超界按 M、N、K 分块，每片局部重排，按相同 Za 计算。Bpanel-v1 每面板 16 列，K 不补齐。A 和 C 每物理行向上补零到 8 字节。标准 `split_all` 八片均请求 GEMM，另一个重放配置预先把四片单行尾块选为 GEMV。内部可按单行路径计算，线上 OP 保持提交者所选值。`seam` 为 GEMV 1×2433×17，两个物理块分别为 K=2432 和 1。C 的第 0 列最终为 40,778,627，禁止用 FP32 代替整数参考。

## 仍待联合决策

- 受信工蜂可用受保护服务隔离 FD 和私有地址空间。若选择内核归并，需另审交付接口。普通库封装无法在不可信共享进程内强制隔离。
- Linux 控制帧、消费记录保存期和新旧 ABI 隔离由蜂巢评审。单 B 槽须先退役并撤销旧绑定再覆盖，短写两者均无效。独立暂存槽允许封存后切换，但需要额外预算。
- 平台持久账本、启动早期保留、计时源和期限、映射、时钟、复位、GP0 上界、IRQ 路由与双 HP 隔离仍待证明。AXI-Lite 半写和 B 响应尚未返回时的复位竞争仍需裁定。详见 `open_choices`。

请按上述三个摘要回复实测入口、结果及分歧。J2 须等待双方对齐和用户验收 J1。
