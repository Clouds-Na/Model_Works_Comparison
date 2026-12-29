# 截图工具（Windows）

Windows 平台独立截图工具。项目背景、MVP 范围与需求池见 `项目手册.md`，技术栈学习笔记见 `笔记.md`。

## 环境

- Python 3.12.10
- 依赖见 `requirements.txt`

## 安装依赖

```bash
pip install -r requirements.txt
```

## 运行骨架验证

直接双击 `启动.cmd` 即可启动；也可在命令行运行：

```bash
python main.py           # 显示 Hello World 窗口，手动关闭
python main.py --smoke   # 显示 2.5 秒后自动退出，用于自动化验证
启动.cmd --smoke         # 通过启动脚本做同样的验证
```
