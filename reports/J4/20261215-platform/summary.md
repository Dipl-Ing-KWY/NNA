# NNA J4 N2 离线矩阵联调

**结论为 HOLD。** 离线正常通路已有可复核结果。板级操作仍停在[一次会话第 0 项](../../../docs/j4/N2_FIRST_SESSION.md)。无设备访问、部署、实机时延、实际频率或 ASR 结果。保留双核 CPU/SSH 及 W3-P1、WR4.5、G0、r03、N1。用户决定是否接受及何时进入下一步。

## 绑定和入口

- 根目录 `D:/Github_Project/NNA-J4-N2` 为本地独立副本，基线 `514ffa3d3efc90121ead6d4def7b9abe111d1fcc`。N1 另存，原工作树未写入。MAI v2 2.0.0-j1.3 + E1 的 schema、ZIP、manifest、E1 和 binding 均按原摘要复读。模型名称只在用例元数据中出现。
- [硬件视图](hardware-contract.json) `5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188`。沿用[原配对](../20261215-normal/paired-manifest.json) `4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8`，候选 ID `0x4a340101`。原件 `D:/Github_Project/NNA-J4-N1/artifacts/local/J4/N1/navigator_mai_j3.bit` SHA-256 `e2b83cb68c0309ee98fb1f823c2c47c7b77120f5e12e3bccda1099e9f9e239f1`，同目录 `navigator_mai_j3.xsa` 为 `d5620571fe173e056b04606d58b8893663758ff36ece39fe9356fd4d8135d2df`。[独立检查](n2-freeze-binding.json)比对唯一内嵌位流。硬件接口与 RTL 无变更，本轮无新综合、布线或位流。
- [离线会话清单](session-manifest.json) `9da748b408a8586f666dc16b2798f380e9157b26eb2a8b6eacbb3fba9affe870` 核对蜂巢 `D:/Github_Project/Bienenstock-J4-N2/reports/J4/20261215-platform/paired-replays.json` 和 `wire-r2.json`。蜂巢的 `session-crosscheck.json` 为 `fd7779b44887965a9d56d93a60008b278bb80679d0082741ac788918592a3cb3`，同一清单和三份独立报告，双方均未放行设备。四个参与编译或绑定的蜂巢文件逐字节核对。N1 已配对的 13 项 Linux 文件和 GE_PS 三个回退文件原样存在。这里没有为改变后的 Linux 模块或镜像作启动配对。

## 运行及边界

1. [公开 API 独立验证](n2-independent-matrix.json)。在一个会话执行 `mai2_open(SIM) → prepare_b → mai2_execute → release_b`，运行原工蜂分块、Bpanel 打包、受信适配器与确认。测试外壳只把适配器关闭时机延至第六片。原始 [worker 日志](../../../build/j2-verify/n2-matrix02/driver.log) 和 [XSim](../../../build/j2-verify/n2-matrix02/xsim-console.log) 覆盖 epoch 1、generation 1–6。连续五单共 12,611 个 INT32 逐元素吻合，逐片确认六次，发布五次。先前 matrix01 在第一片之前因测试程序把输出元素数传成字节数而停，保留[失败记录](../../../build/j2-verify/n2-matrix01/driver.log)。已按元素数修正，拆 K 两个分片各自打包。
2. [线级独立验证](n2-independent-wire.json)。蜂巢 `n2_wire.c` 原件 `88777d9d6fc8750107dec4058f6d69ce425d70a61906f2b8147731947f1c7d1e` 通过 ARM Linux 用户态语法检查和本机带警告即错的编译，宿主 ESTALE 来自 ARM 头。真实 C 回调与 N1 plane RTL 交互，输入来自第一项的六片，未将输出装入模型。epoch `0x100000001`，floor `0xfffffffd`，generation `0xfffffffe…0x100000003`。共 1,336 次交互，1,046 次读、137 次写，126 次 EMIO 准备/翻转，余 27 次为测试台同步。六个开始、六次 IRQ 上升沿、六次唯一 ACK。每片按完整键双读 T，核对状态、掩码、精确字节、发出和退休计数。每片 C 连同尾部填充与第一项相同。
3. 边界问题由正常递增作业触发。旧蜂巢 C `b32d87c5…` 将 ACK 后 HWM 截为 32 位。[修前](../../../build/j2-verify/n2-wire01/wire.log)与[修后](../../../build/j2-verify/n2-wire02/wire.log)均在第三片 TX 692 写 ACK，TX 693–701 回读 STATE=READY，IRQ/T_VALID/CONTROL_RC/DIRTY 均为 0，HWM 上下字为 1 和 0。修前 C 拒绝，测试台随后因对端停止而超时。修后用 64 位比较并完成后续三片。原来编写为负向验证的错代 ACK 探针仍存在于封存 N1 台架，此前将该台架概括为“无故障注入”不准确。N2 生成副本只发送本代正确 ACK，未改 N1。
4. [同一代号的联合独验](n2-independent-joint.json)。另启全新会话，同时运行一个公开 API 工蜂、一个蜂巢 C 寄存器调用进程与一个 N1 plane RTL 实例。epoch=1，六次 generation=1…6。启动前没有预置命令、T 或 C。运行时每片由工蜂关闭输入文件后给出标记，寄存器 C 层实际写入描述符。以有效期内读取的 T 作为 17 字段回执的前 13 项，ACK 后再次核对 epoch、状态、IRQ、CONTROL_RC 与 HWM，再发布完成标记。确认交接后才允许下一片。共 1,384 次测试台交互，PL 启动、IRQ、ACK、工蜂确认各六次。前两项的历史输出仅在计算完成后参加对照。[执行记录](joint-result.json)与[输入绑定](joint-inputs.json)独立于已回传的会话清单，未替换原清单。

公开 API 和联合入口使用原工蜂的外部驱动适配器路径，不编入 CPU 代算分支。每一片都能对应到 RTL 新写的 C、独立参考、真实回调日志和确认记录。测试输出中的 fallback=0 由限定后端的测试程序记录，依据还包括所有提交、完成与逐元素结果一致。实板回退计数未观测。测试台的外部可见性事件来自模拟 RAM 的逐拍写入、区间覆盖和在途检查。实际 N1 板级顶层无法提供这组观测。工蜂适配器中的缓存与中断状态仍属模型。联合测试覆盖到 RTL 的 AXI-Lite 和 HP 端口，未执行 PS7、真实 GIC、Linux 内核、ARM 缓存或受信平台代码。

## 按片核对

下表字节为每个物理请求的有效总线跨度，含行尾和面板填充。后三列为 matrix02 的 RTL 起算点到相应事件的拍数，来自同一套固定的仿真响应模型。寄存器进程模式还含文件交换等待，不能换算成应用时延。

|序号及用例|M × K × N|Za|HP0 读字节|HP2 读字节|C 写字节|VIS_REQ|IRQ|ACK|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|1 FFN3|32 × 640 × 192|1|81920|61440|24576|47990|48120|48343|
|2 OUT|32 × 2432 × 192|76|311296|233472|24576|131149|131279|131502|
|3 m17|17 × 33 × 17|1|1192|544|1224|1617|1747|1970|
|4 one_mv|1 × 9 × 17|113|16|288|72|181|311|534|
|5 seam 首片|1 × 2432 × 17|131|41344|38912|72|16688|16818|17041|
|6 seam 尾片|1 × 1 × 17|131|8|32|72|125|255|478|

HP0 读含 A 和奇数 B 条带，HP2 读偶数 B 条带。合计 HP0 读 435,776 字节，HP2 读 334,688 字节，写回 50,592 字节。两个读通道分别为 681 和 821 条搬运命令，写为 6,324 条单拍事务，均等量退休。读命令可能再拆为多个 AXI3 burst。

FFN3 和 OUT 是同一录音在主机原图首个编码步的捕获。其余输入为冻结 Golden。m17、one_mv、seam 的四个物理片分别核对 A、Bpanel、C 的原始 Golden，共 12 份文件。seam 两个部分和独立比对，私有 INT64 归并后第 0、15、16 列为 40,778,627、−1,280、892。最后一片只执行 K=1，不以浮点近似。

## 首轮必须保留的边界

| 项目 | 可复核的离线事实 | 实机前仍缺 |
|---|---|---|
| 版本与时钟 | [N1 原时序与路径审计](../20261215-normal/summary.md) 在 100 MHz 约束下 WNS +0.003 ns、WHS +0.036 ns、WPWS +3.870 ns。96 条 EMIO 输入首级、32 条回传和 1 条外部复位首级无有限裕量。复用同一 XSA，无调整约束 | 新 Linux 组的完整启动配对、实测 FCLK0、复位与独立监测 |
| 首次访问与停止 | 0x43c00000，4 KiB，LE32。转换器和两个 HP 共用 FCLK0。本地 16 拍仅针对已到 Lite 侧的特定不完整写或应答背压 | 首次 ID 读之前就要有独立的 GP0 全链上界、迟到应答封锁、外部停止能力。不能靠同钟超时器覆盖停钟 |
| HP0/HP2 与可见性 | 两端口 AXI3 64 位，512 字节条带。XSA 中两个端口的八个 HP 队列计数输出未连接。EMIO 能发送 op9，硬件比对请求和键。vis_base/bytes/epoch/gen 及逐拍观察量未上送 | 证明双 HP 启动无遗留请求，专用 DMA 池、共享映射、跨重启账本和不确定时隔离。可信提供者须在 op9 前独立证实匹配的写回可见性，不由本地 B、T、idle 或软件超时推导 |
| 交付与回退 | 观察到 IRQ 高电平与带键 ACK 后清除。目标 IRQ_F2P[2]、GIC 63、DT 0/31/4。完整 T 不包含预先完成的 ACK 回执 | 必须核实真实 GIC 屏蔽、屏障、清排、同步、CPU 可读与最终确认竞态，不能把预期键当已观察 ACK。失败则停止新作业、隔离保留风险页和首错，禁止自动重试或回收 |

Linux 工作快照初期发现先发布句柄再查重、用紧密长度代替 DMA 跨度，以及设备已经拥有 B 后仍查填充。已在对方后续源码看到相应改动，仅作代码核对，未在内核执行。全域长度计算覆盖 77,824 个 A 行形状和 6,144 个 C 行形状。其中 895 和 34 个在按行补齐后多占一个 4 KiB 页。例如 M=31 K=132 的 A 为 4092→4216 字节，M=9 N=113 的 C 为 4068→4104 字节。此处是算术枚举，五个逻辑用例才是实际 XSim 覆盖。

未证实退休时禁止复位后复用风险页，未证实可见性时不发 op9。若采用外部硬件见证，应先独立证明 N1 上的访问保护、双 HP 退休和同一输出区间的有序可见性。若需修改 PL，必须新 build ID、重新综合布线及重新配对。NNA #27 及蜂巢 #6 保留。没有主动故障注入、长稳或自动恢复。本次不操作板卡、介质、虚拟机、服务或网络，不推送合并，不替用户验收。真实矩阵逐项通过后再审核短段真实 ASR，无端到端加速声明。

截至蜂巢 Linux `2af939d8…` 与交易层 `62fd38a0…` 的只读核对，成功执行返回正的 read_bytes，但外层只在 rc=0 时清 active。此处需要由同版 Linux 路径实证第二片能够在确认、释放或合法复用后继续。已在[同机交接单](../../N2/HANDOFF.md)注明快照与最小核查点。后续源码变化不追溯修改本次证据。

本轮新增的[联合入口](../../../scripts/verification/run_mai_n2_joint.py)与先前双侧清单分开绑定。联合运行结果 `dbfd3edef11d058066da8039d8a4d840f19bbe7ed5b2e90a5d21b100242fe46e`，真实编译输入记录 `829bc5ed89ff22b0dd49d40919e91d1c5fc6189560c13a9b1c4a0d79e5cb45ca`，独验结果 `bd73f618d797c570353221135cdcc5aba9cbbb34359c5a4208224ace3196c0ad`。原始[工蜂](../../../build/j2-verify/n2-joint01/plane/worker.log)、[寄存器](../../../build/j2-verify/n2-joint01/plane/wire.log)、[仿真](../../../build/j2-verify/n2-joint01/plane/xsim-console.log)三份日志均在隔离副本。

## 复核命令

在 D 盘独立根目录用 PowerShell 和原 Vivado 2025.2 环境。前两条为现有交接清单核对。其余复核直接读取保存的运行目录。生成独立报告需选新路径以区分当前 Git 快照。

```powershell
D:/Python/python.exe -I -B scripts/verification/describe_mai_n2.py
D:/Python/python.exe -I -B scripts/verification/review_mai_n2.py
D:/Python/python.exe -I -B tests/mai_j4_n2/check_n2_freeze.py --output build/n2-verify/replay-freeze.json
D:/Python/python.exe -I -B tests/mai_j4_n2/review_n2_matrix.py --run-root build/j2-verify/n2-matrix02 --output build/n2-verify/replay-matrix.json
D:/Python/python.exe -I -B tests/mai_j4_n2/review_n2_wire.py --run-root build/j2-verify/n2-wire02 --matrix build/j2-verify/n2-matrix02 --output build/n2-verify/replay-wire.json
D:/Python/python.exe -I -B tests/mai_j4_n2/review_n2_joint.py --run-root build/j2-verify/n2-joint01 --output build/n2-verify/replay-joint.json
```

实际运行的三个仿真入口如下。每次新执行必须改用未使用的目录，第二条的 `--matrix` 指向第一条新生成的目录。第三条只在计算完成后读取已核验结果作对照，不会用历史值填充当前输出。输入来自同机只读的 `Bienenstock-J4-N2` 和 `Bienenstock-J2-Link`，需要 D 盘的冻结 Golden、N1 工件、既定工具链及运行环境。工作目录中的完整编译/展开命令分别见 inputs.json。不同运行的仿真文件交换时长和主机编译产物摘要可能变化。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_n2_matrix.py --out build/j2-verify/n2-matrix02
D:/Python/python.exe -I -B scripts/verification/run_mai_n2_wire.py --out build/j2-verify/n2-wire02 --matrix build/j2-verify/n2-matrix02
D:/Python/python.exe -I -B scripts/verification/run_mai_n2_joint.py --out build/j2-verify/n2-joint01
```

## 蜂巢联合回执

蜂巢同机只读回执 `D:/Github_Project/Bienenstock-J4-N2/reports/J4/20261215-platform/joint-crosscheck.json` 的 SHA-256 为 `d59605f903ba963fb0f81e5917ce4b9ff463bf8d92fcf3b069173d6863bce827`。已逐一核对会话、联合输入、结果、独立报告、工蜂入口输入与 wire C 的摘要。回执确认同一 epoch 下六代模拟交接和 12,611 个元素，实板字段均为空。

## 分工

GPT-6.3 Astra Max 负责架构与规格评审，GPT-6.2 Sol Medium 做主管核对和联合路径复审。两名 GPT-6 Luna High 分别负责公开 API 台架与联合 I/O 实现、独立参考和四项冷读验证。GPT-6.2 Sol High 审查 GP0、EMIO、HP2、ACK 与 Linux 交接风险。主任务完成硬件视图、寄存器 C 与 RTL 连接、联合入口编排、实际 XSim 执行和双方证据绑定。蜂巢代码由对方任务维护。本次均为工程评审材料。
