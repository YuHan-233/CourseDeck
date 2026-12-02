# CourseDeck · 课序

[简体中文](#简体中文) | [English](#english)

[**下载 Windows x64 便携版 / Download for Windows x64**](https://github.com/YuHan-233/CourseDeck/releases/latest/download/CourseDeck-Windows-x64.exe) · [发布页 / Release Page](https://github.com/YuHan-233/CourseDeck/releases/latest)

## 简体中文

CourseDeck 是一款用 Python 和 PySide6 编写的 Windows 桌面课表。它把课程、临时日程和备注整理到每周视图，支持将课表显示为桌面挂件。课表保存在本机。

### 核心特性

- 周课表支持单双周、自定义作息、午休折叠和当前时间标记，侧栏显示下一节课及倒计时。
- 点击顶部的 **中 / EN** 即可切换界面语言，应用重新启动后会记住选择。
- 支持多学期、课程搜索、八种主题色、桌面挂件和系统托盘。
- 支持 JSON 备份与恢复，以及用于 Excel 的 CSV 导入、导出和模板。

### 截图

![CourseDeck 中文每周课表，使用示例数据](docs/weekly-schedule-zh.png)

### 快速启动

#### 运行便携版

下载 `CourseDeck-Windows-x64.exe`，放到有写入权限的文件夹中，双击运行。便携版适用于 Windows x64，无需安装 Python。

#### 从源代码启动

在装有 Python 3.10 或更高版本的 Windows 电脑上，从项目目录打开 PowerShell 并运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

以后也可以双击 **Start-CourseDeck.cmd**。点击空白课表格即可预填星期和节次，也可按 `Ctrl+N` 新建课程。点击课表卡片可编辑，点击左下角月历可跳转日期。

### 数据与备份

- 首次启动时，程序从 `data/schedule.example.json` 初始化 `data/schedule.json`。示例课程采用中英并列名称，可在「学期与作息」修改示例学期的首周日期。课程名、地点等自行填写的内容会按原文显示。
- 课程、作息和界面语言 `settings.language` 保存在 `data/schedule.json`。挂件不透明度和置顶设置保存在 `data/window.ini`，这些本地文件均由 Git 忽略。
- 「数据管理 → 导出 JSON」备份所有学期。在「恢复备份」中点击「选择备份」，校验后会提示替换课表，并保留当前界面语言。
- 「保存模板」生成可在 Excel 中编辑的 CSV。模板沿用「课程名称」「星期」「开始节次」「结束节次」等中文列名。导入目标为当前学期，发现错误时可根据提示的行号修正后重试。

### PyInstaller 打包

完成快速启动中的依赖安装后，在 Windows 的项目目录运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name CourseDeck --hidden-import PySide6.QtSvg --add-data 'data/schedule.example.json:data' --add-data 'ui/icons:ui/icons' main.py
```

在 `dist/CourseDeck.exe` 找到可执行文件。请将它放在可写目录，程序会在同目录的 `data/` 下创建课表和挂件设置。打包命令只嵌入示例课表及界面资源。 [PyInstaller 打包文档](https://pyinstaller.org/en/stable/usage.html)

### 源码与许可证

`main.py` 是应用入口，`i18n.py` 管理界面翻译，`models.py` 和 `storage.py` 负责课表模型与文件读写，`ui/` 包含窗口、课表和对话框。项目使用 [MIT License](LICENSE)。

## English

CourseDeck is a Windows desktop timetable built with Python and PySide6. It brings classes, one-off events, and notes together in a weekly view that can also run as a desktop widget. Your timetable is stored locally.

### Features

- Weekly view with odd/even week rules, custom periods, a collapsible lunch break, and a current-time marker. The sidebar shows your next class and a countdown.
- Switch between Simplified Chinese and English with **中 / EN** in the top toolbar. CourseDeck remembers your choice across restarts.
- Manage multiple terms, search courses, choose from eight course colors, and access widget mode from the system tray.
- Back up and restore terms with JSON, or import and export an Excel-compatible CSV.

### Screenshots

![CourseDeck weekly schedule in English with example data](docs/weekly-schedule-en.png)

### Quick start

#### Run the portable app

Download `CourseDeck-Windows-x64.exe`, save it in a folder you can write to, and double-click it. The portable app runs on Windows x64 without a Python installation.

#### Run from source

On Windows with Python 3.10 or newer, open PowerShell in the project directory and run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

You can also double-click **Start-CourseDeck.cmd** after setup. Click an empty timetable cell to prefill its day and period, or press `Ctrl+N` to create a course. Click a card to edit it, and select a date in the mini calendar to jump to that week.

### Data and backups

- On first launch, CourseDeck uses `data/schedule.example.json` to create `data/schedule.json`. The example uses bilingual course names. You can edit the example start date under **Term & Periods**. User-entered names and locations appear as written.
- Courses, periods, and the interface language (`settings.language`) are stored in `data/schedule.json`. Widget opacity and pinning are stored in `data/window.ini`. Git ignores both local files.
- Use **Data Management → Export JSON** to back up all terms. In **Restore Backup**, click **Choose Backup** to select a file. CourseDeck validates it before asking to replace the schedule and keeps your current interface language.
- Use **Save Template** to create a CSV you can edit in Excel. For compatibility, the template uses the existing Chinese column names, including `课程名称` (course name), `星期` (weekday), `开始节次` (start period), and `结束节次` (end period). Imports apply to the active term and report the row number for any error.

### Build with PyInstaller

After installing the dependencies in the quick start, run these commands from the project directory on Windows.

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name CourseDeck --hidden-import PySide6.QtSvg --add-data 'data/schedule.example.json:data' --add-data 'ui/icons:ui/icons' main.py
```

Find the executable at `dist/CourseDeck.exe`. Keep it in a writable folder so CourseDeck can create its `data/` directory alongside it. The build embeds the example schedule and UI assets. [PyInstaller usage documentation](https://pyinstaller.org/en/stable/usage.html)

### Source and license

`main.py` starts the app, `i18n.py` handles interface translations, and `models.py` and `storage.py` handle schedules and file operations. `ui/` contains the windows, timetable, and dialogs. CourseDeck is available under the [MIT License](LICENSE).
