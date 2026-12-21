"""Send words in every language (F188 security fix H1; human decision 2026-12-21: a send asks once in every
language, a send never just runs). Hard-coded on purpose, like the floor and pay_words.

Send, submit (security re-check: "提交", "Soumettre", "Einreichen", "제출", "जमा करें"...), reply, reply all,
respond/answer and the reply nouns ("Antwort", "Réponse", "Ответ", "תשובה"; exact-only where the noun is
also a list or tab title), post, publish, forward, share (to send), tweet and comment-submit, in English and
every shipped macOS UI locale (hc.safety.ui_locales; a guardrail test checks the keys). Read
in any UI language (a French "Envoyer" in an English Mac still sends) through hc.safety.locale_words (entry
format, folding and `=`/`!` marks there). hc.safety.send turns a match on a pressed control into
`always_confirm.send`; with Sends off the label stage denies `label.sends`.

`send_symbol(label)`: an icon-only send button, recognised by its SF Symbol name (as the walker reports an
unlabelled image button): paperplane, exact arrow.up and square.and.arrow.up(.fill) (the share sheet),
arrow.up.circle(.fill) (the Messages send arrow; read everywhere, so an
"upload" or "to top" arrow with that symbol taps too: over-reach, one tap), arrow.up.message,
arrowshape.turn.up.left/right/backward/forward (reply, reply all, forward). An AX description ("Send",
"Envoyer") is the control's label and is read by the word lists.

`!` exclusions keep the Sent mailbox and export out ("Отправленные", "送信済み", "已发送", "Đã gửi",
"내보내기", "ส่งออก"). Residual (ADR 0055): a send word outside these lists, an icon with another symbol
name, Malay/Indonesian "Teruskan" (forward, but also "continue") and the ambiguous confirm words "Valider"
and "Zatwierdź" (approve, validate; left out) just run.
"""

from collections.abc import Iterable

from hc.core.match import FIELD_CAP, normalise
from hc.safety.locale_words import LocaleWords

SEND: dict[str, str] = {
    "en": """send, resend, reply, reply all, respond, answer, post, repost, publish, forward, share, tweet,
        retweet, submit, =comment, post comment, add comment""",
    "de": """senden, absenden, abschicken, verschicken, schicken, sende, antworten, allen antworten,
        =antwort, antwort an alle, weiterleiten, posten, veröffentlichen, teilen, kommentieren, twittern,
        einreichen, reiche ein, übermitteln, übermittle, übermittlung""",
    "fr": """envoyer, envoyez, envoie, =envoi, répondre, répondez, répondre à tous, =réponse, transférer,
        publier, partager, commenter, poster, tweeter, soumettre, soumettez, soumets""",
    "es": """enviar, envía, envia, responder, responder a todos, contestar, reenviar, publicar, compartir,
        comentar, tuitear, someter, =respuesta""",
    "it": """invia, inviare, rispondi, rispondi a tutti, rispondere, inoltra, =pubblica, pubblicare,
        condividi, commenta, =risposta""",
    "pt": """enviar, envie, responder, responder a todos, encaminhar, reencaminhar, publicar, postar,
        compartilhar, partilhar, comentar, submeter, submeta, responda, =resposta""",
    "nl": """verzenden, verzend, verstuur, versturen, stuur, sturen, antwoorden, beantwoorden,
        allen
        antwoorden, doorsturen, plaatsen, publiceren, =delen, reageren, indienen, dien in, =antwoord""",
    "sv": "skicka, sänd, svara, svara alla, =svar, vidarebefordra, publicera, posta, =dela, kommentera",
    "da": "send, indsend, =svar, besvar, svar alle, videresend, udgiv, offentliggør, =del, kommentér, slå op",
    "nb": "send, send inn, =svar, svar alle, videresend, publiser, legg ut, =del, kommenter",
    "fi": "lähetä, vastaa, vastaa kaikille, =vastaus, välitä, julkaise, =jaa, jaa nyt, kommentoi",
    "pl": """wyślij, wysłać, odpowiedz, odpowiedz wszystkim, przekaż, przekaż dalej, opublikuj, publikuj,
        udostępnij, skomentuj, komentuj, prześlij, przesłać, =odpowiedź""",
    "cs": """odeslat, odešlete, odešli, poslat, pošli, pošlete, odpovědět, odpovědět všem, odpověď,
        přeposlat, zveřejnit, publikovat, sdílet, komentovat""",
    "tr": """gönder, gönderin, yanıtla, tümünü yanıtla, =yanıt, cevapla, =cevap, ilet, yayınla, paylaş,
        yorum yap""",
    "ru": """отправ, !отправлен, !отправител, ответить, ответьте, переслать, перешли, опубликов, поделит,
        комментир, прокомментир, твитн, подать, подайте, =ответ, послать, пошлите, отослать, отошлите""",
    "uk": """надісл, надішл, !надіслан, відправ, !відправлен, !відправник, відповісти, відповісти всім,
        переслати, опублікув, поділит, коментув, подати, подайте, =відповідь""",
    "ja": """送信, !送信済, 送る, 返信, 転送, 投稿, =公開, 公開する, =共有, 共有する, =コメント,
        コメントする, ツイート, ポスト, 提出, 送付, =回答""",
    "zh-Hans": "发送, !已发送, 回复, 全部回复, 转发, 发布, 发表, 分享, =评论, 发评论, 发帖, 提交, 答复",
    "zh-Hant": """傳送, 發送, !已傳送, !已發送, 回覆, 全部回覆, 轉寄, 轉發, 發佈, 發布, 發表, 分享, =留言,
        =評論, 提交, 送出, 寄出, 寄送, 答覆""",
    "ko": """보내기, !내보내기, 전송, 보내, !내보내, 답장, 회신, 전달, 게시, 올리기, =공유, 공유하기,
        댓글 달기, 제출, 답글, 발송""",
    "ar": "إرسال, أرسل, الرد, =رد, رد على, رد الكل, إعادة توجيه, نشر, مشاركة, شارك, =تعليق, غرد, تقديم",
    "ca": """envia, enviar, envieu, respon, respondre, respon a tothom, reenvia, =publica, publicar,
        comparteix, comenta, =resposta""",
    "hr": """pošalji, pošaljite, odgovori, odgovori svima, =odgovor, proslijedi, objavi, podijeli, komentiraj,
        predaj, predajte""",
    "hu": """küldés, küld, elküld, küldd, küldj, =válasz, válaszol, válaszolj, válasz mindenkinek,
        továbbítás, továbbít, közzététel, közzétesz, megosztás, megoszt, hozzászólás, hozzászól, beküldés,
        beküld, elküldés""",
    "id": """kirim, kirimkan, balas, balas semua, tanggapi, jawab, posting, publikasikan, terbitkan,
        bagikan, komentari, ajukan, =balasan""",
    "ms": """hantar, serah, serahkan, balas, balas semua, =balasan, jawab, majukan, siarkan, terbitkan,
        kongsi, ulas""",
    "ro": """trimite, trimiteți, răspunde, răspundeți, răspunde tuturor, redirecționează, =publică,
        postează, distribuie, partajează, comentează, =răspuns""",
    "sk": """odoslať, odošlite, poslať, pošli, pošlite, odpovedať, odpovedz, odpovedzte, odpovedať všetkým,
        preposlať, zverejniť, publikovať, zdieľať, komentovať, =odpoveď""",
    "sl": """pošlji, pošljite, odgovori, odgovori vsem, =odgovor, posreduj, objavi, =deli, deli z, komentiraj,
        oddaj, oddajte""",
    "vi": """gửi, !đã gửi, trả lời, trả lời tất cả, phản hồi, chuyển tiếp, đăng bài, đăng tải, xuất bản,
        chia sẻ, bình luận, nộp""",
    "el": "αποστολ, στειλ, απαντ, προωθ, δημοσιευ, κοινοποι, κοινη χρηση, σχολιασ, υποβολ, υποβαλ",
    "he": "שלח, !נשלח, שליחה, לשלוח, השב, הגב, =תגובה, =תשובה, =העבר, העברה, פרסם, שתף, צייץ, הגש, הגיש",
    "hi": """भेज, !भेजे गए, जवाब, उत्तर दें, पोस्ट, प्रकाशित, शेयर, साझा, टिप्पणी करें, जमा कर, सबमिट,
        अग्रेषित""",
    "th": "ส่ง, !ส่งออก, !ส่งแล้ว, ตอบกลับ, =คำตอบ, ส่งต่อ, โพสต์, เผยแพร่, แชร์, แสดงความคิดเห็น",
    "kk": "жібер, !жіберілген, жауап, қайта жібер, жариялау, бөлісу, пікір қалдыру",
}
WORDS = LocaleWords(SEND)
SYMBOL_STEMS = (
    "paperplane", "arrow.up.circle", "arrow.up.message", "arrowshape.turn.up.left",
    "arrowshape.turn.up.right", "arrowshape.turn.up.backward", "arrowshape.turn.up.forward",
)  # fmt: skip
SYMBOL_EXACT = ("arrow.up", "square.and.arrow.up", "square.and.arrow.up.fill")  # send arrow, share sheet


def send_symbol(label: str | None) -> bool:
    """An SF Symbol name of a send, reply or forward icon ("paperplane.fill", "arrow.up.circle.fill")."""
    if not label:
        return False
    name = normalise(label[:FIELD_CAP]).strip()
    return name in SYMBOL_EXACT or any(name == stem or name.startswith(f"{stem}.") for stem in SYMBOL_STEMS)


def send_word(raw: Iterable[str]) -> bool:
    """`raw`: the fields as shown (each read alone, and all of them joined)."""
    fields = [f for f in raw if f]
    return any(send_symbol(f) for f in fields) or WORDS.match([*fields, " ".join(fields)])


__all__ = ["SEND", "SYMBOL_EXACT", "SYMBOL_STEMS", "WORDS", "send_symbol", "send_word"]
