# CourseDeck · 课序

[简体中文](#简体中文) | [English](#english)

[**Windows x64 便携版 v1.1.0 / Windows x64 Portable v1.1.0**](https://github.com/YuHan-233/CourseDeck/releases/download/v1.1.0/CourseDeck-Windows-x64-v1.1.0.exe) · [发行说明 / Release notes](https://github.com/YuHan-233/CourseDeck/releases/tag/v1.1.0)

## 简体中文

CourseDeck（课序）是一款面向 Windows 的本地课表、模拟选课工具与桌面挂件。用模拟选课比较教学班和备选方案，再在周课表管理课程、临时日程和格子备注。

### 1.1.0 更新

- 模拟选课的教学班列表、方案课表、年级和实践课胶囊条采用随主题变化的圆角滚动条。快速连拨滚轮时持续滚动，触控板像素滚动和滑块拖动即时响应。
- 普通滚轮可横移两条胶囊栏。在冻结表头上也能滚动课表，按住 `Shift` 可横移。操作水平滑块时，正在进行的垂直滚动可继续。
- 列表滚动跨过教学班时，会在停稳后刷新课表预览。同一张卡片内微滚会保留预览，悬停后立即选课也会保留课表中的预览位置。

### 1.0.0 更新

- 新增「模拟选课」。可直接导入教务 XLSX 或 CSV，合并同一教学班的多个上课时段，也可手动添加教学班。
- 支持按关键词、年级、校区和课程筛选，独立维护三套方案。悬停即可预览周课表、任课教师和面向班级，冲突判断使用实际重叠的教学周与节次。
- 支持复制或保存抢课清单。固定时段可追加到当前学期、替换课程或导入新学期，并支持撤销。无固定时间的实践课计入方案学分。

### 核心特性

- 周课表支持单双周、自定义作息、折叠午休和收起空周末。当前时间线在课程卡片下方绘制，悬停在非本周课程上可查看详情与周次。小月历会标记有课程或日程的日期。
- 拖选空白格可一次录入连续节次，拖动课程卡片时可预览目标时段和冲突。表单显示所选节次的起止时间，并提供自动补全和智能配色。课程列表支持排序、筛选、在课表中定位和多选删除。
- 浅色、深色和跟随系统三档主题可即时切换。界面支持简体中文和英语，图标适配 Windows 高分屏。侧栏用课程色显示实时进度，点击倒计时卡片可定位到对应课程或日程。
- 挂件可浮动或嵌入 Windows 桌面，启动时会恢复上次使用的窗口模式。锁定挂件可避免误拖、误缩放和误编辑，仍可切周和悬停查看课程详情。更多菜单可折叠午休、隐藏空周末或自动隐藏控制栏。仅背景透明时可调至 10–100%，整窗透明时可调至 60–100%。
- 支持多学期管理、JSON 备份与恢复，以及可在 Excel 中编辑的 CSV 导入、导出和模板。

### 截图

#### 模拟选课

![CourseDeck 浅色中文模拟选课，展示年级筛选、课程预览和任课教师，使用示例数据](docs/course-planner-zh.png)

#### 每周课表

![CourseDeck 浅色中文课表，使用示例数据](docs/weekly-schedule-zh.png)

### 快速启动

#### 运行便携版

通过页面顶部的 Windows x64 便携版链接下载 EXE，放到有写入权限的文件夹中，双击运行。便携版适用于 Windows x64，无需安装 Python。

#### 从源代码启动

在装有 Python 3.10 或更高版本的 Windows 电脑上，从项目目录打开 PowerShell 并运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

以后也可以双击 **Start-CourseDeck.cmd**。点击空白格或按 `Ctrl+N` 新建课程，点击本周课程卡片打开编辑器，点击小月历跳转日期。使用 `Alt+←` 和 `Alt+→` 切周、`Ctrl+T` 回本周、`Ctrl+F` 搜索。使用 `Ctrl+Z` 撤销课程变更，使用 `Ctrl+Y` 或 `Ctrl+Shift+Z` 重做，跨学期操作会切回受影响的学期。移动、删除或导入课程后也可以点击提示中的「撤销」。

### 数据与备份

- 首次启动时，程序从 `data/schedule.example.json` 初始化 `data/schedule.json`。示例课程采用中英并列名称，可在「学期与作息」修改示例学期的首周日期。课程名、地点等自行填写的内容会按原文显示。
- 课程、作息和界面语言 `settings.language` 保存在 schema v1 的 `data/schedule.json`。主题、窗口位置和大小、挂件及周课表显示偏好保存在 `data/window.ini`。这些本地文件均由 Git 忽略。
- 模拟选课课库、三套方案及筛选偏好独立保存在 `data/course_planner.json`。复制整个 `data/` 目录可一并备份或迁移。
- 从旧版升级时，在原文件夹中替换 EXE 即可沿用课表和偏好。如果换到新目录，请一并复制旧目录下的 `data/` 文件夹。
- 「数据管理 → 导出 JSON」备份所有学期。在「恢复备份」中点击「选择备份」，校验后会提示替换课表，并保留当前界面语言。
- 「保存模板」生成可在 Excel 中编辑的 CSV。模板沿用「课程名称」「星期」「开始节次」「结束节次」等中文列名。导入目标为当前学期，发现错误时可根据提示的行号修正后重试。

### PyInstaller 打包

完成快速启动中的依赖安装后，在 Windows 的项目目录运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name CourseDeck-Windows-x64 --version-file packaging/version_info.txt --hidden-import PySide6.QtSvg --add-data 'data/schedule.example.json:data' --add-data 'ui/icons:ui/icons' main.py
```

在 `dist/CourseDeck-Windows-x64.exe` 找到可执行文件。请将它放在可写目录，程序会在同目录的 `data/` 下创建课表和界面设置。打包命令只嵌入示例课表及界面资源。 [PyInstaller 打包文档](https://pyinstaller.org/en/stable/usage.html)

### 源码与许可证

`main.py` 是应用入口，`i18n.py` 管理界面翻译，`models.py` 和 `storage.py` 负责课表模型与文件读写，`planner.py` 负责模拟选课的数据处理，`ui/` 包含窗口、课表和对话框。项目使用 [MIT License](LICENSE)。

## English

CourseDeck is a local Windows timetable, course planner, and desktop widget. Compare class sections and trial plans, then manage classes, one-off events, and cell notes in the weekly view.

### Changes in 1.1.0

- The class list, plan timetable, year filters, and practical-class strip use rounded scrollbars that follow the theme. Rapid wheel input keeps scrolling in motion, while pixel-based touchpad input and thumb dragging respond immediately.
- Use the wheel to scroll either pill strip horizontally. Scroll over the frozen timetable header, or hold `Shift` to scroll sideways. The vertical scroll can continue while you move the horizontal thumb.
- When scrolling moves the pointer to another class, the preview refreshes as soon as the list settles. Short moves within the same card keep the preview, and selecting a previewed class preserves its timetable position.

### Changes in 1.0.0

- Import university class lists directly from XLSX or CSV in **Course Planner**. CourseDeck combines meeting times for the same section, and you can add sections manually.
- Filter by keyword, year group, campus, or course and keep three independent plans. Hover to preview classes, instructors, and target groups. Conflicts depend on overlapping periods and shared teaching weeks.
- Copy or save an enrollment list. Add fixed meeting times to the current term, replace courses, or import into a new term with undo support. Unscheduled practical work counts toward plan credits.

### Features

- Set odd/even week rules and custom periods, fold the lunch break, and hide empty weekends. The current-time line runs behind course cards. Hover over an off-week class to see its details and teaching weeks. The mini calendar marks dates with classes or events.
- Drag over empty cells to add consecutive periods, or drag a card to preview its new slot and any conflicts. The editor shows the selected times and offers autocomplete and smart colors. The course list supports sorting, filtering, locating entries in the timetable, and deleting selected rows together.
- Switch between light, dark, and system themes in either Simplified Chinese or English, with icons that scale on high-DPI Windows displays. The sidebar shows live progress in the course color. Click the countdown card to locate the class or event in the timetable.
- Float the widget or embed it on the Windows desktop. CourseDeck restores the last window mode on startup. Lock the widget to prevent accidental movement, resizing, and editing while keeping week navigation and course tooltips available. Use the menu to fold lunch, hide empty weekends, or auto-hide the controls. Adjust opacity from 10–100% for the background alone or from 60–100% for the whole window.
- Manage multiple terms, back up and restore with JSON, or use Excel-compatible CSV import, export, and templates.

### Screenshots

#### Course Planner

![CourseDeck dark-theme planner in English showing year filters and a class preview with example data](docs/course-planner-en.png)

#### Weekly Schedule

![CourseDeck dark-theme weekly schedule in English with example data](docs/weekly-schedule-en.png)

### Quick start

#### Run the portable app

Use the Windows x64 Portable link at the top of this page to download the EXE. Save it in a folder you can write to and double-click it. The portable app runs on Windows x64 without a Python installation.

#### Run from source

On Windows with Python 3.10 or newer, open PowerShell in the project directory and run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

You can also double-click **Start-CourseDeck.cmd** after setup. Click an empty cell or press `Ctrl+N` to add a course. Click a class card in its teaching week to edit it or select a date in the mini calendar to jump to its week. Use `Alt+Left` and `Alt+Right` to switch weeks, `Ctrl+T` for the current week, and `Ctrl+F` to search. Press `Ctrl+Z` to undo a course change and `Ctrl+Y` or `Ctrl+Shift+Z` to redo it. CourseDeck switches to the affected term when needed. You can also select **Undo** in the notification after moving, deleting, or importing courses.

### Data and backups

- On first launch, CourseDeck uses `data/schedule.example.json` to create `data/schedule.json`. The example uses bilingual course names. You can edit the example start date under **Term & Periods**. User-entered names and locations appear as written.
- Courses, periods, and the interface language (`settings.language`) are stored in the schema v1 file `data/schedule.json`. Theme, window geometry, widget, and timetable display preferences are stored in `data/window.ini`. Git ignores both local files.
- The planner stores its class library, three plans, and filter preferences in `data/course_planner.json`. Copy the entire `data/` directory to back up or move them along with the timetable.
- To upgrade, replace the EXE in its existing folder to keep your schedule and preferences. If you move to a new folder, copy the old `data/` directory with it.
- Use **Data Management → Export JSON** to back up all terms. In **Restore Backup**, click **Choose Backup** to select a file. CourseDeck validates it before asking to replace the schedule and keeps your current interface language.
- Use **Save Template** to create a CSV you can edit in Excel. For compatibility, the template uses the existing Chinese column names, including `课程名称` (course name), `星期` (weekday), `开始节次` (start period), and `结束节次` (end period). Imports apply to the active term and report the row number for any error.

### Build with PyInstaller

After installing the dependencies in the quick start, run these commands from the project directory on Windows.

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name CourseDeck-Windows-x64 --version-file packaging/version_info.txt --hidden-import PySide6.QtSvg --add-data 'data/schedule.example.json:data' --add-data 'ui/icons:ui/icons' main.py
```

Find the executable at `dist/CourseDeck-Windows-x64.exe`. Keep it in a writable folder so CourseDeck can create its `data/` directory alongside it. The build embeds the example schedule and UI assets. [PyInstaller usage documentation](https://pyinstaller.org/en/stable/usage.html)

### Source and license

`main.py` starts the app, `i18n.py` handles interface translations, and `models.py` and `storage.py` handle schedules and file operations. `planner.py` handles course-planning data, and `ui/` contains the windows, timetable, and dialogs. CourseDeck is available under the [MIT License](LICENSE).
