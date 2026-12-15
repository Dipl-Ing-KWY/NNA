# N1 正常矩阵联仿

本轮范围为 NNA-J4-G0 `874fde9ce660b23e0d4c4a342b2052b0a1e986ff` 后的 N1 候选。内存与平台证明端由仿真台驱动。两次独立启动，各提交一片，均从 epoch 1、generation 1 开始。本表只统计分次执行的 CLI。另见文末同一模拟租约下的两笔请求。未做故障注入、长稳或自动恢复。保持硬件和生产入口禁用。

## 重放

在 D:/Github_Project/NNA-J4-N1 下运行，输出目录每次使用新名称。第一条命令写入本候选，第二条只读。首次运行目录为 build/j2-verify/n1-link01。[输入锁](worker-inputs.json)固化了同机工蜂、生成头文件、驱动适配器及两个原始捕获。Bienenstock-J4-N1 的 MAI 工作线程用其实际六个 C 源文件构建，调用 `--backend sim run gemm`。比较组使用同样的六个源文件，单独以 `MAI2_DRIVER_CPU_MOCK` 编译，在蜂巢模拟计算及退休。两次编译产生不同程序。Linux 的 mai2_n1 内核模块未链接进上述两种主机程序。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --board-plane --normal-n1 --bee D:/Github_Project/Bienenstock-J4-N1 --link D:/Github_Project/Bienenstock-J2-Link --out build/j2-verify/n1-link02 --cases ffn3 out
D:/Python/python.exe -I -B scripts/verification/compare_mai_n1.py --run build/j2-verify/n1-link01
```

第一个命令用于新的仿真。第二个命令复核存档的 link01 及对方独立记录，哈希绑定原始执行，包括日志时间和工作目录。新跑结果需另留新证据，不覆盖本轮记录。

## 逐元素和握手结果

|观测量|FFN3|OUT|
|---|---:|---:|
|M × K × N，Za|32 × 640 × 192，1|32 × 2432 × 192，76|
|INT32 相符个数|6,144 / 6,144|6,144 / 6,144|
|HP0 读 A + 奇 B，字节|81,920|311,296|
|HP2 读偶 B，字节|61,440|233,472|
|HP0 写 C，字节|24,576|24,576|
|AR 握手 HP0 / HP2|640 / 510|2,432 / 1,938|
|八字节 R 拍 HP0 / HP2|10,240 / 7,680|38,912 / 29,184|
|AW / W / B 握手|3,072 / 3,072 / 3,072|3,072 / 3,072 / 3,072|
|第一次 AR / 最后一次 R|5 / 43,133|5 / 126,617|
|第一次 AW / 最后一次 B|10,124 / 47,988|38,369 / 131,143|
|计算结束 / 请求可见性证明|47,982 / 47,990|131,137 / 131,145|
|IRQ / ACK / 观察结束|48,120 / 48,388 / 48,410|131,275 / 131,543 / 131,565|
|内部 cycles / wait_vis|48,118 / 129|131,273 / 129|
|R0 / R2 反压周期|10,339 / 17,697|1,799 / 30,059|
|工蜂消费 / 确认 / 发布|1 / 1 / 1|1 / 1 / 1|

周期以 PL 接收启动的边沿为相对零点。不同通道、计算与输出重叠，反压周期不能相加。门铃准备、ACK 后 CPU 同步、整机调用与业务耗时均不能从这些计数推得。终态 T 的发出/退休单位与仿真线上的 AR 握手单位不同，不能混用。两例 T 的 error=0、proof=0x3f；可见性请求在最后 R、最后 B 和计算结束之后，模拟提供者回传 op 9 后才观察到 IRQ，按键 ACK 后电平为低。程序检查带填充的物理 A、Bpanel-v1、C 与原始整数算术，核对输出文件和各自的消费确认。

[交叉核对记录](cross-check.json)将蜂巢独立模拟、J2-Link 的原始 A/B/C 和 N1 板级 plane 的 XSim 输出绑定在一起。XSim 正常路径读取到 BUILD_ID=0x4a340101，四次负地址检查已从本次台架移除。主机桥模拟的是 EMIO、AXI-Lite、HP0/HP2、DDR 及可信见证者。没有驱动真实 PS7、GP0 转换器、Linux GIC、缓存、DDR 或复位链。该结果不验证部署条件。

## 同一次准入下的正常顺序

另用 [C 测试调用者](../../../pl/tb/integration/mai_n1_pair.c)和未改的同版 mai2_sim_tile、驱动适配器及 core，在同一个 XSim DUT 上先做 FFN3，再做 OUT。实际入口如下。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_n1_sequence.py --out build/j2-verify/n1-seq03
```

归档为 [n1-seq02](sequence-result.json)。[工蜂交接日志](sequence-driver.txt)和 [XSim 轨迹](sequence-xsim.txt)显示一次 op 8、一份 lease、epoch=1，两个 op 9 分别绑定 generation 1 和 2。第一片私有 C 复制、显式确认及 6,144 项比对早于第二请求，第二片确认及比对完成后关闭模拟租约。相对启动的 IRQ 分别为 48,120 与 131,274 拍，ACK 分别取自该次轨迹。两组输出哈希与上表真实 CLI 独立请求一致。该补充台架直接调用适配器，不覆盖两个 Linux 进程的复用、真实中断或整单模型发布。

首次 n1-seq01 的两个结果虽吻合，标准输出和标准错误分别缓冲，交接记录顺序无法判别。首轮证据保留但不计通过。改用单一无缓冲日志流后按原判据重跑，未修改工蜂库、RTL 或 ACK 顺序。
