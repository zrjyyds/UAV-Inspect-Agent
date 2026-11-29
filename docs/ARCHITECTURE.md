# V1.0 系统架构

## 1. 总览

```
┌──────────────────────── Windows 本地（决策中心） ────────────────────────┐
│ 浏览器 http://127.0.0.1:18765/                                          │
│   ├─ /agent, /api/agent/*   → 本地 Agent 服务（Python 标准库）          │
│   └─ 其他页面/接口          → 反向代理 127.0.0.1:18767                   │
│                                                                         │
│  Agent 服务：agent_core(多轮/预算/取消/Trace) + config_store(DPAPI)      │
│              + remote_client(工具发现/调用/断线检测)                     │
│  模型：DeepSeek（OpenAI 兼容），API Key 仅存本机 DPAPI                   │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ SSH 正向隧道（无反向转发）
                    18766 → 远程 18766  18767 → 远程 8765
┌───────────────────────────────┴──── Linux 远程（执行中心） ──────────────┐
│ robot_tool_server 127.0.0.1:18766  （19 工具 · Bearer 令牌 · 白名单）    │
│   ├─ 数据类：list_experiments / search_data_assets / get_bag_info        │
│   │          query_tsfile / get_pointcloud_frame / list_maps             │
│   │          verify_data_integrity / get_data_provenance                │
│   ├─ 感知类：query_map_region / query_coverage / list_semantic_maps      │
│   │          query_semantic_map / query_sensor_data                     │
│   ├─ 规划类：plan_scan / plan_inspection / validate_path                │
│   └─ 行动类：execute_waypoints（仅 OFFLINE_SIMULATION）/ query_task_status│
│              / cancel_task / generate_report                            │
│                                                                         │
│ p3_web 工作台 127.0.0.1:8765（/capture /storage /planning /semantic      │
│   /preview /agent + /api/data/*）                                       │
│ 数据层：data_service / data_query / frame_decode / p2_tsfile / map_manager│
│ 感知：ResPointNet++-Geo（height-only）+ inspection_ckpt                 │
│ 仿真：PX4 SITL + Gazebo 11 + MAVROS + A-LOAM（隔离 master 11345）        │
└─────────────────────────────────────────────────────────────────────────┘
```

## 2. 分层职责

| 层 | 职责 | 确定性 |
|---|---|---|
| 本地 Agent | 自然语言任务、模型选择、多轮决策、证据汇总、报告 | 非确定（LLM） |
| 远程工具服务 | 工具执行、参数校验、数据/质量/运动门禁 | 确定 |
| 数据层 | 资产索引、Bag/TsFile/PCD 查询、完整性校验 | 确定 |
| 执行层 | PX4/MAVROS 控制、安全包络、异常中止 | 确定（LLM 不可绕过） |

## 3. 关键合同

- 工具信封：`{ok, data|error, source, quality, frame, version, remote, request_id}`
- 时间合同：`tsfile.time` = 纳秒仿真时间；bag 索引时间 = LiDAR header + 6~7 ms
- 质量状态：`DOMAIN_UNVERIFIED_PREDICTION` / `CLASS_MAPPING_UNVERIFIED` / `UNVERIFIED_REFERENCE`
- 运动等级：`OFFLINE_SIMULATION` < Gazebo 仿真 < 真机（本轮仅前两级）
