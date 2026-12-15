# NNA × Bienenstock N1 离线交付

**结论**　已生成并核对 0x4a340101 的新硬件与同版 Linux 离线候选。两项真实工蜂 CLI 联仿和同一租约下的两笔正常请求得到正确的 INT32 结果。保留 HOLD、生产允许表为空、设备树 disabled、deployable=false。未测试真实开发板，不作部署或验收决定。

本地隔离副本 D:/Github_Project/NNA-J4-N1，输入为 NNA-J4-G0 `874fde9ce660b23e0d4c4a342b2052b0a1e986ff`。冻结 MAI v2 2.0.0-j1.3 + E1 的 schema、manifest、Golden ZIP、E1 和 binding 摘要见 [interface.json](interface.json)。源自 `c1ca43ffdb18b22a1b57797d225c7460b0be5e5b`，schema SHA-256 `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`。保留原寄存器、默认禁止准入和 GPIO 定义。硬件协议不含模型 ID。

## 正式配对

[联合清单](paired-manifest.json) SHA-256 `4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8`。其中 12 个候选文件和 interface.json 逐项核实。硬件原件在本机 artifacts/local/J4/N1/，蜂巢原件在 D:/Github_Project/Bienenstock-J4-N1/build/n1/。模型和原来的启动介质不在本包内。

|文件|SHA-256|
|---|---|
|[硬件证明](hardware.json)|`e996c7b3d0e78f51c79fa10236ebdf17fd45575d9597dfa6a8ee9266ce17c0a3`|
|navigator_mai_j3.xsa|`d5620571fe173e056b04606d58b8893663758ff36ece39fe9356fd4d8135d2df`|
|navigator_mai_j3.bit|`e2b83cb68c0309ee98fb1f823c2c47c7b77120f5e12e3bccda1099e9f9e239f1`|
|蜂巢 review-01/n1-offline-review.zip|`ced00150d04d37793e82b69dd88e79e300a57ca6cb4e44cfb8e19dc64246db98`|
|蜂巢 review-01/linux-candidate.json|`44ffdf45c6012012df8324b96c4f47b0b690476ebe54876c1416427d1ee8291e`|
|BOOT.BIN|`5abe93d15d6dbd58fd4fc8af3fe2364610ffed31a921b45adc4380872e182e5f`|
|image.ub|`aa24f89ecd9d1d5df640e4f60c66f5bf08367b7996eb73ce12270b703c4e38dc`|
|bee_matrix2_n1.ko|`50f87fffb88f8fdf501799cce58eae069a30e921194618ab00d9aab400b3b030`|

[启动检查](boot-check.json)独立读取四个分区，逐段核对 FSBL 和 U-Boot 的 ELF 装载内容、PL 的 4,045,564 字节配置数据逐字变换和额外末字、控制 DT 及启动脚本 CRC。FSBL 来源为不含位流的 PS 预览。正式 XSA 的 HWH、初始化三件套与预览逐字节一致。正式 XSA 唯一内含的 bit 与交付 bit 全文件相同，且配置内容有别于 r03。

[Linux 核对](linux-check.json)读取 FIT 默认配置，将内核、系统 DT 和内存盘逐个核对内嵌 SHA-256 与原文件。对比已知 GE_PS，内核未变，原 87 个 DT 节点不变，只新增禁用的 /axi/matrix@43c00000。非一致 DMA，4 KiB 窗口，IRQ_F2P[2] 对应 INTID 63、SPI <0 31 4>，FCLK0 目标 100 MHz。原内存盘 1,379 个文件系统条目的模式与内容相同，计数不含 CPIO 终止记录。仅新增 .ko 和 mai2-probe。另核蜂巢 independent-pack 归档，包哈希不同，13 项文件与 linux-candidate.json 一致。Linux 端无可信硬件提供者，NO_PROOF 必须仍拒绝。静态文件匹配不证明成功启动。

## 物理结果

Vivado 2025.2，xc7z020clg400-2。板级顶层 NORMAL_N1=1，综合日志同时绑定 G0_SYNC_GUARD=1 和 0x4a340101。旧 r03 为 0x4a330003，G0 模拟专用为 0x4a340001。独立保留两套旧源码及原配对，不得将其当 N1。未放宽 10 ns 约束，未添加例外。

|阶段|WNS ns|WHS ns|
|---|---:|---:|
|综合|−0.189|+0.037|
|布局优化后|+0.099|−0.073|
|首次布线，排除|−0.157|+0.036|
|布线后 AggressiveExplore|+0.003|+0.036|
|复开选定的 DCP|+0.003|+0.036|

初始布线有 9 个建立端点违例，含描述符 CE 和读路径。最终布线共 38,655 条可布线网络，全部完成，路由错误 0。建立及保持各 50,125 个受约束端点，脉宽 12,934 个，WPWS +3.870 ns，三项失败数为 0。建立仅余 3 ps，最差为 A 行缓存到阵列 DSP 输入，任何新实现均须重查。17,075 LUT、11,800 寄存器、64 BRAM tile、196/220 DSP。最终 DRC 有 203 项 DSP 流水警告，DPIP-1 6、DPOP-1 2、DPOP-2 195。方法学报告另有 64 项 SYNTH-6。首次未过时序的警告和检查点保留，正式候选仅取 build/j3/n1/post/export/。

[布线检查](structure.json)绑定 DCP `db9322826806304c7b12f037d049baa578b1be32a925f8102046326a1c740ae7`。通过 EDIF、时钟树、授权扇入和 324 条路径各 max/min 查询复核。原始报告在 build/n1-review/n1/。仅一个 BUFGCTRL_X0Y16，12,936 个引脚负载。本次没有 r03 的串联 BUFG。HP0、HP2 和 GP0 接同一 FCLK0。外部和接地辅助复位的例外仅在各自首级，实际运行的复位时序及恢复不由此证明。

|路径组|建立 / 保持最差余量 ns|结论|
|---|---|---|
|96 个 EMIO 首级到二级|+8.870 / +0.118|每个首级只接相应二级|
|96 个二级到采样|+7.281 / +0.130|检查到全部同步触发器|
|二级授权源发起的路径|+1.111 / +0.130|每个方向查看最差 20 条。64 个方向位、8 个授权头位均能追到 isolated、online、failed 三个寄存器的扇入|
|外部复位链后 3 段|+8.879 / +0.159|首级单列|

全部 648 个查询都有对应引脚及数据延迟。其中 96 条 PS 输出到首级、32 条 PL 返回到 PS、1 条外部复位到首级在两个角都没有有限 slack。PS 输出到首级的最大数据延迟 3.526 ns，PL 返回最大 1.992 ns。不能把布线延迟或 CDC 报告当作跨域采样裕量、总线原子性、MTBF 或实际板级频率的保证。

## 计算和独立验证

[工蜂与仿真轨迹](link.md)分别记录两次真实 CLI 和同一租约的补充台架。每轮 FFN3、OUT 各 6,144 个 INT32，零差异。两次独立 CLI 从 PL 启动到 IRQ 为 48,120 和 131,275 拍。同一租约下的两笔补充请求为 48,120 和 131,274 拍，在一次 op 8 后分别完成 generation 1 和 2，第一笔私有复制与确认在第二笔提交前。授信者、PS、HP 另一端、DDR 和缓存生命周期仍由测试台模拟。两组数字不能换算成实板吞吐或应用端性能。

|独立检查|结果与范围|
|---|---|
|[源码](independent-binding.json)|基线、规格、5 个冻结输入、板级参数和版本共 30 项|
|[CLI](independent-run.json)|实际六份工蜂编译输入、两组原始 A/B/C、INT32 重算、物理 Bpanel 与 DMA、证明、IRQ、ACK、工蜂消费和确认|
|[顺序](independent-sequence.json)|同一 lease 和 epoch、两组物理输入输出、先交接再提交、无中途复位或故障注入|
|[物理和配对](independent-physical.json)|原始映射和 post 覆盖项逐文件校验，重读原生 XSA/bit、综合绑定、STA、DRC、资源及配对身份。早期复核把 post 与原运行目录混用导致 HOLD，保留原报告，修正路径、严格限定 ID 后以 r05 为准|

按项目分工，GPT-6.3 Astra Max 负责架构与规格，GPT-6.2 Sol Medium 做主管复核，两名 GPT-6 Luna High 分担实现和独立判据与执行，GPT-6.2 Sol High 审查撤权、时序风险、停错与交接语义。集成主任务负责本机 Vivado、顺序测试运行、交付与双侧文件核对。蜂巢的软件构建和独立打包由对方任务完成，本侧只读比较。

## 本地复查与复现

在 D:/Github_Project/NNA-J4-N1 下执行。统一入口使用同机的已归档运行目录、蜂巢只读目录和 D:/anaconda3/python.exe 的 zstandard。它重读物理报告和仿真原件，重新独立检查，不启动 Vivado、虚拟机或硬件。统一入口已在 build/n1-verify/bundle01 运行，11 项均通过，详见[执行清单](offline-recheck.json)。每次使用新的 --run 名称。

```powershell
D:/Python/python.exe -I -B scripts/verification/recheck_mai_n1.py --run localreview01
```

以下为本次物理构建、复开和配对环节的实际命令摘录。第一条仅适用于拥有冻结材料的全新隔离副本，原运行目录禁止覆盖。编译日期、位流头和工具输出会变化，后续重建必须产生自己的证据并重新配对。publish_mai_n1 和 pair_mai_n1 绑定本次预览与哈希，复读本轮时不传写入选项。本机 Vivado 启动会自动打开仅在进程期间存在的本机回环服务，未向其发请求或修改配置。

```powershell
D:/Python/python.exe -I -B scripts/build/package_mai_j3.py --run n1 --build --refine
D:/Python/python.exe -I -B scripts/build/package_mai_j3.py --run n1 --verify
D:/Python/python.exe -I -B scripts/build/publish_mai_n1.py --publish
D:/Python/python.exe -I -B scripts/build/run_mai_n1_review.py --review n1
D:/anaconda3/python.exe -I -B scripts/verification/audit_mai_n1.py --review build/n1-review/n1 --record
D:/Python/python.exe -I -B scripts/build/pair_mai_n1.py --linux D:/Github_Project/Bienenstock-J4-N1/build/n1/review-01/linux-candidate.json --record
```

## 首轮门槛

按[一次会话的关卡和回退](../../../docs/j4/N1_FIRST_MATRIX.md)执行审核。原 GE_PS 回退组、W3-P1、WR4.5、r03、G0 及原工作树保留。首轮应保留禁用状态直至受信平台补齐首次访问前的独立 GP0 边界，核实实际时钟、复位、双 HP 无旧事务或强隔离、真实 DMA 池与可见性提供者、GIC 和缓存交接。禁止用静态令牌、timeout、idle 或软件期望替代证明。NNA #27 与蜂巢 #6 继续跟踪，本轮不做长稳、故障注入或自动恢复。无上板、介质写入、实机服务或网络改动，无推送或合并。是否接受及后续动作均由用户决定。
