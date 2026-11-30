"""
Mahalla ro'yxat boti (Telegram)
Kutubxona: pyTelegramBotAPI (telebot). Baza yo'q: ma'lumot bitta JSON faylda.

Ishga tushirish:
    py -m pip install -r requirements.txt
    py main.py

Token va ID kodda emas, .env faylda (yoki Render Environment'da) turadi.

Admin buyruqlari:
    /myid                      - o'zingizning Telegram ID ingiz
    /addmahalla Nomi           - mahalla qo'shish           (bosh admin)
    /mahallalar                - mahallalar va ID lari      (bosh admin)
    /addadmin TG_ID MAHALLA_ID - mahalla adminini tayinlash (bosh admin)
    /stat                      - statistika (o'z doirasida)
    /export                    - CSV yuklab olish (o'z doirasida)
"""
import csv
import io
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime

import telebot
from dotenv import load_dotenv
from telebot import types

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN or BOT_TOKEN.startswith("BU_YERGA"):
    sys.exit("BOT_TOKEN topilmadi. .env faylga (yoki Render Environment'ga) yozing.")

SUPER_ADMINS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",")
                if x.isdigit()}
DATA_PATH = os.getenv("DATA_PATH", "data.json")
MIN_AGE = 14

# threaded=False: xabarlar birma-bir qayta ishlanadi, JSON faylga xavfsiz yoziladi
bot = telebot.TeleBot(BOT_TOKEN, threaded=False)

CONSENT_TEXT = (
    "📋 <b>Ma'lumotlarni qayta ishlashga rozilik</b>\n\n"
    "Bu bot mahalla aholisi sonini aniqlash uchun ma'lumot yig'adi: "
    "FIO, tug'ilgan sana, pasport seriya/raqami, manzil va telefon raqami.\n\n"
    "• Ma'lumotlar faqat mahalla aholisini hisobga olish uchun ishlatiladi.\n"
    "• Ularni faqat vakolatli adminlar ko'ra oladi.\n"
    "• Siz o'z ma'lumotlaringizni istalgan vaqtda tahrirlashingiz yoki "
    "butunlay o'chirishingiz mumkin.\n\n"
    "Davom etish uchun rozilik bering."
)
# DIQQAT: bu matnni mahalla raisi / yurist bilan kelishib, o'zingizga moslang.

BTN_ADD = "➕ A'zo qo'shish"
BTN_FAM = "👨‍👩‍👧 Mening oilam"
BTN_DEL = "🗑 Ma'lumotlarimni o'chirish"


# ====================== Ma'lumotlar (JSON) ======================
def load():
    if not os.path.exists(DATA_PATH):
        return {"mahallas": {}, "next_mahalla": 1, "admins": {},
                "households": {}, "next_member": 1}
    with open(DATA_PATH, encoding="utf-8") as f:
        return json.load(f)


def save():
    tmp = DATA_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(DATA, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_PATH)  # yarim yozilgan fayl qolmasligi uchun


DATA = load()
STATE = {}  # uid -> {"step": ..., ...}  (suhbat holati, xotirada)


def get_hh(uid):
    return DATA["households"].get(str(uid))


def find_member(uid, mid):
    """Faqat o'z oilasidagi a'zoni topadi."""
    hh = get_hh(uid)
    if hh:
        for mem in hh["members"]:
            if mem["id"] == mid:
                return mem
    return None


def passport_taken(p, except_id=None):
    for hh in DATA["households"].values():
        for mem in hh["members"]:
            if mem["passport"] == p and mem["id"] != except_id:
                return True
    return False


def mname(mid):
    return DATA["mahallas"].get(str(mid), "?")


# ====================== Yordamchilar ======================
def age_of(bd):
    t = date.today()
    return t.year - bd.year - ((t.month, t.day) < (bd.month, bd.day))


def parse_birth(text):
    try:
        bd = datetime.strptime(text.strip(), "%d.%m.%Y").date()
    except ValueError:
        return None
    return bd if bd <= date.today() else None


def parse_passport(text):
    p = re.sub(r"\s", "", text).upper()
    return p if re.fullmatch(r"[A-Z]{2}\d{7}", p) else None


def mask(p):
    return f"{p[:2]}•••{p[-2:]}"


def menu_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(BTN_ADD, BTN_FAM)
    kb.row(BTN_DEL)
    return kb


def phone_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    kb.add(types.KeyboardButton("📱 Raqamni yuborish", request_contact=True))
    return kb


def mahalla_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(*sorted(DATA["mahallas"].values()))
    return kb


def relation_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("O'zim", "Turmush o'rtog'im")
    kb.row("O'g'lim", "Qizim")
    kb.row("Ota-onam", "Boshqa")
    return kb


def inline(*buttons):
    kb = types.InlineKeyboardMarkup()
    kb.row(*[types.InlineKeyboardButton(text=t, callback_data=d) for t, d in buttons])
    return kb


REMOVE = types.ReplyKeyboardRemove()


def say(chat_id, text, **kw):
    bot.send_message(chat_id, text, **kw)


# ====================== Umumiy buyruqlar ======================
@bot.message_handler(commands=["start"])
def cmd_start(m):
    uid = m.from_user.id
    STATE.pop(uid, None)
    if get_hh(uid):
        return say(m.chat.id, "Asosiy menyu 👇", reply_markup=menu_kb())
    say(m.chat.id,
        "Assalomu alaykum! Mahalla aholisini ro'yxatga olish botiga xush kelibsiz.\n"
        f"{MIN_AGE} yoshdan katta har bir kishi ro'yxatdan o'tishi kerak. "
        "Bitta odam butun oilasi ma'lumotlarini kirita oladi.")
    say(m.chat.id, CONSENT_TEXT, parse_mode="HTML",
        reply_markup=inline(("✅ Roziman", "consent_yes"),
                            ("❌ Rozi emasman", "consent_no")))


@bot.message_handler(commands=["cancel"])
def cmd_cancel(m):
    STATE.pop(m.from_user.id, None)
    if get_hh(m.from_user.id):
        say(m.chat.id, "Bekor qilindi.", reply_markup=menu_kb())
    else:
        say(m.chat.id, "Bekor qilindi. Qayta boshlash: /start", reply_markup=REMOVE)


@bot.message_handler(commands=["myid"])
def cmd_myid(m):
    say(m.chat.id, f"Sizning Telegram ID ingiz: {m.from_user.id}")


@bot.message_handler(commands=["deleteme"])
def cmd_deleteme(m):
    ask_wipe(m.chat.id)


def ask_wipe(chat_id):
    say(chat_id,
        "⚠️ Barcha ma'lumotlaringiz (oila a'zolari, manzil, telefon) "
        "butunlay o'chiriladi. Tasdiqlaysizmi?",
        reply_markup=inline(("Ha, hammasini o'chir", "wipe_y"), ("Bekor", "no")))


# ====================== Admin buyruqlari ======================
def admin_scope(uid):
    """None = hammasi (bosh admin); set = faqat shu mahallalar; False = admin emas."""
    if uid in SUPER_ADMINS:
        return None
    ids = DATA["admins"].get(str(uid))
    return set(ids) if ids else False


def in_scope(hh, scope):
    return scope is None or hh["mahalla_id"] in scope


@bot.message_handler(commands=["addmahalla"])
def cmd_addmahalla(m):
    if m.from_user.id not in SUPER_ADMINS:
        return
    parts = m.text.split(maxsplit=1)
    if len(parts) < 2:
        return say(m.chat.id, "Foydalanish: /addmahalla Nomi")
    name = parts[1].strip()
    if name in DATA["mahallas"].values():
        return say(m.chat.id, "Bunday mahalla bor.")
    DATA["mahallas"][str(DATA["next_mahalla"])] = name
    DATA["next_mahalla"] += 1
    save()
    say(m.chat.id, f"✅ «{name}» qo'shildi.")


@bot.message_handler(commands=["mahallalar"])
def cmd_mahallalar(m):
    if m.from_user.id not in SUPER_ADMINS:
        return
    lines = [f"{i}. {n}" for i, n in DATA["mahallas"].items()]
    say(m.chat.id, "\n".join(lines) or "Bo'sh.")


@bot.message_handler(commands=["addadmin"])
def cmd_addadmin(m):
    if m.from_user.id not in SUPER_ADMINS:
        return
    parts = m.text.split()
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        return say(m.chat.id, "Foydalanish: /addadmin TG_ID MAHALLA_ID")
    if parts[2] not in DATA["mahallas"]:
        return say(m.chat.id, "Bunday mahalla ID si yo'q. /mahallalar ni ko'ring.")
    ids = DATA["admins"].setdefault(parts[1], [])
    if int(parts[2]) not in ids:
        ids.append(int(parts[2]))
    save()
    say(m.chat.id, "✅ Admin tayinlandi.")


@bot.message_handler(commands=["stat"])
def cmd_stat(m):
    scope = admin_scope(m.from_user.id)
    if scope is False:
        return
    ages, by_m, by_s = Counter(), Counter(), Counter()
    total = houses = 0
    for hh in DATA["households"].values():
        if not in_scope(hh, scope):
            continue
        houses += 1
        mn = mname(hh["mahalla_id"])
        for mem in hh["members"]:
            a = age_of(date.fromisoformat(mem["birth"]))
            ages["14–17" if a < 18 else "18–59" if a < 60 else "60+"] += 1
            by_m[mn] += 1
            by_s[f"{mn} / {hh['street']}"] += 1
            total += 1
    out = [f"👥 Jami: {total} kishi", f"🏠 Xonadonlar: {houses}", "", "🎂 Yosh bo'yicha:"]
    out += [f"  {k}: {ages[k]}" for k in ("14–17", "18–59", "60+")]
    out += ["", "🏘 Mahalla bo'yicha:"] + [f"  {k}: {v}" for k, v in by_m.most_common()]
    out += ["", "🛣 Ko'cha bo'yicha:"] + [f"  {k}: {v}" for k, v in by_s.most_common(40)]
    say(m.chat.id, "\n".join(out))


@bot.message_handler(commands=["export"])
def cmd_export(m):
    scope = admin_scope(m.from_user.id)
    if scope is False:
        return
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Mahalla", "Ko'cha", "Uy", "FIO", "Tug'ilgan sana",
                "Pasport", "Qarindoshlik", "Telefon"])
    rows = []
    for hh in DATA["households"].values():
        if in_scope(hh, scope):
            for mem in hh["members"]:
                rows.append([mname(hh["mahalla_id"]), hh["street"], hh["house"],
                             mem["name"], mem["birth"], mem["passport"],
                             mem["relation"], hh["phone"]])
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    w.writerows(rows)
    f = io.BytesIO(buf.getvalue().encode("utf-8-sig"))
    f.name = "aholi.csv"
    bot.send_document(m.chat.id, f)


# ====================== Tugmalar (inline) ======================
@bot.callback_query_handler(func=lambda c: True)
def on_callback(c):
    uid, data, chat = c.from_user.id, c.data, c.message.chat.id
    try:
        if data == "consent_no":
            bot.edit_message_reply_markup(chat, c.message.message_id)
            say(chat, "Rozilik bermasangiz, ro'yxatdan o'tib bo'lmaydi. "
                      "Fikringiz o'zgarsa /start ni bosing.")

        elif data == "consent_yes":
            bot.edit_message_reply_markup(chat, c.message.message_id)
            STATE[uid] = {"step": "phone",
                          "consent_at": datetime.now().isoformat(timespec="seconds")}
            say(chat, "Rahmat! Telefon raqamingizni yuboring:", reply_markup=phone_kb())

        elif data.startswith("ed:"):
            _, field, mid = data.split(":")
            if not find_member(uid, int(mid)):
                return bot.answer_callback_query(c.id, "Topilmadi.", show_alert=True)
            STATE[uid] = {"step": "edit", "mid": int(mid), "field": field}
            prompt = {"name": "Yangi Familiya Ism Sharifni yozing:",
                      "birth": "Yangi tug'ilgan sana (KK.OO.YYYY):",
                      "passport": "Yangi pasport (AA1234567):"}[field]
            say(chat, prompt + "\n(Bekor qilish: /cancel)", reply_markup=REMOVE)

        elif data.startswith("del:"):
            mid = int(data.split(":")[1])
            mem = find_member(uid, mid)
            if not mem:
                return bot.answer_callback_query(c.id, "Topilmadi.", show_alert=True)
            say(chat, f"«{mem['name']}» ni o'chirishni tasdiqlaysizmi?",
                reply_markup=inline(("Ha, o'chir", f"dely:{mid}"), ("Bekor", "no")))

        elif data.startswith("dely:"):
            mid = int(data.split(":")[1])
            hh = get_hh(uid)
            if hh and find_member(uid, mid):
                hh["members"] = [x for x in hh["members"] if x["id"] != mid]
                save()
                bot.edit_message_text("🗑 O'chirildi.", chat, c.message.message_id)

        elif data == "wipe_y":
            if DATA["households"].pop(str(uid), None) is not None:
                save()
            STATE.pop(uid, None)
            bot.edit_message_text("🗑 Barcha ma'lumotlaringiz o'chirildi. "
                                  "Qayta ro'yxatdan o'tish uchun /start.",
                                  chat, c.message.message_id)

        elif data == "no":
            bot.edit_message_text("Bekor qilindi.", chat, c.message.message_id)
    finally:
        try:
            bot.answer_callback_query(c.id)
        except Exception:
            pass


# ====================== Kontakt (telefon) ======================
@bot.message_handler(content_types=["contact"])
def on_contact(m):
    uid = m.from_user.id
    st = STATE.get(uid)
    if not st or st["step"] != "phone":
        return
    if m.contact.user_id != uid:
        return say(m.chat.id, "Iltimos, o'zingizning raqamingizni yuboring.")
    if not DATA["mahallas"]:
        STATE.pop(uid, None)
        return say(m.chat.id, "Hozircha mahallalar kiritilmagan. "
                              "Administrator bilan bog'laning.", reply_markup=REMOVE)
    st.update(phone=m.contact.phone_number, step="mahalla")
    say(m.chat.id, "Qaysi mahallada yashaysiz?", reply_markup=mahalla_kb())


# ====================== Suhbat bosqichlari ======================
def step_phone(m, st, text):
    say(m.chat.id, "Iltimos, «📱 Raqamni yuborish» tugmasini bosing.")


def step_mahalla(m, st, text):
    for mid, name in DATA["mahallas"].items():
        if name == text:
            st.update(mahalla_id=int(mid), step="street")
            return say(m.chat.id, "Ko'cha nomini yozing:", reply_markup=REMOVE)
    say(m.chat.id, "Iltimos, tugmalardan birini tanlang.")


def step_street(m, st, text):
    st.update(street=text.title(), step="house")
    say(m.chat.id, "Uy raqamini yozing (masalan: 12 yoki 12-A):")


def step_house(m, st, text):
    DATA["households"][str(m.from_user.id)] = {
        "phone": st["phone"], "mahalla_id": st["mahalla_id"],
        "street": st["street"], "house": text,
        "consent_at": st["consent_at"], "members": []}
    save()
    STATE.pop(m.from_user.id, None)
    say(m.chat.id, "✅ Xonadon saqlandi. Endi oila a'zolarini qo'shing "
                   "(o'zingizdan boshlang).", reply_markup=menu_kb())


def step_name(m, st, text):
    if len(text.split()) < 2:
        return say(m.chat.id, "Kamida familiya va ismni yozing.")
    st.update(name=text, step="birth")
    say(m.chat.id, "Tug'ilgan sanasi (KK.OO.YYYY), masalan: 15.03.1990")


def step_birth(m, st, text):
    bd = parse_birth(text)
    if not bd:
        return say(m.chat.id, "Sana noto'g'ri. Format: KK.OO.YYYY (15.03.1990)")
    if age_of(bd) < MIN_AGE:
        STATE.pop(m.from_user.id, None)
        return say(m.chat.id, f"Bu shaxs {MIN_AGE} yoshga to'lmagan, "
                              "ro'yxatga olinmaydi.", reply_markup=menu_kb())
    st.update(birth=bd.isoformat(), step="passport")
    say(m.chat.id, "Pasport seriya va raqami (masalan: AA1234567):")


def step_passport(m, st, text):
    p = parse_passport(text)
    if not p:
        return say(m.chat.id, "Format noto'g'ri. Masalan: AA1234567")
    if passport_taken(p):
        return say(m.chat.id, "Bu pasport allaqachon ro'yxatdan o'tgan.")
    st.update(passport=p, step="relation")
    say(m.chat.id, "Oila boshlig'iga qarindoshligi kim?", reply_markup=relation_kb())


def step_relation(m, st, text):
    uid = m.from_user.id
    hh = get_hh(uid)
    if not hh:
        STATE.pop(uid, None)
        return say(m.chat.id, "Avval /start orqali ro'yxatdan o'ting.")
    hh["members"].append({"id": DATA["next_member"], "name": st["name"],
                          "birth": st["birth"], "passport": st["passport"],
                          "relation": text})
    DATA["next_member"] += 1
    save()
    STATE.pop(uid, None)
    say(m.chat.id, f"✅ {st['name']} ro'yxatga olindi. Oilangizda jami: "
                   f"{len(hh['members'])} nafar.\n"
                   "Yana qo'shish uchun «➕ A'zo qo'shish» ni bosing.",
        reply_markup=menu_kb())


def step_edit(m, st, text):
    uid = m.from_user.id
    mem = find_member(uid, st["mid"])
    if not mem:
        STATE.pop(uid, None)
        return say(m.chat.id, "Topilmadi.", reply_markup=menu_kb())
    field = st["field"]
    if field == "name":
        if len(text.split()) < 2:
            return say(m.chat.id, "Kamida familiya va ismni yozing.")
        mem["name"] = text
    elif field == "birth":
        bd = parse_birth(text)
        if not bd:
            return say(m.chat.id, "Sana noto'g'ri. Format: KK.OO.YYYY")
        if age_of(bd) < MIN_AGE:
            return say(m.chat.id, f"{MIN_AGE} yoshdan kichik bo'lishi mumkin emas. "
                                  "Kerak bo'lsa, a'zoni o'chiring.")
        mem["birth"] = bd.isoformat()
    else:
        p = parse_passport(text)
        if not p:
            return say(m.chat.id, "Format noto'g'ri. Masalan: AA1234567")
        if passport_taken(p, except_id=mem["id"]):
            return say(m.chat.id, "Bu pasport boshqa a'zoda mavjud.")
        mem["passport"] = p
    save()
    STATE.pop(uid, None)
    say(m.chat.id, "✅ Yangilandi.", reply_markup=menu_kb())


STEPS = {"phone": step_phone, "mahalla": step_mahalla, "street": step_street,
         "house": step_house, "name": step_name, "birth": step_birth,
         "passport": step_passport, "relation": step_relation, "edit": step_edit}


# ====================== Oddiy matnlar ======================
def show_family(m):
    hh = get_hh(m.from_user.id)
    if not hh:
        return say(m.chat.id, "Avval /start orqali ro'yxatdan o'ting.")
    if not hh["members"]:
        return say(m.chat.id, "Hali hech kim qo'shilmagan.", reply_markup=menu_kb())
    for mem in hh["members"]:
        bd = date.fromisoformat(mem["birth"]).strftime("%d.%m.%Y")
        kb = types.InlineKeyboardMarkup()
        mid = mem["id"]
        kb.row(types.InlineKeyboardButton("✏️ FIO", callback_data=f"ed:name:{mid}"),
               types.InlineKeyboardButton("✏️ Sana", callback_data=f"ed:birth:{mid}"),
               types.InlineKeyboardButton("✏️ Pasport", callback_data=f"ed:passport:{mid}"))
        kb.row(types.InlineKeyboardButton("🗑 O'chirish", callback_data=f"del:{mid}"))
        say(m.chat.id, f"👤 {mem['name']}\n🎂 {bd}\n🪪 {mask(mem['passport'])}\n"
                       f"👪 {mem['relation']}", reply_markup=kb)


@bot.message_handler(content_types=["text"])
def on_text(m):
    uid, text = m.from_user.id, m.text.strip()
    if text.startswith("/"):
        return say(m.chat.id, "Noma'lum buyruq.")
    st = STATE.get(uid)
    if st:
        return STEPS[st["step"]](m, st, text)

    if text == BTN_ADD:
        if not get_hh(uid):
            return say(m.chat.id, "Avval /start orqali ro'yxatdan o'ting.")
        STATE[uid] = {"step": "name"}
        say(m.chat.id, "Familiya Ism Sharifini yozing:\n(Bekor qilish: /cancel)",
            reply_markup=REMOVE)
    elif text == BTN_FAM:
        show_family(m)
    elif text == BTN_DEL:
        ask_wipe(m.chat.id)
    else:
        say(m.chat.id, "Menyudan foydalaning yoki /start ni bosing.")


if __name__ == "__main__":
    print("Bot ishga tushdi...")
    bot.infinity_polling(skip_pending=True)
