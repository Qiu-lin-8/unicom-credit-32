"""Only synthetic data. No fixture here reads a workbook or database on disk."""
from io import BytesIO
from openpyxl import Workbook

DEPT = "示例一部"
OTHER = "示例二部"


def workbook(title, sheets):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        ws = book.create_sheet(name)
        for row in rows:
            ws.append(row)
    out = BytesIO()
    book.save(out)
    out.seek(0)
    return out, title+".xlsx"


def sample():
    names = {"A":"李＊华","B":"李＊华","C":"周＊","D":None,"E":"李＊华","F":"外＊部"}
    summary = [["账期","部门简称","姓名","HR编码","违规事项","违规大类备注","总扣分",
                "涉及违规数量","违规涉及事项/渠道备注","扣分分值（/分）","扣罚文件名称","队伍类型","单位全称"]]
    social = [["账期","对应渠道经理HR编码","考核类型","渠道编码","业务号码","涉及户数",
               "信誉分值","对应渠道经理名字","渠道名称","岗位名称","折算系数"]]
    own = [["账期","升档发展人HR人员编码","DEVICE_NUMBER","升档发展人/客户经理","升档受理渠道","异常类型"]]
    rank = [["账期","HR编码","岗位","截至2026年9月信誉分得分（分）","队伍排名","部门简称","人员姓名"]]
    for i, who in enumerate("FEDCBAG"):
        name = {"A":"外部排名名","G":"赵＊兰"}.get(who,names.get(who))
        rank.append([202609,"FIX-"+who,"演示岗位",80-i,i+1,OTHER if who in "AEF" else DEPT,name])

    def add(who,period,kind,points,phones=(),*,dept=DEPT,code="X",file=None):
        scene = str(period%100)+"月"+("先升后降" if kind=="自有人员" else "新入网销户")
        if kind=="稽核处罚":
            scene = "业务受理差错" if dept==DEPT else "外部专属事项"
        hr = "FIX-"+who
        summary.append([period,dept,names[who],hr,scene,kind,-points,len(phones) or 1,code,
                        -phones[0][1] if kind=="自有人员" else None,file,
                        "模拟渠道组" if who=="A" else "模拟经营组","演示分公司"])
        for tail,rate in phones:
            if kind=="社会渠道":
                social.append([period,hr,scene,code,"1030000"+tail,1,-rate,names[who],
                               "模拟门店"+code,"渠道经理",.1])
            else:
                own.append([period,hr,"1030000"+tail,names[who],"模拟自有厅","先升后降"])
    add("A",202607,"社会渠道",3.9,[("1101",.3),("1102",3.6)],file="七月渠道考核.xlsx")
    add("A",202607,"自有人员",6,[("1201",3),("1202",3)],file="七月自有考核.pdf")
    add("A",202608,"稽核处罚",1.5,file="八月业务差错通报.pdf")
    add("A",202608,"社会渠道",.6,[("1103",.6)],file="八月渠道考核.pdf")
    add("B",202607,"社会渠道",.8,[("2101",.8)],file="乙渠道考核.pdf")
    add("B",202608,"自有人员",3,[("2201",3)])
    add("C",202607,"稽核处罚",2,file="业务差错通报.pdf")
    add("C",202701,"稽核处罚",1)
    add("D",202608,"稽核处罚",.45)
    add("A",202607,"社会渠道",91,[("9101",91)],dept=OTHER,code="Y",file="跨部门依据.pdf")
    add("E",202607,"社会渠道",71,[("9102",71)],dept=OTHER,code="Y",file="外部同名.pdf")
    add("F",202612,"稽核处罚",56,dept=OTHER)
    add("B",202607,"社会渠道",9,code="Z",file="待核专属.pdf")
    return [workbook("汇总",{"扣罚汇总":summary}),workbook("社会",{"社会渠道":social}),
            workbook("自有",{"先升后降":own}),workbook("历史",{"历史排名":rank})]
