# P4-001 / PD-01 独立仿真记录

**本记录仅覆盖 RTL 仿真。** 核心回归与边界回归在同一份 RTL 上独立建立判据，合跑时按配置和用例统计一次。

## 快照与判据

- 基线：`4759826ce45eed69122ed3d3dec9eb1292aab926`。
- 规格：[`M8_PREFILL_DECODE_V01.md`](../../../docs/spec/implementation/M8_PREFILL_DECODE_V01.md)，SHA-256 `BFC6F6A4CAA739D16A559F43FB9C55924A0EB3DEA78CB703AA6F792D71640D39`。
- 冻结判据：[`criteria_v0.5.md`](criteria_v0.5.md)，SHA-256 `A0F0B9E54FADE0FD67F26E3516BD84D1D269237F10726C88C724D9963785DB45`。
- 本地验证提交：`da6ee85634acd6073e9a991c36eddd8da6079390`。
- DUT：top `DCB84CFEB0A901CF5267F4E7A7DCB2ECE97F177D83AAD34A16A4571A14A6F9C9`。GEMV `9933B555249F34499AD4C58683A6E17B1A8A704BDCF8B586C6574D8596B63B09`。
- 最终 testbench SHA-256 `24DFECC8CA80D01D43FD35FBF0A4B593BE76F3ADCA7CE90DE395579CC56689C0`。主 runner SHA-256 `19870655A80726A47A13C02577B3E98801C003BB2EEC32453314A25E8FFAE195`。所有最终 `--suite all` 结果均记录源码编译前后哈希且 `source_stable_during_run=true`。
- 默认关闭优先级短测 runner SHA-256 `EEDE9D8B0A315E8368C0110365ED27AD2D49808E2AF9C602B56B56DB2E07D710`。

## 结果

| 运行 | 状态 | 用例 | 证据目录 |
|---|---:|---:|---|
| W0 真实 FFN3/OUT host harness 回归 | PASS | 2 projections | `build/pd01/verify/w0-baseline-run/` |
| generic `--suite all` | PASS | 9 | `build/pd01/verify/generic-all-final-9a92/` |
| shared `--suite all` | PASS | 50 | `build/pd01/verify/shared-all-final-9a92/` |
| GEMV `--suite all` | PASS | 50 | `build/pd01/verify/gemv-all-final-9a92/` |
| shared V3 边界复跑 | PASS | 37 | `build/pd01/verify/shared-boundaries-v3-ackedge/` |
| GEMV V3 边界复跑 | PASS | 37 | `build/pd01/verify/gemv-boundaries-v3-ackedge/` |
| `PD_GEMV_ON` 定义、`PD_OPT_ON` 未定义的优先级探针 | PASS | 3 | `build/pd01/verify/default-priority-final3/` |

三组 `--suite all` 的性能记录见 [`all-final-9a92.csv`](../../../build/pd01/all-final-9a92.csv)，并与首轮逐项 CSV 字节一致。各 run 下保留完整 `xvlog.log`、`xelab.log`、`xsim.log`、`result.json`、输入与期望流。W0 目录保留其构建、仿真日志及 vector 文件。`results.csv` 给出机器可读的 run 状态与日志索引。

独立 INT64 oracle 使用真实 OUT `(M=32,N=192,K=2432,Za=114)` 与 FFN3 `(32,192,640,Za=1)`。两者完整 6144 个 INT32 结果均与历史 Golden 字节一致。oracle 同时生成 M16 切片与 M1 首行参考。Golden 顺序按旧 `[M tile][N panel][row][column]` 对齐，新 DUT 流按 `[N panel][M tile][row][column]` 单独序列化。详情见 `build/pd01/verify/reference.json`。

[原 W0 测试台](../../../pl/tb/dataflow/tb_matrix_raw_loader.sv) 复核了 12,288 个 INT32 输出和 73,728 个逻辑 M8 向量。从同一起点计，OUT 和 FFN3 到 `done` 分别为 138,098 和 44,720 拍，等到私有 C 写回及最终状态完成的 `job_done` 则为 138,139 和 44,761 拍。每个投影写回 24,576 B。这两个窗口均包含 MMIO 操作，不用于与 PD 局部 E0 计算加速比。

### 代表性本地周期

周期从描述符 E0 到事件边沿计数。固定 pace1 为 `s_valid` 按 `(cycle % 13) < 9`、`m_ready` 按 `(cycle % 17) >= 4`。周期与字节、stall 计数均可从上述 JSON 重算。

| FFN3 形状/模式 | generic | shared | GEMV |
|---|---:|---:|---:|
| M32 mode0，pace0，DONE | 40,241 | 40,241 | 40,241 |
| M32 mode1，pace0，DONE | — | 32,561 | 32,561 |
| M1 mode0，pace1，DONE | 30,613 | 30,613 | 30,613 |
| M1 mode2，pace0，DONE | — | 16,041 | 15,597 |
| M1 mode2，pace1，DONE | — | 22,956 | 22,484 |

输出、`keep`、`last`、输入和输出握手次数逐项与独立参考比较。mode2 低列数尾块、INT8 极值、Za=255 抵消、尾块、随机固定种子节流、模式切换、忙命令、非法命令和 malformed `s_last` 均在 `--suite all` 覆盖。

V3 专项在一次 tile 请求握手后向 OS 注入错误 MAC 序号。两组仿真都观察到内部 `bad_mac` 引发的粘性故障。错误终态可见后一拍采样 ACK，后继模式 2 作业记录 `ACK_TO_E0=1`、`MODE_SWITCH=1`。复位探针分别检查 `rstn` 拉低后、首次上升沿之前及之后的握手和通知。错误帧到达时禁止同时送 MAC，共享版在错误终态检查 `commit_pipe=0`，重试结果逐拍正确。

默认优先级测试只编译宏 `PD_GEMV_ON`、不定义 `PD_OPT_ON`，快照有效参数为 `ENABLE_PD=0, DECODE_IMPL=1`。真实 FFN3 M1 mode0 仍正确完成，mode1 与 mode2 均拒绝且不消费载荷。

## 诊断记录与边界

早期 `shared-boundaries-v3-9a92` 直接强制故障输出，覆盖同步复位边沿，后续输入等待超时。改为让 OS 自己检测非法 MAC 后，`*-natural-fault` 批次重试成功，但测试台晚一拍确认故障。最终 `*-ackedge` 及 `--suite all` 两组记录均显示从错误终态到 ACK 正好间隔 1 拍。

本报告不覆盖综合、布线、板测、PS/DDR 真实调用成本、CDC 或部署。性能周期是局部 RTL 仿真结果，不能外推为板级时延或物理带宽。本阶段未签收，等待用户审核。

## 实际入口命令

以下是原始命令。重复执行时请使用[复跑说明](../20261212-pd01/reproduce.md)中的新输出目录。

```powershell
python scripts/verification/run_m8_prefill_decode_w0_baseline.py --sim xsim --private-c --mmio --out build/pd01/verify/w0-baseline-run
python scripts/verification/run_m8_prefill_decode.py --variant generic --suite all --sim xsim --out build/pd01/verify/generic-all-final-9a92
python scripts/verification/run_m8_prefill_decode.py --variant shared --suite all --sim xsim --out build/pd01/verify/shared-all-final-9a92
python scripts/verification/run_m8_prefill_decode.py --variant gemv --suite all --sim xsim --out build/pd01/verify/gemv-all-final-9a92
python scripts/verification/run_m8_prefill_decode.py --variant shared --suite boundaries --sim xsim --out build/pd01/verify/shared-boundaries-v3-ackedge
python scripts/verification/run_m8_prefill_decode.py --variant gemv --suite boundaries --sim xsim --out build/pd01/verify/gemv-boundaries-v3-ackedge
python scripts/verification/run_m8_prefill_decode_default_priority.py --out build/pd01/verify/default-priority-final3
```
