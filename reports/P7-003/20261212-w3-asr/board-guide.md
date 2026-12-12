# 领航者 W3-P1 接入 ASR 的离线上板包

**当前只交付离线候选。** 未操作板卡、SD 卡、串口、JTAG 或网络。未启用 owner，未运行物理 DMA，用户验收待定。候选内核按现状无法接纳 W3 作业。冷启动及后续每一阶段均须由操作人另行放行，任何一项不满足就停在该项，不以跳过检查的方式继续。

## 文件与信任边界

| 路径 | 用途 |
| --- | --- |
| `candidate/BOOT.BIN`、`candidate/boot.scr`、`candidate/image.ub` | 只供另行批准的原生 SD 冷启观察。仅 BOOT.BIN 有变化。 |
| `rollback/BOOT.BIN`、`rollback/boot.scr`、`rollback/image.ub` | 2026-12-11 已经 MMC0 冷启动的三件，基于当时写后读回及同次启动记录。仅限文件级恢复。 |
| `platform/navigator_w3_p1.bit`、`platform/w3_100mhz.xsa`、`platform/manifest.json` | 供主机审阅。XSA 不内含位流，不放入启动分区。原始 DCP 仍保存在本机 W3-P1-9eddeb9 交付中。 |
| `ram.tar` | 独立 Linux ARMv7 硬浮点运行目录，包含脚本、输入、参考 C 和三支执行程序。仅在获准后解至新的专用 tmpfs 目录。避免从 FAT 直接执行。 |
| `optional/asr_stock_ccf_observer.ko` | 历史原内核只读时钟观察器，未加载。先核对内核、模块版本及来源，另获授权后才可在 RAM 中使用。无自动加载动作。 |
| `host/check_w3_asr_capture.py` | 在主机上检查已归档的采集文件。只核对数据，不证明来源或授权。 |
| `evidence/`、`SHA256SUMS.txt` | 包内清单、离线记录及复现说明。包内清单不替代外部保存的包哈希。 |

目标为正点原子领航者 Zynq-7020，工程器件 `xc7z020clg400-2`，DDR3 1 GiB，ES8388。实物版本待核对。历史 SD 为 31,266,439,168 B，FAT32 分区偏移 16,384 B，序列号记录 121220160204。盘符、容量或历史串号单独都不能授权写入。未确认现在插入的卡或当前内容。

## 分阶段放行与回滚

1. **离线复核**。先将交付归档和外部 SHA-256 对照。解包后从包根运行 `python -B host/verify_bundle.py`。确认候选 BOOT 为 `dcb10cbfc5fa4381d521ef0056bb858cc4cf0d1e6ce1be7344855636693a0e5d`。确认原生 SD 开机模式、实物板型、恢复通道和断电条件。卡片操作未获许可时在此结束。
2. **保留原卡**。后续获准后，优先使用可回退的独立试验卡。先离卡备份实际目录、三件、分区信息和可被引导程序选中的其他配置，例如 uEnv、extlinux、替代 FIT。核对原名、长度、摘要与隐藏入口。实际三件与 rollback 任一不同就暂停并以实际备份为先，不能覆盖未知版本。只允许在已核实的同一启动布局中替换候选 BOOT，另两件应与回退逐字节相同。写后读回复核全部三件、刷新、安全弹出，断电换卡。XSA、独立 bit、ram.tar 和 ko 都不作为 FAT 启动文件。
3. **先冷启观察**。记录新 boot ID 及完整引导日志，确认 BootROM → 原 100 MHz FSBL → W3 PL → U-Boot `2025.01-g5e0d8abc7e09-dirty` → MMC0 原 boot.scr → 0x10000000 的 image.ub，配置 `conf-system-top.dtb`，内核装入和入口 0x00200000。核对 FIT 各分量摘要、Linux `6.12.40-xilinx-g31626ef92ff1`、最终有效 FDT 和内存排除区。历史有效 FDT 摘要 `7a1c28dc1f4b50650d963741ad121f98f6fcd9c9078022640512b6cc6587fa22` 仅作差异对照，U-Boot 可修改 FDT，不能以 FIT 内的静态 DT 代替运行时树。任何异常停止。
4. **双核与时钟**。经批准把 ram.tar 解至独占、可执行、容量充足的 tmpfs，在解出的 ram 目录运行 `sh ./run-w3-asr.sh --observe-only`。仅采集 CPU、内核和内存元数据，每核 4,096 次亲和性核对。检查 /proc/iomem 是否被遮掩，核实任意保留、CMA、initrd、FDT、音频租约及地址转换。另行核准时钟观察。须在同一次启动保留 CCF cell 15 和 SLCR 的完整两条记录，IO PLL ×54、锁定、无旁路、FCLK0 /6 /3、未门控，CCF 整数语义为 99,999,999 Hz。独立时基、计数窗口和不确定度需单列。仅当 observe/complete 记录的 boot ID 一致且亲和性样本完整时，脚本才接受 CPU 操作。当前包没有频率计，现阶段没有实际 PL 频率读数。
5. **只读身份**。必须先证明 PL 已配置、时钟/复位/隔离正确、GP0 桥有效、有事务完成上界和异常处置能力。缺一项就停在元数据阶段。不得使用无界的 /dev/mem 或用用户态超时代替总线保护。仅由另经批准的受控读口按下表采样。不写 CTRL，不清中断。任何错值均停止。当前 FIT 只有旧 observer 节点且没有 W3 受控读口或 owner。不可用旧驱动探测 W3。
6. **CPU 文件基准**。独立 CPU 检查可在元数据通过、运行环境获准后执行 `sh ./run-w3-asr.sh --cpu-only`。检查文件识别结果，留存 cpu 目录。该步骤不需要硬件设备。
7. **活跃作业另行放行**。需要经过评审的独立 W3 启动证明、稳定不可变的有效树、唯一的 `asr,matrix-w3-p1-v1` 节点、独占 `shared-dma-pool` 和 `no-map`，同一 B 物理页在两口全跨度映射一致，M5 固定池分配与同步、GP0 完成上界、独占电平 IRQ 以及故障隔离证据。现有内核配置 `CONFIG_OF_OVERLAY=y`，现有 owner 拒绝这种配置。未提供授权池地址或可信证明头。不得通过改开关、绕过 ID、应用 overlay、替换模块、默认 CMA 或内存直映绕过。**本包在此受阻**。若后续内核或启动链变化，必须更新及重新验证整包和脚本版本检查。
8. **故障与回退**。出现 STS、卡死、超时、错误 IRQ、数值差异、守卫变化或跨代响应时停止提交，不发布未验证的 C，不在同一会话重试或释放所有权。保留日志、错误状态和在途信息。局部复位、进程退出或挂起计数归零均不足以证明停写。经授权完整断电，优先恢复原卡。若恢复文件，按备份恢复全部原名和原内容，复核三个 SHA-256 与原有替代配置，刷新、安全弹出。冷启核查原引导链、双核和 CPU 对照。回退包也未启用矩阵驱动。

| GP0 地址 | 期望 32 位小端值 |
| --- | --- |
| 0x43c40000 / 04 / 08 / 0c | 0x4d4a5631 / 0xf6060003 / 0xf6064301 / 0x00000001 |
| 0x43c40014 / 18 | STATUS=0，ERROR=0 |
| 0x43c40048 / 4c | 两个 pending 均为 0 |
| 0x43c40060 | IRQ_SOURCE=0x00010000，终态断言时 0x00010001 |

## 活跃作业的后续顺序

当前 run-w3-asr.sh 固定拒绝 single、pair 和 trace 的三个操作选项，即使设备节点存在也会拒绝。下表命令是未来活跃包的接口约定，当前仅可用于冷启观察与 CPU 文件基准。每次动作需新建获准的 owner 生命周期及新的 RAM 目录，重新做同次启动观察。发放句柄后关闭 fd 会永久隔离该会话。重新解包或删除标记不会重置 owner。一次验证计划可复用同一批文件和对照，不能在当前保护逻辑下把多次硬件进程当成一次可连续复用的启动。

| 次序 | 入口与判据 |
| --- | --- |
| 1 | 首先核验两路 MM2S 的 0x85、S2MM 的 0x86、tag、KEEP、LAST 及字节。坏 STS 即使全局 error 为 0 也必须隔离。核对超时、晚到 IRQ、错代和 ACK 后撤销。IRQ_F2P[2] 对应 GIC <0 31 4>，INTID 63，核对当次 virq。5 秒 IRQ 等待上限不能约束 GP0 事务。 |
| 2 | 在独立 FFN3 生命周期运行 `sh ./run-w3-asr.sh --one-approved-ffn3`。核对 `single/FFN3.c.i32le` 的 6,144 个值并保存两侧护栏。Za=1。 |
| 3 | OUT 必须另行具备能容纳 A=77,824 B、B=466,944 B 和 C=24,576 B 的独占执行器。当前固定 FFN3 owner 拒绝 OUT。仅交付 `golden/OUT.*` 与离线比较器，Za=114。不得向 FFN3 槽写 OUT。 |
| 4 | 在独立 ASR 生命周期运行 `sh ./run-w3-asr.sh --approved-pair`，先 CPU_ONLY 原图，再显式 W3_FFN3 定点 FFN3 图。两边均用相同的 1.f32le，16 kHz、82,449 样本、ORT 两线程。文本均须为“重点呢想谈三个问题首先呢就是这一轮全球金融动荡的表现”，Decode 各八次，W3 的 B 加载一次、八次提交与中断退休、C 共 196,608 B。失败保持非零；回退是另外一次 CPU_ONLY 调用。 |
| 5 | 另一个已批准生命周期用 `--approved-trace-pair`。分列 B 首装、A 同步复制、描述符、提交到终态、终态校验、私有 C 读取和 ORT 复制。计时窗口有嵌套，不相加。应用完整耗时取启动前到退出后的 /proc/uptime，精度 10 ms。单次配对只做功能与趋势检查。不包括 TTS、实麦采播和 M=1 GEMV。 |

## 采集与离线判读

从解包根目录执行 `python -B host/check_w3_asr_capture.py <cold|FFN3|OUT|pair> <采集目录>`，脚本只读文件。异常退出即拒绝。单纯字节匹配不能证明 DMA 完成。所有原始日志须独立保存来源与时间，记录同一 boot ID，不得用合成用例替换。

- cold 输入为 observe 目录。在独立授权后追加 `clock.log`、`frequency.log`、`boot.log`、`registers.txt`，每行 `0xAAAAAAAA 0xVVVVVVVV`，共九个不同白名单地址。另附 `capture.json`，含 boot_id、effective_fdt_sha256、boot_sha256、fit_sha256、source 的 MMC0 值、measured_hz、uncertainty_hz、independent_timebase 和按四个文件名建立的 sha256 字典。未提供该记录时只报告元数据。读数来源、误差是否可接受及启动链真实性由独立人员核实。
- FFN3 或 OUT 输入为同名 `<节点>.c.i32le`。可选 `telemetry.json` 绑定 boot_id、node、c_sha256、generation、completed_generation、status、error、rd_pending、wr_pending、rd_bytes、wr_bytes、irq_source、irq_source_after_ack、irq_quiesced、cpu_acquired、guards_intact、sts_verified、timed_out 和同一时基的 start_ns、irq_ns、ack_ns、cpu_visible_ns。核对 START 至 IRQ 窗口、ACK 和 CPU 可见，不把用户态 ioctl 耗时当成硬件窗口。
- HP0/HP2 双口的真实吞吐需要独立的同步握手记录。可在 telemetry.json 增加 handshakes，字段为 window 固定值 START_to_IRQ、handshakes.log 的 sha256、hp0_read_bytes、hp2_read_bytes、hp0_write_bytes、hp0_stall_cycles、hp2_stall_cycles。FFN3 预计两口分别读 76,800 / 66,560 B，OUT 预计 291,840 / 252,928 B，均在 HP0 写 24,576 B。只统计有效握手字节，十进制 MB/s 等于字节数 × 1,000 / 窗口纳秒数。读口合计可用作业退役字节与同窗实测时间计算。W3-P1 的计数器只给合计值，缺少独立端口探测时分口结果保留空值，不能将预计拆分冒充实测。
- pair 输入为脚本的 pair 或 trace 目录。对照真实文本、退出码、线程数、作业计数及窗口。标称频率、DDR 口宽、仿真与 HOST 用时均无法证明板级加速比。

## 仍未解决的硬件风险

[HP2 风险 #27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 中异步复位至 FIFO RAM 写使能的 REQP-1839/1840 和 PDCN-1569 尚未解决。跨复位停写和跨代恢复未验证。HP0 另见 [#3](https://github.com/Dipl-Ing-KWY/NNA/issues/3)。保留相关 #20、#25、#26 待核项。音频两条 CDC-10、时钟路由例外、aud_scl / aud_sda 外部时序缺口仍在。文件回放不能覆盖这些路径。任何活跃测试前应先裁定影响及隔离方案。
