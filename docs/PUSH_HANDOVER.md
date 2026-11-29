# GitHub 发布交接说明（PUSH HANDOVER）

准备完成时间：2026-11-29
发布目录：`D:\基于三维语义感知与agent的无人机自主巡检系统\release\UAV-Inspect-Agent`
本地提交：`490f129`（初始）+ `8de535c`（审计报告）
文件数：102 · 体积：1.2 MB

---

## 当前状态：已就绪，待凭证

发布包已全部准备好并通过敏感信息扫描（CLEAN）。**唯一阻塞是 GitHub 认证**：

| 检查项 | 结果 |
|---|---|
| `gh` CLI | **未安装** |
| `GITHUB_TOKEN` / `GH_TOKEN` 环境变量 | 未设置 |
| Windows 凭据管理器 | 无 github / git 条目 |
| `.git-credentials` | 不存在 |
| 本地 SSH 私钥 | 存在（`~/.ssh/id_rsa`，指纹 `SHA256:Iol3h0CtfTVFSuMyowjSTWA0P8yO+FpKu9vsZRGfllo`） |
| SSH 到 `ssh.github.com:443` | 传输可达，但 **`Permission denied (publickey)`** → 该密钥未注册到账号 |
| `github.com:22` | 被网络侧关闭（`Connection closed by 198.18.1.22`） |
| `api.github.com` | 可达但 **403 rate limit exceeded**（共享出口 IP 被限流） |

---

## 方案 A：使用 Personal Access Token（推荐，最快）

1. 在 GitHub 生成一个 **fine-grained / classic PAT**，至少勾选 `repo`（创建私有仓库 + 推送）。
2. 在本机设置（只在当前会话，不写入仓库）：

```powershell
$env:GITHUB_TOKEN = "<你的PAT>"
```

3. 我随后执行（或你自行执行）：

```powershell
cd "D:\基于三维语义感知与agent的无人机自主巡检系统\release\UAV-Inspect-Agent"

# 1) 创建私有仓库（若用 API；受 403 限流影响时改用网页新建）
Invoke-RestMethod -Method Post -Uri https://api.github.com/user/repos `
  -Headers @{ Authorization = "Bearer $env:GITHUB_TOKEN"; "User-Agent" = "uav-agent" } `
  -ContentType "application/json" -Body (@{
      name = "UAV-Inspect-Agent"; private = $true
      description = "Embodied UAV inspection agent: local LLM decision + remote robot tool server, 5 workbenches"
      topics = @("llm-agent","function-calling","robotics","ros","px4","gazebo","point-cloud","uav")
  } | ConvertTo-Json)

# 2) 推送（禁止 force push）
git remote add origin https://github.com/zrjyyds/UAV-Inspect-Agent.git
git push -u origin main
```

## 方案 B：注册 SSH 公钥

1. 将下面这把公钥加入 GitHub → Settings → SSH and GPG keys：

```
（见 ~/.ssh/id_rsa.pub，指纹 SHA256:Iol3h0CtfTVFSuMyowjSTWA0P8yO+FpKu9vsZRGfllo）
```

2. 由于 22 端口不可用，需通过 443 端口推送：

```powershell
git remote add origin ssh://git@ssh.github.com:443/zrjyyds/UAV-Inspect-Agent.git
git push -u origin main
```

---

## 仍需 Owner 确认的两件事

1. **README v2**：`UAV-Inspect-Agent-README-v2.zip` 在本机未找到（已搜索 Downloads / Desktop /
   Documents / 用户目录）。当前 README 已按新版要求重写（仅项目名/简介/技术栈 → 五个模块 +
   截图 → 架构图 → 仓库结构 → 快速开始 → 状态与边界；已删除测试数量、通过率、Token、门禁、
   开发日志与事故记录）。若仍需使用 v2 压缩包，请提供文件路径，我直接替换。

2. **成果公开权限**：仓库将创建为 **Private**，未经你明确授权不会转 Public。
   如需 Public，请在发布后明确指示。

---

## 发布后核验清单（凭证就绪后我会执行）

```
[ ] 仓库 URL 可访问（Private）
[ ] 默认分支 main
[ ] README 图片正常渲染（docs/screenshots/*.png）
[ ] docs 内 5 篇文档链接可点开
[ ] Topics 已设置
[ ] 提交 SHA 记录
[ ] 原始研发仓库未被修改（远程 28eb60c / 本地 bb06b88）
```
