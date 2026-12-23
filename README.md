# 联通 32 号 · 信誉分管控系统

本机演示项目。管理员上传考核 Excel，员工核对本人的分类扣罚、依据和异议，部门负责人查看授权范围内的汇总。支持站内通知、申诉复核和业务交互日志。

## 启动

Windows 安装 Python 3.13 后，双击「启动演示.cmd」。首次启动会创建项目专用的虚拟环境并安装依赖。浏览器打开 [本机登录页](http://127.0.0.1:8032/) 后，选择演示账号一键填写。服务绑定 127.0.0.1，适用于本机演示。

克隆后数据库为空。稽核管理员可用「上传表格」导入获准使用的脱敏样本，至少提交扣罚汇总表。若要使用「载入本机四表」，将汇总、历史排名、社会渠道明细和自有人员明细放入本机的 `data/演示四表`。应用会在本机生成 SQLite 数据库。

## 本地验收

在项目目录用 PowerShell 执行。需要已安装 Microsoft Edge。

```powershell
New-Item -ItemType Directory -Force -Path tmp
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -B code\test_categories.py
.\.venv\Scripts\python.exe -B code\test_pending.py
.\.venv\Scripts\python.exe -B code\test_effective.py
.\.venv\Scripts\python.exe -B code\test_messages.py
.\.venv\Scripts\python.exe -B code\test_source_mapping.py
```

这些测试使用临时数据库与合成工作簿。其他验收脚本可能需要本机演示表或已导入的演示批次。

业务资料、原始表格、数据库、原件附件和运行日志由各自本地保管。模型调用为可选功能，本地流程无需 API 配置。
