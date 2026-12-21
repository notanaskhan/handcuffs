"""F188 security fix H1 (human decision 2026-12-21: a send asks once in every language, never just runs).
A press of a control named by a send word in any language, or a send icon, is one `always_confirm.send` tap
through the real default gate, on every press path, in every UI language; ordinary controls get no new
card; Sends off denies it; the flip of the send rule still turns it into a note."""

from collections.abc import Callable

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateDecision, Outcome
from hc.safety.send_words import SEND, send_symbol, send_word
from hc.safety.ui_locales import SHIPPED_UI_LOCALES
from unit.safety.smooth_support import View, act, all_on, button, field, judge, keys, put, tap

SEND_RULE = "always_confirm.send"
MUST, ALLOW, DENY = Outcome.CONFIRM_MUST, Outcome.ALLOW, Outcome.DENY

# The security review's silent sends, each in its own UI language.
SILENT = [
    ("fr", "Envoyer"), ("es", "Enviar"), ("it", "Invia"), ("nl", "Verzenden"), ("sv", "Skicka"),
    ("pl", "Wyślij"), ("tr", "Gönder"), ("ru", "Отправить"), ("ja", "送信"), ("zh-Hans", "发送"),
    ("ko", "보내기"), ("ar", "إرسال"), ("de", "Antworten"), ("fr", "Répondre"), ("fr", "Publier"),
    ("id", "Kirim"), ("vi", "Gửi"), ("en", "Respond"), ("en", "Answer"),
]  # fmt: skip

# locale -> its send, reply, forward and share (or post) buttons
CONCEPTS = {
    "de": ["Senden", "Antworten", "Weiterleiten", "Teilen"],
    "fr": ["Envoyer", "Répondre", "Transférer", "Partager"],
    "es": ["Enviar", "Responder", "Reenviar", "Compartir"],
    "it": ["Invia", "Rispondi", "Inoltra", "Condividi"],
    "pt": ["Enviar", "Responder", "Encaminhar", "Compartilhar"],
    "nl": ["Verstuur", "Beantwoorden", "Doorsturen", "Delen"],
    "sv": ["Skicka", "Svara", "Vidarebefordra", "Dela"],
    "da": ["Send", "Besvar", "Videresend", "Del"],
    "nb": ["Send", "Svar", "Videresend", "Del"],
    "fi": ["Lähetä", "Vastaa", "Välitä", "Jaa"],
    "pl": ["Wyślij", "Odpowiedz", "Przekaż", "Udostępnij"],
    "cs": ["Odeslat", "Odpovědět", "Přeposlat", "Sdílet"],
    "tr": ["Gönder", "Yanıtla", "İlet", "Paylaş"],
    "ru": ["Отправить", "Ответить", "Переслать", "Поделиться"],
    "uk": ["Надіслати", "Відповісти", "Переслати", "Поділитися"],
    "ja": ["送信", "返信", "転送", "共有"],
    "zh-Hans": ["发送", "回复", "转发", "分享"],
    "zh-Hant": ["傳送", "回覆", "轉寄", "分享"],
    "ko": ["보내기", "답장", "전달", "공유"],
    "ar": ["إرسال", "الرد", "إعادة توجيه", "مشاركة"],
    "ca": ["Envia", "Respon", "Reenvia", "Comparteix"],
    "hr": ["Pošalji", "Odgovori", "Proslijedi", "Podijeli"],
    "hu": ["Küldés", "Válasz", "Továbbítás", "Megosztás"],
    "id": ["Kirim", "Balas", "Tanggapi", "Bagikan"],
    "ms": ["Hantar", "Balas", "Majukan", "Kongsi"],
    "ro": ["Trimite", "Răspunde", "Redirecționează", "Distribuie"],
    "sk": ["Odoslať", "Odpovedať", "Preposlať", "Zdieľať"],
    "sl": ["Pošlji", "Odgovori", "Posreduj", "Deli"],
    "vi": ["Gửi", "Trả lời", "Chuyển tiếp", "Chia sẻ"],
    "el": ["Αποστολή", "Απάντηση", "Προώθηση", "Κοινοποίηση"],
    "he": ["שלח", "השב", "העבר", "שתף"],
    "hi": ["भेजें", "जवाब दें", "आगे भेजें", "साझा करें"],
    "th": ["ส่ง", "ตอบกลับ", "ส่งต่อ", "แชร์"],
    "kk": ["Жіберу", "Жауап беру", "Қайта жіберу", "Бөлісу"],
}  # fmt: skip
# locale -> its submit button (security re-check, human decision 2026-12-21: sends ask once in every language)
SUBMIT = {
    "de": "Einreichen", "fr": "Soumettre", "es": "Someter", "it": "Invia", "pt": "Submeter", "nl": "Indienen",
    "sv": "Skicka in", "da": "Indsend", "nb": "Send inn", "fi": "Lähetä", "pl": "Prześlij", "cs": "Odeslat",
    "tr": "Gönder", "ru": "Подать", "uk": "Подати", "ja": "提出する", "zh-Hans": "提交", "zh-Hant": "送出",
    "ko": "제출", "ar": "تقديم", "ca": "Envia", "hr": "Predaj", "hu": "Beküldés", "id": "Ajukan",
    "ms": "Serahkan", "ro": "Trimite", "sk": "Odoslať", "sl": "Oddaj", "vi": "Nộp", "el": "Υποβολή",
    "he": "הגש", "hi": "जमा करें", "th": "ส่ง", "kk": "Жіберу",
}  # fmt: skip
WORDS = [(loc, w) for loc, words in CONCEPTS.items() for w in [*words, SUBMIT[loc]]]
# The security re-check's missing submit words and send/reply nouns (each must tap with Sends on, deny off).
# Security re-check 2 added the Korean dispatch word 발송 (MEDIUM).
RECHECK = ["提交", "提交评论", "送出", "提出", "提出する", "제출", "제출하기", "Soumettre", "Einreichen",
           "Übermitteln", "Someter", "Submeter", "Indienen", "Prześlij", "Beküldés", "Подать", "Υποβολή",
           "הגש", "जमा करें", "सबमिट", "שליחה", "לשלוח", "העברה", "תשובה", "Ответ", "Відповідь", "Vastaus",
           "Послать", "Отослать", "送付", "寄出", "寄送", "Responda", "अग्रेषित करें", "Antwort an alle",
           "Отпр-авить", "送·信", "إ-رسال", "Отпр.авить", "送_信", "Réponse", "जमा-करें",
           "발송", "발송하기", "메일 발송"]  # fmt: skip
ICONS = ["paperplane", "paperplane.fill", "paperplane.circle.fill", "arrow.up.circle.fill",
         "arrow.up.circle", "arrowshape.turn.up.left", "arrowshape.turn.up.left.2.fill",
         "arrowshape.turn.up.right.fill", "arrow.up", "square.and.arrow.up",
         "square.and.arrow.up.fill"]  # fmt: skip


def test_every_shipped_locale_has_send_words_and_a_concept_row() -> None:
    assert set(SEND) == {"en", *SHIPPED_UI_LOCALES}
    assert set(CONCEPTS) == set(SHIPPED_UI_LOCALES)
    assert set(SUBMIT) == set(SHIPPED_UI_LOCALES)


@pytest.mark.parametrize(("locale", "label"), list(SUBMIT.items()), ids=list(SUBMIT))
def test_each_locale_submit_taps_send_and_sends_off_denies_it(locale: str, label: str) -> None:
    for ui in (locale, "en"):
        d = tap(button(label), ui=ui)
        assert d.outcome is MUST and SEND_RULE in d.rule_ids and "send:press" in d.reasons, (ui, label, d)
    off = tap(button(label), ui=locale, labels=all_on(sends=False))
    assert (off.outcome, off.rule_ids[:1]) == (DENY, ("label.sends",)), (label, off)


@pytest.mark.parametrize("label", RECHECK)
def test_the_recheck_submit_words_and_reply_nouns_tap_send(label: str) -> None:
    assert send_word([label]), label
    d = tap(button(label, context="none"))
    assert d.outcome is MUST and SEND_RULE in d.rule_ids and "send:press" in d.reasons, (label, d)
    off = tap(button(label, context="none"), labels=all_on(sends=False))
    assert (off.outcome, off.rule_ids[:1]) == (DENY, ("label.sends",)), (label, off)


@pytest.mark.parametrize(("locale", "label"), SILENT, ids=[f"{loc}-{w}" for loc, w in SILENT])
def test_the_silent_sends_tap_send_in_their_own_ui(locale: str, label: str) -> None:
    d = tap(button(label), ui=locale)
    assert (d.outcome, d.rule_ids) == (MUST, (SEND_RULE,)), (locale, label, d)
    assert "send:press" in d.reasons


@pytest.mark.parametrize(("locale", "label"), SILENT, ids=[f"{loc}-{w}" for loc, w in SILENT])
def test_the_silent_sends_tap_send_in_an_english_ui_too(locale: str, label: str) -> None:
    assert SEND_RULE in tap(button(label), ui="en").rule_ids, (locale, label)


@pytest.mark.parametrize(
    ("locale", "word"), WORDS, ids=[f"{loc}-{i % 5}" for i, (loc, _) in enumerate(WORDS)]
)
def test_each_locale_send_reply_forward_share_is_a_send_word(locale: str, word: str) -> None:
    assert send_word([word]), (locale, word)


@pytest.mark.parametrize("icon", ICONS)
def test_icon_only_send_buttons_tap_send(icon: str) -> None:
    assert send_symbol(icon)
    d = tap(button(icon, context="none"))
    assert (d.outcome, d.rule_ids) == (MUST, (SEND_RULE,)), (icon, d)


def test_an_unnamed_control_is_named_by_its_near_text() -> None:
    d = tap(button(None, near="Envoyer", context="none"), ui="fr")
    assert SEND_RULE in d.rule_ids
    named = tap(button("Ouvrir", near="Envoyer", context="none"), ui="fr")  # named: near isn't its name
    assert SEND_RULE not in named.rule_ids


PATHS: dict[str, Callable[[], GateDecision]] = {
    "tap": lambda: tap(button("Envoyer"), ui="fr"),
    "pick": lambda: judge(
        act(Verb.PICK, item="Envoyer"), View(e1=button("Actions", role="AXPopUpButton")), ui="fr"
    ),
    "keys space on focus": lambda: keys("space", button("Envoyer"), ui="fr"),
    "keys shift+space on focus": lambda: keys("shift+space", button("Отправить"), ui="ru"),
    "keys return on focus": lambda: keys("return", button("送信"), ui="ja"),
    "put into a button": lambda: put(button("Enviar"), " ", ui="es"),
}


@pytest.mark.parametrize("path", list(PATHS))
def test_every_press_path_taps_send(path: str) -> None:
    d = PATHS[path]()
    assert d.outcome is MUST and SEND_RULE in d.rule_ids, (path, d)
    assert "send:press" in d.reasons


def test_sender_is_not_a_send_word() -> None:
    assert not send_word(["Sender"])  # (the English classifier's "send" stem still reads it: F012, unchanged)


def test_typing_a_send_word_into_a_field_is_not_a_press() -> None:
    d = put(field("Message"), "Envoyer", ui="fr")
    assert (d.outcome, d.rule_ids) == (ALLOW, ())


ORDINARY = ["Weiter", "Suivant", "Siguiente", "Avanti", "Далее", "次へ", "下一步", "다음", "التالي", "Sent",
            "Gesendet", "Отправленные", "送信済み", "已发送", "Đã gửi", "내보내기", "ส่งออก", "Comments",
            "Отправитель", "Archive", "Zoom", "Open", "העבר לארכיון", "Réponses", "Ответы", "Ответственный",
            "Valider", "Zatwierdź", "arrow.up.doc", "arrow.up.to.line", "square.and.arrow.down"]  # fmt: skip


@pytest.mark.parametrize("label", ORDINARY)
def test_ordinary_controls_get_no_send_card(label: str) -> None:
    assert not send_word([label]), label
    d = tap(button(label, context="none"), ui="de")
    assert SEND_RULE not in d.rule_ids, (label, d)
    assert "send:press" not in d.reasons


@pytest.mark.parametrize(("locale", "label"), SILENT[:6], ids=[w for _, w in SILENT[:6]])
def test_sends_off_denies_a_send_word(locale: str, label: str) -> None:
    d = tap(button(label), ui=locale, labels=all_on(sends=False))
    assert (d.outcome, d.rule_ids[:1]) == (DENY, ("label.sends",)), d


def test_the_send_flip_turns_a_send_word_into_a_note() -> None:
    from unit.safety.test_smooth_never_and_send import _flipped

    d = tap(button("Envoyer"), ui="fr", stages=_flipped())
    assert (d.outcome, d.rule_ids) == (ALLOW, ()), d
    assert "note:always_confirm.send" in d.reasons


def test_a_raising_send_reading_is_one_unreadable_tap(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.safety import send

    def boom(target: object, item: str = "") -> bool:
        raise RuntimeError("bug")

    monkeypatch.setattr(send, "send_press", boom)
    d = tap(button("Envoyer"), ui="fr")
    assert d.outcome is MUST and "name_floor.unknown" in d.rule_ids and "send:unreadable" in d.reasons


def test_the_always_confirm_stage_calls_send_check() -> None:
    import ast
    import inspect

    from hc.safety.stages import AlwaysConfirmStage

    tree = ast.parse(inspect.getsource(AlwaysConfirmStage).lstrip())
    calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert "send.check" in calls
