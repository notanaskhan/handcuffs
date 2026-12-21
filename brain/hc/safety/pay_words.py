"""Pay words in other languages (F188 Rev 2 item 1). Hard-coded on purpose, like the floor and label_words.

Order/checkout, subscribe, book/reserve, rent, donate, pay and buy, for every shipped macOS UI locale: de, fr,
es, it, pt, nl, sv, da, nb, fi, pl, cs, tr, ru, uk, ja, zh-Hans, zh-Hant, ko, ar. Read in any UI language
(a German checkout page in an English Mac still pays). label_words.money() reads them, so with Spends on a
press is one spend tap (hc.safety.spend), and with Spends off the label stage denies `label.spends`.

- Latin-script words are whole tokens of the normalised text with ø/ł/æ/œ/đ/ß folded ("Köp" -> kop, "Køb"
  -> kob, "Zapłać" -> zaplac, "Sipariş" -> siparis); a few are phrases ("un don", "satin al").
- Other scripts are substrings of label_words.fold(raw) (NFKD, marks dropped, casefolded), so inflections
  and particles around them still match ("注文を確定する", "Оформить заказ", "إتمام الطلب").
Residual (ADR 0055): a pay word outside these lists, or one spelled with look-alike letters of another
script, isn't read. Over-reach fails safe (one tap): short or shared words ("Zahlen" is also "numbers",
"طلب" also "request", "订单" also an orders list).
"""

from collections.abc import Iterable

from hc.safety.label_words import fold, tokens

_LATIN = """
kaufen kauf kaufe bestellen bestellung bestelle zahlungspflichtig kostenpflichtig bezahlen bezahle bezahlung
zahlen zahlung abonnieren abonniere abonnement abo buchen buche buchung reservieren reserviere reservierung
mieten miete leihen ausleihen spenden spende kasse
acheter achete achetez achat commander commande commandez payer payez paiement regler reglez abonner abonnez
reserver reservez louer louez caisse
comprar compra compre pedido pedir tramitar pagar pague pago suscribirse suscribirme suscribete suscripcion
reservar reserva alquilar alquila alquiler donar donacion
acquista acquistare acquisto comprare ordina ordinare ordine paga pagare pagamento abbonati abbonarsi
abbonamento iscriviti prenota prenotare prenotazione noleggia noleggiare noleggio affitta affittare dona
donare donazione cassa
encomendar encomenda pagamento assinar assine assinatura inscrever inscreva alugar alugue aluguel aluguer
doar doacao
kopen koop koopt bestel bestelling betalen betaal betaling afrekenen abonneren abonneer boeken reserveren
reserveer reservering huren huur doneren doneer donatie
kop kopa kopet bestall bestalla bestallning bestallningen betala betalning prenumerera prenumeration boka
bokning reservera hyr hyra donera kassan kassa
kob kobe kobet bestil bestille bestilling betal betale abonner lej leje doner donere kassen
kjop kjope kjopet bestill lei leie
osta ostaa osto ostos tilaa tilaus maksa maksu maksaa varaa varaus vuokraa vuokraus lahjoita lahjoitus
kassalle
kup kupuje kupic kupuj zamow zamawiam zamowienie zaplac zaplacic platnosc subskrybuj zasubskrybuj subskrypcja
zarezerwuj rezerwuj rezerwacja wypozycz wynajmij wynajem darowizne darowizna wplac kasy
koupit kupte nakoupit objednat objednejte objednavka objednavku objednavky zaplatit zaplatte platit platba
predplatit predplatne rezervovat rezervace pronajmout pronajem pujcit darovat prispet pokladna pokladny
siparis siparisi siparisini ode odeme odemeye abone rezervasyon rezerve kirala kiralama bagis bagisla
"""
LATIN_WORDS = frozenset(_LATIN.split())
LATIN_PHRASES = ("un don", "faire un don", "satin al", "satin alma")
_SCRIPT = """
заказ оплат заплат купи покупк подписат подписк бронир аренд пожертв задонат
замов сплат підписат підписк бронюв заброню оренд пожертв купі
注文 購入 支払 決済 レジに 会計 購読 予約 レンタル 寄付 買う 買い
订单 下单 结算 订阅 预订 预约 租 捐 支付 付款 购买 购物 买
訂單 下單 結帳 結賬 訂閱 預訂 預約 購買 購物 買
주문 결제 구독 예약 대여 렌탈 기부 후원 지불 구매 구입
طلب دفع اشتر شراء حجز استئجار استأجر إيجار تأجير تبرع سدد
"""
SCRIPT_WORDS = tuple(dict.fromkeys(fold(w) for w in _SCRIPT.split()))


def _phrase(words: list[str], phrase: str) -> bool:
    return f" {phrase} " in f" {' '.join(words)} "


def pay_word(raw: Iterable[str], latin: str) -> bool:
    """`latin`: the normalised text with ø/ł/æ/œ/đ/ß folded; `raw`: the fields as shown."""
    words = tokens(latin)
    if any(w in LATIN_WORDS for w in words) or any(_phrase(words, p) for p in LATIN_PHRASES):
        return True
    folded = [fold(text) for text in raw]
    return any(w in text for text in folded for w in SCRIPT_WORDS)


__all__ = ["LATIN_WORDS", "SCRIPT_WORDS", "pay_word"]
