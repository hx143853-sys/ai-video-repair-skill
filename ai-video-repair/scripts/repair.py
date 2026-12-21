"""Local-only frame sheets, masked compositing and video export. Python 3.10+."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import cv2 as cv
import numpy as np

cv.setNumThreads(3)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ffmpeg():
    if os.environ.get("IMAGEIO_FFMPEG_EXE"):
        return os.environ["IMAGEIO_FFMPEG_EXE"]
    if shutil.which("ffmpeg"):
        return shutil.which("ffmpeg")
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def local(path):
    require(not str(path).startswith(("//", "\\\\")), "仅处理本地文件")
    f = path.resolve(strict=True)
    require(f.is_file(), "需要本地普通文件")
    return f


def save(path, image):
    ok, data = cv.imencode(".png", image)
    require(ok, "无法编码 PNG")
    with path.open("xb") as f:
        f.write(data.tobytes())


def read(path):
    data = cv.imdecode(np.fromfile(local(path), np.uint8), cv.IMREAD_UNCHANGED)
    require(data is not None and data.dtype == np.uint8, "需要 8 位 PNG 或 JPEG")
    if data.ndim == 2:
        return cv.cvtColor(data, cv.COLOR_GRAY2BGR)
    if data.shape[2] == 4:
        require(data[:, :, 3].min() == 255, "重绘或蒙版含透明通道，请先铺实背景")
        return data[:, :, :3].copy()
    return data


def folder(path):
    require(not path.exists(), "输出目录已存在，请换一个新目录，避免覆盖上次结果")
    path.mkdir(parents=True)


def probe(src):
    require(src.suffix.lower() in (".mp4", ".mov", ".mkv"), "只接受本地 MP4、MOV、MKV")
    args = [ffmpeg(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
            "-i", str(src), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-"]
    p = subprocess.run(args, stderr=subprocess.PIPE, text=True, errors="replace")
    require(p.returncode == 0, "FFmpeg 无法解码视频")
    header = p.stderr.split("Stream mapping:")[0]
    video = next((s for s in header.splitlines() if "Video: " in s), "")
    require(not re.search("smpte2084|arib-std-b67|bt2020|p10le|p12le", video),
            "请先导出 8 位 SDR 副本，避免 HDR 和色彩误差")
    require("rotation of" not in header, "请先把旋转信息烘焙到画面，导出正向副本")
    require(not re.search(r"SAR (?!1:1\b)\d+:", video), "请先转为方形像素")
    cap = cv.VideoCapture(str(src), cv.CAP_FFMPEG)
    try:
        require(cap.isOpened(), "OpenCV 无法读取源视频")
        w, h, n = [int(cap.get(k)) for k in (3, 4, 7)]
        fps = cap.get(cv.CAP_PROP_FPS)
        require(0 < w <= 8192 and 0 < h <= 8192 and w % 2 == h % 2 == 0,
                "需要宽高为偶数、单边不超过 8192 的画面")
        require(n > 0 and 1 <= fps <= 120, "请先导出恒定帧率视频")
        # Check presentation timestamps, including NTSC rates with millisecond rounding.
        times = []
        if hasattr(cv, "CAP_PROP_PTS"):
            for i in range(min(n, 180)):
                if not cap.grab():
                    break
                times.append(cap.get(cv.CAP_PROP_POS_MSEC))
        if len(times) > 3 and times[-1] > times[0]:
            err = np.diff(times) - 1000 / fps
            require(abs(err).max() < 2.5, "检测到不规则时间戳，请先转为恒定帧率")
        rate = str(Fraction(fps).limit_denominator(100000))
        return dict(width=w, height=h, frames=n, rate=rate)
    finally:
        cap.release()


def stream(src, meta):
    w, h = meta["width"], meta["height"]
    size = w * h * 3
    args = [ffmpeg(), "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
            "-i", str(src), "-map", "0:v:0", "-fps_mode", "passthrough",
            "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    p = subprocess.Popen(args, stdout=subprocess.PIPE)
    try:
        while True:
            b = p.stdout.read(size)
            if not b:
                break
            require(len(b) == size, "解码帧不完整")
            yield np.frombuffer(bytearray(b), np.uint8).reshape(h, w, 3)
        require(p.wait() == 0, "解码中断")
    finally:
        if p.poll() is None:
            p.terminate()
        p.stdout.close()
        p.wait()


def pick(src, meta, wanted):
    selected = {}
    frames = stream(src, meta)
    try:
        for i, frame in enumerate(frames):
            if i in wanted:
                selected[i] = frame
                if len(selected) == len(wanted):
                    break
    finally:
        frames.close()
    require(len(selected) == len(wanted), "片段超出实际可解码范围")
    return selected


def inspect_clip(args, src, meta):
    print(json.dumps(meta))
    if args.out is None:
        return
    last = meta["frames"] - 1 if args.end is None else args.end
    require(0 <= args.start <= last < meta["frames"], "检查帧范围有误，帧号从 0 开始")
    require(1 <= args.count <= 36, "count 取 1 至 36")
    ids = np.unique(np.linspace(args.start, last, args.count).round().astype(int))
    cols = min(len(ids), 3)
    width = 416
    height = min(600, round(width * meta["height"] / meta["width"]))
    rows = math.ceil(len(ids) / cols)
    board = np.zeros((rows * (height + 32), cols * width, 3), np.uint8)
    folder(args.out)
    frames = stream(src, meta)
    n = 0
    try:
        for i, frame in enumerate(frames):
            if i not in ids:
                continue
            y, x = divmod(n, cols)
            x, y = x * width, y * (height + 32)
            r = min(width / frame.shape[1], height / frame.shape[0])
            thumb = cv.resize(frame, None, fx=r, fy=r, interpolation=cv.INTER_AREA)
            xx = x + (width - thumb.shape[1]) // 2
            board[y:y+thumb.shape[0], xx:xx+thumb.shape[1]] = thumb
            label = f"#{i}   {i / float(Fraction(meta['rate'])):.3f}s"
            cv.putText(board, label, (x+6, y+height+23), cv.FONT_HERSHEY_SIMPLEX,
                       .62, (255, 244, 240), 1, cv.LINE_AA)
            if args.full:
                save(args.out / f"frame-{i}.png", frame)
            n += 1
            if n == len(ids):
                break
    finally:
        frames.close()
    require(n == len(ids), "抽帧失败，请检查素材时长")
    save(args.out / "contact.png", board)


def validate_boxes(boxes, meta):
    require(1 <= len(boxes) <= 3, "每组使用 1 至 3 帧")
    prev = -1
    for box in boxes:
        require(len(box) == 4 and all(type(v) is int for v in box), "区域应为 帧号,x,y,边长")
        f, x, y, size = box
        require(prev < f < meta["frames"], "帧号须升序、唯一且在视频内")
        require(32 <= size <= 4096 and 0 <= x <= meta["width"]-size and
                0 <= y <= meta["height"]-size, "裁切越界或边长不在 32 至 4096 之间")
        prev = f


def prepare(args, src, meta):
    boxes = [[int(n) for n in b.split(",")] for b in args.box]
    validate_boxes(boxes, meta)
    require(128 <= args.side <= 1536, "单格边长须在 128 至 1536 之间")
    folder(args.out)
    frames = pick(src, meta, {b[0] for b in boxes})
    tiles = []
    for f, x, y, size in boxes:
        tile = frames[f][y:y+size, x:x+size]
        tiles.append(cv.resize(tile, (args.side, args.side), interpolation=cv.INTER_LANCZOS4))
        cv.rectangle(frames[f], (x, y), (x+size-1, y+size-1), (52, 24, 255), 2)
        save(args.out / f"location-{f}.png", frames[f])
    save(args.out / "input.png", np.hstack(tiles))
    manifest = dict(version=1, source_sha256=digest(src), meta=meta, boxes=boxes, side=args.side)
    (args.out / "plan.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"input.png  {len(boxes)*args.side} x {args.side}   {len(boxes)} frames")


def resize(img, side):
    method = cv.INTER_AREA if img.shape[0] > side else cv.INTER_CUBIC
    return cv.resize(img, (side, side), interpolation=method)


def align(old, new, strength):
    # Each panel describes its own frame. Do not propagate a still face across a blink.
    if not strength:
        return new
    s = len(old)
    gray = lambda a: cv.cvtColor(resize(a, 200), cv.COLOR_BGR2GRAY)
    solver = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_MEDIUM)
    solver.setFinestScale(0)
    flow = solver.calc(gray(old), gray(new), None)
    flow = resize(cv.GaussianBlur(flow, (0, 0), 5), s) * (s / 200)
    grid = np.indices((s, s), np.float32)[::-1].transpose(1, 2, 0)
    field = grid + np.clip(flow * strength, -.035*s, .035*s)
    return cv.remap(new, field, None, cv.INTER_CUBIC, borderMode=cv.BORDER_REFLECT101)


def blend(old, new, mask, strength):
    s = len(old)
    new = align(old, resize(new, s), strength).astype(np.float32)
    old = old.astype(np.float32)
    delta = resize(new-old, 64)
    new -= .14 * resize(cv.GaussianBlur(delta, (0, 0), 5), s)
    y, x = np.indices((s, s), np.float32) / s
    if mask is None:
        r = ((x-.51)/.451)**2 + ((y-.48)/.50)**2
        weight = np.clip((1-r)/.38, 0, 1)
    else:
        weight = resize(mask, s).astype(np.float32)/255
    edge = np.clip(np.minimum.reduce([x, y, 1-x, 1-y])/.06, 0, 1)
    if mask is None:
        weight = weight**2 * (3-2*weight)
    a = np.clip(weight * edge**2 * (3-2*edge), 0, 1)[:, :, None]
    return np.rint(old + (new-old)*a).clip(0, 255).astype(np.uint8)


def render(args, src, meta):
    require(0 <= args.align <= .25, "--align 取 0 至 0.25")
    tasks = {}
    source_id = digest(src)
    for path in args.job:
        plan = json.loads((path / "plan.json").read_text(encoding="utf-8-sig"))
        require(plan["version"] == 1 and plan["source_sha256"] == source_id
                and plan["meta"] == meta, "计划和源视频不一致")
        boxes = plan["boxes"]
        validate_boxes(boxes, meta)
        sheet = read(path / "redraw.png")
        require(sheet.shape[1] == sheet.shape[0] * len(boxes), "重绘图比例不对，必须等宽正方形拼接")
        require(64 <= sheet.shape[0] <= 4096, "重绘单格尺寸异常")
        custom = path / "mask.png"
        masks = [None]*len(boxes)
        if custom.exists():
            mask = read(custom)
            require(mask.shape == sheet.shape, "mask.png 必须与 redraw.png 同尺寸")
            masks = np.hsplit(cv.cvtColor(mask, cv.COLOR_BGR2GRAY), len(boxes))
        for (f,x,y,s), tile, m in zip(boxes, np.hsplit(sheet, len(boxes)), masks):
            tasks.setdefault(f, []).append((x, y, s, tile, m))
    folder(args.out)
    w,h = meta["width"], meta["height"]
    tmp = args.out / "encoding.mp4"
    args_ff = [ffmpeg(), "-loglevel", "error", "-nostdin", "-n", "-f", "rawvideo",
               "-pixel_format", "bgr24", "-video_size", f"{w}x{h}", "-framerate", meta["rate"],
               "-i", "-", "-protocol_whitelist", "file,pipe", "-i", str(src), "-map", "0:v:0",
               "-map", "1:a:0?", "-map_metadata", "-1", "-map_chapters", "-1",
               "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
               "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
               "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-threads", "6",
               "-c:a", "copy", "-movflags", "+faststart", str(tmp)]
    proc = subprocess.Popen(args_ff, stdin=subprocess.PIPE)
    frames = stream(src, meta)
    n = 0
    try:
        for n, frame in enumerate(frames, 1):
            for j, (x, y, size, tile, mask) in enumerate(tasks.get(n-1, [])):
                patch = frame[y:y+size,x:x+size]
                before = patch.copy()
                patch[:] = blend(before, tile, mask, args.align)
                save(args.out / f"compare-{n-1}-{j}.png", np.hstack((before, patch)))
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        require(proc.wait() == 0, "编码失败，检查 FFmpeg 和音频的 MP4 兼容性")
    finally:
        frames.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    require(n == meta["frames"] and max(tasks)<n, "输出帧数异常，检查源片帧率和时长")
    check = probe(tmp)
    require(check["frames"] == n and check["width"] == w and check["height"] == h
            and abs(float(Fraction(check["rate"]))-float(Fraction(meta["rate"])))<.001,
            "重新读取后视频属性不符")
    tmp.rename(args.out / "repaired.mp4")
    print(f"repaired.mp4  {w} x {h}  frames={n}  patched={len(tasks)}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="op", required=True)
    for cmd in ("inspect", "prepare", "render"):
        sub = commands.add_parser(cmd)
        sub.add_argument("video", type=Path)
        sub.add_argument("--out", type=Path, required=cmd!="inspect")
        if cmd == "inspect":
            sub.add_argument("--start", type=int, default=0)
            sub.add_argument("--end", type=int)
            sub.add_argument("--count", type=int, default=12)
            sub.add_argument("--full", action="store_true")
        elif cmd == "prepare":
            sub.add_argument("--box", action="append", required=True, metavar="FRAME,X,Y,SIDE")
            sub.add_argument("--side", type=int, default=576)
        else:
            sub.add_argument("--job", type=Path, required=True, action="append")
            sub.add_argument("--align", type=float, default=.04)
    a = p.parse_args()
    source = local(a.video)
    commands = {"inspect": inspect_clip, "prepare": prepare, "render": render}
    commands[a.op](a, source, probe(source))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, cv.error, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"处理失败 / {exc}")
