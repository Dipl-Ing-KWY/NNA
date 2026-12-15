# G0 离线复查与复跑

从 D:/Github_Project/NNA-J4-G0 的 PowerShell 执行。结果和临时文件只放 D 盘。本机需相邻 NNA-J3、Bienenstock-J3、Bienenstock-J2、Bienenstock-J2-Link 的原始留档，冻结的 J1.3 ZIP，Python 及 Anaconda zstandard、Icarus、standalone XSim 2025.2 和工蜂原编译器。这里没有实机操作。

## 复核既有记录

```powershell
$env:TMP = 'D:\Github_Project\NNA-J4-G0\build\g0-temp'
$env:TEMP = $env:TMP
D:/Python/python.exe -I -B scripts/verification/recheck_mai_g0.py
```

该命令用原 J3 复核入口检查配对、实物文件及证据引用，核对 FSBL ARM 指令和初始化表，读 DCP 的 EDIF 和 XDC，并用内嵌 Tcl 解释器核对时序查询清单。随后核验各运行源、日志、输出与独立判据，以及本地审查 ZIP。成功消息中的 HOLD 继续生效。已归档的运行路径固定，新的运行请使用全新目录。归档没有 bit、XSA、FSBL、模型、可执行驱动或介质镜像。

## 重跑台架

以下给出实际使用命令的下一组新目录名。每行检查退出码，失败即停。原运行名依次为 g0-fenced01、r05、r01、g0-base01、g0-link01。J2 外壳及独立台架复用冻结的 min 输入。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --pins-only
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_fenced.py --out build/j2-verify/g0-fenced02
D:/Python/python.exe -I -B tests/mai_j4/run_g0_consumer.py
D:/Python/python.exe -I -B tests/mai_j4/run_g0_op9.py --fixture build/j2-verify/g0-fenced02
D:/Python/python.exe -I -B scripts/verification/run_mai_g0_boundary.py --out build/g0-boundary/r06
D:/Python/python.exe -I -B scripts/verification/run_mai_g0_retirement.py --out build/g0-retirement/r02
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --board-plane --out build/j2-verify/g0-base02 --bee D:/Github_Project/Bienenstock-J2 --link D:/Github_Project/Bienenstock-J2-Link --cases seam ffn3 out split_all last_hp2
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --board-plane --g0-sync-guard --out build/j2-verify/g0-link02 --bee D:/Github_Project/Bienenstock-J2 --link D:/Github_Project/Bienenstock-J2-Link --cases seam ffn3 out split_all last_hp2
D:/Python/python.exe -I -B tests/mai_j3/audit_link_results.py --run-root build/j2-verify/g0-base02 --source-root . --out build/j3-check/g0-base02
D:/Python/python.exe -I -B tests/mai_j3/audit_link_results.py --run-root build/j2-verify/g0-link02 --source-root . --out build/j3-check/g0-link02
```

本轮还验证单独传 `--g0-sync-guard` 会在创建任何测试目录之前拒绝，必须搭配 `--board-plane`。混合仿真 r01–r04 是编译环境和台架调试，修正端口声明、顶层参数传递、AXI 依赖及模拟时间单位后使用 r05。首轮两版整数复核时一个基线用例尚未写完，已等它结束再独立复核。独立验证早期各次尝试也留在 build/j4-verify，最终以绑定的 manifest 和原始日志为准。

## 原生时序工作待办

[只读脚本](../../scripts/build/audit_mai_g0_paths.tcl) 的 `--inventory` 已用纯 Tcl 核验 324 对路径。其中 96 对为异步入向，96 对为首级至二级，96 对为二级至采样，32 对为返回，4 对为活动复位链。未运行 Vivado 的 `--report` 分支。本机安装的 Vivado 初始化会尝试启动本地监听服务，本轮未变更初始化或启动服务。待有符合授权的干净离线环境，再在全新的 build/g0-sta 子目录读取原 DCP 并导出 max、min 和 RAM 两方向报告。脚本不设置时钟、例外或延时约束。结果若为 MISSING、无有限时序值、起止点偏离或仅有摘要，保留缺口。先分类异步首级、PS 捕获和复位例外，再逐条查同步段的有限裕量。专查 BRAM 叶端建立、保持和脉宽。即使查询成功也不能签核真实 PS 跨界。

[风险矩阵](../../reports/J4/20261215-gate0/summary.md) · [一次上电前置清单](POWER_PLAN.md)
