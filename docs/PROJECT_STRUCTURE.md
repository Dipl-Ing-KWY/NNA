# 项目目录与模块开发位置

> v1.1 · 2026-11-18 · 音频采集和前处理的本机实现与验证入口已建立。

导航：[项目入口](../README.md) · [开发计划](AGENT_DEVELOPMENT_PLAN.md) · [子模块实现规格](spec/implementation/00_IMPLEMENTATION_INDEX.md) · [需求追踪](verification/REQUIREMENTS_TRACEABILITY.md)

2026-11-27 P9 中文 TTS 增量见[开发计划](TTS_DEVELOPMENT_PLAN.md)、[M9 模式控制](spec/09B_SPEECH_MODE_CONTROL.md)、[M10 TTS](spec/10_TTS_RUNTIME.md)和[M11 播放](spec/11_AUDIO_PLAYBACK.md)。§8 登记源码归属，已建立的运行入口和验收见[PS 复跑指南](verification/TTS_PS_RUNTIME.md)。

2026-12-02 当前增量：[项目 v0.6](DEVELOPMENT_PLAN_V0.6.md) 为 V06-00～08 排程入口；[v0.5](DEVELOPMENT_PLAN_V0.5.md)、[U0～U8](ACCELERATOR_THROUGHPUT_OPTIMIZATION_PLAN.md) 与历史微架构评估保留证据。新 matrix profile 仍按 M3/M4/M5/M6/M7/M8 归属，专属访存与控制在 pl/rtl/control/ 和 pl/rtl/dataflow/，硬件生成在 scripts/build/，M5 driver/HAL 和模型准备沿用现有目录。V06-01 冻结规格与具体文件归属，旧 U4 接口保留。

2026-11-29 排程变更：取消此前 INT4 I0～I7；旧计划撤回，实验与报告保留。当前以项目 v0.6 和主开发计划 §29 为准。

[J2 离线 RTL 接口](spec/implementation/MAI_V2_J2_RTL.md)记录 MAI v2 到 PD-03 的单槽控制、双 HP 读和 HP0 写回。[仿真入口](../scripts/verification/run_mai_j2.py)使用[独立判据](../tests/mai_j2/criteria.md)与[冻结输入和结果](../reports/J2/20261214-pd03-rtl/summary.md)。

[J2 物理作业保护](spec/implementation/MAI_V2_J2_FENCED.md)给出双 HP 线端核验、复位隔离与 IRQ 顺序。[保护回归](../scripts/verification/run_mai_j2_fenced.py)和[工蜂联跑](../scripts/verification/run_mai_j2_link.py)共用原冻结输入。参见[设备描述和结果](../reports/J2/20261214-platform-guard/summary.md)。

## 1. 目录权威与边界

本文负责目录、文件归属和产物流向；公共接口与模块规格继续负责行为、时序和验收，不在目录说明中重定义。沿用原计划 `ps/`、`pl/`、`model/`、`scripts/` 名称。既有 M1–M8 的 53 个 S 单元保持原归属；2026-11-26 新增 M9 的 8 个计划单元和 P8 上层应用任务，见 §3.9。

以下树中的目录已在项目原位创建。第 3～4 节列出源码和配置的归属。M1/M2 的本机实施和复跑状态见 [项目入口](../README.md)。`.gitkeep` 为目录占位，首次填充目录时可移除。

## 2. 已建立的层次

```text
ASR_Accelerator/
├── README.md / AGENTS.md / .gitignore
├── LICENSE / NOTICE / CITATION.cff     项目许可、署名与研究引用
├── LICENSES/                           适用于指定文件的其他许可文本
├── OVERALL_DESIGN.md                    历史原文，保留
├── docs/
│   ├── OVERALL_DESIGN.md                当前总体设计入口
│   ├── AGENT_DEVELOPMENT_PLAN.md
│   ├── DEVELOPMENT_PLAN_V0.6.md  当前 PL 自主访存与带宽优化任务入口
│   ├── DEVELOPMENT_PLAN_V0.5.md  历史 INT8 集成与 FAST_DEV 规则
│   ├── ACCELERATOR_THROUGHPUT_OPTIMIZATION_PLAN.md  历史 INT8 U0～U8 设计依据
│   ├── reviews/                        固定版本评估与设计依据
│   ├── PROJECT_STRUCTURE.md             本文：目录与文件归属
│   ├── spec/implementation/             公共/父规格及 53 个子模块规划
│   ├── verification/                    测试、指标、追踪及审查
│   └── decisions/                       ADR 与 TBD
├── ps/
│   ├── include/                         共享头、UAPI、受控生成头
│   ├── app/
│   │   ├── audio/                       M1.S01 + M2
│   │   └── runtime/                     M4；应用入口位于 app 根部
│   ├── ort_custom_op/                   M3 Reference + M4 包装
│   ├── pl_hal/                          M5 用户态接口/规划
│   └── driver/dts/                      M5 内核驱动；dts 为设备树
├── pl/
│   ├── rtl/
│   │   ├── common/                      共享类型、生成 package/ROM
│   │   ├── audio/                       M1
│   │   ├── control/                     M6
│   │   ├── dataflow/                    M7
│   │   ├── compute/                     M8
│   │   └── top/                         自定义 PL 系统连接/包装
│   ├── bd/                              PS/IP/AXI/时钟复位的重建配置
│   ├── ip/                              可复现 IP 源配置
│   ├── constraints/{board,timing}/
│   └── tb/
│       ├── common/{bfm,scoreboard}/
│       └── {audio,control,dataflow,compute,integration}/
├── scripts/{model_preparation,build,verification,benchmark}/
├── tests/
│   ├── common/                          软件测试辅助与 mock
│   ├── golden/                          小型合成输入与预期值
│   ├── ps_only/{model_preparation,preprocessing,runtime,custom_op}/
│   ├── audio/
│   ├── dma/{mock,board}/
│   └── end_to_end/
├── model/
│   ├── {original,prepared,golden}/      模型与大数据，按版本/run 隔离
│   └── metadata/schemas/                元数据及版本化 schema
├── configs/{board,model_preparation,runtime,toolchains,verification}/
├── third_party/{src,licenses,patches}/
├── reports/                             后续按 <task_id>/<run_id> 写入
├── build/{host,arm,pl,tests}/            构建输出
├── artifacts/{bitstreams,deploy}/       核验后交付包
└── work/                                保留的编辑记录/临时工作
```

`{a,b}` 表示多个已建子目录，`<...>` 表示未来实际标识，未创建带尖括号的目录。`driver/dts` 的父目录 `driver` 放驱动 C 源码，`metadata/schemas` 的父目录 `metadata` 放受控元数据。

## 3. 53 个子模块的源码归属

以下路径均相对项目根目录。只链接已存在的实现规格，不把尚未存在的源文件做成链接。每模块的验证目录供其 S 子项使用；具体 test ID、输入、步骤和 oracle 仍以实现规格与 TEST_PLAN 为准。内部辅助头跟随所属源码，跨模块公共类型按第 4 节管理。

### 3.1 M1 — 音频采集

[实现规格](spec/implementation/01_AUDIO_CAPTURE_IMPL.md) · 任务：P2-001/002/004。验证开发位置：`pl/tb/audio/`、`tests/audio/`。

| 子模块 | 源码位置 | 文件责任 |
|---|---|---|
| M1.S01 | `ps/app/audio/audio_profile_manager.cc` | Codec 与板级音频配置 |
| M1.S02 | `pl/rtl/audio/i2s_rx.sv` | I²S 串行接收 |
| M1.S03 | `pl/rtl/audio/audio_cdc_fifo.sv` | 音频跨时钟 FIFO |
| M1.S04 | `pl/rtl/audio/pcm_packetizer.sv` | PCM period 打包 |
| M1.S05 | `pl/rtl/audio/capture_lifecycle.sv` | 采集启动、停止与故障 |
| M1.S06 | `pl/rtl/audio/capture_status_snapshot.sv` | 一致状态快照 |

### 3.2 M2 — 音频前处理

[实现规格](spec/implementation/02_AUDIO_PREPROCESSING_IMPL.md) · 任务：P2-003；P6-001 集成。验证开发位置：`tests/ps_only/preprocessing/`、`tests/audio/`。

| 子模块 | 源码位置 | 文件责任 |
|---|---|---|
| M2.S01 | `ps/app/audio/period_ingest.cc` | period lease 与连续性检查 |
| M2.S02 | `ps/app/audio/pcm_normalizer.cc` | PCM 解码与归一化 |
| M2.S03 | `ps/app/audio/stream_resampler.cc` | 连续重采样 |
| M2.S04 | `ps/app/audio/wave_queue.cc` | 有界 WaveBlock 队列 |
| M2.S05 | `ps/app/audio/audio_epoch_coordinator.cc` | epoch、EOF 与 RESET 协调 |
| M2.S06 | `ps/app/audio/feature_contract.cc` | 特征配置校验 |

P2-004 的离线 PCM 重放入口为 `ps/app/audio/mic_finite_replay.cc`，使用 `scripts/build/build_mic_finite_replay.py` 构建。`ps/app/audio/mic_finite_export.py` 校验并发布 PCM24 WAV 和归档 JSON。独立测试在 `tests/audio/`，配套输入、日志和报告按运行保存。[PS 工具合同](spec/implementation/M1_M5_P2_004_MIC_BOARD.md#7-本地读取wav与arm32输入)

M1 的采集顶层位于 `pl/rtl/audio/audio_capture_top.sv`。M2 的组合入口位于 `ps/app/audio/audio_frontend.cc`，共享音频类型位于 `ps/include/audio_types.h`。合成 PCM 整链测试由 `scripts/verification/run_capture_frontend_bridge.py` 驱动。真实原模型的 host 桥接实现在 `tests/audio/m2_sherpa_waveform.cpp`，由 `scripts/verification/run_m2_sherpa_pc_bridge.py` 调度。

### 3.3 M3 — 模型准备

[MAI v2 J1.3 评审入口](../contracts/mai_v2_j13/README.md)独立保留两层交付语义与跨 K 精度样例。[同源生成](../scripts/model_preparation/generate_mai_v2_j13.py) · [Golden 扩展](../scripts/model_preparation/mai_golden_j13.py) · [冷读复核](../tests/mai_v2_j13/cold_read.py) · [J1.3 核验记录](../reports/J1/20261214-mai-v2-j13/summary.md)

[MAI v2 联合候选](../contracts/mai_v2/README.md)由 [generate_mai_v2.py](../scripts/model_preparation/generate_mai_v2.py) 和 [mai_golden.py](../scripts/model_preparation/mai_golden.py) 生成 C、SV 和矩阵参考包。[独立判据与测试](../tests/mai_v2/criteria.md) · [J1 复核记录](../reports/J1/20261214-mai-v2-candidate/summary.md)。现行硬件和驱动接口保持原样。

[实现规格](spec/implementation/03_MODEL_PREPARATION_IMPL.md) · 任务：P1-001/002/005/006。验证开发位置：`tests/ps_only/model_preparation/`、`tests/ps_only/custom_op/`。

| 子模块 | 源码位置 | 文件责任 |
|---|---|---|
| M3.S01 | `scripts/model_preparation/freeze_sources.py` | 来源、revision 与 hash |
| M3.S02 | `scripts/model_preparation/inspect_graph.py`；`scripts/model_preparation/trace_stream.py` | 真实图和流式状态分析 |
| M3.S03 | `scripts/model_preparation/derive_numeric_contract.py` | 数值与位宽合同 |
| M3.S04 | `scripts/model_preparation/rewrite_fixed_subgraph.py`；`ps/ort_custom_op/reference_kernel.cc` | 离线改图与 CPU Reference |
| M3.S05 | `scripts/model_preparation/compile_work_schedule.py`；`scripts/model_preparation/compile_projection_work.py` | 固定 work、copy plan 与 ROM 表；双投影的 M8 仿真逻辑表 |
| M3.S06 | `scripts/model_preparation/reference_pack.py` | 字节布局及 pack/unpack oracle |
| M3.S07 | `scripts/model_preparation/validate_bundle.py`；`scripts/model_preparation/publish_bundle.py` | 联合校验、同源生成与发布 |

第三个固定投影候选由 [prepare_third_projection.py](../scripts/model_preparation/prepare_third_projection.py) 生成实验 ONNX、工作表及参考包，使用既有 8×8 数据通路。[候选规格](spec/implementation/M3_THIRD_PROJECTION_CANDIDATE.md) · [离线验收](../reports/P7-002/20261126-third-projection/summary.md)

37 节点候选由 [prepare_ffn_batch.py](../scripts/model_preparation/prepare_ffn_batch.py) 从固定图生成改图、HAL 和 M6 工作表。数值与工作包独立检查入口为 [check_ffn_batch.py](../scripts/verification/check_ffn_batch.py)。[批量规格](spec/implementation/M3_FFN_BATCH_CANDIDATE.md) · [验证结果](../reports/P7-002/20261126-ffn-batch/summary.md)

同一批量入口使用 `--expanded` 时增加容量内的 FFN 输入投影和顶层投影，共 161 个节点。[扩展结果](../reports/P7-002/20261126-expanded-gemm/summary.md)

`--linear-pos` 在 161 节点候选上追加全部容量内的位置投影，共 173 个节点。[位置投影验收](../reports/P7-002/20261126-linear-pos-gemm/summary.md)

### 3.4 M4 — ASR 运行时

[实现规格](spec/implementation/04_ASR_RUNTIME_IMPL.md) · 任务：P1-003/004/005；P5；P6。验证开发位置：`tests/ps_only/runtime/`、`tests/ps_only/custom_op/`、`tests/end_to_end/`。P1-003 最小注册验证使用 `tests/ps_only/runtime/custom_op/`；固定依赖与跨编译入口见[复跑说明](verification/P1_003_RUNTIME_SMOKE.md)。

| 子模块 | 源码目标（尚未实现） | 文件责任 |
|---|---|---|
| M4.S01 | `ps/app/runtime/bundle_loader.py`（Windows 离线启动）、规划的 `bundle_loader.cc`（目标原生部署） | 部署包与模式校验。[离线启动合同](spec/implementation/M4_P5_002_OFFLINE_STARTUP.md) |
| M4.S02 | `ps/app/runtime/sherpa_adapter.cc` 与相邻私有头 | sherpa 会话和 stream 适配。[固定投影 Decode 合同](spec/implementation/M4_SHERPA_FIXED_DECODE.md) |
| M4.S03 | `ps/app/runtime/audio_worker.cc` | Audio Worker 调用 M2 |
| M4.S04 | `ps/app/runtime/inference_worker.cc` 与相邻私有头 | 唯一 stream 所有者。[文件输入合同](spec/implementation/M4_INFERENCE_WORKER_FILE.md) · [复跑入口](../scripts/verification/run_m4_inference_worker.py) |
| M4.S05 | `ps/ort_custom_op/pl_custom_op.cc` | ORT Custom Op 包装；现有 `asr.poc::AddOne` 用于 P1-003 注册验证 |
| M4.S06 | `ps/app/runtime/sherpa_file_main.cc`（离线流式入口）、规划的 `result_publisher.cc`（通用结果发布） | 带身份的结果发布。[管道流式合同](spec/implementation/M4_STDIN_STREAMING.md) |
| M4.S07 | `ps/app/runtime/runtime_supervisor.cc` | 运行、停止与恢复协调 |

P5-001a 的固定投影入口位于 `ps/ort_custom_op/fixed_projection_op.h/.cc`，共享 C++ 接口位于 `ps/include/asr_fixed_projection_backend.h`。M5 侧的显式主机后端位于 `ps/pl_hal/host_projection_backend.h/.cc`。独立夹具、真实 ORT 测试与 worker 到 ORT 的绑定测试位于 `tests/ps_only/runtime/custom_op/`，统一复跑入口为 `scripts/verification/run_p5_001_fixed_projection_backend.py`。[离线后端合同](spec/implementation/M4_P5_001_FIXED_PROJECTION_BACKEND.md) · [ORT Run 绑定](spec/implementation/M4_FIXED_ORT_RUN_BINDING.md)

### 3.5 M5 — 共享内存与 DMA

[实现规格](spec/implementation/05_SHARED_MEMORY_DMA_IMPL.md) · 任务：P3-001/002/004/005/006；P5-001。验证开发位置：`tests/dma/mock/`、`tests/dma/board/`、`tests/audio/`。

`scripts/build/build_navigator_dma_probe.tcl` 在已验证的领航者 PS BD 副本上生成 P3-001 回环探针。离线 pack 配置位于 `configs/model_preparation/navigator_dma_8x8_reference.json`，数据包的独立验收入口为 `scripts/verification/run_p1_006_reference.py`。[DMA 探针证据](../reports/P3-001/20261123-navigator-8x8-dma/summary.md)

P3-002 的内部参考实现位于 `ps/driver/asr_submit_mock.c` 和相邻私有头，覆盖 S02 固定表预检、S03 Buffer 生命周期及 S04 的提交交接面。正式内核、UAPI 和 HAL 文件仍按下表落位。[主机参考合同](spec/implementation/M5_P3_002_SUBMIT_MOCK.md) · [独立测试](../tests/dma/mock/test_submit_mock.c) · [复跑入口](../scripts/verification/run_p3_002_submit_mock.py)

Linux staging 驱动通过 `ps/driver/Makefile` 构建。内核私有类型在 `asr_staging_internal.h`，用户 smoke 在 `tests/dma/board/p3_002_staging_smoke.c`。[Linux staging 合同](spec/implementation/M5_P3_002_LINUX_STAGING.md) · [构建入口](../scripts/build/build_p3_002_staging.sh)

领航者 P3-002 板测通过 `ps/driver/dts/navigator-staging-test.dtso` 描述回环测试用的 DMA provider 与 staging 设备。已加载对应回环 bitstream、完成 provider 绑定后，由 `tests/dma/board/run_p3_002_target.sh` 核对身份并运行两个板级 smoke。[临时设备树](../ps/driver/dts/navigator-staging-test.dtso) · [板测入口](../tests/dma/board/run_p3_002_target.sh)

P3-004 的物理回环探针位于 `ps/driver/asr_dma_loopback.c`，经 `scripts/build/build_p3_004_dma_loopback.sh` 独立交叉构建。目标板通过 `tests/dma/board/run_p3_004_dma_loopback.sh` 校验测试硬件、模块结果和寄存器记录。[回环探针规格](spec/implementation/M5_P3_004_DMA_LOOPBACK.md)

P3-004 的联合探针位于 `ps/driver/asr_m6_joint_probe.c`。`pl/rtl/integration/` 包含 `navigator_m6_joint_top.v`、`navigator_m6_joint_probe.v` 和 `m6_joint_axis_stub.sv`，由 `scripts/build/build_navigator_m6_joint_probe.tcl` 接入领航者测试 BD。`scripts/model_preparation/generate_navigator_m6_joint_config.py` 从 `configs/verification/navigator_m6_joint_probe.json` 和 `ps/driver/dts/navigator-m6-joint-test.dtso.in` 生成设备树和映射常量。独立验证入口分别是 `scripts/verification/run_m6_joint_probe_rtl.py` 和 `tests/dma/board/run_p3_004_m6_joint_probe.sh`。[联合探针规格](spec/implementation/M5_P3_004_M6_JOINT_PROBE.md) · [实板证据](../reports/P3-004/20261124-navigator-m6-joint/summary.md)

V05-02 的 BTT19 候选复用同一 M5 执行器与 Linux HAL，显式选择 `ASR_BTT19_GROUP_EXEC`。M3 的 `generate_u3_btt19_group_profile.py --v05-platform` 生成配套 M6/M7 表、PS 头、DT 及平台 manifest。整机入口使用 `build_navigator_u3_group_board_refine.tcl --btt19` 与 `pl/rtl/integration/navigator_u3_btt19_group_board_top.sv`。独立末组发布判据位于 `tests/dma/v05_02_publication_oracle.py`。[BTT19 公共合同](spec/00_INTERFACE_CONTRACT.md#v05-02-btt19-固定组开发候选-v10)

P3-004 的异步联合探针复用同一硬件和 `asr_completion.c`。`ps/driver/asr_m6_async_probe.c` 提供测试文件设备，`ps/driver/asr_m6_async_test.h` 保存测试接口。构建入口为 `scripts/build/build_p3_004_m6_async_probe.sh`。`tests/dma/board/p3_004_m6_async_smoke.c` 和 `run_p3_004_m6_async_probe.sh` 核对文件关闭、完成事件、恢复及原始轨迹。[异步板测合同](spec/implementation/M5_P3_004_M6_ASYNC_BOARD.md) · [实板验收](../reports/P3-004/20261124-navigator-m6-async/summary.md)

| 子模块 | 源码或规划目标 | 文件责任 |
|---|---|---|
| M5.S01 | `ps/driver/asr_dma_provider.c` | DMA provider 适配。已有通道与分配设备选择 |
| M5.S02 | `ps/driver/asr_uapi.c`、`ps/driver/asr_fixed_submit.c`、`ps/include/asr_uapi.h` | 用户接口、可信固定表、快照提交和回执 |
| M5.S03 | `ps/driver/asr_buffer.c` | Buffer、handle 与 lease。已有 coherent allocation、TX 映射和 VMA 引用 |
| M5.S04 | `ps/pl_hal/job_planner.cc`、`ps/pl_hal/linux_staging.cc` | 固定 job 预检、拷贝计划、Linux staging 与显式固定提交 |
| M5.S05 | `ps/driver/asr_job_executor.c` | 顺序 work 执行及结果组装 |
| M5.S06 | `ps/driver/asr_completion.c`、`ps/driver/asr_completion.h` | 联合完成、期限和唯一终态。使用 [T-DMA-04 测试](../tests/dma/mock/test_completion.c) 和[复跑入口](../scripts/verification/run_p3_004_completion_tests.py) |
| M5.S07 | `ps/driver/asr_recovery.c` | 期限、停 DMA 与隔离恢复 |
| M5.S08 | `ps/driver/asr_audio_period.c`、`ps/driver/asr_audio_period.h` | 音频 period 的顺序、所有权和停止证明。使用 [独立测试](../tests/dma/mock/test_audio_period.c) 和[复跑入口](../scripts/verification/run_p3_005_audio_period_tests.py) |

P3-005 合成板测使用 `ps/driver/asr_audio_sg_probe.c`、`pl/rtl/integration/audio_sg_synthetic_source.sv` 和 `pl/rtl/integration/navigator_audio_sg_top.v`。`configs/verification/audio_sg_board_synthetic.json` 经 `scripts/model_preparation/generate_audio_sg_board_profile.py` 生成各语言配置和设备树。构建入口在 `scripts/build/`，板上执行器、独立 AWK 检查及宿主解析回归在 `tests/dma/board/`。[合成 SG 板级合同](spec/implementation/M5_P3_005_AUDIO_SG_BOARD.md)

P2-004 的有限采集控制使用 `ps/driver/asr_mic_finite_session.c/.h`，复用 M5.S08 的 period 状态。`tests/dma/mock/test_mic_finite_session.c` 构造采集和清理证据，复跑入口为 `scripts/verification/run_p2_004_mic_session_tests.py`。[采集控制合同](spec/implementation/M1_M5_P2_004_MIC_BOARD.md#62-asr_mic_finite_session精确内部api)

`ps/driver/asr_mic_archive.c/.h` 管理有限录音的只读 CPU 归档。独立 VFS 夹具和测试位于 `tests/dma/mock/`，构建和执行入口为 `scripts/verification/run_p2_004_mic_archive.sh`。[内核归档验收](../reports/P2-004/20261125-mic-ps-linux-archive/summary.md)

`ps/driver/asr_mic_capture_facts.c/.h` 读取并解码有限采集快照和 S2MM 停止证据。`configs/verification/mic_finite_board_test.json` 经 `scripts/model_preparation/generate_mic_finite_board_profile.py` 生成 PS 头。独立测试与复跑入口分别为 `tests/dma/mock/test_mic_capture_facts.c` 和 `scripts/verification/run_p2_004_mic_capture_facts.py`。[证据解码验收](../reports/P2-004/20261125-mic-ps-facts/summary.md)

`ps/driver/asr_mic_finite_dispatch.c/.h` 将有限模式参数、ARM 证据和最终快照绑定到既有 period/session 状态。独立模拟执行位于 `tests/dma/mock/test_mic_finite_dispatch.c`，复跑入口为 `scripts/verification/run_p2_004_mic_dispatch.py`。[执行次序验收](../reports/P2-004/20261125-mic-ps-dispatch/summary.md)

HAL 使用 `ps/pl_hal/Makefile` 生成用户态静态库。构建时从发布包生成 HAL 和内核两张表，分别为 `hal_projection_tables.inc` 与 `asr_kernel_projection_tables.inc`，保存在 `build/`。[固定提交合同](spec/implementation/M5_P3_002_FIXED_SUBMIT.md) · [同源表生成器](../scripts/model_preparation/generate_hal_projection_tables.py)

领航者固定投影板测使用 `ps/driver/asr_projection_exec.c`、`ps/include/asr_projection_exec_uapi.h` 和 `ps/pl_hal/linux_projection_backend.cc`，调用 HP0 上的 GEMM，范围为诊断配置的两处固定投影。板端及主机验收入口位于 `tests/dma/board/`。[HYBRID 配对板测流程](verification/NAVIGATOR_HYBRID.md)

### 3.6 M6 — 加速器控制

[实现规格](spec/implementation/06_ACCELERATOR_CONTROL_IMPL.md) · 任务：P3-003；P4-004。验证开发位置：`pl/tb/control/`、`pl/tb/integration/`。

| 子模块 | 合成配置源码 | 文件责任 |
|---|---|---|
| M6.S01 | `pl/rtl/control/axil_frontend.sv` | AXI-Lite 通道与提交 |
| M6.S02 | `pl/rtl/control/register_file.sv` | 寄存器、快照与命令 |
| M6.S03 | `pl/rtl/control/work_validator.sv` | 固定 work 校验 |
| M6.S04 | `pl/rtl/control/work_sequencer.sv` | 本地工作状态机 |
| M6.S05 | `pl/rtl/control/event_irq.sv` | 事件、首错与 IRQ |
| M6.S06 | `pl/rtl/control/control_counters.sv` | 字节与周期计数 |

### 3.7 M7 — 数据流与缓冲

[实现规格](spec/implementation/07_DATAFLOW_BUFFER_IMPL.md) · [8×8 供数合同](spec/implementation/M7_8X8_PROJECTION_FEED.md) · P4-001/003/004。验证开发位置为 `pl/tb/dataflow/`、`pl/tb/integration/`。

| 子模块 | 源码或规划目标 | 文件责任 |
|---|---|---|
| M7.S01 | `pl/rtl/dataflow/m7_projection_work.sv`、`m7_projection_feed.sv` | 8×8 工作响应、末片门控与本地分片调度 |
| M7.S02 | `pl/rtl/dataflow/m7_projection_feed.sv` | 8×8 包解析与段校验。串行参考 parser 规划为 `axis_ingress_parser.sv` |
| M7.S03 | `pl/rtl/dataflow/tile_ram.sv` | Tile 存储与读写提交 |
| M7.S04 | `pl/rtl/dataflow/operand_reader.sv` | A/B 配对供数 |
| M7.S05 | `pl/rtl/dataflow/result_store.sv` | 结果检查和存储 |
| M7.S06 | `pl/rtl/dataflow/axis_tx_packer.sv` | 输出打包与背压保持 |
| M7.S07 | `pl/rtl/dataflow/m7_projection_work.sv` | 8×8 首错、取消与静止屏障 |

8×8 供数的联合仿真入口为 [runner](../scripts/verification/run_m7_projection_feed.py)，测试顶层位于 [pl/tb/dataflow](../pl/tb/dataflow/tb_m7_projection_feed.sv)，独立综合入口位于 [scripts/build](../scripts/build/synth_m7_projection_feed.tcl)。

同一 runner 以 `--work-output` 执行 M7/M8 回放，以 `--joint-control` 执行 [Navigator 投影核心](../pl/rtl/integration/navigator_projection_core.sv) 的 M6/M7/M8 联合仿真。单独的结果叶子 bench 位于 [pl/tb/dataflow](../pl/tb/dataflow/tb_m7_result_tx.sv)，完整核心 OOC 入口位于 [scripts/build](../scripts/build/implement_projection_ooc.tcl)。[结果输出规格](spec/implementation/M7_8X8_RESULT_TX.md) · [集成规格](spec/implementation/M6_P4_004_PROJECTION_CORE.md)

P4-005 系统壳复用 `navigator_m6_joint_top.v` 与 `navigator_m6_joint_probe.v` 的物理接口，`PROJECTION_REPLAY=1` 接入真实投影核心。构建入口为 [Navigator BD Tcl](../scripts/build/build_navigator_m6_joint_probe.tcl)，`--board-wrapper` 回归覆盖物理地址与局部复位。ARM32 模块位于 [asr_projection_replay.c](../ps/driver/asr_projection_replay.c)，目标验收入口位于 [run_p4_005_projection_replay.sh](../tests/dma/board/run_p4_005_projection_replay.sh)。[系统回放合同](spec/implementation/M5_P4_005_NAVIGATOR_PROJECTION_REPLAY.md)

8×8 双缓冲候选的装载调度与分页 RAM 位于 [m7_projection_feed_overlap.sv](../pl/rtl/dataflow/m7_projection_feed_overlap.sv)。M7/M8 回放用 `--work-output --overlap-load` 选择，独立协议验证位于 [tb_m7_overlap_protocol.sv](../pl/tb/dataflow/tb_m7_overlap_protocol.sv)。[核心 OOC 入口](../scripts/build/implement_projection_ooc.tcl) 同样接受 `--overlap-load`。默认 V1 及 Navigator 板级配置使用串行装载。[候选合同](spec/implementation/M7_8X8_OVERLAP_CANDIDATE.md) · [对照结果](../reports/P4-003/20261125-gemm-overlap-eval/summary.md)

### 3.8 M8 — 计算引擎

PD-01 是默认关闭的独立 [prefill 与 decode v0.1 原型](spec/implementation/M8_PREFILL_DECODE_V01.md)。[局部入口](../pl/rtl/compute/m8_prefill_decode_top.sv) 复用原 OS 阵列，可选[八路 GEMV](../pl/rtl/compute/m8_pd_gemv.sv)。[传输核算](../scripts/benchmark/m8_prefill_decode.py) · [独立参考](../scripts/verification/run_m8_prefill_decode_oracle.py)。现有 W0 顶层、寄存器及 ASR 默认入口保持不变。

本轮选用共享阵列和分离供数调度（`ENABLE_PD=1, DECODE_IMPL=0`）。[整条 PL 路径吞吐审计](../reports/P4-001/20261212-pl-throughput/summary.md)分别核对 W0 作业窗口和共享原型的局部窗口。[周期模型与证据复核](../scripts/benchmark/pl_throughput.py) · [逐形状结果](../reports/P4-001/20261212-pl-throughput/shapes.csv)。

[PD-02 共享阵列供数及写回合同](spec/implementation/M8_SHARED_OVERLAP_V02.md)在 W0 增加可独立开启的 B 预取和 C 双行写回，在共享 PD 入口增加连续 decode、双区预取和结果队列。两个入口默认行为不变。[双投影实测周期与复跑](../reports/P4-001/20261212-pd02/summary.md) · [一键仿真](../scripts/verification/run_m8_shared_overlap.py) · [对照脚本](../scripts/benchmark/m8_shared_overlap.py) · [队列故障测试](../pl/tb/dataflow/tb_matrix_overlap_faults.sv) · [并发首错测试](../pl/tb/dataflow/tb_matrix_overlap_reject.sv)。

[PD-03 双读口合同](spec/implementation/M8_DUAL_HP_V03.md)沿用同一计算阵列。P0 由 HP0 和 HP2 分担权重，P1 在此基础上重叠 A 与首批 B 的读取。两个参数默认关闭。固定投影使用 [W3 供数](../pl/rtl/integration/matrix_w3_projection_input.sv)、[MMIO 台架](../pl/tb/dataflow/tb_matrix_w3_engine.sv)和[仿真入口](../scripts/verification/run_matrix_w3_engine.py)。可变形状使用 [PD 双路入口](../pl/rtl/integration/m8_pd_hp_top.sv)、[条带台架](../pl/tb/compute/tb_m8_pd_hp.sv)和[仿真入口](../scripts/verification/run_m8_pd_hp.py)。[故障检查](../pl/tb/dataflow/tb_matrix_w3_faults.sv) · [核算脚本](../scripts/benchmark/m8_dual_hp.py) · [周期对照与复跑](../reports/P4-001/20261212-pd03/summary.md)。

[Navigator W3 P1 板级候选](spec/implementation/NAVIGATOR_W3_P1.md)由 [W3 构建入口](../scripts/build/build_navigator_w0.tcl)选择 [HP2 只读互连](../scripts/build/navigator_w3_hp2.tcl)、[实现流程](../scripts/build/route_navigator_w3.tcl)和[独立导出](../scripts/build/export_navigator_w3_bit.tcl)。[读侧逐拍对比](../pl/tb/control/tb_matrix_panel_predecode.sv) · [生成 IP 台架](../pl/tb/dataflow/tb_navigator_w3_hp2.sv) · [判据](../pl/tb/dataflow/tb_navigator_w3_hp2.md) · [小测入口](../scripts/verification/run_navigator_w3_hp2.py) · [硬件交接检查](../scripts/verification/check_navigator_w3.py) · [实现记录与复跑](../reports/P7-003/20261212-w3-p1/summary.md)。

[逐拍验证](../pl/tb/compute/tb_m8_prefill_decode.sv) · [验证入口](../scripts/verification/run_m8_prefill_decode.py) · [关闭优先级](../scripts/verification/run_m8_prefill_decode_default_priority.py) · [W0 对照](../scripts/verification/run_m8_prefill_decode_w0_baseline.py) · [周期核算](../scripts/benchmark/summarize_m8_prefill_decode.py) · [开发结果与复跑](../reports/P4-001/20261212-pd01/summary.md)。

[实现规格](spec/implementation/08_COMPUTE_ENGINE_IMPL.md) · 任务：P4-001/002。验证开发位置：`pl/tb/compute/`、`pl/tb/integration/`。

16×16 混合 DSP/LUT 映射实验沿用 M8 RTL，通过 `DSP_ROWS` 选择 DSP 行数。[16×16 候选规格](spec/implementation/M8_16X16_ARRAY_CANDIDATE.md) · [性能评估](../reports/P4-001/20261126-m8-array-16x16/summary.md)

Navigator 16×16 双投影候选由 [M3 生成入口](../scripts/model_preparation/prepare_navigator_16x16.py) 生成改图、路由表和控制 ROM，通过 [独立回放](../scripts/verification/run_navigator_16x16_replay.py) 检查软件参考和联合 RTL。板级 17 位 BTT 参数与验收顺序见 [16×16 回放合同](spec/implementation/M5_NAVIGATOR_16X16_REPLAY_CANDIDATE.md)。

输出驻留原型由 `pl/rtl/compute/compute_engine_top.sv` 负责分片上下文、输入校验和结果响应，`pl/rtl/compute/systolic_array.sv` 负责错拍、PE 乘加和提交。独立验证位于 `pl/tb/compute/tb_systolic.sv`，复跑入口为 `scripts/verification/run_m8_systolic_tests.py`。[原型规格](spec/implementation/M8_SYSTOLIC_PROTOTYPE.md)

JTAG 板上自检电路与 VIO 顶层分别位于 `pl/tb/audio/` 和 `pl/tb/compute/`，板测约束在 `pl/constraints/`，构建与采集入口分别在 `scripts/build/`、`scripts/verification/`。[JTAG 复跑与适用范围](verification/PL_BOARD_SMOKE.md)

16×32 W4A8 频率自检位于 `pl/tb/compute/m8_w4_clock_board_smoke*.sv`，构建入口为 `scripts/build/build_m8_w4_clock_board_smoke.tcl`，JTAG 探测使用 `m8_w4_clock` 变体。[频率验证记录](../reports/P4-001/20261128-m8-clock-validation/summary.md)

| 子模块 | 折叠参考方案的源码目标 | 文件责任 |
|---|---|---|
| M8.S01 | `pl/rtl/compute/compute_context.sv` | 分片上下文与参数快照 |
| M8.S02 | `pl/rtl/compute/operand_latch.sv` | 操作数锁存与扩展 |
| M8.S03 | `pl/rtl/compute/folded_scheduler.sv` | 输出折叠调度 |
| M8.S04 | `pl/rtl/compute/mac_lanes_accumulator.sv` | 乘加通道与累加提交 |
| M8.S05 | `pl/rtl/compute/result_finalizer.sv` | 最终 bias、requant 或 cast |
| M8.S06 | `pl/rtl/compute/compute_response.sv` | 结果、响应和取消汇总 |

### 3.9 M9 — PS 应用服务与外部接口（规划）

串口 PC 工具入口为 `scripts/host/serial_app.py`，工作台、Linux 手动终端和 Profile 窗口位于 `scripts/host/serial_gui.py`、`console_panel.py`、`profile_window.py`。阶段 B 板端包装与串口适配位于 `ps/app/serial/`。独立测试位于 `tests/ps_only/serial_app/`、`tests/end_to_end/serial_app/`。P8-S01～S04 归属及实机边界见[串口规格](spec/09A_PS_SERIAL_PROTOTYPE.md)。

以下 8 个 M9.S 单元属于后续网口工作包，不是串口原型必须实现的模块清单。

[详细规格](spec/09_PS_APPLICATION_SERVICE.md) §3 是 M9.S01～S08 的逐文件归属，§14 是 P8-001～008 的执行合同。主代码位于规划的 `ps/app/service/`；配置为 `configs/application/`；API/schema fixture 为 `docs/spec/schemas/application_v1/`；独立测试为 `tests/ps_only/application/`、`tests/end_to_end/app_service/`。本次没有创建这些空源码目录。

M9.S01 配置/启动，S02 会话，S03 RuntimeBridge，S04 结果分发/codec，S05 持久journal，S06 HTTP/WS，S07 状态指标，S08 外部接收协议参考。M4/音频/驱动文件仍由原 owner 维护；服务进程只投递控制、消费结果与清理证据。协议schema由P8整合者唯一维护，M5 UAPI与M3模型profile不混入网络字段。

## 4. 公共文件与集成所有权

| 交付位置（尚未实现） | 唯一维护责任 | 约束 |
|---|---|---|
| `ps/include/asr_uapi.h` | M5.S02；集成任务审核兼容性 | 不复制一套用户态/内核态结构；范围、对齐、版本有测试 |
| `ps/include/asr_contract_generated.h` | M3.S07 同源生成 | 与 SV package、工作表、测试常量绑定同一 schema/profile/hash |
| `pl/rtl/common/asr_contract_pkg.sv` | M3.S07 生成；M6/M7/M8 消费 | packed 类型来自合同，不手抄宽度/ID |
| `pl/rtl/common/` 的 work ROM 数据/封装 | M3.S05/S07 生成表；M6.S03 消费 | 来源与发布 hash 明确；不写入 DDR 地址或用户指针 |
| `model/metadata/schemas/` | M3 维护 schema；接口相关修改联合 M5/M6 | schema 版本与消费者同步；不制造第二套部署 profile |
| `model/metadata/implementation_profile.json` 等交接元数据 | M3.S07 汇总；M1/M2/M5/M6/M7/M8 提供各自证据 | 真部署拒绝 TBD；生成头/SV/work 在同一清单内校验 |
| `pl/rtl/audio/audio_capture_top.sv` | M1 集成（P2） | 连接 M1 叶子、域及接口 |
| `pl/rtl/control/accelerator_control_top.sv` | M6 集成 | 连接 M6，不接管 DMA 编程 |
| `pl/rtl/dataflow/dataflow_top.sv` | M7 集成 | 连接 M7 和公共 M6/M8 通道 |
| `pl/rtl/compute/compute_engine_top.sv` | M8 集成 | 连接 M8 叶子和公共通道，当前接入脉动阵列原型 |
| `pl/rtl/top/`、`pl/bd/`、`pl/ip/` | P3/P4 系统集成 | 自定义连接、厂商 IP 源配置、HP/GP/时钟复位的职责分开 |
| `pl/constraints/board/`、`pl/constraints/timing/` | 板级/时序集成 | 来源、器件/板 revision、约束理由可追溯，实际值待核对 |
| `ps/driver/dts/` | M5 与板级集成 | Linux 硬件描述，与 BD 地址/中断/IP 身份匹配 |
| `pl/rtl/integration/navigator_audio_mic_*.{sv,v}`、`pl/constraints/navigator_audio_mic.xdc` | M1/M5 板级集成 | ES8388 到 Audio SG 的有限录音验证配置 |
| `ps/driver/asr_mic_live_probe.c`、`ps/app/audio/mic_live_cpu_only.cc` | M5 与 M2/M4 板级集成 | 一次性 SG 采集和 `CPU_ONLY` 流式验证，板测入口在 `tests/dma/board/` |
| `ps/driver/asr_audio_tx.c`、`ps/include/asr_audio_tx_uapi.h`、`pl/rtl/audio/navigator_audio_tx.sv`、`pl/rtl/audio/i2s_tx_serializer.sv` | M5 与 M11 板级集成 | 领航者固定 WAV 的 MM2S 与 I²S 播放。接口、配套构建与板测证据按 [P9-T03](spec/implementation/M11_P9_T03_NAVIGATOR_TX.md) 管理。 |
| `configs/` | 对应配置责任方；集成任务协调组合 | 板级身份/工具链/运行/验证输入，不复制接口常量 |
| `configs/model_preparation/fixed_source.json` | M3.S01 | 固定原模型发行资产、来源身份和文件 SHA-256 |
| `configs/verification/p1_pc_baseline.json` | P1 主机验证 | 原模型的 PC 波形/尾处理与 FLEURS 小样本清单 |
| `scripts/build/requirements-m3-pc-win64.txt` | P0-003 / P1 | Windows x64 PC 参考的 Python 依赖锁 |
| `scripts/build/setup_cloud_linux.sh`、`scripts/verification/run_cloud_checks.sh`、`.github/workflows/` | P0-003 / 集成 | [云端开发](CLOUD_DEVELOPMENT.md)的 Linux 工具安装、离线检查与证据归档 |
| 各源码目录的构建描述及 `scripts/build/` 调度入口 | 对应模块；P0-003/P1/P4 集成 | 真代码出现后建立，输出到 `build/` |

共享目录不表示共享同一文件所有权：M1.S01 与 M2 分别维护 `ps/app/audio/` 内各自文件；M3 负责 `reference_kernel.cc` 的数学，M4 负责 `pl_custom_op.cc` 的 ORT 调用与生命周期。跨模块改动先同步合同与引用，不另外复制一个“修正版”。

生成文件策略：生成器和 schema 是源；构建时先生成到独立工作区。经检查的头、package、ROM 可在以上规定位置发布为受控快照，记录来源/hash 并统一更新；不能在并行构建时悄悄改写共享快照。大型生成权重/模型留 `model/prepared/`，构建按 manifest 引用。

## 5. 测试、配置与产物流向

| 内容 | 唯一放置规则 | 详情 |
|---|---|---|
| 软件/驱动/系统测试 | `tests/`，不放产品源码；按模块表映射 | [测试目录](../tests/README.md) |
| RTL 激励、checker、断言、仿真顶层 | `pl/tb/`；公共 BFM/scoreboard 只维护一份 | [RTL 验证目录](../pl/tb/README.md) |
| 统一执行入口 | `scripts/verification/`、`scripts/benchmark/`；算法/用例本身仍在所属目录 | [脚本目录](../scripts/README.md) |
| 小型合成 Golden | `tests/golden/`，保留生成依据和预期值 | 与真实模型大 Golden 分开 |
| 真实模型、转换结果和真实 Golden | `model/original/`、`model/prepared/`、`model/golden/`；显式版本/run 输出 | [模型目录](../model/README.md) |
| 人工维护配置 | `configs/`；板级 XDC 和设备树留所属源码区 | [配置目录](../configs/README.md) |
| 外部源码及许可/补丁 | `third_party/`；清单固定版本和来源 | [依赖目录](../third_party/README.md) |
| 可再生成工作库/数据库/中间文件 | `build/<host或arm或pl或tests>/<配置或build_id>/` | [构建工作区](../build/README.md) |
| 核验后的 bitstream / 组合部署包 | `artifacts/bitstreams/<build_id>/`、`artifacts/deploy/<bundle_id>/` | [产物目录](../artifacts/README.md) |
| 可复现的运行证据 | `reports/<task_id>/<run_id>/`；引用确切输入/产物/profile/hash | [报告规则](../reports/README.md) |
| 临时文档编辑与一次性检查 | `work/`；正式依赖和工具不能仅留这里 | [工作记录](../work/README.md) |

流向为：受控源码/配置 → 构建工作区 → 校验 → 版本化模型/交付包；每一步执行证据写独立 run。包的发布状态与测试结果分开，放入某个目录不会自动产生 PASS。相对数据路径以 manifest 所声明根目录解析，不能依赖开发机当前目录。

## 6. 版本控制与现有文件处理

根目录 `.gitignore` 保留源码、规格、schema、小型固定测试数据、许可证、补丁、报告摘要和 manifest。`build/`、`artifacts/` 的生成内容、模型大文件、第三方下载副本、`reports/**/raw/` 和 `work/` 临时内容默认忽略，对应 README 和目录占位按规则保留。

不使用全局 `*.json`、`*.bin`、`*.log` 忽略，以免隐藏 ABI 元数据、小型 Golden 或关键证据。被忽略的数据也必须有来源/hash 和持久保存位置，不意味着允许删除。没有下载许可证或已选定依赖版本时只登记待办，不生成假的 dependency lock。

已有目录内容未迁移或删除：根目录总体设计原文保留，`docs/` 继续维护规范，`work/` 继续保存历史编辑文件。当前仅调整开发计划/实现入口的目录导航，并在 docs 总体设计末尾追加本次目录说明；其余模块规格不因目录创建改变行为。

## 7. 后续开发领取与状态

1. 从 P 任务和 S ID 选择工作项，读取父规格、实现规格、相关 requirement/test 与 TBD。
2. 在第 3～4 节的所属目录添加真实源文件及必要私有头；同步实现规格中任何经过论证的路径变更。
3. 将对应测试放入模块表指定目录，引用公共 oracle/固定输入，建立有明确环境及退出码的运行入口。
4. 在 `reports/<task_id>/<run_id>/` 留存实际证据，交付源码/profile/工具/输入的身份；按任务完成判据报告。

P0-002 的目录、文件归属、入口说明及忽略规则子项已建立。P0-001 环境/工具链/资料审计、依赖版本清单和 P0-003 可执行入口仍待完成；P0-002 整项及 G0～G5 不因此通过。本次没有源码/模型/驱动/RTL 实现、综合或板测，所有相关性能/资源实测值保持 TBD。

## 8. P9 TTS 增量的计划位置（2026-11-27）

[增量计划 §7](TTS_DEVELOPMENT_PLAN.md#7-文件归属与集成规则) 与三份规格给出具体任务归属。下表均为未来实现位置，本轮未创建空源码。

| 模块 / 单元 | 计划位置 | 所有权与交接 |
|---|---|---|
| M10.S01～S05 | `ps/app/tts/`；`scripts/model_preparation/freeze_tts_sources.py`；`scripts/benchmark/benchmark_tts.py` | 来源/profile、前端、引擎、worker、PCM与统计；固定一个 TTS，不更换 ASR manifest |
| M9.V01/V02 | `ps/app/voice/`，协作现有 `ps/app/runtime/` | 模式/计算许可和 ASR bridge；M4 owner 操作 stream |
| M9.V03 | 既有 `ps/app/serial/`、`scripts/host/serial_app.py` | 同一应用的 v2 扩展；不另建重复串口栈 |
| M11.S01～S03 | 既有 `ps/app/audio/` 中具名新增播放文件 | profile/数值/队列；共享 Codec owner 与采集侧协调 |
| M11.S04 / M5 | `ps/pl_hal/`、`ps/driver/`、`ps/include/` | TX DMA 适配、coherent lease/UAPI；M5 单一写入者 |
| M11.S05 | `pl/rtl/audio/`、`pl/tb/audio/` | AXIS/FIFO/I²S TX 与独立 monitor |
| M11.S06 / 集成 | 既有 BD/DT/XDC/profile 和板测入口 | 同一匹配镜像；先固定 WAV，再真实 TTS/采集切换 |
| M9.V04 / 验证 | `tests/ps_only/tts/`、`tests/ps_only/voice/`、`tests/end_to_end/voice/`，已有音频/DMA验证目录 | 独立数值与事件 oracle，host/RTL/ARM/Board 分层 |
| 模型配置 | `model/metadata/tts/`、`configs/runtime/tts/` | schema/manifest/小型配置可入 Git；大权重按原规则 |
| 运行证据 | `reports/P9-Txx/<run_id>/` | 命令、版本/hash、原始结果、指标与未决项 |

`docs/spec/09B_SPEECH_MODE_CONTROL.md`、`10_TTS_RUNTIME.md`、`11_AUDIO_PLAYBACK.md` 为行为权威，`docs/TTS_DEVELOPMENT_PLAN.md` 为任务入口。跨模块公共头、BD/DT/XDC 和 codec 配置仍由单一整合者合入；不以增加新模块为由复制共享类型或绕过原 M4/M5 所有权。


## 领航者 W3-P1 与 ASR v0.6 离线交接

[接入规格](spec/implementation/NAVIGATOR_W3_ASR_PREFLIGHT.md)与[上板指南](../reports/P7-003/20261212-w3-asr/board-guide.md)定义原生 SD 冷启观察、CPU 对照与 W3 作业边界。入口与原有文件识别程序共用 `ps/app/runtime/sherpa_file_main.cc`。专用传输在 `ps/pl_hal/linux_w3_ffn3_fd.cc`，UAPI 在 `ps/include/asr_w3_ffn3_uapi.h`，M5 编译期选择和映射门在 `ps/driver/asr_w3_ffn3_profile.h`、`asr_w3_admission.h`。默认关闭。

[离线复建](../reports/P7-003/20261212-w3-asr/reproduce.md)使用 `scripts/build/build_w3_asr_offline.py`、`scripts/verification/*w3_asr*.py`、`run_w3_ffn3_fd_port.py` 和 `scripts/run_w3_asr.sh.in`。板侧辅助程序与主机替身放在 `tests/ps_only/runtime/` 及其 `custom_op/`。中间件在 `build/w3-asr/`，离线交付放在 `artifacts/local/W3-ASR-<commit>/`，证据见[运行记录](../reports/P7-003/20261212-w3-asr/summary.md)。

## 领航者 W3-P1 独立矩阵板测

[RAM 单作业规格](spec/implementation/NAVIGATOR_W3_MATRIX_STANDALONE.md)与[放行步骤](../reports/P7-003/20261213-w3-matrix/board-guide.md)限定首个现场停点。控制器、PS-only ARM 平台和独立验证放在 [w3_standalone](../tests/dma/board/w3_standalone/)。[离线构建](../scripts/build/build_w3_matrix.py)、[板级身份 RTL 仿真](../scripts/verification/run_w3_matrix_rtl.py)、[复跑与封装](../reports/P7-003/20261213-w3-matrix/reproduce.md)和[证据](../reports/P7-003/20261213-w3-matrix/summary.md)共同绑定本地候选。中间件位于 `build/w3-matrix/`，旧版故障台架使用 `build/pd03/`，交付位置为 `artifacts/local/W3-MATRIX-<commit>/`。

## 领航者 W3-P1 单次上电分组

[六关组合](spec/implementation/NAVIGATOR_W3_PS_BATCH.md)与[现场范围](spec/implementation/NAVIGATOR_W3_PS_SCOPE.md)分开绑定。该版仅预留三组身份只读检查，六关留作离线候选。当前限制见下节。[交接单](../reports/P7-003/20261213-w3-ps-batch/board-guide.md)、[技术复核](../reports/P7-003/20261213-w3-ps-batch/review.md)和[复跑](../reports/P7-003/20261213-w3-ps-batch/reproduce.md)说明两份包、风险和回退。入口由 `scripts/verification/stage_w3_ps_batch.py` 和 `w3_matrix_ps_batch.tcl.in` 生成。同目录 `test_w3_ps_batch.py`、`replay_w3_ps_{batch,identity}.py`、`check_w3_ps_limits.py`、`run_w3_ps_batch.py` 负责核验，`check_w3_ps_batch.py` 与 `package_w3_ps_batch.py` 负责清单和封装。独立判据见 [batch_criteria.md](../tests/dma/board/w3_standalone/verify/batch_criteria.md)。临时目录为 `build/w3-matrix/batch-*`，本地交付为 `artifacts/local/W3-PS-<commit>/`。

## 领航者 W3-P1 目标端失联保护

当前暂停上电，旧三项不单跑，六关 HOLD。按[目标保护 v0.3](spec/implementation/NAVIGATOR_W3_PS_GUARD.md)、[检查表](../reports/P7-003/20261213-w3-ps-guard/checklist.md)、[路径审计](../reports/P7-003/20261213-w3-ps-guard/review.md)和[离线复跑](../reports/P7-003/20261213-w3-ps-guard/reproduce.md)交接。`tests/dma/board/w3_standalone/guard/guard.S` 与 `guard.ld` 仅用于独立 OCM 实验。`verify/ps7_sandbox.{S,c,ld}` 是隔离模拟器的 PS 表实验，判据见 `verify/guard_criteria.md`。构建脚本为 `scripts/build/build_w3_ps_guard.py`。统一入口 `scripts/verification/run_w3_ps_guard.py` 调用同目录 `audit_w3_guard_fsbl.py`、`replay_w3_guard_{fsbl,handoff,boundaries}.py`、`replay_w3_ps7_sandbox.py`、`test_w3_ps_guard.py` 和 `test_w3_guard_traces.py`。临时目录为 `build/w3-ps-guard/`。`package_w3_ps_guard.py` 生成 `artifacts/local/W3-GUARD-<commit>/` 下的离线证据和补丁。

## 领航者 W3-P1 六关独立超时与失联隔离

实机 HOLD，离线验证见[检查表](../reports/P7-003/20261213-w3-ps-containment/checklist.md)、[路径与风险](../reports/P7-003/20261213-w3-ps-containment/review.md)及[复跑](../reports/P7-003/20261213-w3-ps-containment/reproduce.md)。按[六关合同](spec/implementation/NAVIGATOR_W3_PS_CONTAINMENT.md)和[反馈资格](spec/implementation/NAVIGATOR_W3_PS_FEEDBACK.md)复核。`tests/dma/board/w3_standalone/contain/` 内有模拟用 ARM 程序、独立参考域监督器、回执资格和联仿台架，同级 `verify/containment_criteria.md`、`tb_w3_aon_guard.sv` 和 `tb_w3_hold_feedback.sv` 为独立判据与测试。统一入口 `scripts/verification/run_w3_ps_containment.py` 调用 `scripts/build/build_w3_ps_containment.py` 及验证目录下的 `test_w3_aon_guard.py`、`replay_w3_ps_containment.py`、`w3_aon_bridge.py` 和 `check_w3_ps_containment.py`。中间产物在 `build/w3-ps-contain/`。`package_w3_ps_containment.py` 在 `artifacts/local/W3-CONTAIN-<commit>/` 归档纯文本证据和补丁。无板级入口。

## 领航者 W3D1 r02 独立矩阵实测

[诊断版目录与离线复现](../tests/dma/board/w3_standalone/diag/README.md)收录真实使用的 PS7 生成脚本、U18 约束、双 HP 同步桥、原计算核心的诊断顶层及独立台架。[实板证据](../reports/P7-003/20261213-w3d-matrix/summary.md)记录同一次供电的一次易失装载、两个调试连接、实测时钟与两项 M=32 矩阵结果。原始回读和现场专用入口在本地 `artifacts/local/W3D1-9a061c74/`。不替代生产 W3-P1、正式失联保护或 GIC 中断验收。

[PS 发起与 GIC63 入口](../tests/dma/board/w3_standalone/diag/psirq/README.md)收录 Cortex-A9 裸机源码、构建和离线回放。[同次供电的实测记录](../reports/P7-003/20261213-w3d-psirq/summary.md)覆盖 CPU0 主动提交 FFN3、OUT、真实异常入口和中断清除。原始 ELF、会话和 DDR 证据在本地 `artifacts/local/W3D1-PSIRQ-d80e7681/`。该入口仅适用本轮 W3D1 r02 诊断状态。

[CPU0 分段计时与异常入口](../tests/dma/board/w3_standalone/diag/pstime/README.md)记录同一供电下连续三组 FFN3、OUT 与 GIC63 的运行契约和离线复现方式。[计时报告](../reports/P7-003/20261213-w3d-pstime/summary.md)分别列出 PL 周期、PS 提交至 ISR 和全量校验开销。原始核验包在本地 `artifacts/local/W3D1-PSTIME-0f4b3c87/`。

[PS 批量提交和完整内存校验](../tests/dma/board/w3_standalone/diag/psbatch/README.md)与[两轮同供电实测对照](../reports/P7-003/20261213-w3d-psbatch/summary.md)提供每项 146 帧的优化入口、原 202 帧完整路径和回放两份证据包的比较脚本。保留 r02 位流与两项 M=32 矩阵的全部数值检查。

[三模式 PS 离线开发与复现](../tests/dma/board/w3_standalone/diag/psmodes/README.md)及[离线报告](../reports/P7-003/20261213-w3d-psmodes/summary.md)覆盖 FULL、LIGHT、FAST 的 ARM 编译、故障注入和双 HP 矩阵 RTL 回放。保留 PSBATCH 原入口。[九组板测](../reports/P7-003/20261213-w3d-psmodes-board/summary.md)分别记录单项和组级吞吐，可用[离线复算脚本](../tests/dma/board/w3_standalone/diag/psmodes/verify/replay_board.py)核对实板证据包。

[缩短 EMIO 帧间等待](../tests/dma/board/w3_standalone/diag/psgap/README.md)保留既有长等待和完整校验入口。[同次供电实测](../reports/P7-003/20261213-w3d-psgap/summary.md)提供两版 FFN3、OUT 调用与整组数据、IRQ63 轨迹及双归档离线复算。

## J4 第 0 关离线准备

[G0.1 规格](j4/G0_SPEC.md)、[离线入口](j4/REPLAY.md)、[一次上电前置清单](j4/POWER_PLAN.md)与[证据和风险矩阵](../reports/J4/20261215-gate0/summary.md)共同记录 J3 配对边界。板级 plane 与 platform 的可选撤权保护在 pl/rtl/integration，混合 IP 和退休台架在 pl/tb/integration，独立判据在 tests/mai_j4，核验入口在 scripts/verification/recheck_mai_g0.py。scripts/build/audit_mai_g0_paths.tcl 只列时序查询或读取原 DCP，不负责编译部署。

### J4 N1 同版离线候选

- [正常矩阵规格](j4/N1_SPEC.md)、[首轮门槛和回退](j4/N1_FIRST_MATRIX.md)、[同机只读交接](../reports/N1/HANDOFF.md)、[本轮记录](../reports/J4/20261215-normal/summary.md)。
- 板级顶层仍在 pl/rtl/integration。scripts/build/ 下的 publish_mai_n1.py、run_mai_n1_review.py、review_mai_n1.tcl 与 pair_mai_n1.py 分别校验原生导出、复开时序和配对。D 盘本机原件在 artifacts/local/J4/N1/，保留旧 G0、r03 和 GE_PS。
- [工蜂 CLI 与板级 plane 仿真](../scripts/verification/run_mai_j2_link.py)及[同租约补充测试台](../scripts/verification/run_mai_n1_sequence.py)共享冻结输入。pl/tb/integration/mai_n1_pair.c 只用于后者。脚本 compare_mai_n1.py、audit_mai_n1.py、check_mai_n1_boot.py、check_mai_n1_fit.py 位于 scripts/verification/，独立判据在 [tests/mai_j4_n1/](../tests/mai_j4_n1/)。离线证据不放行硬件。

### J4 N2 真实矩阵通路的离线核对

- [规格](j4/N2_SPEC.md)、[一次联合会话前置与回退](j4/N2_FIRST_SESSION.md)、[只读交接](../reports/N2/HANDOFF.md)、[证据](../reports/J4/20261215-platform/summary.md)。
- scripts/verification/describe_mai_n2.py 生成 [N1 对应的单一设备视图](../reports/J4/20261215-platform/hardware-contract.json)。run_mai_n2_matrix.py 与 run_mai_n2_wire.py 分别验证工蜂公开入口和蜂巢 wire C 访问 N1 RTL，台架在 pl/tb/integration/mai_n2_*，原始运行目录在 build/j2-verify/，独立判据在 [tests/mai_j4_n2/](../tests/mai_j4_n2/)。不含现场操作。
- [同会话联合入口](../scripts/verification/run_mai_n2_joint.py)通过 pl/tb/integration/mai_n2_joint_io.h 交接状态。review_mai_n2.py 核对双方已绑定的两次离线结果和回退原件。联合入口的独立证据另列在 reports/J4/20261215-platform/。

## J4 N3 OBS1

- `pl/rtl/integration/{mai_n3_*,navigator_mai_n3}.sv` 接出 PS7 双 HP 队列与只读 EMIO 快照。保留 J3/N1 顶层。
- `scripts/build/*mai_n3*` 在 D 盘隔离目录构建并从同一布线检查点导出 XSA 和 bit。
- `scripts/verification/*mai_n3*`、`pl/tb/integration/mai_n3*` 与 `tests/mai_j4_n3/` 用于输入复核、联合仿真与独立检查。
- `reports/N3/HANDOFF.md`、`reports/J4/20261215-board/` 提供双方绑定文件、首次测试门槛和审核记录。产物留在 `artifacts/local/J4/N3/`。

## J4 N4 COLD1

- `pl/tb/integration/mai_n4_peer_transport.h` 与 `scripts/verification/*mai_n4*` 连接主机调用入口、受控的 GPIO 传输和模拟 DDR，核对 N3 布线与 N4 试验镜像。保持正式 RTL 和冻结接口不变。
- `tests/mai_j4_n4/` 存放独立判据与验证入口。原始记录在 `build/j2-verify/n4-normal-*/` 和 `build/n4-verify/`。
- `reports/J4/20261215-normal/N4-HANDOFF.md`、`platform-contract.json` 和 `n4-*` 为 N4 交接和证据；同目录 N1 记录保持原样。离线审核包在 `artifacts/local/J4/N4/`。
