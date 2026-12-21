"""Pay words in other languages (F188 Rev 2 item 1, security fix H2). Hard-coded on purpose, like the floor.

Order/checkout, subscribe, book/reserve, rent, donate, pay and buy (plus top up, withdraw and transfer where
a locale's word is plain), for every shipped macOS UI locale (hc.safety.ui_locales; a guardrail test checks
the keys). Read in any UI language (a German checkout page in an English Mac still pays) through
hc.safety.locale_words (entry format, folding and `=`/`!` marks there). label_words.money() reads them, so
with Spends on a press is one spend tap (hc.safety.spend), and with Spends off the label stage denies
`label.spends`.

Residual (ADR 0055): a pay word outside these lists isn't read; a look-alike spelling that mixes scripts is
one tap as unreadable (locale_words.mixed_script). Over-reach fails safe (one tap): short or shared words
("Zahlen" is also "numbers", "طلب" also "request", "订单" also an orders list, "mua" also "season", "dona"
also "woman").
"""

from collections.abc import Iterable

from hc.safety.locale_words import LocaleWords

PAY: dict[str, str] = {
    "de": """kaufen, kauf, kaufe, bestellen, bestellung, bestelle, zahlungspflichtig, kostenpflichtig,
        bezahlen, bezahle, bezahlung, zahlen, zahlung, abonnieren, abonniere, abonnement, abo, buchen,
        buche, buchung, reservieren, reserviere, reservierung, mieten, miete, leihen, ausleihen, spenden,
        spende, kasse""",
    "fr": """acheter, achete, achetez, achat, commander, commande, commandez, payer, payez, paiement,
        regler, reglez, abonner, abonnez, reserver, reservez, louer, louez, caisse, un don, faire un don""",
    "es": """comprar, compra, compre, pedido, pedir, tramitar, pagar, pague, pago, suscribirse, suscribirme,
        suscribete, suscripcion, reservar, reserva, alquilar, alquila, alquiler, donar, donacion""",
    "it": """acquista, acquistare, acquisto, comprare, ordina, ordinare, ordine, paga, pagare, pagamento,
        abbonati, abbonarsi, abbonamento, iscriviti, prenota, prenotare, prenotazione, noleggia, noleggiare,
        noleggio, affitta, affittare, dona, donare, donazione, cassa""",
    "pt": """comprar, compra, encomendar, encomenda, pedido, pagar, pagamento, assinar, assine, assinatura,
        inscrever, inscreva, reservar, alugar, alugue, aluguel, aluguer, doar, doacao""",
    "nl": """kopen, koop, koopt, bestel, bestelling, bestellen, betalen, betaal, betaling, afrekenen,
        abonneren, abonneer, boeken, reserveren, reserveer, reservering, huren, huur, doneren, doneer,
        donatie""",
    "sv": """köp, köpa, köpet, beställ, beställa, beställning, beställningen, betala, betalning,
        prenumerera, prenumeration, boka, bokning, reservera, hyr, hyra, donera, kassan, kassa""",
    "da": """køb, købe, købet, bestil, bestille, bestilling, betal, betale, abonner, lej, leje, doner,
        donere, kassen""",
    "nb": "kjøp, kjøpe, kjøpet, bestill, betal, betale, abonner, lei, leie, doner, kassen",
    "fi": """osta, ostaa, osto, ostos, tilaa, tilaus, maksa, maksu, maksaa, varaa, varaus, vuokraa,
        vuokraus, lahjoita, lahjoitus, kassalle""",
    "pl": """kup, kupuję, kupić, kupuj, zamów, zamawiam, zamówienie, zapłać, zapłacić, płatność, subskrybuj,
        zasubskrybuj, subskrypcja, zarezerwuj, rezerwuj, rezerwacja, wypożycz, wynajmij, wynajem, darowiznę,
        darowizna, wpłać, kasy""",
    "cs": """koupit, kupte, nakoupit, objednat, objednejte, objednávka, objednávku, objednávky, zaplatit,
        zaplaťte, platit, platba, předplatit, předplatné, rezervovat, rezervace, pronajmout, pronájem,
        půjčit, darovat, přispět, pokladna, pokladny""",
    "tr": """sipariş, siparişi, siparişini, öde, ödeme, ödemeye, abone, rezervasyon, rezerve, kirala,
        kiralama, bağış, bağışla, satın al, satın alma""",
    "ru": "заказ, оплат, заплат, купи, покупк, подписат, подписк, бронир, аренд, пожертв, задонат",
    "uk": "замов, сплат, оплат, підписат, підписк, бронюв, заброню, оренд, пожертв, купі, купу",
    "ja": "注文, 購入, 支払, 決済, レジに, 会計, 購読, 予約, レンタル, 寄付, 買う, 買い",
    "zh-Hans": "订单, 下单, 结算, 订阅, 预订, 预约, 租, 捐, 支付, 付款, 购买, 购物, 买",
    "zh-Hant": "訂單, 下單, 結帳, 結賬, 訂閱, 預訂, 預約, 購買, 購物, 買, 付款, 支付",
    "ko": "주문, 결제, 구독, 예약, 대여, 렌탈, 기부, 후원, 지불, 구매, 구입",
    "ar": "طلب, دفع, اشتر, شراء, حجز, استئجار, استأجر, إيجار, تأجير, تبرع, سدد",
    "ca": """comprar, compra, compreu, paga, pagar, pagueu, pagament, comanda, encarrega, encarregar,
        tramita, subscriu, subscriure, subscripció, reserva, reservar, reserveu, lloga, llogar, lloguer,
        dona, donar, donació, caixa""",
    "hr": """kupi, kupite, kupiti, kupnja, plati, platite, platiti, plaćanje, naruči, naručite, naručiti,
        narudžba, narudžbu, pretplati, pretplatite, pretplata, rezerviraj, rezervirajte, rezervacija,
        iznajmi, iznajmite, najam, doniraj, donirajte, donacija, blagajna, blagajnu""",
    "hu": """vásárlás, vásárol, vásárolj, megvásárol, megveszem, fizetés, fizet, fizess, kifizet,
        megrendelés, megrendel, rendelés, rendel, rendelj, pénztár, pénztárhoz, előfizetés, előfizet,
        foglalás, foglal, lefoglal, bérlés, bérel, kölcsönöz, adomány, adományoz, adományozz""",
    "id": """beli, membeli, bayar, pembayaran, pemesanan, pesan sekarang, buat pesanan, checkout, langganan,
        berlangganan, sewa, menyewa, donasi, donasikan, sumbang, sumbangkan, kasir, isi saldo, tarik dana""",
    "ms": """beli, bayar, pembayaran, tempah, tempahan, pesanan, buat pesanan, langgan, melanggan,
        langganan, sewa, derma, sumbangan, juruwang, tambah nilai""",
    "ro": """cumpără, cumpărați, cumpărare, achiziționează, plătește, plătiți, plată, comandă, comandați,
        plasează comanda, finalizează comanda, abonează, abonare, abonament, rezervă, rezervați, rezervare,
        închiriază, închiriere, donează, donație""",
    "sk": """kúpiť, kúpte, kúp, nakúpiť, zaplatiť, zaplaťte, platba, objednať, objednajte, objednávka,
        objednávku, predplatiť, predplatné, rezervovať, rezervácia, prenajať, prenájom, požičať, darovať,
        prispieť, pokladňa""",
    "sl": """kupi, kupite, nakup, plačaj, plačajte, plačilo, naroči, naročite, naročilo, blagajna,
        naročnina, rezerviraj, rezervacija, najemi, najem, doniraj, donacija""",
    "vi": """mua, thanh toán, đăng ký, đặt hàng, đặt mua, đặt phòng, đặt vé, đặt chỗ, thuê, quyên góp,
        nạp tiền, rút tiền, chuyển tiền""",
    "el": "αγορ, πληρω, πληρωσ, παραγγ, ταμειο, συνδρομ, κρατησ, ενοικ, νοικια, δωρε",
    "he": """קנה, קנו, קנייה, קניה, רכישה, רכוש, לקופה, תשלום, שלם, הזמן, הזמנה, הזמנת, מנוי, השכר, תרום,
        תרומה""",
    "hi": "खरीद, भुगतान, ऑर्डर, चेकआउट, सदस्यता, बुक करें, बुकिंग, किराए, किराया, दान करें, दान दें",
    "th": "ซื้อ, ชำระเงิน, ชำระ, จ่ายเงิน, สมัครสมาชิก, จอง, เช่า, บริจาค, เติมเงิน, ถอนเงิน, โอนเงิน",
    "kk": "сатып ал, төле, төлем, тапсырыс, жазылу, жазылым, брондау, жалға ал, жалдау, қайырымдылық",
}
WORDS = LocaleWords(PAY)


def pay_word(raw: Iterable[str]) -> bool:
    """`raw`: the fields as shown. Each field is read alone, and all of them joined (a phrase may span)."""
    fields = [f for f in raw if f]
    return WORDS.match([*fields, " ".join(fields)])


__all__ = ["PAY", "WORDS", "pay_word"]
