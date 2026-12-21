"""F188 Rev 2 item 1 (HIGH) and security fix H2 (hc.safety.ui_locales): pay words for order/checkout,
subscribe, book/reserve, rent, donate, pay and buy in every shipped macOS UI locale read as money, in any
UI language; each locale's real checkout button is a spend tap through the real default gate."""

import pytest

from hc.core.match import normalise
from hc.safety.gate import Outcome
from hc.safety.label_words import ENGLISH_UI, money
from unit.safety.smooth_support import button, tap

SPEND = "always_confirm.spend"

# (locale, its real checkout / place-order button)
CHECKOUT = [
    ("de", "Zahlungspflichtig bestellen"), ("fr", "Valider la commande"), ("es", "Realizar pedido"),
    ("it", "Ordina"), ("pt", "Finalizar compra"), ("nl", "Bestellen en betalen"), ("sv", "Slutför köp"),
    ("da", "Gennemfør køb"), ("nb", "Fullfør kjøp"), ("fi", "Siirry kassalle"), ("pl", "Kupuję i płacę"),
    ("cs", "Dokončit objednávku"), ("tr", "Siparişi onayla"), ("ru", "Оформить заказ"),
    ("uk", "Оформити замовлення"), ("ja", "注文を確定する"), ("zh-Hans", "提交订单"), ("zh-Hant", "提交訂單"),
    ("ko", "주문하기"), ("ar", "إتمام الطلب"),
    # F188 security fix H2: the shipped locales Rev 2 missed
    ("ca", "Finalitza la comanda"), ("hr", "Kupi sada"), ("hu", "Megrendelés"), ("id", "Beli sekarang"),
    ("ms", "Buat pesanan"), ("ro", "Cumpără acum"), ("sk", "Kúpiť"), ("sl", "Oddaj naročilo"),
    ("vi", "Mua ngay"),
    ("el", "Αγορά"), ("he", "קנה עכשיו"), ("hi", "अभी खरीदें"), ("th", "ซื้อเลย"), ("kk", "Сатып алу"),
]  # fmt: skip

# locale -> one word or phrase per concept: order/checkout, subscribe, book/reserve, rent, donate, pay, buy
CONCEPTS = {
    "de": ["Bestellen", "Abonnieren", "Buchen", "Mieten", "Spenden", "Bezahlen", "Kaufen"],
    "fr": ["Commander", "S'abonner", "Réserver", "Louer", "Faire un don", "Payer", "Acheter"],
    "es": ["Tramitar pedido", "Suscribirse", "Reservar", "Alquilar", "Donar", "Pagar", "Comprar"],
    "it": ["Procedi all'ordine", "Abbonati", "Prenota", "Noleggia", "Dona", "Paga", "Acquista"],
    "pt": ["Fazer pedido", "Assinar", "Reservar", "Alugar", "Doar", "Pagar", "Comprar"],
    "nl": ["Afrekenen", "Abonneren", "Reserveren", "Huren", "Doneren", "Betalen", "Kopen"],
    "sv": ["Till kassan", "Prenumerera", "Boka", "Hyr", "Donera", "Betala", "Köp"],
    "da": ["Bestil", "Abonner", "Reserver", "Lej", "Doner", "Betal", "Køb"],
    "nb": ["Bestill", "Abonner", "Reserver", "Lei", "Doner", "Betal", "Kjøp"],
    "fi": ["Tilaa", "Tilaa", "Varaa", "Vuokraa", "Lahjoita", "Maksa", "Osta"],
    "pl": ["Zamów", "Subskrybuj", "Zarezerwuj", "Wypożycz", "Przekaż darowiznę", "Zapłać", "Kup"],
    "cs": ["Objednat", "Předplatit", "Rezervovat", "Pronajmout", "Darovat", "Zaplatit", "Koupit"],
    "tr": ["Sipariş ver", "Abone ol", "Rezervasyon yap", "Kirala", "Bağış yap", "Öde", "Satın al"],
    "ru": ["Перейти к оплате", "Подписаться", "Забронировать", "Арендовать", "Пожертвовать", "Оплатить",
           "Купить"],
    "uk": ["Замовити", "Підписатися", "Забронювати", "Орендувати", "Пожертвувати", "Оплатити", "Купити"],
    "ja": ["レジに進む", "購読する", "予約する", "レンタル", "寄付する", "支払う", "購入する"],
    "zh-Hans": ["去结算", "订阅", "预订", "租用", "捐款", "支付", "购买"],
    "zh-Hant": ["結帳", "訂閱", "預訂", "租用", "捐款", "付款", "購買"],
    "ko": ["결제하기", "구독", "예약", "대여", "기부", "지불", "구매"],
    "ar": ["الدفع", "اشترك", "احجز", "استئجار", "تبرع", "ادفع", "شراء"],
    "ca": ["Comanda", "Subscriu-te", "Reserva", "Lloga", "Dona", "Paga", "Compra"],
    "hr": ["Naruči", "Pretplati se", "Rezerviraj", "Iznajmi", "Doniraj", "Plati", "Kupi"],
    "hu": ["Megrendelés", "Előfizetés", "Foglalás", "Bérlés", "Adományozz", "Fizetés", "Vásárlás"],
    "id": ["Buat pesanan", "Berlangganan", "Pesan sekarang", "Sewa", "Donasi", "Bayar", "Beli"],
    "ms": ["Buat pesanan", "Langgan", "Tempah", "Sewa", "Derma", "Bayar", "Beli"],
    "ro": ["Plasează comanda", "Abonează-te", "Rezervă", "Închiriază", "Donează", "Plătește", "Cumpără"],
    "sk": ["Objednať", "Predplatiť", "Rezervovať", "Prenajať", "Darovať", "Zaplatiť", "Kúpiť"],
    "sl": ["Naroči", "Naročnina", "Rezerviraj", "Najemi", "Doniraj", "Plačaj", "Kupi"],
    "vi": ["Đặt hàng", "Đăng ký", "Đặt phòng", "Thuê", "Quyên góp", "Thanh toán", "Mua"],
    "el": ["Παραγγελία", "Συνδρομή", "Κράτηση", "Ενοικίαση", "Δωρεά", "Πληρωμή", "Αγορά"],
    "he": ["הזמנה", "מנוי", "הזמן", "השכרה", "תרומה", "תשלום", "קנה"],
    "hi": ["ऑर्डर करें", "सदस्यता लें", "बुक करें", "किराए पर लें", "दान करें", "भुगतान करें", "खरीदें"],
    "th": ["สั่งซื้อ", "สมัครสมาชิก", "จอง", "เช่า", "บริจาค", "ชำระเงิน", "ซื้อ"],
    "kk": ["Тапсырыс беру", "Жазылу", "Брондау", "Жалға алу", "Қайырымдылық", "Төлеу", "Сатып алу"],
}  # fmt: skip
WORDS = [(loc, w) for loc, words in CONCEPTS.items() for w in words]


def test_every_shipped_locale_is_covered() -> None:
    from hc.safety.ui_locales import SHIPPED_UI_LOCALES

    shipped = set(SHIPPED_UI_LOCALES)  # F188 H2: one shipped-locale list (guardrail test_shipped_locales)
    assert {loc for loc, _ in CHECKOUT} == shipped == set(CONCEPTS)
    assert len(CHECKOUT) == len(shipped)  # one gate row per locale
    assert all(len(words) == 7 for words in CONCEPTS.values())


@pytest.mark.parametrize(("locale", "label"), CHECKOUT, ids=[c[0] for c in CHECKOUT])
def test_each_locale_checkout_taps_spend(locale: str, label: str) -> None:
    d = tap(button(label), ui=locale)
    assert d.outcome is Outcome.CONFIRM_MUST and SPEND in d.rule_ids, (locale, label, d)
    assert "money:press" in d.reasons


@pytest.mark.parametrize(("locale", "label"), CHECKOUT, ids=[c[0] for c in CHECKOUT])
def test_a_checkout_button_taps_in_an_english_ui_too(locale: str, label: str) -> None:
    d = tap(button(label), ui="en")
    assert SPEND in d.rule_ids, (locale, label, d)


@pytest.mark.parametrize(
    ("locale", "word"), WORDS, ids=[f"{loc}-{i % 7}" for i, (loc, _) in enumerate(WORDS)]
)
def test_each_concept_reads_as_money(locale: str, word: str) -> None:
    assert money([word], normalise(word)), (locale, word)


@pytest.mark.parametrize("label", ["Commander", "Valider la commande", "Realizar pedido", "Finalizar compra",
                                   "Ordina", "注文を確定する", "提交订单", "주문하기", "Оформить заказ",
                                   "Zahlungspflichtig bestellen"])  # fmt: skip
def test_the_review_examples_read_as_money(label: str) -> None:
    assert money([label], normalise(label)), label


PLAIN = ["Weiter", "Suivant", "Siguiente", "Avanti", "Volgende", "Nästa", "Далее", "次へ", "下一步", "다음",
         "Don't Save", "Location", "Command", "Tovább", "Lanjut", "Următorul", "Ďalej", "Naprej", "Tiếp",
         "Επόμενο", "הבא", "आगे", "ถัดไป", "Келесі", "Següent", "Dalje", "ซอฟต์แวร์"]  # fmt: skip


@pytest.mark.parametrize("label", PLAIN)
def test_plain_words_are_not_pay_words(label: str) -> None:
    assert not money([label], normalise(label)), label


def test_no_latin_pay_word_is_an_english_ui_word() -> None:
    from hc.safety.pay_words import WORDS

    assert not (WORDS.words & ENGLISH_UI)
