# 接 API 前的本地风险个案评测

本轮用真实照片与视频评价风险候选和人工复核入口。共 14 个输入，包含 12 个先标注后冻结的测试个案、2 个诊断个案。测试覆盖 11 个来源组，视频按约 1 Hz 采样，共取得 26 张真实证据帧，包括 12 张独立照片。所有推理均在本机 CPU 上执行。复跑环境为 Windows 11（系统构建 26200）、Python 3.11.0、OpenCV 4.12.0、PyAV 16.0.1。ONNX Runtime 版本见预测文件。

## 复跑

用发布包的安装脚本配置环境后，在项目根目录执行：

```bat
.venv\Scripts\python.exe scripts\evaluate_local_risks.py --output eval-rerun
```

- [reference.json](reference.json) 包含逐案风险类型、标注、归一化区域、参考框或片段相对时间，也记录标注时间和开发来源组。[reference.sha256](reference.sha256) 保证脚本读取冻结后的同一份参考，脚本另行逐项检查素材字节的 SHA-256。
- [sources.json](sources.json) 记录来源、作者、版权许可及既往转码。两段 V003 衍生剪辑均归到同一个来源组，其他同源作品或帧同样按组计算。同一个源片的多个片段仍然只算一个独立来源。
- [predictions.json](results/predictions.json) 保留模型和规则哈希、每帧 PTS、原始目标框、原始观察以及合并事件。[metrics.json](results/metrics.json) 保留逐案匹配及人员、手机框的明细。复跑时的同机结果文件应和发布结果一致。

## 标注与匹配

Codex 先查看无框图片及实际视频，标注可见线索和场景边界，然后冻结参考文件并运行固定模型。标注只评价画面所呈现的线索。使用指定的人工 ROI，烟雾无需 ROI。已有历史 T 组及成员复核记录保留原状态，本轮只将其中若干来源已登记的媒体用于新的目视个案标注。当前仍缺少第二位成员的独立复核。

图片以同类候选和参考框 IoU ≥ 0.30 判为命中。视频以达到持续条件的同类事件和参考时间区间 IoU ≥ 0.30 判为命中。计数单位是一个素材、一个指定类别的可见线索。通常同一帧可能有多个观察，单个个案最多贡献一个 TP。额外候选仍保留在预测表，现场是否违规由人工确认。负例一旦产生相应层级的候选即计 FP。所有不确定和诊断样本都从二分类分母排除。对人员及手机，使用已有同类、置信度降序、一对一 IoU ≥ 0.50 的目标检测匹配脚本。完整视频不按相邻帧重复计入该目标检测统计。

R2 的室外烟雾与蒸汽、R3 的车站围挡和学校连廊、R4 的室内手机操作用于验证可见线索，场景均与目标教学实验室有差异。R1 样本来自研究实验室。已浏览过的两项烟雾案例列在诊断集。来源分组核对使用项目可追溯的素材来源及本轮规则开发记录，预训练模型的原始训练数据接触情况无法确定。

## 个案结果

| 类别 | 测试案例 | TP | FP | FN | TN | 不确定 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| R1 实验服 | 3 | 1 | 0 | 0 | 1 | 1 |
| R2 烟雾 | 2 | 0 | 1 | 1 | 0 | 0 |
| R3 通道 | 3 | 0 | 0 | 1 | 1 | 1 |
| R4 手机 | 4 | 0 | 0 | 1 | 2 | 1 |

这些计数只描述选定个案，样本量和场景覆盖不足以估计教学实验室的准确率。

- **EV01，时间合并。** 视频 5 帧，采样位置为 0、1.001、2.002、3.003、4.004 秒。左侧粉衬衣人员产生一条持续候选 E001，右侧另有一条候选 E002。两条记录均保存代表帧及起止时间。EV02 的白色实验服对照没有产生风险候选，EV03 的暗处和遮挡触发待人工复核。
- **EV04、EV05，烟雾误差。** EV04 的烟区很广，产生的小候选框与参考烟区 IoU 约 0.03，因此漏检。EV05 的堆肥蒸汽误报为待核查羽流。诊断例 EV14 的沸水蒸汽也产生候选。当前视觉规则对低彩度和软边缘敏感，仍需人工辨别烟、蒸汽和光影。
- **EV07、EV08、EV09，通道边界。** EV07 的施工围挡未被当前选定的 COCO 障碍物类别捕获。EV08 的连廊有行人经过，未产生占物候选。EV09 看不到足够通道地面，按缺少通道区提示人工核验。
- **EV10、EV11、EV12、EV13，手机边界。** EV10 的小手机未被检测到，导致手持线索漏检。EV11 手机静置桌面，未触发风险候选。EV12 只见手和手机，模型另报两个不符合本轮完整人员口径的人员框，需要人工确认。EV13 的真实手机显微镜演示产生五条时序证据不足的候选，均保留人工核对状态，科研用途来自来源上下文。
- **目标框子集。** 五张已标框的图片上，人员有 3 TP、2 FP、0 FN，手机有 2 TP、0 FP、1 FN。两个假阳性人员框均来自 EV12，手机漏检来自 EV10。模型分数为目标检测分数。

## 开发样例的复现

以下素材在规则开发或验收演示时已经查看或运行过。可以复现页面上的候选与时间证据，样例结果未进入冻结测试统计。区域顶点依次为左上、右上、右下、左下，坐标为图宽和图高的比例。

- **R2，发展中的室外烟柱。** 上传 [ab-A017.jpg](../../src/labguard/static/ab-A017.jpg)，仅勾选可见烟雾，直接运行。收到 1 条待核查羽流候选，能打开单帧与外框。照片为 Hila Shaked 的公开原片衍生图，经方向校正、缩小和 JPEG 重新编码。 [素材来源](https://commons.wikimedia.org/wiki/File:Carmel_Fire_Smoke_Habonim_031210.jpg) [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/)
- **R3，实拍视频的事件合并。** 从首页恢复历史任务 `DEMO-VIDEO-001`，或上传 [sprint-v002.mp4](../../src/labguard/static/sprint-v002.mp4)，仅勾选通道遮挡，画通道区 `[[0,.43],[.74,.43],[.74,1],[0,1]]`。候选记录含 1–7 秒的 6 帧和 4–15 秒的 11 帧。素材中的镜头会移动，演示区仅用于查看物件候选怎样合并。视频由美国疾控中心发布，取原片 1–17 秒，无音轨 H.264 转码。 [素材来源](https://commons.wikimedia.org/wiki/File:Stock_lab_footage.webm) [公有领域](https://creativecommons.org/publicdomain/mark/1.0/)
- **R4，手持和局部遮挡。** 上传 [D008.jpg](development/D008.jpg)，仅勾选手机使用，标操作区 `[[0,0],[1,0],[1,1],[0,1]]`，可恢复人员与手持手机的单帧待核查候选。D008 是家庭办公场景，按比例缩放为 1600×1068，未裁剪。再上传 [ab-A006.jpg](../../src/labguard/static/ab-A006.jpg) 并用同一区域，手及手机可见，躯干框需要人工排查。A006 按比例缩小并转为 JPEG。 [D008，Shixart1985](https://commons.wikimedia.org/wiki/File:Woman_using_smartphone_while_working_at_home_with_laptop_and_breakfast_on_the_desk.jpg) [A006，Nenad Stojkovic](https://commons.wikimedia.org/wiki/File:Close-up_of_a_woman_holding_a_mobile_phone._(51634339530).jpg) [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)
## 素材署名

同一素材的所有带框截图、帧和转码副本继承对应源文件许可。以下对应关系同时记录于结构化来源表，含变更和许可链接。

| 输入 | 作者或发布者及源文件 | 许可 |
| --- | --- | --- |
| EV01、EV13 | Accelerating Science Award Program，[Smartphone Becomes Microscope](https://commons.wikimedia.org/wiki/File:Smartphone_Becomes_Microscope.webm) | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) |
| EV02 | Murat Kizaibek，[A laboratory](https://commons.wikimedia.org/wiki/File:A_laboratory.jpg) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| EV03 | axventura，[Researcher at work in her laboratory](https://commons.wikimedia.org/wiki/File:Researcher_at_work_in_her_laboratory.jpg) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| EV04 | Юкатан，[Smoke Above Sintagma](https://commons.wikimedia.org/wiki/File:Smoke_Above_Sintagma.jpg) | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) |
| EV05 | Albarubescens，[Steam from compost heaps](https://commons.wikimedia.org/wiki/File:Steam_from_compost_heaps.jpg) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| EV06 | Government of California，[Smoke from Bear Fire in Oroville](https://commons.wikimedia.org/wiki/File:Smoke_from_Bear_Fire_in_Oroville.jpg) | [公有领域](https://creativecommons.org/publicdomain/mark/1.0/) |
| EV07 | JIP，[Corridor at Helsinki Central railway station blocked by construction in March 2025](https://commons.wikimedia.org/wiki/File:Corridor_at_Helsinki_Central_railway_station_blocked_by_construction_in_March_2025.jpg) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| EV08 | WrackAce，[Corridor of Laboratory School](https://commons.wikimedia.org/wiki/File:Corridor_of_Laboratory_School.jpg) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| EV09 | Cmglee，[Cambridge LMB lab](https://commons.wikimedia.org/wiki/File:Cmglee_Cambridge_LMB_lab.jpg) | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) |
| EV10 | Kristin Hardwick，[Woman texting on a smartphone](https://commons.wikimedia.org/wiki/File:Woman_texting_on_a_smartphone.jpg) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| EV11 | JESHOOTS.COM jeshoots，[White work table with notes, smartphone and laptop](https://commons.wikimedia.org/wiki/File:White_work_table_with_notes,_smartphone_and_laptop_(Unsplash).jpg) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| EV12 | Océanos y dados，源页另署 bohed、Pixabay，[Smartphone Use](https://commons.wikimedia.org/wiki/File:Smartphone_Use.jpg) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| EV14 | Plorpy2，[Boilingkettle](https://commons.wikimedia.org/wiki/File:Boilingkettle.jpg) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
