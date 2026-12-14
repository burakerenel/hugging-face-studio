# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · [Türkçe](README.tr.md) · 简体中文 · [Español](README.es.md) · [Français](README.fr.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**说出你想要的，让你的电脑来完成。**

由一个聪明的模型（Claude、GPT 或 Gemini）规划任务并编写提示词，再由适合你硬件的 Hugging Face 小型开源模型在你自己的电脑上执行。安装完成后，一切操作都在应用内进行。

![Explore](images/explore.png)

## 能做什么

- **生成：** 图像、视频、音乐、配音、3D 模型
- **理解：** 照片、录音、文档、表格
- **组合：** 画出来、抠图、转成 3D，一句话完成
- **探索：** 50 多个现成流程，一键启动

## 示例

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

这首歌由 AI 根据下面两句话生成：

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## 安装

需要 Python 3.11 至 3.14、Git 和网络连接。

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

安装脚本会创建 `.venv`，检测到 NVIDIA 显卡时会选择 CUDA 版 PyTorch。Apple 芯片使用 Metal。其他电脑使用 CPU，速度较慢。

## 快速开始

1. 打开 **Settings** 连接账户：可通过浏览器登录（Claude Console、ChatGPT、OpenRouter），也可使用 API 密钥（包括 Gemini, Grok, Z.ai）。服务商可能会收取费用。 + Ollama, LM Studio.
2. 在 **Create** 中写下需求，或在 **Explore** 中选择一个示例。
3. 点击 **Start**。所需模型会在首次使用时自动下载。
4. 在 **Processes** 中实时查看进度并保存结果。

![Processes](images/process.png)

## 页面说明

- **Create：** 输入文字或语音，添加文件，选择规划模型
- **Explore：** 现成流程，以及用日常语言编写的自定义流程
- **Processes：** 每一步的提示词、模型和结果
- **Personas：** 声音与角色。请只克隆你已获授权的声音
- **Knowledge：** 每次请求都应遵循的信息和规则
- **Models：** 每项任务的标准模型
- **Tokens：** 用量与估算费用
- **Storage** 和 **System：** 清理空间，实时查看硬件负载

## 更多功能

### 全部 Hugging Face 模型

在 **Hugging Face** 页面搜索所有公开模型，查看哪些能在你的电脑上运行以及预计占用的内存。**I'm feeling lucky** 会随机抽取一个合适的模型，并用它做点有趣的东西。

![全部 Hugging Face 模型](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### 多台电脑

在 **Computers** 页面，这台电脑负责思考，局域网内的其他电脑负责干活。在另一台电脑上也安装本应用，打开 **Let this computer help others**，然后在这里输入显示的代码。地图会实时显示每台电脑在做什么。你可以给电脑命名、分配工作类型，也可以中断正在运行的步骤，换一台电脑重新开始。

![多台电脑](images/cluster.png)

### 在 Claude 中使用

**Settings > Connect to Claude** 会把本应用作为 MCP 服务器添加到 Claude Desktop 或 Claude Code。Claude 负责规划，本地模型负责执行。在你开启之前，此功能处于关闭状态。

## 模型如何选择

每项任务只有一个标准模型，因此相同的请求始终使用相同的模型。你可以在 **Models** 页面更改。如果在请求中写出其他模型的名称，也可以使用该模型。

应用会测算内存需求，只提供你的电脑能够运行的模型。绝不加载 pickle 文件或模型仓库中的自定义代码。

## 存储

模型保存在应用文件夹的 `models/` 中，结果保存在 `outputs/` 中。设置环境变量 `HUGGING_FACE_STUDIO_HOME` 可同时更改两者的位置。**Storage** 页面可删除长期未使用的模型。自动清理默认关闭。

## 隐私

你连接的规划模型会收到：你的请求、硬件摘要、模型列表、所选知识库、附加文档的文本、表格的列名和前几行，以及识别出的标签和转录文本。照片和视频的小尺寸预览图也会发送，除非你在设置中关闭。完整的媒体文件和本地模型始终留在你的电脑上。密钥保存在 macOS 钥匙串或 Windows 凭据管理器中。

已连接的电脑只会收到它们所执行步骤的文件和提示词，并通过局域网加密传输。开启 Claude 连接后，Claude 可以读取结果，并使用你指定的文件。

## 当前状态

早期版本，已在 16 GB 内存的 Apple M3 上测试。安装和启动在配有 NVIDIA GTX 1650 Ti（4 GB）的 Windows 11 上也能正常进行，安装脚本在那里选择了 PyTorch 的 CUDA 版本。在 Windows 和 NVIDIA 显卡上的生成尚未测试。界面提供英语和土耳其语。多台电脑协作目前只在一台 Mac 的不同进程之间测试过。

## 许可证

Apache-2.0。每个模型都有各自的许可证，使用结果前请先查看。本项目是独立的社区项目，与 Hugging Face 没有关联。

*本译文由 AI 生成，欢迎指正。内容以[英文版](../README.md)为准。*
