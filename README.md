# 媒体下载面板

Windows 桌面版 `yt-dlp` 图形界面。先解析链接或完整播放列表，再选择需要下载的曲目：

- 完整播放列表曲目列表、搜索、全选和逐首选择
- 视频画质 `最佳 / 1080P / 720P / 480P`
- MP3 品质 `320 / 256 / 192 kbps`
- 封面、标题、歌手、专辑、曲目号写入 MP3 标签
- 播放列表名称作为缺失专辑名时的回退值
- 字幕、浏览器登录信息、实时进度、取消任务和打开保存文件夹

封面来自下载源的缩略图。源站没有封面或专辑信息时，程序不会伪造；播放列表中缺失的专辑会使用列表名称。

## 下载发布版

[下载最新 Windows 版本](https://github.com/ggooaappee/media-downloader/releases/latest)

## 界面

![主界面](outputs/界面预览.png)

![曲目选择](outputs/曲目选择预览.png)

## 直接运行源码

需要先安装 `yt-dlp`、`ffmpeg` 和 Python 3.11 或更高版本。

```powershell
python video_downloader.py
```

## 重新打包 EXE

```powershell
python -m pip install --upgrade pyinstaller
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

生成的程序位于 `outputs\媒体下载器.exe`。

程序调用本机已安装的 `yt-dlp` 和 `ffmpeg`，不会把几百 MB 的 FFmpeg 一起打包。
