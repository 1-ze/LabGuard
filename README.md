# LabGuard — 实验室安全风险多模态视觉核查工作台

LabGuard 是一个面向教学与科研实验室场景的视觉安全风险核查系统，覆盖 **R1 实验服穿着、R2 可见烟雾、R3 安全通道遮挡、R4 操作区手持手机** 四类可见风险线索的识别、ROI 空间约束、视频时序关联、人工复核与离线报告导出。

本仓库在 **LabGuard 0.5.3** 基线架构上完成了 **DeepSeek 端到端多模态视觉推理改造**：默认使用 DeepSeek 多模态模型替代原有的 `YOLOv10n ONNX + OpenCV` 规则链路，并支持 **山东大学模型网关优先、失败自动回退 DeepSeek 官方接口** 的容错配置，同时保留原本地基线模式用于对照评测。

## 核心特性

- **DeepSeek 端到端多模态视觉判定**（[deepseek_vision.py](src/labguard/deepseek_vision.py)）
  - 默认后端 `LABGUARD_VISION_BACKEND=deepseek`，直接对单帧图像与归一化 ROI 多边形完成 R1–R4 端到端线索判定、定位框输出与视频时序合并。
  - **双通道自动回退**：默认按 `sdu,official` 顺序调度——优先调用山东大学模型网关（`SDU-AI/DeepSeek-V4-Flash`），遇不可达、鉴权异常、超时或格式拒绝时自动回退至 DeepSeek 官方多模态接口（`deepseek-flash`）。
  - 可通过设置 `LABGUARD_VISION_BACKEND=yolo` 切换回原本地基线进行配对复现。
- **Web 核查工作台与离线报告**：支持图片/MP4 上传、固定场景标定与版本快照、时间轴逐帧证据回看、人工修订保存、AI 文本辅助复核建议以及离线 HTML / PDF / JSON 报告导出。
- **严格凭据隔离**：所有 API Key 仅通过本地环境变量或已加入 `.gitignore` 的 `.env` 注入，仓库内绝不包含任何密钥，运行时亦防止凭据回显至日志或数据库。

## 40 图冻结数据集配对评测结果（DeepSeek vs YOLO 0.5.0 基线）

在 40 张来源去重且带 SHA-256 校验的均衡单帧测试集（R1–R4 每类 5 正 5 负，详见 [experiments/eval40/scores.json](experiments/eval40/scores.json) 与 [逐图结果.csv](experiments/eval40/%E9%80%90%E5%9B%BE%E7%BB%93%E6%9E%9C.csv)）上的实测配对结果如下：

| 风险类别 | YOLO 0.5.0 准确率 | DeepSeek 版准确率 | 准确率提升 | YOLO 0.5.0 F1 | DeepSeek 版 F1 | F1 提升 | DeepSeek (TP/FP/FN/TN) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **总体 (ALL, n=40)** | 62.50% | **95.00%** | **+32.50%** | 54.55% | **95.00%** | **+40.45%** | 19 / 1 / 1 / 19 |
| **R1 实验服 (n=10)** | 70.00% | **100.00%** | +30.00% | 66.67% | **100.00%** | +33.33% | 5 / 0 / 0 / 5 |
| **R2 可见烟雾 (n=10)** | 50.00% | **90.00%** | +40.00% | 44.44% | **88.89%** | +44.45% | 4 / 0 / 1 / 5 |
| **R3 通道占物 (n=10)** | 40.00% | **90.00%** | +50.00% | 0.00% | **90.91%** | +90.91% | 5 / 1 / 0 / 4 |
| **R4 手持手机 (n=10)** | 90.00% | **100.00%** | +10.00% | 88.89% | **100.00%** | +11.11% | 5 / 0 / 0 / 5 |

- 覆盖率：`40 / 40`（100%，0 弃权），共修复原基线错误 15 例（仅 2 例误差：`LG007` 烟囱排烟/蒸汽混淆、`LG035` 走廊边缘推车占道判定）。
- 40 张图全量推理消耗：输入 30,522 tokens、输出 1,946 tokens（合计 32,468 tokens），单图平均耗时 4.27 秒（中位数 3.71 秒）。

> 注：以上指标为固定单帧可见线索评测结果，不代表实际教学实验室长期违规率；系统所有输出均为辅助人工复核的线索，不作为自动处罚依据。

## 目录结构

```text
src/labguard/              FastAPI 后端、DeepSeek 视觉推理模块、时序合并、报告导出与 Web 前端
scripts/                   离线评测、交互启动、环境验证脚本
tests/                     单元测试与 DeepSeek 回退集成测试
docs/                      场景定义、标注规范、架构接口、DeepSeek 接入与素材署名文档
data/acceptance_eval/      14 例课程冻结个案集（含图/视频、参考标注、来源署名与基线结果）
experiments/eval40/        40 图均衡单帧评测脚本、冻结元数据与实测配对成绩
models/yolov10n_onnx/      原本地基线权重来源说明与 AGPL-3.0 协议（不含二进制权重文件）
.env.example               模型与 API 环境变量模板（请复制为本地 .env 后填入自己的密钥）
```

## 快速开始（Windows / Python 3.11）

1. **安装依赖**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
   ```
2. **配置模型与 API Key**（切勿将真实 `.env` 提交到 Git）
   ```powershell
   Copy-Item .env.example .env
   # 编辑 .env，填入 DEEPSEEK_SDU_API_KEY（首选）和/或 DEEPSEEK_OFFICIAL_API_KEY（备选回退）
   ```
3. **启动本地工作台**
   ```powershell
   ._start_demo.cmd
   # 或使用交互式密钥启动脚本：
   ._start_with_api.cmd
   ```
   启动后访问 `http://127.0.0.1:8020/`（Swagger 文档：`http://127.0.0.1:8020/docs`）。
4. **运行单元测试与离线评测**
   ```powershell
   $env:PYTHONPATH = "$PWD\src"
   .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_deepseek_vision.py" -v
   .\.venv\Scripts\python.exe scripts\evaluate_local_risks.py --output eval-deepseek
   ```

## 素材许可与安全边界

- 仓库内置样例与冻结测试集的原始作者、出处与 CC / 公有领域许可均完整登记在 [docs/23_素材和模型.md](docs/23_%E7%B4%A0%E6%9D%90%E5%92%8C%E6%A8%A1%E5%9E%8B.md) 与 [data/acceptance_eval/sources.json](data/acceptance_eval/sources.json)。
- 本服务默认仅监听 `127.0.0.1`，无公网鉴权，请勿直接暴露至公网。
