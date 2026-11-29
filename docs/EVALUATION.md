# V1.0 测试与技术指标

## 1. 回归

```
远程 tests/p3：112 项全部通过（最近一次 REG_RC=0）
五页面导航：Chromium CDP 真实点击 20/20 通过
数据存储 E2E：11/11（筛选/组合查询/分页/时间范围/帧读回/SHA256/空结果/非法范围）
三维预览：tsfile 11,935 点 / bag 15,087 点，SHA256 校验通过，旋转缩放可用
```

## 2. 数据资产（实测扫描）

```
ROS Bag 106 个 · TsFile 100 个 · PCD 625 个 · 合计 19.08 GB · 实验记录 11 条
411 帧完整 TsFile：索引 37,832 B + 外部载荷 195,839,072 B，逐帧 SHA256 全部匹配
```

## 3. 感知

```
inspection 模型（ResPointNet++ height-only，25.45 M 参数）
  验证 4 场景：val OA 0.9578 / mIoU 0.8229
  55 场景 holdout（450,560 点）：OA 0.9549 / mIoU 0.8265
  无人机 13,898 点地图推理：5 类非退化输出，均值置信度 0.833，耗时 0.8 s
语义质量状态：DOMAIN_UNVERIFIED_PREDICTION / CLASS_MAPPING_UNVERIFIED（未用于设备识别）
```

## 4. Agent（真实 DeepSeek）

```
Owner 原任务：SUCCESS，7 步 / 50,490 tokens / 8 次请求 / 7 条证据
T1（定向）：PARTIAL（报告工具首次空证据 → 重试成功，验证错误恢复）
T3（定向）：SUCCESS，4 步 / 11,673 tokens
开放式 T2/T4/T5/T6：BUDGET_EXCEEDED（10 步未收敛）
负向：401 / unknown_tool / missing_args / bad_type / path_traversal /
      取消 / 超预算 / 远程断开(REMOTE_UNAVAILABLE) 全部按预期
```

## 5. 仿真运动（历史已验收）

```
三段闭环飞行：半径 0.246 / 0.239 / 0.249 m，高度≈0.61 m，8 阶段全 True
异常中止：流中断 → AUTO.LAND → 解除武装，z_before_abort 0.303 m
包络：机体半径 0.3835 m，安全间距 0.883 m
实时率：订阅者接入后 RTF 0.98 → 0.31（联合 SLAM 的主要瓶颈）
```

## 6. 未达标项

```
GT↔SLAM 时空标定：BLOCKED（共同时间样本 0）
类别 0..4 语义映射：NOT_VERIFIED（无定义文件）
跨域语义评价：BLOCKED（依赖上面两项）
LEVEL 2/3 具身闭环：未执行
```
