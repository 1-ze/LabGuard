# ROI 与数据库设计 V1

## 1. ROI 坐标

- 使用归一化二维坐标，范围 `[0, 1]`。
- 多边形至少 3 个不同顶点。
- 不自动使用画面中央区域。
- 当前版本检查坐标范围、不同顶点、非零面积及非相邻边自交；接口最多100个顶点，末尾不重复首顶点。

## 2. scene 表

| 字段 | 说明 |
|---|---|
| scene_id | 场景唯一编号 |
| scene_name | 场景名称 |
| camera_id | 固定机位或摄像头编号 |
| reference_width | 标定画面宽度 |
| reference_height | 标定画面高度 |
| status | active/inactive |
| created_at | 创建时间 |

## 3. roi 表

| 字段 | 说明 |
|---|---|
| roi_id | ROI 唯一编号 |
| scene_id | 所属场景 |
| roi_type | operation_area/safety_passage |
| polygon_json | 归一化多边形 JSON |
| version | 同类 ROI 版本 |
| created_by | 标定人员 |
| created_at | 创建时间 |
| active | 是否为当前有效版本 |

## 4. analysis_task 表

| 字段 | 说明 |
|---|---|
| task_id | 任务编号 |
| mode | fixed_scene/temporary_upload/no_roi |
| scene_id | 可为空 |
| media_type | image/video |
| media_path | 文件路径 |
| temporary_rois_json | 临时 ROI，可为空 |
| status | pending/running/completed/failed |
| created_at | 创建时间 |

## 5. 版本规则

新增同类 ROI 时，旧版本保留但设为非活动状态。分析结果引用具体 `roi_id` 和 `version`，以便复现历史判断。

## 6. 图片与任务关联 V1.1

新增`media_asset`表，保存服务生成的`media_id`、相对路径、真实媒体类型、规范化MIME类型、宽高、字节数、SHA256及创建时间。原始文件名和EXIF不入库。

`analysis_task`新增`media_id`外键、`requested_risks_json`及`roi_snapshot_json`，通过增量迁移保留旧记录。固定场景任务保存创建时的ROI编号、版本及坐标快照，不随新区域版本改变；临时任务保存当前坐标。

旧任务新增字段为空，表示历史输入信息未记录，不补造版本或来源。旧`media_path`请求仍只做接口预检，不读取或验证任意本地路径；实际上传任务使用`media_id`。

## 7. 固定场景完整标定 V1.2

`scene`增量添加`reference_media_id`、`calibration_revision`、`calibration_status`、`calibration_note`、`calibrated_by`和`calibrated_at`。旧数据保留，状态默认为`legacy`；完整原子标定后为`valid`；视角变化或旧接口单区更新后为`invalid`。

场景修订号在完整标定、标记失效、单区修改时递增，是并发控制令牌；各ROI的`version`仍独立递增，不与场景修订号混为一谈。完整标定用一个事务保存两类区域和参考图，任一步失败全部回滚。
固定场景任务新增`scene_revision`和`scene_reference_media_id`。旧任务字段为空，新任务保存创建时的修订和参考图，不随场景更新改写。

事务使用`BEGIN IMMEDIATE`使修改串行化；读取完整标定时显式开启读事务以获取一致快照。参考：https://www.sqlite.org/lang_transaction.html 。

