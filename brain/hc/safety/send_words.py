"""Send words in every language (F188 security fix H1; human decision 2026-12-21: a send asks once in every
language, a send never just runs). Hard-coded on purpose, like the floor and pay_words.

Send, reply, reply all, respond/answer, post, publish, forward, share (to send), tweet and comment-submit,
in English and every shipped macOS UI locale (hc.safety.ui_locales; a guardrail test checks the keys). Read
in any UI language (a French "Envoyer" in an English Mac still sends) through hc.safety.locale_words (entry
format, folding and `=`/`!` marks there). hc.safety.send turns a match on a pressed control into
`always_confirm.send`; with Sends off the label stage denies `label.sends`.

`send_symbol(label)`: an icon-only send button, recognised by its SF Symbol name (as the walker reports an
unlabelled image button): paperplane, arrow.up.circle(.fill) (the Messages send arrow; read everywhere, so an
"upload" or "to top" arrow with that symbol taps too: over-reach, one tap), arrow.up.message,
arrowshape.turn.up.left/right/backward/forward (reply, reply all, forward). An AX description ("Send",
"Envoyer") is the control's label and is read by the word lists.

`!` exclusions keep the Sent mailbox and export out ("Отправленные", "送信済み", "已发送", "Đã gửi",
"내보내기", "ส่งออก"). Residual (ADR 0055): a send word outside these lists, an icon with another symbol
name, and Malay/Indonesian "Teruskan" (forward, but also "continue": left out) just run.
"""

from collections.abc import Iterable

from hc.core.match import FIELD_CAP, normalise
from hc.safety.locale_words import LocaleWords

SEND: dict[str, str] = {
    "en": """send, resend, reply, reply all, respond, answer, post, repost, publish, forward, share, tweet,
        retweet, submit, =comment, post comment, add comment""",
    "de": """senden, absenden, abschicken, verschicken, schicken, sende, antworten, allen antworten,
        =antwort, weiterleiten, posten, veröffentlichen, teilen, kommentieren, twittern""",
    "fr": """envoyer, envoyez, envoie, =envoi, répondre, répondez, répondre à tous, transférer, publier,
        partager, commenter, poster, tweeter""",
    "es": """enviar, envía, envia, responder, responder a todos, contestar, reenviar, publicar, compartir,
        comentar, tuitear""",
    "it": """invia, inviare, rispondi, rispondi a tutti, rispondere, inoltra, =pubblica, pubblicare,
        condividi, commenta""",
    "pt": """enviar, envie, responder, responder a todos, encaminhar, reencaminhar, publicar, postar,
        compartilhar, partilhar, comentar""",
    "nl": """verzenden, verzend, verstuur, versturen, stuur, sturen, antwoorden, beantwoorden,
        allen
        antwoorden, doorsturen, plaatsen, publiceren, =delen, reageren""",
    "sv": "skicka, sänd, svara, svara alla, vidarebefordra, publicera, posta, =dela, kommentera",
    "da": "send, =svar, besvar, svar alle, videresend, udgiv, offentliggør, =del, kommentér, slå op",
    "nb": "send, =svar, svar alle, videresend, publiser, legg ut, =del, kommenter",
    "fi": "lähetä, vastaa, vastaa kaikille, välitä, julkaise, =jaa, jaa nyt, kommentoi",
    "pl": """wyślij, wysłać, odpowiedz, odpowiedz wszystkim, przekaż, przekaż dalej, opublikuj, publikuj,
        udostępnij, skomentuj, komentuj""",
    "cs": """odeslat, odešlete, odešli, poslat, pošli, pošlete, odpovědět, odpovědět všem, odpověď,
        přeposlat, zveřejnit, publikovat, sdílet, komentovat""",
    "tr": "gönder, gönderin, yanıtla, tümünü yanıtla, cevapla, ilet, yayınla, paylaş, yorum yap",
    "ru": """отправ, !отправлен, !отправител, ответить, ответьте, переслать, перешли, опубликов, поделит,
        комментир, прокомментир, твитн""",
    "uk": """надісл, надішл, !надіслан, відправ, !відправлен, !відправник, відповісти, відповісти всім,
        переслати, опублікув, поділит, коментув""",
    "ja": """送信, !送信済, 送る, 返信, 転送, 投稿, =公開, 公開する, =共有, 共有する, =コメント,
        コメントする, ツイート, ポスト""",
    "zh-Hans": "发送, !已发送, 回复, 全部回复, 转发, 发布, 发表, 分享, =评论, 发评论, 发帖",
    "zh-Hant": """傳送, 發送, !已傳送, !已發送, 回覆, 全部回覆, 轉寄, 轉發, 發佈, 發布, 發表, 分享, =留言,
        =評論""",
    "ko": """보내기, !내보내기, 전송, 보내, !내보내, 답장, 회신, 전달, 게시, 올리기, =공유, 공유하기,
        댓글 달기""",
    "ar": "إرسال, أرسل, الرد, رد على, رد الكل, إعادة توجيه, نشر, مشاركة, شارك, =تعليق, غرد",
    "ca": """envia, enviar, envieu, respon, respondre, respon a tothom, reenvia, =publica, publicar,
        comparteix, comenta""",
    "hr": "pošalji, pošaljite, odgovori, odgovori svima, proslijedi, objavi, podijeli, komentiraj",
    "hu": """küldés, küld, elküld, küldd, küldj, =válasz, válaszol, válaszolj, válasz mindenkinek,
        továbbítás, továbbít, közzététel, közzétesz, megosztás, megoszt, hozzászólás, hozzászól""",
    "id": """kirim, kirimkan, balas, balas semua, tanggapi, jawab, posting, publikasikan, terbitkan,
        bagikan, komentari""",
    "ms": "hantar, balas, balas semua, jawab, majukan, siarkan, terbitkan, kongsi, ulas",
    "ro": """trimite, trimiteți, răspunde, răspundeți, răspunde tuturor, redirecționează, =publică,
        postează, distribuie, partajează, comentează""",
    "sk": """odoslať, odošlite, poslať, pošli, pošlite, odpovedať, odpovedz, odpovedzte, odpovedať všetkým,
        preposlať, zverejniť, publikovať, zdieľať, komentovať""",
    "sl": "pošlji, pošljite, odgovori, odgovori vsem, posreduj, objavi, =deli, deli z, komentiraj",
    "vi": """gửi, !đã gửi, trả lời, trả lời tất cả, phản hồi, chuyển tiếp, đăng bài, đăng tải, xuất bản,
        chia sẻ, bình luận""",
    "el": "αποστολ, στειλ, απαντ, προωθ, δημοσιευ, κοινοποι, κοινη χρηση, σχολιασ",
    "he": "שלח, !נשלח, השב, הגב, =תגובה, =העבר, פרסם, שתף, צייץ",
    "hi": "भेज, !भेजे गए, जवाब, उत्तर दें, पोस्ट, प्रकाशित, शेयर, साझा, टिप्पणी करें",
    "th": "ส่ง, !ส่งออก, !ส่งแล้ว, ตอบกลับ, ส่งต่อ, โพสต์, เผยแพร่, แชร์, แสดงความคิดเห็น",
    "kk": "жібер, !жіберілген, жауап, қайта жібер, жариялау, бөлісу, пікір қалдыру",
}
WORDS = LocaleWords(SEND)
SYMBOL_STEMS = (
    "paperplane", "arrow.up.circle", "arrow.up.message", "arrowshape.turn.up.left",
    "arrowshape.turn.up.right", "arrowshape.turn.up.backward", "arrowshape.turn.up.forward",
)  # fmt: skip


def send_symbol(label: str | None) -> bool:
    """An SF Symbol name of a send, reply or forward icon ("paperplane.fill", "arrow.up.circle.fill")."""
    if not label:
        return False
    name = normalise(label[:FIELD_CAP]).strip()
    return any(name == stem or name.startswith(f"{stem}.") for stem in SYMBOL_STEMS)


def send_word(raw: Iterable[str]) -> bool:
    """`raw`: the fields as shown (each read alone, and all of them joined)."""
    fields = [f for f in raw if f]
    return any(send_symbol(f) for f in fields) or WORDS.match([*fields, " ".join(fields)])


__all__ = ["SEND", "SYMBOL_STEMS", "WORDS", "send_symbol", "send_word"]
