# 在 wujie14 的 D 盘离线复核

在 `D:\Github_Project\NNA-PD` 的本地 develop 隔离副本执行。父提交为 `f29672b4e651404ef5dcb1bbee1883c753946fa2`。无需开发板，入口没有硬件参数。不要把模型 ELF 交给现场工具。仿真输出只进 `build/w3-ps-contain/` 下的新目录，旧数据不覆盖。

```powershell
Set-Location -LiteralPath 'D:\Github_Project\NNA-PD'
& D:/Python/python.exe -B scripts/verification/run_w3_ps_containment.py
```

本次统一运行键为 `1797161853134867600`。复跑时由程序生成新的键。使用 Python 3.12.3、本地 Unicorn 2.1.4、D:/iverilog/bin 下的 Icarus 和 VVP 12.0，以及 D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-none-eabi/bin 下的 ARM 工具。Unicorn 已在 `build/w3-matrix/emulator` 提供。命令、工具摘要、源码和输出绑定见[收据](receipt.json)。固定依赖来自以下本地封存位置。

| 文件 | SHA-256 |
|---|---|
| `artifacts/local/W3-P1-9eddeb9/w3_100mhz.xsa` | `29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d` |
| `navigator_ps.hwh`，从 XSA 读取 | `c6e54f03283d80962fba748db466edca00e95dcf40bc80ead1343845773bc4e1` |
| `clock-only-fsbl.elf`，另核 `build/w3-asr/sd-w3/inputs/fsbl.elf` | `a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f` |
| `FFN3-ps.elf` | `11270a7d0fa7900514ca5b6a76913c8359e8ba0a4875eaf333f7cab4c120e89e` |
| 三段 `FFN3-0.bin` 至 `FFN3-2.bin` 按序拼接 | `ba21a5912f002b36e16deeda286699b05dcd4f2b6f724d042938228c6cde6d25` |
| 预检拒绝计算的完整 464 字节观察报告 | `c0c5c544ee9ece9b72962caf604e8e6f8b3a40b7b2d22e5e5f0c14494299d18f` |

两个封存 ELF、分段载荷和仅用于静态比对的 `observe.tcl` 在 `artifacts/local/W3-PS-910dc8b/W3-PS-BATCH/PS-only/`。验证过程不解释执行该 Tcl。另绑定 [旧包固定清单](../20261213-w3-ps-batch/loop-check.json)。仅有 Git 源码无法代替本地原件，缺失或变更时入口拒绝。

## 运行结果与复核索引

| 子目录前缀 | 内容和判据 |
|---|---|
| `boot-`、`repeat-` | 两次编译、链接和反汇编退出码均为 0。九项比较均一致，包含唯一 PT_LOAD、三版命令、ELF、符号与清单。模拟 ELF 仅留在构建区 |
| `aon-`、`feedback-` | [独立监督器结果](aon-check.json)和[反馈资格输出](feedback.log)，分别为 49 和 28 项。Icarus 与 VVP 都返回 0 |
| `run-` | 83 个原始 JSON 位于 `cases/`，含完整参考输入输出、控制读写、首个注入位置、在途和终态记录。`manifest.json` 绑定原始数据。[判读器](checks.json)逐笔检查表序、写入前缀、两遍块顺序、报告与反馈，11 个独立语义篡改均被拒绝 |
| `log-` | 每条命令保留 argv、stdout、stderr、rc。7 项正向命令返回 0。`reject_body`、`reject_load`、`reject_symbols`、`reject_descriptor` 通过同一回放入口注入非法输入，4 项按预期返回 1，未生成场景或完成清单 |

| 本次绑定 | SHA-256 |
|---|---|
| `w3_aon_guard.sv` | `67b2419b7b5fe8bb289dc91190eb83a464b4b79972d26d6d5f10374f0e9fe71d` |
| `w3_hold_feedback.sv` | `fc6ee99854d7bc3dfe8bdcb4fb6ef401aba44326aff9b29908aab1e0654e4bed` |
| `chain.model.elf` | `830995c0872ee666cde2ba8f9d44325b5e7c4c3408dc8052f74a186a6b6c0739` |
| `objdump.txt` | `90118c56354682aa0c8857f553018fe946dd1c4464b20621dce7c52ef5acb905` |
| `audit/ps7-tables.json` | `b58ffe1c8ef58bc44952695c9d6672e4a1108d0ecc29e60c946b8ebababcabfa` |
| `run-…/manifest.json` | `5ff91ca681a68ba5afc05db311f28441a74136302bfe736373938348ed99cf21` |
| `checks.json` | `65358e9a0b15d8f9b9ae2b6f5b8212ba50172ada68d7054e66de82ab71666f81` |
| `receipt.json` | `fb705af2c11753d2295e802c014e37050abba0ecfddad8e7a188f86a6c9d1131` |

`package_w3_ps_containment.py` 从父提交上的单一本地提交生成 `artifacts/local/W3-CONTAIN-<短提交>/`。归档时校验源文件与提交、构建输出与收据、ZIP 全部条目、从 ZIP 解出的原始场景和临时索引的补丁回放。保留 `SHA256SUMS`、`archive-check.json`、纯文本证据 ZIP、源码补丁和本页配套检查表。压缩包不含 ELF、载荷、位流、XSA、Tcl、VVP 或板级启动器。构建区保留原始换行，仓库中的独立测试摘要按 LF 保存。
