"""Command lists shown by /social, /utility, /coupons and the help pages."""


def _page(title, rows, footer):
    body = "\n".join(f"{icon} {cmd} - {text}" for icon, cmd, text in rows)
    return f"<b>{title}</b>\n\n{body}\n\n👉 <i>{footer}</i>"


SOCIAL = _page("🎭 Eʟᴀʀᴀ Aᴄᴛɪᴏɴ Cᴏᴍᴍᴀɴᴅꜱ", [
    ("🤗", "/hug", "wrap someone in a warm hug"),
    ("😘", "/kiss", "give someone a sweet kiss"),
    ("🫂", "/cuddle", "cuddle up with someone"),
    ("🥰", "/pat", "give a gentle head pat"),
    ("🙌", "/highfive", "share a high five"),
    ("😁", "/bite", "take a playful bite"),
    ("👋", "/slap", "slap someone"),
    ("🦵", "/kick", "send someone flying"),
    ("😉", "/flirt", "try your best line"),
    ("❤️", "/love", "check the love between you"),
    ("💘", "/crush", "reveal a crush"),
    ("💞", "/couple", "see the couple of the day"),
    ("💍", "/propose", "propose to someone"),
    ("💒", "/marriage", "check your marriage"),
    ("💔", "/divorce", "end a marriage"),
], "Reply to someone's message with a command to use it.")

UTILITY = _page("🛠 Uᴛɪʟɪᴛʏ Cᴏᴍᴍᴀɴᴅꜱ", [
    ("🖼", "/q", "turn a message, video or GIF into a sticker"),
    ("🎙", "/voice", "turn your text into a voice note"),
    ("🔤", "/font 1-4", "write your text in a stylish font"),
    ("🧩", "/own", "save a photo or sticker to your pack"),
    ("🌐", "/tr", "translate any message"),
    ("🛡", "/admins", "list the group admins"),
    ("👑", "/owner", "tag the group owner"),
    ("🤔", "/truth", "get a truth question"),
    ("🔥", "/dare", "get a dare"),
    ("🏆", "/topgamers", "biggest game winners"),
    ("📊", "/mystats", "your game stats and winnings"),
], "Font styles: /font 1 ᴇʟᴀʀᴀ · 2 𝐄𝐥𝐚𝐫𝐚 · 3 𝗘𝗹𝗮𝗿𝗮 · 4 𝙴𝚕𝚊𝚛𝚊")

COUPONS = _page("🎟 Cᴏᴜᴘᴏɴ Cᴏᴍᴍᴀɴᴅꜱ", [
    ("✨", "/create_coupon CODE amount users", "create a coupon"),
    ("🎁", "/coupon CODE", "claim your coupon balance"),
    ("🔎", "/status", "see how many claims are left"),
    ("🗑", "/del_coupon", "delete it and get the rest back"),
    ("📜", "/coupons", "show this list"),
], "One coupon per group. Only a Premium admin with enough balance can create it.")

LUDO = _page("🎲 Lᴜᴅᴏ", [("🎲", "/ludo", "start a Ludo game with your friends")],
             "Send it in your group, then tap Join.")

GAMES = _page("🎮 Eʟᴀʀᴀ Gᴀᴍᴇꜱ (14)", [
    ("🎯", "WordSeek", "guess the hidden word"),
    ("🔗", "Word Chain", "continue the chain of words"),
    ("❌", "Tic Tac Toe", "three in a row wins"),
    ("🛸", "Hack", "crack the secret code"),
    ("🃏", "Card Game", "play your best cards"),
    ("✂️", "RPS Arena", "rock, paper, scissors battle"),
    ("🕵️", "Mafia", "find the killers"),
    ("🎨", "Pixel Battle", "claim the most cells"),
    ("👑", "Shadow Syndicate", "secret roles and bluffing"),
    ("🔠", "Word Grid", "find words in the grid"),
    ("🎴", "UNO", "empty your hand first"),
    ("♟", "Chess", "classic chess duel"),
    ("🪙", "Carrom", "pocket your coins"),
    ("🎲", "Ludo", "race your tokens home"),
], "Tap a game below to see its commands.")
