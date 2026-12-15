# N3 复现及证据分层

在 `D:/Github_Project/NNA-J4-N3` 根目录执行。全部是离线入口。重验现有封存使用第一段，后续命令记录从空输出目录构建时的调用方式。不要覆盖已有运行目录。核验只读同机相邻目录中的既有文件，不需要板卡、服务、SSH 或 VM。

## 已配对快照的一条命令

```powershell
D:/Python/python.exe -I -B scripts/verification/review_mai_n3_release.py
```

预期退出 0，`check=MATCHED_OFFLINE_BYTES_AND_XSIM_ONLY`，`status=HOLD`，`deployable=false`。输出与 [joint-review.json](joint-review.json) 一致。此命令从实际 XSA、BOOT、FIT、驱动、原始日志和独立报告复验摘要，另读蜂巢同版清单。应用端数字必须为 null。相邻 `Bienenstock-J4-N3` 的 `build/n3` 和两侧的核验记录必须保留。离线审核 ZIP 不含蜂巢启动文件，也不能作为可写卡镜像。

## 原始构建和复核

使用 Vivado 2025.2、XSim、D 盘 Python 与既有 GNU 工具链。工作目录、TEMP、TMP 和中间产物均在 D 盘。NNA-J4-N2、Bienenstock-J4-N2、Bienenstock-J2-Link 的原始输入只读。先检查 [intake.json](intake.json) 并保留同哈希的冻结 J1.3 ZIP 在 `artifacts/local/MAI-v2-J1-6e51f022/`。从相邻 NNA-J4-N2 以相对路径复制到 `build/j2-verify/` 的仅有 `n2-wire02/inputs.json` 和 `n2-matrix02/t{1..6}.{command,a.mem,b.mem,c.mem,status}`，31 份均与原件字节相同。这些文件用于比较，不放入新会话目录。

```powershell
$env:TEMP = "$PWD/build/n3-temp"
$env:TMP = $env:TEMP
D:/Python/python.exe -I -B scripts/verification/check_mai_n3_inputs.py
D:/Python/python.exe -I -B scripts/build/package_mai_n3.py --run n3b --build --refine
D:/Python/python.exe -I -B scripts/build/publish_mai_n3.py --run n3b --preview --publish
D:/Python/python.exe -I -B scripts/build/publish_mai_n3.py --run n3b --publish
D:/Python/python.exe -I -B scripts/build/publish_mai_n3.py --run n3b
D:/Python/python.exe -I -B scripts/build/run_mai_n3_review.py --run n3b --review bound01
D:/Python/python.exe -I -B scripts/verification/review_mai_n3_paths.py
```

`--publish` 仅生成本地文件。已有文件不同则拒绝覆盖。重构建必须另选空隔离目录并重新配对时间戳、位流、XSA 和启动件。原始时序、DRC、utilization、route 报告位于 `build/j3/n3b/`，实际网表追踪位于 `build/n3-review/bound01/`。只复核封存件时无需重做综合与布线。

## 仿真与独立验证

下列为实际运行标识，原始命令在各运行目录的 inputs.json、日志和报告中。运行器拒绝覆盖。已有文件时重跑选新输出标识。读页稳定样本取 n3-normal03，跨相位回放用 n3-normal04 的逐拍日志。两者是固定输入。复查 7 组末帧时旧版的边沿序列也在最终 06 会话再现，独立检查器同时核对最终会话。已保留早期 N3 仿真编译失败、观察页测试时间单位修正和各次读页排查。旧版差异仅作历史证据。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_n2_joint.py --out build/j2-verify/n3-n2-base
D:/Python/python.exe -I -B scripts/verification/run_mai_n3_joint.py --out build/j2-verify/n3-normal03
D:/Python/python.exe -I -B scripts/verification/review_mai_n3_reader.py --id obs07
D:/Python/python.exe -I -B scripts/verification/review_mai_n3_frames.py --source obs07 --id frames06
D:/Python/python.exe -I -B scripts/verification/review_mai_n3_edges.py --source obs07 --id edge04
D:/Python/python.exe -I -B scripts/verification/run_mai_n3_peer.py --out build/j2-verify/n3-normal06 --source obs07
D:/Python/python.exe -I -B tests/mai_j4_n3/run_observer_hold.py --run observer-hold03
D:/Python/python.exe -I -B tests/mai_j4_n3/review_normal.py --run-root build/j2-verify/n3-normal06 --output build/n3-verify/n3-normal06-independent-matrix.json
D:/Python/python.exe -I -B tests/mai_j4_n3/independent_n3_final_audit.py --frames frames06 --edges edge04 --normal n3-normal06 --out build/n3-verify/n3-final-hardware-independent.json
D:/Python/python.exe -I -B scripts/verification/review_mai_n3_boot.py --boot boot-05 --fit fit-05 --module module-driver-05 --transport transport-328939de
```

`n3-normal06/plane` 下的 worker.log、wire.log、xsim-console.log、t*.command、t*.mem 和 t*.status 是真实仿真输出，cases 下每个 published.i32le 为最终矩阵。最终 C 源 328939de 在 obs07 中的三个源码文件与 ARM 编译输入一致。N2 与 N3 仿真使用主机编译的工蜂调用器。驱动模块和 ARM 工蜂的字节校验分开，未将其描述为运行过的内核程序。

独立判据见 [criteria.md](../../../tests/mai_j4_n3/criteria.md)。报告目录的独立 Markdown 使用 LF 格式，原始文件在 `build/n3-verify`。独立 JSON 逐字节保留。
