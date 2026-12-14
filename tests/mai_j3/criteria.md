# J3 独立平台审计判据

## 锁定输入

- 验证工作区：`D:/Github_Project/NNA-J3`，detached `529a92a8f082f9286797dd9920a738831ae54671`。正式输入须在审计记录中保存 Git commit 与逐文件 SHA-256；J2 的仿真报告不得被解释成生产平台映射。
- MAI 合同仍为 J1.3+E1。J2 设备档案 `reports/J2/20261214-platform-guard/device-profile.json` 标记 `deployable=false`，production MMIO/IRQ/compatible 为空；其范围明确排除生产 GP0、HP0/HP2 隔离/DDR 一致性、GIC、DMA API、Linux UAPI、综合/时序/位流/板测。
- 旧 J2 结果可作为回归基线：`reports/J2/20261214-pd03-rtl/run.json`（13 个物理片、19,118 个物理 INT32 元素、RD0/RD2/WRITE 三类故障），`reports/J2/20261214-platform-guard/independent-audit.json` 与 `reports/J2/20261214-pd03-rtl/summary.md`。结果只代表单时钟仿真和共享行为 DDR。J3 复用时须重新从绑定 J1.3 Golden 计算，不能只信 DUT/历史结果。
- 独立 PS 参考：`reports/P1-003/20261121-navigator-ps-xsa/summary.md` 及其原始 XSA/摘要（若可读）。Bienenstock LAN 资料只支持 Navigator Zynq-7020 V3.9/V2.5、GE_PS MIO 路由等历史候选；其中的 PS-only XSA 与 Vivado 片段不是 MAI 硬件证据。

## raw XSA/.hwh 检查

通过 `python -I -B tests/mai_j3/audit_hardware.py --xsa <raw.xsa> --out build/j3-check/<run>` 审计 ZIP 与唯一 `.hwh`。raw 阶段必须清晰报告 `deployable=false`、bitstream/timing/implementation 未验证；不得以 HWH 的目标配置代替时钟实测。

接受的板级设计身份和连接：

1. HWH `SYSTEMINFO` 器件必须是 `xc7z020clg400-2`；设计的板卡适配记录必须指向领航者核心板/载板版本，不能仅凭 part number 宣称实物修订已确认。
2. PS7 配置必须证据化 1 GiB DDR 几何/地址窗、UART0、SD0，以及 FCLK0=100 MHz。`PCW_CLK0_FREQ`/`PCW_ACT_FPGA0_PERIPHERAL_FREQMHZ` 是配置意图；部署前仍需板上实际时钟观察。
3. MAI 控制口必须经 PS `M_AXI_GP0` 到 `0x43C00000..0x43C00FFF`，AXI4-Lite；若 XSA 中多出别名、窗口大小错误或路径不完整，拒绝。
4. HP0 与 HP2 两个 PS DDR HP slave port 均须连接、启用且为 64-bit AXI3；HP0 承担 A/C，HP2 承担 B 的协议映射须与 RTL/平台记录一致。仅“端口已开”不证明地址隔离、真实 DDR、退休或 CPU 可见。
5. PL IRQ 必须单根进入 `IRQ_F2P[2]`，按 Zynq-7000 映射记作 SPI 31 / GIC INTID 63；XSA/HWH 必须能显示连接位，不可仅凭 RTL 信号名或 Device Tree 推断。
6. 同步释放复位拓扑需从 block design/HWH/Tcl/原理图可追溯；异步复位解除安全、HP2 时钟丢失、GP0 无响应边界均不能仅由静态连线通过。

`audit_hardware.py` 可接收 raw XSA（未含 bit），或 final XSA 与 `--bit`。final 检查要求 SHA-256 清单把同一实现运行的 XSA、bitstream、时序报告、资源报告绑定；XSA 若内部含 bit，必须与外部 bit 逐字节一致。缺任一绑定输入只允许生成 raw 审计结果，不允许得到 final pass。

## 最终时序、资源及配对

- 位流必须由最终实现 XSA 的同一 Vivado run 生成；报告保存工具版本、器件、实现状态、目标周期、XSA 和 bitstream 的绝对路径/哈希。不能以综合结果、目标频率、仿真周期或既有位流顶替。
- 100 MHz 为 10 ns 设计约束。最终实现报告须给出 WNS/WHS、时钟未约束端点检查、DRC、资源利用率（LUT/FF/BRAM/DSP）；未达到非负 setup/hold slack、存在未约束时钟端点或 unresolved DRC 时拒绝候选。资源接受门限需由项目集成负责人另行给出，本判据只记录实数，不臆造预算。
- 输出 manifest 为不可部署审计记录，记录 schema SHA、NNA 源 commit、XSA/bit/timing/utilization SHA、Vivado 版本和每项 PASS/FAIL/UNVERIFIED。`deployable` 永远为 false，直到独立用户授权及真实板级验证。

## 逻辑与失败覆盖

- 冷审 J2 输入：冻结 schema/Golden hash 与 NNA 源文件 hash；FFN3/OUT 仅为离线运算回归代理。另覆盖有符号权重、非对齐、拆 K/Bpanel seam、尾块、背压与取消。
- 从真实构建/仿真入口运行 RTL。至少检查双 HP 全部请求/应答退休、迟到 IRQ/重复 IRQ、错误/取消不得发布结果、GP0 故障 fail-closed、HP2 复位/掉钟下持久隔离、复位同步释放。
- 一切 DMA 可见性 ACK、DDR model、IRQ model、板卡身份及 100 MHz 测量必须清楚标记其来源。testbench witness 只能算 RTL 协议证据。
- 当前独立审计先建立条件和输入边界，不自验收主实现、不运行 Vivado 综合/实现、不接触设备。缺少真正的 final XSA/bit/report 时应输出 raw pass + final unverified，不能签为 J3 完成。

## 独立 r02/r03 证据和 W0 PREPARE_SIZE 判据（2026-12-15）

### 输入与结果绑定

- 计算 oracle `tests/mai_j3/audit_link_results.py` 以冻结 J1.3 seam、split_all 及 Bienenstock handoff 的原始 U8/S8 输入执行无界 Python 整数累加 `(A-Za)*B`，检查每个结果可容纳 INT32 并按 little-endian 编码；同时要求 result.json 中每个源、运行日志和输出文件 SHA-256 与当前指定 candidate source root、run 目录完全相符。缺参数/缺文件/缺 hash 均是拒绝项。
- last_hp2 错误判据：8块中只允许确认/消费7块，最后块无 ACK，隔离计数为1、reason=quarantine、published=0。针对 published=1、isolated=0、ACK>=0 的三种报告篡改必须各自拒绝。
- r02 ordered 与 r03 ordered 的离线计算结果按相同 Golden 和 handoff 对照。禁止把模拟 DDR、观测 ACK 或报告状态解释为实板属性。

### W0 PREPARE_SIZE 局部判据

- 独立台架 `tests/mai_j3/tb_w0_prepare.sv` 由 `run_w0_prepare.py` 分别用 `PREPARE_SIZE=0/1` 实例化同一 candidate `matrix_w0_panel_read`。要求 8字节最短命令正确；从 `0x1ff8` 读取16字节分为 `0x1ff8+8` 与 `0x2000+8`；CMD 背压期间 payload 稳定；prepare期间取消不得发命令；CMD呈现后取消不能撤回未握手命令且随后安全停驻；复位回到可接收空闲态。
- r03 source root 通过：`D:/Python/python.exe -I -B tests/mai_j3/run_w0_prepare.py --source-root build/q --out build/j3-check/w0-prep-r03-02`。PREP=0 与 PREP=1 均通过。r02 没有 `PREPARE_SIZE` 参数，不能用该版本执行启用模式；未将 r02 compile failure 作为 RTL 缺陷。
- 此测试是局部 Icarus RTL 行为检查，不验证 J3 顶层是否正确设参数、不验证 Vivado timing 或板上访问。

### r02/r03 状态

- r02 ordered run：seam、FFN3、OUT、split_all、last_hp2；共18,674个INT32元素由独立整数 oracle 位精确匹配；234项包含声明输入的绑定通过；负向报告篡改三项均被拒绝。最终路径 `build/j3-check/final-r02-audit-01/oracle-report.json`。
- r03 ordered run：seam/FFN3/OUT/split_all/last_hp2 完整；18,674 个元素匹配，234项绑定通过，三类故障报告篡改均拒绝。路径 `build/j3-check/final-r03-audit-02/oracle-report.json`。
- r02 raw XSA 静态检查 13 项 PASS，但缺最终 bitstream/timing/utilization/manifest。单独可读的 r02 综合 timing 不是最终 routed evidence，且其 WNS=-1.940 ns、TNS=-2167.614 ns、WHS=+0.037 ns、THS=0，setup failing，必须明确标 FAIL。



## 旧平台台架说明

- `tb_platform.sv` 是 r01 GPIO 逐字命令协议的历史台架，只用于对应 r01 结果 `build/j3-check/platform-audit-01`。当前 r02 使用 `tb_platform_r02.sv`，含 setup/echo/strobe 规则；不得将 r01 台架用于 r02/r03 判据。

## LF 规范化后的重放（2026-12-15）

- 脚本和台架均已转换为纯 LF 并去除行尾空白；`tb_platform.sv` 为 r01 历史台架，r02/r03 使用 `tb_platform_r02.sv`。
- 最终 r03 ordered 完整 5 项重放：`D:/Python/python.exe -I -B tests/mai_j3/audit_link_results.py --run-root build/q/build/j2-verify/j3-link03-ordered --source-root build/q --out build/j3-check/final-lf-r03-full-01`，PASS，18,674 INT32元素、234项哈希绑定；报告SHA256 `4a943401cc3e2822bd992257d98de7ff4704572df4e054de1ea49b2af0edef99`。
- W0 双模式重放：`D:/Python/python.exe -I -B tests/mai_j3/run_w0_prepare.py --source-root build/q --out build/j3-check/final-lf-r03-w0-01`，两模式 PASS；报告SHA256 `ad48ee0847eea93628d21664dfb200a29f247e8b53aa2a0ea76915e4730691f2`。
- MMIO 14项对拍（当前根快照 `2b4aed8`，比较基线 `529a92a`）：`D:/Python/python.exe -I -B tests/mai_j3/run_mmio_shadow.py --out build/j3-check/final-lf-r03-mmio-01`，PASS；报告SHA256 `2b35b9bfec5167e558ce3927991df3181ed6ce3cba4db1234eb2b709517977cb`。
