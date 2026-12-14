# 媒体下载面板

Windows 桌面版 `yt-dlp` 图形界面。先解析链接或完整播放列表，再选择需要下载的曲目：

- 完整播放列表曲目列表、搜索、全选和逐首选择
- 曲目列表显示真实歌曲名，点击可预览封面、作者和专辑
- SoundCloud 等来源会读取完整元数据，不显示数字 ID
- DRM 保护或不可用歌曲会保留在列表中并明确标注，不能误选
- 视频画质 `最佳 / 1080P / 720P / 480P`
- MP3 品质 `320 / 256 / 192 kbps`
- 封面、标题、歌手、专辑、曲目号写入 MP3 标签
- 播放列表名称作为缺失专辑名时的回退值
- 字幕、浏览器登录信息、实时进度、取消任务和打开保存文件夹

封面来自下载源的缩略图。源站没有封面或专辑信息时，程序不会伪造；播放列表中缺失的专辑会使用列表名称。

## 下载发布版

[下载一键安装包](https://github.com/ggooaappee/media-downloader/releases/latest)

推荐使用 `MediaDownloader-1.1.1-Setup.exe`。安装包会：

- 安装到当前用户目录，不需要管理员权限
- 内置 `yt-dlp`、`ffmpeg`、`ffprobe` 和 Node.js
- 创建桌面快捷方式和开始菜单入口
- 在 Windows“应用和功能”中提供卸载入口

同一 Release 也会提供免安装版 `媒体下载器.exe`。免安装版需要电脑上已经安装
`yt-dlp`、`ffmpeg` 和 Node.js。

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

生成的程序位于 `work\app-dist\媒体下载器.exe`。

程序调用本机已安装的 `yt-dlp` 和 `ffmpeg`，不会把几百 MB 的 FFmpeg 一起打包。

## 构建一键安装包

先安装 Inno Setup 6，然后运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\build-installer.ps1
```

安装包生成于 `outputs\MediaDownloader-1.1.1-Setup.exe`。
