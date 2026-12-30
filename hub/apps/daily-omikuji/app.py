"""A daily fortune slip for the Pixer panel."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import ImageFont, ImageOps

from pixer.draw import canvas, wrap


INK = 16
MID = 72
RANKS_ZH = ("大吉", "中吉", "小吉", "吉", "末吉", "凶")
RANKS_EN = ("GREAT BLESSING", "MIDDLE BLESSING", "SMALL BLESSING", "BLESSING", "LATE BLESSING", "CURSE")
# Weights keep a desk slip kinder than a shrine, without making every day 大吉.
RANK_BAG = (0, 0, 1, 1, 1, 2, 2, 3, 3, 3, 3, 4, 4, 4, 5)

SLIPS_ZH = (
    ("风过纸窗", "灯还亮着", "你要找的", "已在桌上"),
    ("慢一点也没关系", "茶凉之前", "事情会自己", "排好"),
    ("有人记得你", "随口说的那句话", "今天可以", "回信"),
    ("门没有锁", "只是需要你", "先伸手", "推开"),
    ("云从左边来", "雨不一定落下", "适合把桌子", "擦干净"),
    ("旧钥匙还能用", "只是锁已经", "换了地方", "别急着扔"),
    ("把一件小事做完", "比把十件大事", "想完更接近", "答案"),
    ("路上会遇见熟人", "不必解释", "你为什么", "走得慢"),
    ("今晚适合早睡", "明天的问题", "会矮一截", "先休息"),
    ("口袋里的纸团", "先打开", "再决定", "要不要扔"),
    ("有一封未读消息", "它不急", "你也不必立刻", "成为另一个人"),
    ("水开了就关火", "别让等待", "变成另一种", "工作"),
    ("你以为错过的车", "下一班其实", "更空", "再等一会"),
    ("把窗帘拉开一点", "房间会承认", "现在是白天", "起来走走"),
    ("若今日不顺", "就把鞋带", "重新系一次", "再出门"),
    ("幸运不是声音", "很大的东西", "它比较像", "准时的热水"),
    ("先吃饭", "再回复那些", "需要勇气的", "句子"),
    ("有人在远处", "为你留了一盏", "不太亮的灯", "今晚回去"),
    ("适合整理抽屉", "不适合开始", "一场争论", "先停手"),
    ("你要的答案", "写在已经做过", "的那一步里", "回头看一眼"),
    ("今天的风", "适合走路", "不适合说服", "别人"),
    ("把名字写清楚", "比把计划", "写很长", "更有用"),
    ("若感到空", "就去洗一个", "杯子", "再坐下"),
    ("小事会排队", "大事会迟到", "你只需要", "站在自己这边"),
    ("不要向沉默的人", "追问第二次", "答案已经", "在沉默里"),
    ("一页纸足够", "记下今天", "真正完成的事", "其余可明日"),
    ("傍晚之前", "把答应过的", "那件小事", "做掉"),
    ("你不是停住了", "只是在等", "一个更清楚的", "路口"),
    ("灯下还有位置", "坐下来", "就不算迟到", "今晚如此"),
    ("先把桌面空出", "一块地方", "新的事情", "才肯过来"),
)

SLIPS_EN = (
    ("The window is open.", "What you need", "is already", "on the desk."),
    ("Walk slowly.", "The tea can cool.", "The work will", "line itself up."),
    ("Someone kept a sentence", "you said in passing.", "You may answer", "today."),
    ("The door is not locked.", "It only wants", "your hand", "first."),
    ("Clouds from the left.", "Rain may not fall.", "Wipe the desk", "clean."),
    ("The old key still turns.", "The lock has", "simply moved.", "Look again."),
    ("Finish one small thing.", "That is closer", "than planning", "ten large ones."),
    ("You will meet someone.", "You do not owe them", "a reason for", "walking slowly."),
    ("Sleep early.", "Tomorrow's problem", "will be shorter", "after rest."),
    ("Open the crumpled paper", "before you decide", "to throw it", "away."),
    ("One message can wait.", "You do not have to", "become someone else", "tonight."),
    ("When the water boils,", "turn off the flame.", "Waiting is not", "more work."),
    ("The train you missed", "was full.", "The next one", "has room."),
    ("Open the curtain.", "The room will admit", "that it is day.", "Stand up."),
    ("If the day is rough,", "tie the shoe again,", "then leave", "the house."),
    ("Luck is not loud.", "It is more like", "hot water that", "arrives on time."),
    ("Eat first.", "Then answer", "the sentences", "that need courage."),
    ("Someone far away", "left a small lamp", "on for you.", "Go home tonight."),
    ("Tidy a drawer.", "Do not start", "an argument.", "Stop your hand."),
    ("The answer is", "in the step", "you already took.", "Look back once."),
    ("Today's wind", "is good for walking", "and poor for", "persuading."),
    ("Write the name clearly.", "That helps more", "than a long", "plan."),
    ("If you feel empty,", "wash one cup,", "then sit", "down again."),
    ("Small things queue.", "Large things arrive late.", "Stand on", "your own side."),
    ("Do not ask a silent person", "a second time.", "The answer is", "already quiet."),
    ("One page is enough", "for what you", "actually finished", "today."),
    ("Before evening,", "do the small thing", "you already", "promised."),
    ("You have not stopped.", "You are waiting", "for a clearer", "crossing."),
    ("There is still a seat", "under the lamp.", "Sitting down", "is not lateness."),
    ("Clear one patch", "of the desk.", "The next thing", "may come over."),
)

NOTES_ZH = (
    ("愿望", "宜把话说短"),
    ("健康", "宜早睡"),
    ("工作", "宜先做完一件"),
    ("出行", "宜慢行"),
    ("愿望", "忌反复追问"),
    ("健康", "忌空腹硬撑"),
    ("工作", "忌同时开太多头"),
    ("出行", "忌赶最后一班"),
)
NOTES_EN = (
    ("WISH", "Do keep the sentence short"),
    ("HEALTH", "Do sleep early"),
    ("WORK", "Do finish one thing first"),
    ("TRAVEL", "Do walk slowly"),
    ("WISH", "Avoid asking twice"),
    ("HEALTH", "Avoid skipping meals"),
    ("WORK", "Avoid opening too many fronts"),
    ("TRAVEL", "Avoid the last crowded train"),
)


def _zone(name: str):
    text = str(name or "").strip()
    if not text:
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo(text)
    except ZoneInfoNotFoundError:
        return timezone.utc


def _local(now: datetime, tz) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(tz)


def _digest(label: str) -> bytes:
    return hashlib.sha256(label.encode("utf-8")).digest()


def _face(assets, size: int):
    path = assets / "omikuji-type.ttf"
    if path.is_file():
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def render(ctx):
    tz = _zone(ctx.config.get("timezone", "UTC"))
    local = _local(ctx.now, tz)
    language = str(ctx.config.get("language", "zh")).strip().lower()
    if language not in ("zh", "en"):
        language = "zh"
    seed = str(ctx.config.get("seed", "")).strip() or local.strftime("%Y-%m-%d")
    invert = bool(ctx.config.get("invert", False))
    digest = _digest(seed)

    rank_i = RANK_BAG[digest[0] % len(RANK_BAG)]
    slip_i = digest[1] % len(SLIPS_ZH)
    note_a = digest[2] % 4
    note_b = 4 + digest[3] % 4
    number = 1 + digest[4] % 99

    image, draw = canvas()
    face = lambda size: _face(ctx.assets_dir, size)

    # Paper slip centered on the panel.
    slip = (486, 56, 1386, 1348)
    draw.rectangle((0, 0, 1872, 1404), fill=232)
    draw.rectangle(slip, fill=255, outline=INK, width=4)
    draw.rectangle((slip[0] + 18, slip[1] + 18, slip[2] - 18, slip[3] - 18), outline=INK, width=2)

    if language == "zh":
        draw.text((936, 120), "今日神签", font=face(48), fill=INK, anchor="mm")
        draw.line((560, 168, 1312, 168), fill=INK, width=2)
        draw.text((936, 280), RANKS_ZH[rank_i], font=face(120), fill=INK, anchor="mm")
        draw.text((936, 370), f"第 {number:02d} 签", font=face(32), fill=MID, anchor="mm")
        draw.line((600, 420, 1272, 420), fill=INK, width=2)
        y = 490
        for line in SLIPS_ZH[slip_i]:
            draw.text((936, y), line, font=face(44), fill=INK, anchor="mm")
            y += 70
        draw.line((600, 790, 1272, 790), fill=INK, width=2)
        left_note = NOTES_ZH[note_a]
        right_note = NOTES_ZH[note_b]
        draw.text((700, 860), left_note[0], font=face(32), fill=MID, anchor="mm")
        draw.text((700, 920), left_note[1], font=face(36), fill=INK, anchor="mm")
        draw.text((1172, 860), right_note[0], font=face(32), fill=MID, anchor="mm")
        draw.text((1172, 920), right_note[1], font=face(36), fill=INK, anchor="mm")
        draw.line((600, 1000, 1272, 1000), fill=INK, width=2)
        draw.text((936, 1080), local.strftime("%Y年%m月%d日"), font=face(36), fill=INK, anchor="mm")
        draw.text((936, 1160), "一签一日  ·  看过即可", font=face(28), fill=MID, anchor="mm")
    else:
        draw.text((936, 120), "DAILY OMIKUJI", font=face(40), fill=INK, anchor="mm")
        draw.line((560, 168, 1312, 168), fill=INK, width=2)
        rank = RANKS_EN[rank_i]
        draw.text((936, 270), rank, font=face(48 if len(rank) > 14 else 56), fill=INK, anchor="mm")
        draw.text((936, 350), f"Slip {number:02d}", font=face(30), fill=MID, anchor="mm")
        draw.line((600, 400, 1272, 400), fill=INK, width=2)
        y = 470
        for line in SLIPS_EN[slip_i]:
            draw.text((936, y), line, font=face(36), fill=INK, anchor="mm")
            y += 64
        draw.line((600, 760, 1272, 760), fill=INK, width=2)
        left_note = NOTES_EN[note_a]
        right_note = NOTES_EN[note_b]
        draw.text((700, 830), left_note[0], font=face(28), fill=MID, anchor="mm")
        for i, line in enumerate(wrap(left_note[1], face(28), 280, max_lines=2)):
            draw.text((700, 880 + i * 38), line, font=face(28), fill=INK, anchor="mm")
        draw.text((1172, 830), right_note[0], font=face(28), fill=MID, anchor="mm")
        for i, line in enumerate(wrap(right_note[1], face(28), 280, max_lines=2)):
            draw.text((1172, 880 + i * 38), line, font=face(28), fill=INK, anchor="mm")
        draw.line((600, 1000, 1272, 1000), fill=INK, width=2)
        draw.text((936, 1080), local.strftime("%B %d, %Y"), font=face(34), fill=INK, anchor="mm")
        draw.text((936, 1160), "One slip a day", font=face(28), fill=MID, anchor="mm")

    if invert:
        image = ImageOps.invert(image)
    return image
