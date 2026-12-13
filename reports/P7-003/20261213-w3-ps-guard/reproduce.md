# W3 保护验证复跑 · 仅限本地指令模型

基线 `910dc8b73169cf7ed9666134ab6060050208c14c`，Windows 独立副本 `D:\Github_Project\NNA-PD`。结果为 **OFFLINE_CHECKS_COMPLETE / SIX_GATES_HOLD**。现场启动、时钟、CPU1、DDR、JTAG、串口、位流、PL、DMA 和回退均未实测。没有调用任何旧现场入口或单独只读入口。

## 环境和输入

已使用本地 D 盘 Python 3.12.3、`build/w3-matrix/emulator` 中的 Unicorn 2.1.4 与 `D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-none-eabi/bin` 的 ARM 工具。全程校验 [规格](../../../docs/spec/implementation/NAVIGATOR_W3_PS_GUARD.md)、[独立判据](../../../tests/dma/board/w3_standalone/verify/guard_criteria.md)、17 份来源、程序段和两次输出。重建需要已留存的本地输入，补丁本身不含原始供应商包。

- `artifacts/local/W3-PS-910dc8b/W3-PS-BATCH/PS-only/` 中的 6 个输入，其 SHA-256 由旧 `reports/P7-003/20261213-w3-ps-batch/loop-check.json` 绑定。仅把 `observe.tcl` 作为数据读取。核对另一份 `build/w3-asr/sd-w3/inputs/fsbl.elf`。
- `artifacts/local/W3-P1-9eddeb9/w3_100mhz.xsa`。由 ZIP 内的 PS 初始化 C 与头文件复算指令表。两个文件的摘要及 ELF/XSA 摘要见 [audit.json](audit.json)。
- Python、模拟器 DLL、编译工具、各个脚本、构建输入和输出摘要保存在 [receipt.json](receipt.json) 及其引用的记录。工作副本保持收据约定的原始换行。旧 `check_w3_matrix_arm.py` 需要与旧记录逐字节一致。若干早期 Windows 文件为 LF，请勿转换。

## 真实使用入口

从上述隔离副本执行以下无参命令。命令只生成新目录，不接收现场后端或连接参数。

```powershell
& D:/Python/python.exe -B scripts/verification/run_w3_ps_guard.py
```

这次输出目录为 `build/w3-ps-guard/run-1797159531622411200/`。收据 SHA-256 为 `5a021418b1796862ae7f2a298292c84d2dad8a68a5f90cbcf3d09a5393cb0916`。每次使用新编号，命令中的路径及含路径的日志散列可变化。要求两个新目录中的 ELF、代码页、校验字、目标文件、模型 ELF、表头、模型反汇编和场景 JSON 分别逐字节相同。

| 调用序号 | 实际脚本 | 本次退出码和结果 |
|---|---|---|
| 01–02 | `scripts/build/build_w3_ps_guard.py` | 0、0。目标 ELF 为 14100 字节，页 FNV-1a 为 `0xf1ce21a6` |
| 03–04 | `audit_w3_guard_fsbl.py`、`replay_w3_guard_fsbl.py` | 0、0。21 张表一致，43 个原入口场景 |
| 05 | `replay_w3_guard_handoff.py` | 0。五个 AP 已完成写前缀、27 个块和 9 个 DDR 观察场景 |
| 06 | `replay_w3_guard_boundaries.py` | 0。原生 CP15 的 55 例，含 23 个预期未知。另核最小三指令的 8 种 A/I/F 初态 |
| 07–08 | `replay_w3_ps7_sandbox.py` | 0、0。双构建重复 22 例。模型 ELF 和拼接片段保留在本地 build，归档不提供该可执行文件 |
| 09 | `test_w3_ps_guard.py` | 0。44 个场景按判据分类，11 个 ELF 输入变异拒绝。17 个停驻、18 个无报告拒绝、8 个未知、1 个未完成 |
| 10 | `test_w3_guard_traces.py` | 0。独立复核 22 项。统一入口另查每一笔 PC、方向、地址、值、前缀和挂起事务 |
| 11–14 | 两个独立检查器的负控 | 各 1，预期拒绝。短页、带旧提交的报告、错误写值、缺少末组断链场景。后两项先被文件摘要拒绝，另由全轨迹检查分别定位到 `normal-2` 和缺项 |

以上序号除构建器外都位于 `scripts/verification/`。每次调用的 argv、退出码、stdout 和 stderr 在 `commands/`。每个模块的原始结果位于 ZIP 的 `raw/`，相对路径与收据的 outputs 键对应。独立检查器的 PASS 表示判据命中，不能拿预期 UNKNOWN 当作安全停驻。汇总见 [results.json](results.json)，路径解释见 [review.md](review.md)。

## 关键字节绑定

| 文件 | SHA-256 |
|---|---|
| `guard/guard.elf` | `d63ab0dffecdda067886f3e8fde12ba6a2d33e7f87ca063f0c2272a609f0fd2c` |
| `guard/guard-page.bin`，仅构建目录 | `1a7d6ffabddb601aa1aac4eb31da634fac50f632e47e092508d726c266d79851` |
| `model/sandbox.model.elf`，仅构建目录 | `851a90d86dd46514d9d10eb147d62f736128c55d840ff93b2ed0008b6cacace9` |
| 原解释器片段 | `ce91d2b7881fea3dcdbf0b1b1987c0aadcfde4225f686282e88a93b3d28b6344` |
| 缩短重读预算的模型解释器 | `9040f97423ee538ccba83b471624e1a8ed1262d83cf58beb0ae532d35005a98c` |
| 模拟器原程序片段映射缓冲区 | `e82ef71a5af8459794ab6d55f861f5ce633137bb5e05db2663e9346924edf78b` |
| `audit/original/original.json` | `806ede093651f8b28f887013a51d259f9c5dfd70e98f8c127583bd9e32c58518` |
| `handoff/handoff.json` | `70a2035d17ff936e6fd48a2cee8cec844b998ce5254bd1faa97737407475277f` |
| `guard/guard-check.json` | `2477f25bbba8b5a9cc7ba170e3d5e7cdff4eeaa7c8d0fb3653e07c4197fcc39e` |
| `guard/boundaries.json` | `38c6db5557fa6844ad9995d74bd0fcc788afce3dc9f78c91b5897cb4323833ed` |
| `model/scenarios.json` | `b8b7b07df2e1131adc7ae9838b39a923e724c95b28e9743d80d82819ad9213ae` |
| `model/trace-check.json` | `4f8f73b931235dce5fdaac2706d656544a85088211f3914e8d4f4ca757f87261` |

## 本地封装和回退

封装入口 `& D:/Python/python.exe -B scripts/verification/package_w3_ps_guard.py` 只接受以本基线为直接父提交的干净本地快照，并要求收据及原始构建目录仍在。按提交名建立仅一次的 `artifacts/local/W3-GUARD-<commit>/`，不覆盖同名旧包。它检查所有收据输出，在独立 Git 索引把二进制补丁应用到基线并核对完整树，从新 ZIP 取出 `guard.elf` 和轨迹，重跑两个独立检查器和原生边界台架。只允许输入文件夹路径不同，结果须与原报告相同。归档仅含保护 ELF、文档和原始证据，严禁作为下载包。离线文件可弃用，原封存包未改。现场问题未获授权，未做重启、恢复或外部登记。
