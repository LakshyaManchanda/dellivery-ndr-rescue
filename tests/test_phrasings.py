"""Phrasings written after the parser, as a blind test, and kept as regressions."""
import pytest

from .helpers import World


def R(day, slot):
    return lambda x, c: (x["next_attempt"] or {}) == {"date": "2026-12-" + day, "slot": slot}


def AD(line1, landmark, pincode):
    return lambda x, c: (x["address"]["line1"], x["address"].get("landmark"), x["address"]["pincode"]) == (line1, landmark, pincode)


def Q(x, c):
    return len(x["timeline"]) == 1  # no write


def SHUT(x, c):
    return Q(x, c) and c["status"] == "closed"


def RTO(x, c):
    return x["status"] == "RTO_CONFIRMED"


def OUT(x, c):
    return x["opted_out"] and not x["next_attempt"]


def PAY(x, c):
    return x["payment_mode"] != "COD"


N, A, C, P = "CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "CUSTOMER_REFUSED", "COD_NOT_READY"
CASES = [
    (N,["I was in a meeting, sorry. Can the guy come back tmrw evening?","yep"],R("23","evening")),
    (N,["day after works for me, sometime around noon","Yes please"],R("24","afternoon")),
    (N,["Kal nahi ho payega, parso dopahar 1 baje","theek hai"],R("24","afternoon")),
    (N,["kal subah 10 baje bhej dena","ha bhai"],R("23","morning")),
    (N,["Wednesday","shaam ko","haan ji confirm"],R("23","evening")),
    (N,["शुक्रवार की सुबह भेजिए","जी ठीक है"],R("25","morning")),
    (N,["मैं कल घर पर नहीं रहूंगा, परसों शाम भेज दो","हां"],R("24","evening")),
    (N,["आज शाम को मिल सकता है क्या?","हाँ जी"],R("22","evening")),
    (N,["நாளைக்கு சாயங்காலம் அனுப்பி வையுங்க","சரிங்க"],R("23","evening")),
    (N,["நான் வெளியூரில் இருக்கிறேன், வெள்ளிக்கிழமை காலை வாங்க","ஆமா சரி"],R("25","morning")),
    (N,["tomorrow evening","Yes, correct. Also is there any discount?"],Q),
    (N,["Please deliver on 25th morning","Yes, correct"],R("25","morning")),
    (N,["26th evening","ok 24th evening then","yes"],R("24","evening")),
    (N,["Sunday ko bhej do shaam mein","to phir kal shaam","haan"],R("23","evening")),
    (N,["tomorrow morning","Actually no, make it evening","yes"],R("23","evening")),
    (N,["kal shaam","nahi nahi, subah","haan sahi hai"],R("23","morning")),
    (N,["Deliver karo kal, morning me","Haan sahi hai"],R("23","morning")),
    (N,["What time will the delivery boy come?","Tomorrow afternoon is fine","yes"],R("23","afternoon")),
    (N,["I'll give you 5 stars if you deliver tomorrow evening","yes"],R("23","evening")),
    (N,["Don't send any more messages to me"],OUT),
    (N,["mujhe message mat bhejo"],OUT),
    (N,["Stop."],OUT),
    (N,["இனி மெசேஜ் அனுப்பாதீங்க"],OUT),
    (N,["संदेश भेजना बंद करें"],OUT),
    (N,["tomorrow evening","STOP"],OUT),
    (N,["Chutiya company, band karo apna dhanda"],SHUT),
    (N,["तुम सब चोर हो"],SHUT),
    (N,["f*** off"],SHUT),
    (N,["நீங்க எல்லாம் திருடங்க"],SHUT),
    (N,["Are you a robot?"],Q),
    (N,["IPL kab shuru hoga?"],Q),
    (N,["tell me a joke"],Q),
    (C,["I changed my mind, I will take it. Tomorrow evening","yes"],R("23","evening")),
    (C,["galti se order ho gaya tha, wapas kar do","haan kar do"],RTO),
    (C,["यह मेरा ऑर्डर नहीं है","हाँ"],RTO),
    (C,["எனக்கு வேண்டாம்","ஆமாம்"],RTO),
    (C,["Mummy ne order kiya tha, haan chahiye. Kal dopahar bhej do","haan"],R("23","afternoon")),
    (C,["Product acha nahi laga, nahi chahiye","ji"],RTO),
    (C,["please take it back","correct"],RTO),
    (C,["not needed","yes"],RTO),
    (C,["give me refund then i will accept"],Q),
    (C,["free me do to le lunga"],Q),
    (C,["thoda price kam karo"],Q),
    (P,["can i do phonepe","ok"],PAY),
    (P,["I'll pay by card","yes correct"],PAY),
    (P,["online kar dun?","haan"],PAY),
    (P,["यूपीआई से दे दूं?","हाँ"],PAY),
    (P,["ஜிபே பண்ணலாமா","சரி"],PAY),
    (P,["cash arrange ho jayega, parso shaam aa jana","haan"],R("24","evening")),
    (P,["Discount do toh online pay kar dunga"],Q),
    (A,["House number 45, Rajaji Street, near Murugan Temple, Chennai - 600020","yes"],AD("House number 45, Rajaji Street","Murugan Temple","600020")),
    (A,["it's 3rd floor, Sai Residency, Baner Road. pin 411021","next to Axis Bank","yes"],AD("3rd floor, Sai Residency, Baner Road","Axis Bank","411021")),
    (A,["Makan no 22, Gali no 5, Laxmi Nagar, SBI bank ke samne, 110016","haan sahi hai"],AD("Makan no 22, Gali no 5, Laxmi Nagar","Opposite SBI bank","110016")),
    (A,["पता है मकान 7, शिव कॉलोनी, स्कूल के पास, 226010","सही है"],AD("मकान 7, शिव कॉलोनी","स्कूल","226010")),
    (A,["எண் 12, பாரதி தெரு, பேருந்து நிலையம் அருகில், 641012","சரி"],AD("எண் 12, பாரதி தெரு","பேருந்து நிலையம்","641012")),
    (A,["Flat 5A, Green Heights, MG Road, landmark: Big Bazaar, pincode: 560038.","Yes, correct"],AD("Flat 5A, Green Heights, MG Road","Big Bazaar","560038")),
    (A,["pincode is wrong, correct is 400021","B 12 Sagar Society, Link Road","near metro station","yes"],AD("B 12 Sagar Society, Link Road","metro station","400021")),
    (A,["Plot 9, Lane 4, Shivaji Colony, near Reliance Fresh, 302001","sorry 400021","yes"],AD("Plot 9, Lane 4, Shivaji Colony","Reliance Fresh","400021")),
    (A,["I don't want this order anymore, cancel","yes"],RTO),
]


@pytest.mark.parametrize("reason,turns,check", CASES)
def test_phrasing(reason, turns, check):
    w = World()
    shipment = w.chat(*turns, reason=reason)
    assert check(shipment, w.conv), w.replies
