# W3-P1 接入 ASR v0.6 的离线交接

**已备好可回退的冷启观察候选与 CPU 文件基准。现用内核无法接纳 W3 硬件作业。** W3 文件入口、FFN3 单作业及 M5 源码已准备。未操作板卡、串口、JTAG、SD/Flash 或 VM，没有修改原树、蜂巢、内核或远端。未作用户验收。任务于 2026-12-12 开始，12 月 13 日完成离线核验。

[逐项放行与回滚](board-guide.md) · [复现步骤](reproduce.md) · [冻结规格](../../../docs/spec/implementation/NAVIGATOR_W3_ASR_PREFLIGHT.md) · [文件与源码 SHA-256](snapshot.json)

| 阶段 | 已有证据 | 仍需满足 |
| --- | --- | --- |
| 启动文件 | [候选和回退](sd-receipt.json)、[RAM 清单](RAM.SHA256SUMS)、[ARM 依赖](arm-audit.json) | 实物板型、当前卡内容、完整备份与另行授权 |
| 冷启与 CPU | 原内核、控制 DT、U-Boot、脚本和 FIT 保留。ARM 硬浮点 ELF 解释器、库及版本依赖已核对 | 新 boot ID、双核、真实启动选择、有效 FDT、CCF/SLCR 及独立时基、ARM 运行 |
| 只读身份 | 支持离线核对九个白名单寄存器，包括两个 pending | 可信 GP0 受控读口、复位/隔离及总线故障上界。没有这些条件时只采元数据 |
| 矩阵作业 | 显式 W3 用户态、受控 M5 profile 源码、FFN3 单作业和两组 golden | 无可用 W3 owner、独立启动证明或 DT 独占池。不可变树要求与现有 CONFIG_OF_OVERLAY=y 冲突。OUT 另需容量与所有权证明 |
| 实际性能 | 已交付相同录音配对、分段跟踪与同窗握手统计入口 | 板上 IRQ、真实端到端时延、分口吞吐及频率均未测。无板级加速比结论 |

## 入口与验证

默认构建不含 W3 设备路径。单独构建的 W3 程序可显式选择 CPU_ONLY 或 W3_FFN3。W0 保留为独立构建，不能接纳 W3。驱动缺失、错图、错身份、时钟不符或失败退休都不能产生成功转录。单独调用 CPU_ONLY 原图可回退。当前交付脚本硬拒绝全部主动硬件选项，只允许元数据和独立 CPU 基准。

- [真实文件入口](host-entry.json)使用 Windows 主机、sherpa、ORT 1.24.4、模型、HAL 与 FD 传输代码，在系统调用边界注入整数参考。15 个主流程场景通过，另有 4 个单作业场景和一对短音频对照。原始 1.wav 归一为 82,449 个 float32 样本。两路都识别为“重点呢想谈三个问题首先呢就是这一轮全球金融动荡的表现”。两线程、Decode 8 次，W3 替身只装载一次 B，8 次退休、196,608 B 输出。8 组 A、Za、C 与此前独立音频记录逐项一致。截短至 40,960 个样本时双方 4 次 Decode，98,304 B。
- [整数参考](reference.json)使用真实矩阵输入，独立按 INT64 累加、检查范围再转小端 INT32，FFN3 和 OUT 各 6,144 个结果与历史 RTL 回归摘要一致。独立 FD 测试另核 Za=1、7，音频替身逐作业读取描述符零点。
- W0 的[提交核心](legacy/core.txt)含 27 项事务失败及消费失败，[固定池](legacy/backing.txt)含 13 项拒绝，[寄存器](legacy/registers.txt)含 15 项拒绝，[会话](legacy/linux-session.txt)含 28 项检查，[原端口](legacy/port.txt)复测通过。保留 W0 默认与双版本 RTL 精确身份，新增 CPU acquire 后时钟和身份漂移故障。
- [W3 独立判据与执行](independent/manifest.json)涵盖双向排斥、未知和混合身份、八项能力、时钟、错误终态、挂起、错代、超时、短读写、IRQ、屏障和不重试。以生产寄存器 C 代码验证 IRQ 唤醒先检查时钟、ACK 后漂移不发布。M5 只做 HOST 纯函数、回调、Kbuild 拒绝与源码审查，未构建或加载 W3 内核。
- 三支 ARMv7 ELF 及三个配套库与 FIT 的四个系统库做静态依赖核对。工作包内无 TTS。独立复核了启动候选与回退、模板和运行目录。脚本语法、空参、未知选项及三条活跃命令拒绝均通过。[36 项采集故障负例](capture-tests.json)为合成输入。

## 工程与证据边界

使用 9eddeb9 的位流和配套 XSA。两份 PS7 初始化 C 的 SHA-256 同为 `de789ae3b9cdbb49b4f01c5ae413517699a8925f4a757837a6e6d8919d414c48`。Bootgen 输出与回退逐字节比较，只有 PL 分区及镜像头中偏移 2386 的位流文件名字符改变。XSA 不包含 bit。没有重新综合或改变 PL。FSBL 和 100 MHz 约束只说明配置。

独立引入 [PS 快照](ps-source-import.json)的六个文件，来源为 d0ce674 以及已记录的 ASR-only 计数修改。没有合入其他分支。只读核对 Bienenstock 6baeb31 的架构文档中 Matrix Job v1 接口，维持 M5 持有租约、M6 控制 mover 和单作业在途的分工。

首轮只处理固定 M=32。FFN3 单作业能走显式 W3 入口，OUT 只交付离线向量与核对工具，ASR 中其余节点在 CPU。高风险复核发现的双 HP 同址证明、GP0 固定窗口、IRQ 后顺序、最终发布前复核、通用文件长度、PT_INTERP 和观察完成标记均已补齐软件检查。实物证据未补齐。现阶段仍无板级 STS 可观测性或逐口性能记录。[#27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 异步 FIFO 复位和音频 CDC-10、时钟路由及 I/O 约束缺口未修复。
