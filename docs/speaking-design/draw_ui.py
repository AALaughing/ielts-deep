"""Render original UI design boards; no browser or application automation."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import math

OUT = Path(__file__).resolve().parent
W, H = 1440, 960
C = dict(bg='#F5F7FB', panel='#FFFFFF', ink='#17233C', muted='#68778F', line='#E4E9F2', blue='#345FE6', pale='#EDF2FF', green='#237D66', red='#BC4C58')
FONT = 'C:/Windows/Fonts/msyh.ttc'
BOLD = 'C:/Windows/Fonts/msyhbd.ttc'

def font(size=18, bold=False):
    return ImageFont.truetype(BOLD if bold else FONT, size)

def text(x,y,value,size=18,color=None,bold=False):
    d.text((x,y),str(value),font=font(size,bold),fill=color or C['ink'])

def box(x,y,w,h,fill=None,r=16,outline=None):
    d.rounded_rectangle((x,y,x+w,y+h),r,fill=fill or C['panel'],outline=outline)

def line(x1,y1,x2,y2):
    d.line((x1,y1,x2,y2),fill=C['line'],width=1)

def button(x,y,w,label,primary=True):
    box(x,y,w,44,C['blue'] if primary else C['panel'],10,None if primary else C['line'])
    text(x+16,y+10,label,16,'#FFFFFF' if primary else C['ink'])

def tag(x,y,label,fill=None,color=None):
    width=int(d.textlength(label,font=font(13)))+24
    box(x,y,width,28,fill or C['pale'],7)
    text(x+12,y+5,label,13,color or C['blue'])
    return width

def lines(x,y,items,size=17,color=None,gap=32):
    for i,t in enumerate(items): text(x,y+i*gap,t,size,color)

def shell(title, subtitle, active=0):
    global im,d
    im=Image.new('RGB',(W,H),C['bg']); d=ImageDraw.Draw(im)
    d.rectangle((0,0,210,H),fill=C['panel'])
    box(26,28,42,42,C['blue'],12); text(37,34,'S',26,'#FFFFFF',True)
    text(80,28,'Speaking',20,bold=True);text(80,54,'IELTS LOCAL',11,C['muted'])
    text(26,110,'我的口语空间',13,C['muted'])
    for i,(icon,label) in enumerate([('01','口语题库'),('02','模拟考试'),('03','练习记录'),('04','设置与数据')]):
        y=148+i*62
        if i==active: box(16,y-7,178,48,C['pale'],10)
        text(30,y,icon,13,C['blue'] if i==active else C['muted'])
        text(66,y-2,label,17,C['blue'] if i==active else C['ink'],i==active)
    line(24,435,186,435);text(28,460,'返回听力 / 阅读 / 写作',13,C['muted'])
    box(20,810,170,110,C['bg'],12)
    text(34,828,'个人练习 · 本地保存',14,bold=True)
    text(34,858,'题目 / 录音 / 报告',13,C['muted'])
    text(34,886,'数据由自己掌握',13,C['muted'])
    text(250,28,'IELTS Local  /  Speaking',14,C['muted'])
    tag(1200,24,'设计示例 · 非真实记录',color=C['muted'],fill='#E9EDF3')
    text(250,86,title,30,bold=True);text(250,132,subtitle,16,C['muted'])

def save(name):
    im.save(OUT/f'{name}.png')

shell('今天，练好一个回答。','选择话题，开口练习，再和 AI 一起打磨表达。')
box(250,182,1148,128,C['blue'])
text(278,203,'完整口语模拟',24,'#FFFFFF',True)
text(278,246,'Part 1 → Part 2 → Part 3 · 约 11–14 分钟 · 结束后统一反馈',16,'#E2E9FF')
box(1198,224,170,46,'#FFFFFF',10);text(1218,235,'开始考前检查 →',16,C['blue'])
box(250,338,720,48,outline=C['line']);text(270,350,'搜索题目、话题或关键词…',16,C['muted'])
button(992,340,120,'＋ 添加题目',False);button(1130,340,120,'导入题包',False)
for x,label in [(250,'全部'),(328,'Part 1'),(422,'Part 2'),(516,'Part 3')]:
    tag(x,408,label,C['blue'] if label=='全部' else '#FFFFFF','#FFFFFF' if label=='全部' else C['muted'])
text(660,411,'话题：全部    来源：全部    状态：全部',15,C['muted'])
cards=[('Part 1 · Daily life','Home & hometown','Where is your hometown?','日常生活 · 家乡','未练习'),('Part 2 · People','A helpful person','Describe a person who helped you','learn something.','待复习'),('Part 3 · Education','Learning from others','Why do people learn from others?','与人物题卡关联','已练习')]
for i,(part,title,q,sub,status) in enumerate(cards):
    x=250+i*390;box(x,464,368,270)
    tag(x+22,485,part);text(x+22,534,title,23,bold=True)
    text(x+22,579,q,15);text(x+22,607,sub,15,C['muted'])
    text(x+22,681,status,14,C['muted']);button(x+218,670,128,'开始练习 →')
box(250,766,1148,140)
text(274,788,'我的复习清单',20,bold=True);text(274,831,'A helpful person',17)
text(600,834,'上次关注：叙述过去经历时，保持时态一致',15,C['muted'])
button(1210,823,160,'重新回答 →',False)
save('01-library')

shell('A helpful person','自由练习  /  Part 2  /  People · 回答后可以继续向 AI 提问')
box(250,184,342,714);tag(274,206,'PART 2 · CUE CARD')
lines(274,258,['Describe a person who','helped you learn','something.'],23,gap=35)
text(274,391,'You should say:',17,C['muted'])
lines(274,431,['• who the person is','• what you learned','• how they helped you'],17,gap=37)
lines(274,566,['and explain why their help','was useful to you.'],17,gap=30)
button(274,655,144,'播放题目',False)
line(274,727,565,727);text(274,753,'参考思路与表达  ›',16,C['blue'])
text(274,800,'先试着自己回答，再打开参考。',14,C['muted'])
box(612,184,402,714);text(636,209,'你的回答',21,bold=True)
tag(636,255,'文字作答',C['blue'],'#FFFFFF');tag(752,255,'语音作答','#F0F3F8',C['muted'])
box(636,307,354,286,C['bg'],12)
lines(654,328,['Last year, my teacher help me','prepare for an important exam.','He was very patient and','explained things clearly.'],17,gap=33)
text(652,551,'示例草稿',13,C['muted'])
button(636,616,354,'提交回答，获取反馈 →')
line(636,701,990,701);text(636,724,'语音作答时',15,bold=True)
text(636,757,'录音 → 回放 → 校对转写 → 提交',14,C['muted'])
button(636,811,160,'查看上次回答',False)
box(1034,184,364,714);text(1058,210,'AI 口语教练',21,bold=True)
text(1058,251,'先表达清楚，再说得自然。',14,C['muted'])
box(1058,303,316,302,C['pale'],12)
lines(1076,324,['你已经说清楚了老师如何帮助你。','这里可以先改进时态：'],15,gap=30)
text(1076,403,'my teacher help me',17,C['red'])
text(1076,440,'→ my teacher helped me',17,C['green'])
lines(1076,491,['因为你在讲去年发生的事，','help 应使用过去式 helped。','接下来可以补充一个具体例子。'],15,gap=29)
tag(1058,638,'逐句解释');tag(1178,638,'保留原意改写')
tag(1058,681,'继续追问');tag(1178,681,'少用难词')
box(1058,763,316,95,C['bg'],10);text(1072,779,'继续问教练…',15,C['muted'])
text(1294,823,'发送 →',14,C['blue']);save('02-practice')

shell('准备开始完整模拟','完成一次试音和试录，再进入连续的英文口语考试。',1)
box(250,186,704,694);text(278,214,'01  设备检查',23,bold=True)
text(278,271,'考官声音',17,bold=True);button(278,312,210,'播放试音',False)
text(278,391,'你的麦克风',17,bold=True)
box(278,433,646,100,C['bg']);text(302,453,'默认麦克风',17);text(302,488,'录一小段话，确认回放清晰。',15,C['muted'])
button(278,562,170,'试录 5 秒');button(466,562,160,'播放试录',False)
line(278,649,924,649);text(278,680,'02  选择试卷',23,bold=True)
tag(278,736,'随机组卷',C['blue'],'#FFFFFF');tag(407,736,'选择套题','#F0F3F8',C['muted'])
text(278,800,'Part 3 将围绕本次 Part 2 的主题展开。',16,C['muted'])
box(978,186,420,694);text(1006,214,'本次模拟',23,bold=True)
lines(1006,281,['Part 1     4–5 分钟','Part 2     3–4 分钟','Part 3     4–5 分钟'],19,gap=54)
line(1006,461,1370,461)
lines(1006,493,['全程语音作答','考试中不显示范文或纠错','完成后保存录音并生成报告'],17,gap=45)
button(1006,746,364,'开始完整模考 →')
text(1006,811,'试麦时间不计入考试。',14,C['muted']);save('03-preflight')

shell('Speaking mock test','严格模拟 · 题卡与笔记仅在 Part 2 显示',1)
box(250,180,1148,64);tag(280,198,'Part 1  已完成','#EEF6F2',C['green']);tag(477,198,'Part 2  准备中',C['blue'],'#FFFFFF');tag(684,198,'Part 3  待开始','#F0F3F8',C['muted'])
box(250,268,386,630)
d.ellipse((350,322,536,508),fill=C['pale']);d.ellipse((419,354,467,402),fill='#8EA6ED');d.rounded_rectangle((390,412,497,474),40,fill='#8EA6ED')
text(376,538,'Your examiner',21,bold=True);text(339,580,'You have one minute to prepare.',16,C['muted'])
for i in range(31):
    h=int(6+15*abs(math.sin(i*1.8)));x=333+i*7;d.rounded_rectangle((x,640-h,x+3,640+h),2,fill='#9EB3EF')
text(356,711,'准备结束后开始回答',17,C['muted'])
button(340,810,206,'结束本次模拟',False)
box(660,268,738,630);tag(688,292,'CUE CARD')
text(1160,290,'准备剩余',14,C['muted']);text(1245,282,'00:48',30,C['blue'],True)
lines(688,354,['Describe a person who helped you','learn something.'],25,gap=36)
text(688,461,'You should say:',17,C['muted'])
lines(688,501,['• who the person is','• what you learned','• how they helped you'],18,gap=35)
text(688,622,'and explain why their help was useful to you.',18)
line(688,682,1370,682);text(688,707,'准备笔记',16,bold=True)
box(688,747,682,118,C['bg'],10);text(706,766,'teacher · last year · exam · patient · confidence',17,C['muted'])
text(706,826,'笔记不计入评分',13,C['muted']);save('04-mock')

shell('你的口语复盘','完整模拟 · People & learning · 本地转写 + Codex 文字分析 · 示例',2)
box(250,184,270,218,C['blue']);text(275,208,'本次练习',17,'#E4EAFF');text(274,262,'已完成',46,'#FFFFFF',True);text(275,356,'本地版不提供口语总分',14,'#E4EAFF')
for i,(a,b) in enumerate([('流利度与连贯性','组织建议'),('词汇资源','用词建议'),('语法多样性与准确性','语法建议'),('发音','未评估')]):
    x=540+i*218;box(x,184,204,218);text(x+18,209,a,15,C['muted']);text(x+18,274,b,26,bold=True)
    text(x+18,345,'回放自评' if i==3 else '查看原句 →',14,C['blue'])
box(250,426,724,458);text(276,450,'从原句看到问题',22,bold=True)
tag(276,496,'语法 · Part 2');text(276,544,'“Last year, my teacher help me prepare…”',20)
text(276,591,'过去经历要保持时态一致：help → helped。',17,C['muted'])
box(276,638,672,64,C['pale'],10);text(294,659,'Last year, my teacher helped me prepare…',18,C['blue'])
button(276,729,158,'回放这段回答',False);button(450,729,158,'为什么这样改',False)
text(276,817,'录音与转写  /  Part 1    Part 2    Part 3',15,C['muted'])
box(998,426,400,458);text(1024,450,'下一次，专注这三件事',22,bold=True)
lines(1024,511,['01  保持过去时一致','02  给出一个具体细节','03  用意群组织长句'],18,gap=62)
button(1024,731,348,'重新回答这道题 →');button(1024,793,348,'加入复习清单',False)
save('05-report')

shell('看见每一次进步','保留原始回答，比较同类练习，找到下一步。',2)
box(250,186,1148,292);text(278,211,'每次练习时长 · 分钟',21,bold=True);text(1037,215,'示例数据 · 不是成绩',14,C['muted'])
for y in [290,340,390]:line(320,y,1340,y)
for y,t in [(278,'15'),(328,'10'),(378,'5')]:text(278,y,t,13,C['muted'])
pts=[(366,390),(565,340),(764,390),(963,340),(1222,340)]
d.line(pts,fill=C['blue'],width=4)
for x,y in pts:d.ellipse((x-6,y-6,x+6,y+6),fill=C['blue'])
for x,v in zip([346,545,744,943,1202],['11/02','11/05','11/08','11/11','11/15']):text(x,424,v,13,C['muted'])
text(250,514,'练习记录',23,bold=True);tag(1080,517,'全部');tag(1158,517,'完整模拟');tag(1275,517,'单题练习')
box(250,573,1148,313)
for x,label in [(278,'日期'),(464,'题目 / 话题'),(882,'模式'),(1076,'结果'),(1280,'操作')]:text(x,594,label,14,C['muted'])
rows=[('11月15日','People & learning','完整模拟','已复盘'),('11月14日','A helpful person','文字练习','文字反馈'),('11月13日','Home & hometown','语音练习','待复习')]
for i,row in enumerate(rows):
    y=646+i*76;line(278,y-14,1370,y-14)
    for x,v in zip([278,464,882,1076],row):text(x,y,v,16)
    text(1280,y,'查看 →',16,C['blue'])
save('06-history')

shell('设置与数据','连接你的 AI，选择声音，并管理本地练习记录。',3)
box(250,186,714,698);text(278,210,'AI 与语音',23,bold=True)
settings=[('文字教练','Codex（联网分析）','分析、改写与继续对话'),('语音识别','faster-whisper（本地）','录音留在本机，生成可校对的文字'),('考官声音','本地英文朗读','题目朗读与考试引导'),('发音评价','暂不启用','保留录音回放，不凭文字猜测发音')]
for i,(a,b,c) in enumerate(settings):
    y=271+i*128;text(278,y,a,16,bold=True);box(478,y-8,456,44,C['bg'],8);text(494,y,b,16)
    text(478,y+48,c,14,C['muted']);line(278,y+91,934,y+91)
button(278,815,186,'测试连接',False)
box(988,186,410,362);text(1016,210,'本地数据',23,bold=True)
lines(1016,266,['题目、录音、转写和反馈','保存在你的电脑上。'],17,gap=32)
box(1016,355,354,48,C['bg'],8);text(1030,369,'ITLES_Deep / user-data',16)
button(1016,433,164,'导出完整备份');button(1195,433,175,'恢复备份',False)
text(1016,502,'Codex分析时发送文字，录音留在本机。',13,C['muted'])
box(988,572,410,312);text(1016,596,'练习偏好',23,bold=True)
lines(1016,657,['界面：中文 · 题目：英文','目标分数：7.0 · 基础循序提升','讲解：中文解释 + 英文改写'],17,gap=48)
save('07-settings')

# A legible contact sheet, seven screens with clear labels.
names=[('01-library','01 题库'),('02-practice','02 自由练习'),('03-preflight','03 考前检查'),('04-mock','04 严格模考'),('05-report','05 报告'),('06-history','06 历史'),('07-settings','07 设置')]
sheet=Image.new('RGB',(1500,2210),'#E9EDF5');sd=ImageDraw.Draw(sheet)
sd.text((32,20),'IELTS Speaking · 个人口语练习助手',font=font(28,True),fill=C['ink'])
sd.text((32,64),'原创 UI 设计提案 / 2026.11.15 / 图中内容均为示例',font=font(16),fill=C['muted'])
for i,(name,label) in enumerate(names):
    x=26+(i%2)*748;y=116+(i//2)*518
    sd.text((x,y),label,font=font(20,True),fill=C['ink'])
    tile=Image.open(OUT/f'{name}.png').resize((720,480),Image.Resampling.LANCZOS)
    sheet.paste(tile,(x,y+32))
sheet.save(OUT/'ui-overview.png')
print('Generated 7 screens and ui-overview.png')
