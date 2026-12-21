# 操作手册

在 ai-video-repair 文件夹中运行。视频路径可以是绝对路径，含空格时给路径加引号。所有输出目录都要用尚不存在的新名字。示例以 input.mp4 为例。

## 准备环境

在隔离环境安装依赖。终端已有符合版本的 Python 和依赖时可直接执行后续命令。

```sh
python -m venv .venv
```

Windows PowerShell 用 `.venv\Scripts\python.exe` 代替后续的 python，macOS / Linux 用 `.venv/bin/python`。

```sh
python -m pip install -r requirements.txt
python scripts/repair.py inspect input.mp4
python scripts/repair.py inspect input.mp4 --out overview --count 12
```

面向本地、方形像素、8 位 SDR、恒定帧率、偶数宽高的常规短视频。推荐 MP4、H.264、单路 AAC 音轨，视频与音频从零同步开始。只复制第一条音轨，不复制字幕、章节、封面或其他流。没有声音的输入按无声视频导出。先把可变帧率、带转向信息、HDR、长时间轴或特殊封装转换成兼容的工作副本。脚本的输入检查不能识别所有异常时间戳。若无法复制原音轨，请使用单独的兼容副本，不要静默删除音频。

## 定位具体帧

播放原片，先定位时间再看相邻画面。帧号从 0 计，24 fps 下的 20.25 秒对应第 486 帧。截取第 484、485、486 帧的完整 PNG 和小图表。

```sh
python scripts/repair.py inspect input.mp4 --start 484 --end 486 --count 3 --full --out inspect-blink
```

打开 contact.png，再看 frame-486.png 等原尺寸文件。取能包住局部和周围参照物的正方形。坐标从左上角算，x 向右，y 向下。缩略图上量到的坐标必须换算回原片像素。

## 做输入拼图

每个 --box 依次写帧号、x、y、边长。每组按时间顺序给 1 至 3 个框。下面数字来自一段 1920 × 1080、24 fps 的转头动作，换视频要重新量。命令应整行执行。

```sh
python scripts/repair.py prepare input.mp4 --box 484,777,11,298 --box 485,743,62,306 --box 486,696,112,314 --side 576 --out blink
```

检查 location-*.png 中的红框。input.png 是一张 1728 × 576 的无缝横图，plan.json 保存源片指纹、坐标和尺寸。不要把带红框的定位图送去重绘。个别工具不支持 3:1 时，改用一个 --box 和 --side 1024，按帧分别准备。服装和面部需要不同蒙版时分别建组。

## 让图像工具补画

使用已获授权、支持参考图编辑的工具。把 input.png 与可选角色参考图按顺序提供给模型。可参考 [提示词](prompts.md)。案例使用 Nano 3，1K 档，自定义 1728 × 576，一张输出。这组参数不是其他服务的通用配置。把已核实的结果存为 blink/redraw.png。每格必须是正方形且等宽，不能有外框、间距或文字。输出可等比例缩放。若比例失真、裁掉了原图或脸的角度变化过大，先处理这些问题。

## 限定修复区域

默认遮罩是中心柔边椭圆，适合正中面部。偏心目标、横向手势和不规则饰品，推荐在任意图像编辑器中用 redraw.png 作底，新建黑底图层，软白笔涂出需要替换的位置，避开发丝与遮挡物。隐藏底图，把画好的黑白图层单独导出成同尺寸、不透明、8 位灰度 mask.png。白色保留重绘，黑色保留原片，灰色混合。四周还会自动做少量羽化。蒙版坐标应与对齐目标即原片位置一致。

## 合成与检查

```sh
python scripts/repair.py render input.mp4 --job blink --align 0.04 --out result
```

多个任务示例，衣领先合，面部后合。存在重叠时后者覆盖前者的相应部分。

```sh
python scripts/repair.py render input.mp4 --job collar --job blink --out combined
```

脚本把每格缩回原大小。OpenCV DIS 估计同一帧的新旧局部像素位移，默认施加估计值的 4%，并限制位移幅度。它不把单帧传播到其他帧。细线扭曲时试 --align 0，允许范围 0 至 0.25。若出现重影，先缩小替换范围；若动作不对，重新选帧或改重绘图。程序会轻微校正局部低频颜色。

输出 repaired.mp4 和 compare-帧号-层序.png。对比图左侧是本层处理前，右侧是本层处理后。视频重新编码为 H.264、BT.709，未修区域也会有轻微编码差异。打开成片回看动作衔接。不要在旧输出上反复压制。

```sh
python scripts/repair.py inspect result/repaired.mp4 --start 482 --end 488 --count 7 --out verify
```

遇到错误后保留工作目录。若只需重新合成，可复用已经准备好的任务目录并指定新的 --out，无需重新调用模型。
