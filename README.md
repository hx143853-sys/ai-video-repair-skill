# AI 视频局部修复 · Agent Skill

用同一时间点的画面做对比，保留原来的运镜和表演，集中处理 AI 视频中一闪而过的糊脸、眼睛跳动、手指交叠和小饰品变形。

**第一次用，下载 [小红书上手包](https://github.com/hx143853-sys/ai-video-repair-skill/releases/latest/download/ai-video-repair-xhs.zip)。** 里面有完整 Skill、中文说明和三条可直接复制的指令。只要技能目录可以下载 [标准版](https://github.com/hx143853-sys/ai-video-repair-skill/releases/latest/download/ai-video-repair.zip)。

## 把这段话发给 Agent

> 请读取 ai-video-repair/SKILL.md，先检查我提供的视频。找一个最明显的局部问题，给我看定位图和裁切方案。保留原动作、镜头和音轨。有我授权的图像编辑工具就进行局部重绘，否则先导出拼图和提示词，等我提供重绘图。把结果和原片左右并排给我看，通过后再做后续镜头。

## 使用条件

- Agent 需要能读取本地文件、运行 Python 3.10+。依赖为 OpenCV、NumPy 和 FFmpeg。安装见[操作手册](ai-video-repair/references/workflow.md)。
- 解压后保留完整的 `ai-video-repair` 目录。可以直接让 Agent 读取目录中的 `SKILL.md`，也可安装到支持 Agent Skills 的工具中。Codex 个人技能目录通常为 `~/.codex/skills/ai-video-repair/`，新会话中用 `$ai-video-repair` 调用。
- 本包没有内置生图模型或任何账号凭据。重绘需要自己的图像编辑能力或已有重绘图。脚本不会自行请求付费模型。若使用第三方模型，先确认允许发送的内容和费用。
- 只处理自己有权使用的素材。分享给别人时转发干净的原始下载包，不要连同工作目录一起发送。

## 一次眨眼怎么修

一段 24 fps 的视频里，第 484 帧侧转，第 485 帧闭眼，第 486 帧重新睁开。把每帧的面部裁成方形，记录坐标。三块分别缩放到 576 × 576，横向拼成 1728 × 576。让模型按顺序重画，保持中间一格闭眼。回贴前把三格切开，分别缩回原始尺寸。

| 步骤 | 谁来做 | 输出 |
| --- | --- | --- |
| 找到问题时刻 | Agent 查看 `inspect` 输出的帧号和接触表 | `contact.png` |
| 选区、定位、拼图 | Agent 量坐标，运行 `prepare` | `input.png`、定位图、`plan.json` |
| 重画与审图 | Agent 使用获授权的工具，或手动导入 | `redraw.png`、可选 `mask.png` |
| 微调、融合、导出 | `render` 用 DIS 光流校正局部，软蒙版融合，FFmpeg 编码 | `repaired.mp4`、同帧对比 PNG |

默认只改明确选择的帧。光流在同一帧的新旧局部之间做微调。相邻帧也有缺陷时，要增加任务组，不能指望一个静止姿势自动修好全片。适合常规恒帧率 SDR 短片。视频重新编码，只尝试复制第一条音轨。原文件保留。

[Skill 入口](ai-video-repair/SKILL.md) · [命令与排错](ai-video-repair/references/workflow.md) · [重绘提示词](ai-video-repair/references/prompts.md) · [中文上手说明](xhs/先读我.txt)
