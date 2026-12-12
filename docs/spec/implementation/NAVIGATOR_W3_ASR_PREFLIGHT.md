# 领航者 W3-P1 接入 ASR 的上板前规格 v0.1

P7-003 / V06-08，离线候选，`deployable=false`。本版冻结实现与独立验证的接口。板卡操作、介质写入、内核更换、默认启用、发布及签收均不在本轮范围。沿用 [Matrix Job v1](M5_M6_M7_MATRIX_JOB_V1.md)、[W3-P1 板级规格](NAVIGATOR_W3_P1.md) 和 [W3 实现记录](../../../reports/P7-003/20261212-w3-p1/summary.md)。

## 1. 输入与恢复基线

PL 按 `9eddeb95ffa81ac9a63c14e2d0d5f3dd5a117d76`，目标为正点原子领航者 Zynq-7020、`xc7z020clg400-2`、1 GiB DDR3、ES8388。实物版本由操作人复核。位流和不含位流的 XSA 按[同一清单](../../../reports/P7-003/20261212-w3-p1/manifest.json)成对核验，另核对 DCP。XSA 提供 PS 配置与初始化依据。复用 100 MHz FSBL 前须比对初始化、HP0/HP2、时钟、复位、SD 和 UART 配置，核对 BOOT 内实际 PL 载荷、FSBL、U-Boot 与控制 DT。XSA 不作为启动分区。

| 工件 | SHA-256 |
| --- | --- |
| `navigator_w3_p1.bit` | `4ddf144542ba5bdfa251ba91586ad0b6b7e77ff9d6a78d72618bf4f1ad070a7d` |
| `w3_100mhz.xsa` | `29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d` |
| 回退 `BOOT.BIN` | `098eb883b51a82c3353b0214c771bc4fb2b2bd6bd0ab44ae3607d5449d0c9649` |
| 回退 `boot.scr` | `4c7ed60cad10872084bf727b2c9ab0eca9eab992635cf3abf67dfe7ed9cc7807` |
| 回退 `image.ub` | `d1a9094765992820d0eaff97ee9a446d337c3c1fe6087db4beb567abffbeb43b` |

PS 来源为 D 盘 `ASR-v06-audit-exec-20261211` 的 `d0ce674ac5716e1953dcd8b0632fddaa850af567`。保留 W0 原件，独立副本记录差异和 SHA-256。分段追踪的三个未提交源码以该目录 `reports/P7-003/20261211-v06-08-asr-only-audit-execution/manifest.json` 绑定。原始 W0 配对清单 `scripts/w0_asr_perf_pair.SHA256SUMS` 的文件摘要为 `3006bb40b35aef032715949a97c99082723f2dab2edadb142944cfee5e6822f1`。W3 重建独立清单，不借用 W0 接纳凭据。

最近可追溯的 SD 回退为该目录 `build/w0-native-sd-owner-off-candidate-r3/fat/`。依据 `build/sd-r3-pre-owner-off-20261211T223448933Z/` 下 `trial-write.json` 和 `owner-off-cold-receipt.json`，12 月 11 日由 MMC0 经原脚本启动 FIT，内核 `6.12.40-xilinx-g31626ef92ff1`，双核在线，有效 FDT SHA-256 为 `7a1c28dc1f4b50650d963741ad121f98f6fcd9c9078022640512b6cc6587fa22`。该次未观测 CCF/SLCR，无专属池或活跃 owner。历史三文件仅用于恢复，当前卡内容待核。后续经授权先离卡备份实际目录、三件和引导覆盖配置，差异未厘清即停。故障时断电恢复全部原名和已核实字节，校验、刷新并安全弹出，再核实原启动链。

## 2. 显式选择与身份

- 在 `scripts/build/m4_sherpa_fixed_decode.cmake` 单独选择 `ASR_ENABLE_W3_FFN3`，默认 OFF，仅 Linux，和 W0、legacy HYBRID 构建互斥。保留默认行为、CPU_ONLY 和原 W0 构建。真实入口为 `asr-sherpa-file W3_FFN3 ./model.ffn3-only-custom-op.onnx ./tokens.txt ./1.f32le`。只支持文件，拒绝 stdin 和 warm socket。按原 W0 模式先核图与 tokens，再由显式 W3 工厂打开 `/dev/asr-w3-ffn3`，经 MatrixJobBackend 和固定 Custom Op 提交。错误返回非零，无成功转录、自动探测、跨后端重试或静默回退。CPU 回退由单独的 CPU_ONLY 原图调用完成。
- M5 独立编译配置 `ASR_W3_P1_LINUX=1` 与 W0、review 互斥。沿用 built-in、单 owner、单 fd、单在途和既有 UAPI 布局，提交描述符 32 B，能力、句柄、完成分别 60、12、72 B。独立 DT compatible 为 `asr,matrix-w3-p1-v1`。无可信启动证明时关闭。原 FIT 可供 owner-off 启动观察，旧 observer 不能代替 W3 驱动。原核 `CONFIG_OF_OVERLAY=y` 不满足现有 owner 的不可变树要求，禁止绕过。验证后的同启动有效 FDT、独占资源和受控映射缺一均不得接纳作业。
- GP0 基址 `0x43c40000`，长度 `0x10000`，32 位小端。偏移 0/4/8/12 必须分别为 `0x4d4a5631`、`0xf6060003`、`0xf6064301`、1。W0 活跃入口仅认旧 BUILD/CONFIG `0xf6060002/0xf6064001`，历史只读探针保持原样。W3 独立校验，禁止混搭或接受未知值。绑定、QUERY、HAL 安装及提交、内核提交和寄存器事务均绑定所选身份。冷态 `+0x14/+0x18/+0x60` 分别为 0、0、`0x00010000`，接纳前另要求 `+0x48/+0x4c` 挂起为零。七值文件检查仅验证记录格式与值。

## 3. 数据、退休与故障

沿用 [M3 固定权重及 Bpanel-v1](../../../configs/model_preparation/matrix_job_v1_candidate.json) 的节点和数值，文件中的身份字段仅属 W0。M=32、N=192，A 为 uint8，Za 在 0～255，B 为 int8，C 为小端 int32。每个固定作业逐项比对独立参考 `sum_k ((A-Za)*B)` 的 6,144 个结果，保留输入、原始 C 与护栏证据。

| 节点 | K | A / B 字节 | 读 / 写字节 | 入口边界 |
| --- | ---: | ---: | ---: | --- |
| FFN3，2 | 640 | 20480 / 122880 | 143360 / 24576 | 固定 Linux 会话与 ASR |
| OUT，1 | 2432 | 77824 / 466944 | 544768 / 24576 | 独立 Golden，须有匹配容量、权重与所有权证明后才可板测 |

FFN3 只安装一次 B。其驱动固定槽不容纳 OUT，不接受节点 1。ASR 的 OUT 及其余节点留在 CPU。M=1、TTS、实时采播均不进入首测。

- M5 独占设备、IRQ 和内存租约。专属 `shared-dma-pool` 使用 `no-map`，禁用 CMA、默认池回退、共享、重配和用户态 mmap。核查实际 DDR 保留区、DMA 地址平移和排他性，按 8 B 对齐、用宽整数核对全跨度与 32 位末地址。HP0 读 A、部分 B 并写全部 C，HP2 只读 B，须确认两端映射到同一份 B。1 GiB 译码范围不授权分配。HP1 仍属音频。使用受控 coherent 分配和设备前、CPU 取回时的顺序屏障，禁止假定 HP 口自动维护 CPU 缓存。
- M6 独占两路 DataMover CMD/STS。两个读口成功 STS 为 `0x85`，写口为 `0x86`，分别校验 tag、KEEP、LAST 和实际字节。坏 STS 即使全局 error 为 0 也使整代失效。IRQ_F2P[2] 对应 GIC `<0 31 4>`、INTID 63，高电平独占，virq 按当次映射核实。单调非零 generation 与节点、描述符一致。DONE=2 还须零错误、双读和写响应退役、精确字节、零挂起、IRQ_SOURCE 断言。ACK 后验证 READY、源撤销、handler 同步退出及 CPU 可见，才可一次发布 C。
- 超时、异常状态、身份漂移、提交结果不明或同步失败均停止提交，隔离作业及租约，拒绝发布、复用和重试。现有 IRQ 等待上限 5 s 不覆盖阻塞的 GP0 总线事务。pending 清零、局部复位或静默均不能证明停写。发放句柄后关闭 fd 会永久隔离该会话，单作业工具和 ASR 进程须使用独立获准的 owner 生命周期，除非另行复核同 fd 的组合入口。

## 4. 独立验证与后续放行

1. **离线**。绑定双方源码、候选包与独立参考哈希。检查默认关闭、W0/W3 双向拒绝、未知及混合身份、坏图、时钟失配、错误 STS、超时、迟到 IRQ、错代、短读及不发布。分别记录 HOST、ARM 编译、RTL 和真实 Linux 执行。模拟端口不得计为物理 DMA。
2. **冷启观察**。另获授权后记录原生 SD 启动、实际选中 FIT、内核、有效 FDT、boot ID、双核在线及各 4,096 次 affinity 检查。同次读取 SLCR 和 CCF，核实未门控、PLL 锁定、6×3 分频及现有整数口径 99,999,999 Hz。另以独立时基计量 PL 频率并注明误差。确认装载、桥、复位、隔离、总线异常处置和 GP0 事务完成上界后才做只读身份，不能用用户态计时器代替总线保护。缺证停在元数据。
3. **作业与 ASR**。资源与故障门通过后先 FFN3 后 OUT，分别检查 Golden、IRQ、状态和缓存。ASR 单独使用同份 5.1530625 秒 `1.wav` 派生的 `1.f32le`，ORT 两线程，先 CPU_ONLY 原图再 W3_FFN3。两侧各八次 Decode，文本均为“重点呢想谈三个问题首先呢就是这一轮全球金融动荡的表现”。W3 一次 B、八次提交和退休、C 共 196608 B、零回退。保留原始输出、退出码与完整调用耗时。
4. **测量**。不开追踪测端到端，另开 `ASR_PROFILE_PROJECTION` 分列冷 B、A 复制/同步、描述符、提交至端口返回、终态检查、私有 C 读取、ORT 复制及完整 Custom Op。硬件单列 START 到 IRQ、ACK 与 CPU 可见时间。双 HP 按同一窗口各自的有效握手字节、停顿和实测时间报告，再算合计。现有 MMIO 读字节与停顿合并两口，缺独立端口观测时分口吞吐记 TBD。仿真周期、标称位宽和约束频率均不能证明板速或 2×。

[问题 #27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 中 HP2 异步复位至 FIFO RAM 写使能的 REQP-1839/1840 及 PDCN-1569 尚未消除。跨复位停写和跨代恢复待证。原音频 CDC-10、时钟路由例外、`aud_scl/aud_sda` 外部 I/O 延时缺口仍在，文件回放不能覆盖这些路径。保留 #3、#20、#25、#26 的相关待证项。此规格不授权上板或关闭风险。
