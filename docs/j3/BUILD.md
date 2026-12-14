# 在领航者 J3 隔离副本复核

目录为 `D:/Github_Project/NNA-J3`。本页所有命令仅在主机离线执行。目标器件 `xc7z020clg400-2`，Vivado 2025.2 SW 6299465，XSim、Icarus、Python 3.12、Vivado 同版主机 GCC 及 ARM Linux sysroot。所有构建目录须在 D 盘且互相独立。保留 [冻结记录](../../reports/J2/20261214-pd03-rtl/freeze.json)所指 J1.3 ZIP 原字节，不能从其他数据重造。软件配套见[联合清单](../../reports/J3/20261214-navigator/paired-manifest.json)。

## 复核现有实物文件

以下命令使用本地未删减的构建目录。指定 `-B` 避免写入 bytecode。任何一项非零均需停止复核。打包成功只代表可核对来源，必须另读 `path_slacks_nonnegative`、时序及独立检查结论。

```powershell
Set-Location D:/Github_Project/NNA-J3
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --pins-only
D:/Python/python.exe -I -B scripts/verification/bind_mai_j3_rtl.py --run r03
D:/Python/python.exe -I -B scripts/build/package_mai_j3.py --run r03 --verify
D:/Python/python.exe -I -B scripts/verification/report_mai_j3.py
D:/Python/python.exe -I -B scripts/verification/crosscheck_mai_j3.py
D:/Python/python.exe -I -B tests/mai_j3/check_publication.py
D:/Python/python.exe -I -B scripts/verification/pair_mai_j3.py --run r03 --hardware --linux
D:/Python/python.exe -I -B scripts/verification/recheck_mai_j3.py
```

记录 `build/q` 是避免 r02 与 r03 互相干扰的独立 r03 输入镜像。从同一镜像启动实现和 XSim，保留原始绝对路径。核对入口按相对路径取文件并重算哈希。主目录的 r03 来源、日志、结果和硬件报告是逐字节拷贝。重跑请选择全新目录，不能覆盖签名输入。原始检查点、实现日志和原始 bit 位于 `build/j3/r03`。候选的物理版本见 `physical_variant`，选定目录是 `build/j3/r03/post`。原生导出物放在该目录的 `export` 子目录。供离线审阅的两份候选位于 `artifacts/local/J3`，不得混用同名文件。

`recheck_mai_j3.py` 是本地联合复核入口。它同时核对蜂巢最终回读、配对所引用的文件、两边仿真数据、故障哨兵、时序和本地证据包内的全部文件。依赖本机原始目录。Git 快照不含构建缓存、物理检查点、冻结 ZIP 或蜂巢原始材料。摘要针对签入规则转换后的工作目录字节。7 个既有源码和规格文件使用固定 CRLF，其他输入按原规则保留。用 `git -c core.autocrlf=false cat-file --filters HEAD:<路径>` 可重现工作目录字节，不能把未经过滤的 Git blob 直接当作整组硬件源码。

## 重新执行仿真

命令对应 r03 镜像中的本轮目录名，仅可在全新隔离副本直接运行。复用现有副本时为所有 `--out` 指定新标签，后续独立检查也要指向对应的新日志。做联合复核时固定工蜂和输入两个目录，不能把新跑的不同来源结果覆盖原收据。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --out build/j2-verify/j3-base03
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_fenced.py --out build/j2-verify/j3-compat03
D:/anaconda3/python.exe -E -s -B scripts/verification/run_m8_pd_hp.py --config single --suite edges --out build/pd03/j3-single03
D:/anaconda3/python.exe -E -s -B scripts/verification/run_m8_pd_hp.py --config p1 --suite edges --out build/pd03/j3-p103
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --board-plane --out build/j2-verify/j3-link03-ordered --bee D:/Github_Project/Bienenstock-J2 --link D:/Github_Project/Bienenstock-J2-Link --cases seam ffn3 out split_all last_hp2
D:/Python/python.exe -I -B scripts/verification/reject_mai_j3_identity.py --run r03 --out build/j3-check/id-reject03
```

联测使用 J2 固定的工蜂 C 调度入口与实际主机 ORT 激活快照。该入口驱动 PL 外壳、控制面、双 HP DMA、计算和回写。PS7、GP0 上游、DDR、GPIO 发送端、GIC、cache 和外部可见性证明均由台架代替。Linux J3 独立检查的是禁用驱动和拒绝行为。二者不能拼成一次真实 Linux 硬件调用。禁用节点、空允许列表和无独占池条件保持不变。

独立验证先读 [criteria.md](../../tests/mai_j3/criteria.md)。在本地保留镜像可用下列入口生成另一份结果。

```powershell
D:/Python/python.exe -I -B tests/mai_j3/audit_link_results.py --run-root build/q/build/j2-verify/j3-link03-ordered --source-root build/q --out build/j3-check/replay-integers
D:/Python/python.exe -I -B tests/mai_j3/run_w0_prepare.py --source-root build/q --out build/j3-check/replay-w0
D:/Python/python.exe -I -B tests/mai_j3/run_mmio_shadow.py --out build/j3-check/replay-mmio
D:/Python/python.exe -I -B tests/mai_j3/audit_hardware.py --xsa artifacts/local/J3/navigator_mai_j3.xsa --bit artifacts/local/J3/navigator_mai_j3.bit --timing-report build/j3/r03/post/routed_timing.rpt --util-report build/j3/r03/post/routed_utilization.rpt --manifest build/j3/r03/hardware.json --out build/j3-check/replay-physical
```

## 重新执行物理构建

```powershell
D:/Python/python.exe -I -B scripts/build/package_mai_j3.py --run replay03 --build --refine
D:/Python/python.exe -I -B scripts/build/package_mai_j3.py --run replay03 --verify
```

`--build` 使用同一保存的 Vivado 模板，核对唯一导出位置，保留原流程至 write_bitstream，在全新目录写出实际的 `implement.tcl`。随后在非工程模式重新打开原生 routed.dcp 再导出。PS7 的配置和连线以 `scripts/build/mai_j3_bd.tcl` 及其固定 PS 参数为准。BD 41-1306 指出 GPIO 标量连接在自动导出的 BD Tcl 中可能丢失，不能使用该副本再生工程。

本轮原始入口 `scripts/build/run_mai_j3.py --run r03` 在 `build/q` 内完成综合、实现、报告和独立 bit 生成。原 Tcl 以显式命令运行，缺少项目模式 impl_1 记录，末步 write_hw_platform 报 Common 17-69。保存首次失败记录。下面的恢复命令只接受这一条报错且检查完整的位流成功标志、路由、输入和工具版本，拒绝复用旧导出目录。

```powershell
D:/Python/python.exe -I -B scripts/build/package_mai_j3.py --run r03 --recover --refine
```

恢复保留原始综合与布线，不手工编辑 XSA。指定 `--refine` 且初始时序为负时，在 `post` 单独进行一次布线后物理优化，保持 10 ns 时钟约束。本次 hold 合格且建立裕量改善，采用 post 的检查点。用 `Physopt postRoute` 区分这一轮和之前的 `Routed` 报告，最后收据在 `build/j3/r03/hardware.json`。原始和试验报告均保留。Vivado 在非工程模式从相同 routed.dcp 原生导出 `-fixed -include_bit`，重读 FCLK0、路由数量与 setup/hold。只允许 bit 文件头生成日期和时间不同，校验设计、器件和配置负载，单独交付从 XSA 原样取出的 bit。对照同轮 PS-only XSA 必须有相同 HWH、ps7_init.c/.h/.tcl。与较早共享给蜂巢的预览对照时，HWH 只去除根元素 TIMESTAMP，其余字节不变。不同时间再构建会产生新的原始哈希，不得复用本轮的签名或审核结论。

联合清单由 `scripts/verification/pair_mai_j3.py` 在 NNA 侧唯一维护。省略 `--publish-local` 时只核验，不写文件。先以 `--hardware` 绑定位流和 XSA，蜂巢提供相同版本子记录后再加 `--linux`。发布先验证全部输入，再落位候选文件，最后原子更新禁用清单，拒绝覆盖不同候选、丢失已绑定项或开放生产入口。只以清单为读者入口。临时文件与交付文件同卷，异常时撤销此次新建的链接。进程被强制终止后的孤立文件没有放行效力。所有启动及板级操作仍受[后续门槛](J4_CHECKLIST.md)约束。

## 独立检查点复核

在 J3 的全新输出子目录 `build/j3/r03/clock_review` 下执行 `vivado -mode batch -notrace -source D:/Github_Project/NNA-J3/scripts/build/audit_mai_j3_clock.tcl`。输入是相邻 `post/routed.dcp`，应先与硬件摘要核对，已有目录不可复用。另一份独立重开命令见 `build/j3-check/final-r03-physical-01/reopen/reopen_dcp.tcl`。输出记录的两个全局缓冲属于同一 FCLK0。管脚清单和时序例外归档在证据 ZIP 内。

本轮完整运行了原始实现、恢复、一次布线后优化、检查点重开、原生导出、交叉配对和只读复核。新建副本的一键 `--build --refine` 入口验证了模板切分，未重复跑一整轮实现。原失败记录不可作为成功导出结果。
