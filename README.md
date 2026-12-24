# 联通·誉见

联通 32 号赛题的本机演示项目。管理员导入考核 Excel 后，校验通过的批次立即生效，待核项留给稽核处理。系统支持手动发送站内通知、申诉复核和业务交互日志。

- 员工默认查看本人全部月份的累计扣分，可选择单月或起止月份。点击社会渠道、自有渠道、稽核处罚，查看相关记录、可核验的脱敏号码和依据。支持按范围导出本人明细。月分采用标明的模拟值，和历史排名分开展示。
- 员工可就整笔扣罚或勾选的一条、多条、全部已核对明细申请撤销。缺少可靠分值时保留待核。仅已正式发布的复核结果影响有效扣分。
- 部门负责人只读查询授权部门。名单合并本部门排名表人员和已归属的本部门扣罚人员，按编码去重，所选月份无扣罚的人也显示。按姓名搜索后点开个人分类明细。同名人员按批次编号区分。负责人无权代申诉、改分、下载原件或导出员工明细。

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
.\.venv\Scripts\python.exe -B code\test_period_range.py
.\.venv\Scripts\python.exe -B code\test_line_appeals.py
.\.venv\Scripts\python.exe -B code\test_exports.py
.\.venv\Scripts\python.exe -B preview\manager\test_preview.py
```

这些测试使用临时数据库与合成工作簿。其他验收脚本可能需要本机演示表或已导入的演示批次。无需业务数据即可[单独演示负责人查询](preview/manager/README.md)。

业务资料、原始表格、数据库、原件附件和运行日志由各自本地保管。模型调用为可选功能，本地流程无需 API 配置。
