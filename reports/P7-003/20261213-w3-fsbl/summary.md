# 领航者 W3-P1 FSBL 实板验证 · 2026-12-13

**纯 PS 初始化通过，两处 DDR 探针均相符，CPU0 实测停到 `FsblHandoffJtagExit` 首条指令之前（`0xe3c8`）。** 复用用户确认的同一次无卡 JTAG 冷启动，4 个独占调试会话，仅下载和启动 1 次 FSBL。完整六关尚无收据，独立矩阵作业 0 次。结果供用户评审。

主机 WUJIE14，Vivado 2025.2，领航者 Zynq-7020，1 GiB DDR3，线缆 `210512180081`，arm_dap `4ba00477`，xc7z020 `23727093`。隔离副本基线 `9f7edf3ee18b72668a83e1d4f9714c87b01b25ab`。用户明确要求直接进行 FSBL 实板验证，暂缓独立失联保护。此次为专项排查，未执行原六关脚本，未把调试首错覆盖为成功，也没有给旧入口补发通过标志。现场依据包括用户对上电、移卡、独占的确认和 [D1 记录](../20261213-w3-slcr/summary.md)。USB 接入时间和多次取样不能证明会话间持续供电或全程停驻。

## 实测

| 项目 | 现场证据 | 结论 |
|---|---|---|
| 启动与时钟 | BOOT_MODE 为 0，IO_PLL_CTRL 从 `0001a008` 变到 `00036008`，PLL_STATUS 为 `0000003f`，FPGA0_CLK_CTRL 从 `00101800` 变到 `00300600`，THR_CTRL 与 THR_CNT 均为 0 | 按参考时钟 33,333,333 Hz 和 ×54/6/3 推算 99,999,999 Hz。实际频率未测 |
| DDR | `0xf8006054=1`，APU AP0 单字读取 `0x00100000`、`0x00200000` 都是 `aa55aa55` | 与 ELF 的 `0xe188–0xe1b4` 两个写读比较相符。仅证两字，不代表 1 GiB 全空间可靠性或带宽 |
| 分支前 | EOS 报未配置，复位 `01f33f0f`，电平转换 `00000000`，A9 复位控制 `00000000`，DEVCFG_CTRL `4e00e07f`，INT_STS `a802000b` | `PCFG_DONE` 位 2 为 0。对照 [AMD 驱动定义](https://github.com/Xilinx/embeddedsw/blob/master/XilinxProcessorIPLib/drivers/devcfg/src/xdevcfg_hw.h#L159-L211)，保留原始值，未写清状态 |
| CPU0 取值和分叉 | `e34c` 时 r3 为 `f8007000`，`e350` 时 r3 为 `a802000b`，`e354` 时 CPSR 为 `4000005f`，Z=1，下一步为 `e358` | 跳过 `e3b0` 的 `ps7_post_config`。无位流、PL 放行、GP0 或矩阵提交 |
| FSBL 退出 | 重启标志从 `60400002` 回到 `00400002`，LOCKSTA 从 0 回到 1，PC 最终为 `e3c8`，SP 为 `ffff5ff0`，SCTLR 为 `08c51879` | 程序本身完成两次存储。未执行 `e3c8` 起的尾部、关闭 MMU 或转到载荷。仅报告断开前观测 |
| 控制状态 | 退出处 PL310 控制为 0，DEVCFG_STATUS 为 `40000a30`，PL330 管理器及 8 通道状态均为 0 | 仅证取样时的状态。未做 CPU1 隔离，无真实 DMA、IRQ 试验 |

11 个实测单步落点依次为 `e350 → e354 → e358 → e35c → e360 → e364 → e368 → e36c → e370 → e374 → e3c8`。详见[逐字取样、命令数与摘要](receipt.json)和[最后一次 XSDB 记录](xsdb-F4.txt)。

## 调试过程

| 会话 | 记录 | 判定 |
|---|---|---|
| [F1](xsdb-F1.txt) | 完成上电初态复核、停 CPU0、一次下载、确认 CPU0 硬件断点后运行到 `e34c`。下一条 `bplist` 返回 `Invalid context` | STOPPED。临时断点命中后客户端仍可能引用已回收的断点 ID，具体 TCF 失败子调用未证实 |
| [F2](xsdb-F2.txt) | 新会话刚枚举时两核均报 Running。仅连接、两次枚举和断开 | STOPPED。未下载或单步，枚举不能证明 CPU0 已从断点继续执行 |
| [F3](xsdb-F3.txt) | 只读取 PS 和首个 DDR 字。原始响应 `100000:   AA55AA55` 的地址省略前导零，八位地址解析器拒绝 | STOPPED。数据本身相符，未继续读第二字 |
| [F4](xsdb-F4.txt) | 绑定前序证据，核对地址数值和八位数据。等候 1 秒后在原 CPU0 直接读取 `Stopped: (Hardware Breakpoint)` 和 `pc=0000e34c`。无需再发 stop。复核页表、指令与状态后单步 | FSBL_PATH_OK。脚本起点至断开响应约 3.046 秒，包含调试交互，不能用于估算 FSBL 或矩阵性能 |

F4 独立审查计得 228 条命令，含 121 次内存读和 37 次寄存器读，无新下载或再次停核。四个会话的客户端和服务均已退出，每次结束时无 3121 残留监听。Windows 包装进程在前三次中止时也返回 0，判定必须结合首错、原始结果和断开标志。主机没有发出 `mwr`、`rwr`、`rst`、CPU1 控制或其他程序下载命令。FSBL 自身会配置 PS、MIO、PLL、DDR、PCAP 等，并覆盖两个探针字。A9 控制仅在采样时为 0，不能排除镜像的早期条件写入。参见[启动链审计](../20261213-w3-ps-guard/review.md)。

## 复核与边界

- 使用原始 `clock-only-fsbl.elf`，SHA-256 为 `a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f`。本地包 `W3-PS-BATCH-910dc8b.zip` 的 SHA-256 为 `28f42170c5ed33f4016335da6a9a2270aa44d23de1fc69a52df7bc5ddb0480a5`。原包和默认入口未改。
- F1 至 F4 启动前的本地测试分别运行 15、18、11、26 例，均为调试器替身。F1 和 F3 的台架曾缺少临时断点失效和低地址缩写的真实行为，已保留失败证据。F4 复用 F3 的原始枚举和 AP0 返回值，补充第二字与单步模拟。
- 本地离线证据包 `artifacts/local/W3-FSBL-0b0679d8/W3-FSBL-0b0679d8.zip`，SHA-256 为 `cf00f90a9fb5f69c945035afbd9d9a30a7e90cd8f43562ad61a839e718acb8d1`。只在全新目录解包，执行 `D:/Python/python.exe -I -B verify.py` 和 `D:/Python/python.exe -I -B replay.py`。报告的文本附件统一使用 LF，摘要对应包内原始字节。
- [单会话候选的 14 项回放](replay.json)覆盖 1 条正常路径和 13 项拒绝条件。取自 F1、F4 的真实调试响应，持久硬断点及删除本人所设 ID 的交接为模拟。该候选只在替身内运行，拒绝真实 XSDB，单会话尚未实板验证。`test_tamper.py` 另在内存中分别篡改第二个 DDR 字、分支落点、PCFG_DONE 载入值、启动状态及锁状态，五项均被拒绝。
- 此次止于第二个检查点，未启用独立失联保护，未做失联注入、全启动链隔离、真实时钟测量、PL 身份、双 HP 或加速测试。[HP0 #3](https://github.com/Dipl-Ing-KWY/NNA/issues/3)、[HP2 #27](https://github.com/Dipl-Ing-KWY/NNA/issues/27)、GP0 上界和音频 CDC/I/O 缺口仍在。未运行 ASR、TTS 或 CPU 基准，未改 SD、Flash 或 BOOT.BIN。
- 当前纯 PS 分支已经跳过 PL 配置窗口。继续纯 PS 流程时应先重新确认 `e3c8` 停点，再处理 CPU1 隔离、FSBL 尾部和 PS 观察。未来验证 W3 须重新从冷启动的分支位置按授权加载匹配位流，不能在当前出口直接补装。不变更介质的回退是整板断电清除易失状态，断电下恢复原启动选择和原卡。本次未断电或执行回退，未推送或合并。
