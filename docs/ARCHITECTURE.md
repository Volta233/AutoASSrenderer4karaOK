# 代码结构与流程

`ktv_app/backend/app.py` 定义 HTTP API，`service.py` 组织应用服务，`repository.py` 和 `storage.py` 负责落盘，`tasks/` 分离媒体、对齐与渲染任务。`frontend/` 是无需 Node 构建的静态界面。`workflow.py` 定义四个步骤的完成条件。

音频与模型分工：

1. `media.py` 提取音频并记录原始时钟；没有 MV 时先由 `still_video` 把音频与背景图合成为带静态画面的 MP4，此后与视频输入走同一条路径。`separation.py` 核验输入、权重和缓存，独立 `separation_worker.py` 调用 Kim 官方 Mel-Band Roformer，完整人声等长保留。
2. `recognition.py` 运行两遍短窗口 Qwen3-ASR，识别真实演唱内容。ASR 短窗口的粗时间来自音频窗口，ASR 本身不生成词级时间戳。
3. TIFA 为 ASR 窗口提供时间定位，再与确认歌词顺序匹配，寻找分块切点。逐步放宽候选要求，正式输入保持小于 90 秒；没有任何可核验切点时，改用双遍弱匹配与等时比例估算切分，新增切点标注为未核验并在诊断与提示中列出，只有估算后仍无法把输入压到 90 秒以内才明确提示处理失败。
4. `aligners/` 用 TIFA 对正式歌词块对齐，优先保留原生词边界；局部失败重试，缺词用有边界约束的补齐并标记估算。不会把估算计为模型定位成功。没有加载 Qwen FA。
5. `timeline.py` 保留原词、时间与来源，`completion.py` 完成缺失展示数据，`rendering.py` 生成 ASS 与双行滚动视频。最终音轨来自原视频。勾选伴奏版时，`replace_audio` 以 `-c:v copy` 复用同一条视频流，只把音轨换成 `separation.py` 用原混音减人声得到的伴奏，不二次编码画面，也不额外运行分离模型。

模型环境相互隔离，顺序执行；应用服务不直接导入 torch。缓存身份包含输入、配置、源码及权重，替换模型不会静默复用旧人声。

`requirements/assets.lock.json` 是资源锁定清单，`scripts/download_models.py` 只负责下载/校验/安装资源，`install.ps1` 只负责安装编排，`scripts/package_source.py` 只发布公开源码。模型、缓存和任务均不入版本控制。

`serve.py` 启动本机服务并在 Windows Job Object 中管理模型子进程。关闭浏览器不影响服务；`stop.ps1` 根据应用目录、端口、解释器和进程创建时间验证实例，再终止该实例的进程树。服务退出时 Windows 回收同组子进程，避免模型继续占用显存。强制退出后，下一次启动会将处理中任务标记为中断，保留已保存文件。

歌词检索只读取公开歌词来源，用户确认后进入对齐；没有 LLM 调用或密钥配置。第四步仅提供完整视频导出，时间轴的视频播放与字幕叠加仍用于校对。

导出目标由用户在设置中配置：`backend/preferences.py` 把选项保存在项目目录下的 `preferences.json`，保存时校验绝对路径并创建目录；`tasks/export.py` 渲染完成后把成片复制到该目录，重名文件依次编号而不覆盖。下载目录不可用时成片仍保留在项目内，日志与导出结果说明原因，不需要重新渲染。

下载目录可在界面上点「选择目录…」挑选：`folder_picker.py` 在服务端打开系统文件夹对话框（CPython 自带 tkinter 优先，Windows 上不可用时退回 WinForms），用锁保证同时只弹一个窗口；`POST /api/settings/directory` 只把所选路径回填到输入框，仍由用户点保存生效。浏览器无法把本地绝对路径写入服务端，因此该对话框必须由本机服务进程弹出。
