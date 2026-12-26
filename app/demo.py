"""Sample cases for the public demo, so the desk is not empty. The customers are made up; the agent's replies are real.

Each case runs through the same service as a live one, against an in-memory TMS and with a clock set to the past.
They are stored under their own tenant with source "sample", and are written again on every start.
"""
import logging
from datetime import datetime, timedelta, timezone

from . import llm, messages
from .fake_tms import FakeTMS
from .service import IST, Service
from .tms import RateLimiter, TMSClient

log = logging.getLogger("demo")
KEY = "sample-cases"
OPENS, CLOSES = 9.5, 20.5  # couriers and first messages keep to these hours

NR, AD, LATER, NO, COD = ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY")
REMARK = {NR: "Phone switched off, no answer at door", AD: "Could not locate, landmark needed", LATER: "Customer asked to come later",
          NO: "Refused at door", COD: "Customer did not have cash"}

TAKE, REMIND = ("take",), ("remind",)
desk = lambda text: ("desk", text)
book = lambda slot: ("book", slot)
proof = lambda status: ("dispute", status)

# Working hours since the failed attempt, reason, language on file, name, brand, item, price, address, then what happened.
# {d} is the first day we can still book, {e} the one after it, in the customer's language.
CASES = [
    (0.3, NR, "en", "Ananya Iyer", "Plum", "Face wash", 399, "Flat 304, Lakeview Residency, HSR Layout", "Bengaluru", "560102", []),
    (0.6, COD, None, "Rohit Bansal", "boAt", "Wireless earbuds", 1299, "House 88, Sector 12, Dwarka", "Delhi", "110078",
     ["bhai cash nahi tha us time, online pay kar sakta hu kya"]),
    (0.8, AD, "ta", "Selvi Murugan", "Sugar Cosmetics", "Lipstick", 499, "Gandhi Street, Saibaba Colony", "Coimbatore", "641011",
     ["சரி", "14, காந்தி தெரு, near Murugan Temple, 641011"]),
    (1.1, NR, None, "Imran Shaikh", "Snitch", "Cotton T-shirt", 799, "Room 12, Rehmat Manzil, Kurla West", "Mumbai", "400070",
     ["Nobody came to my door. I was home the whole day", "{d} evening", "yes"]),
    (1.4, NR, "hi", "Sunita Devi", "Mamaearth", "Face wash", 349, "Boring Road, near Water Tank", "Patna", "800001",
     ["कूरियर वाला OTP मांग रहा था और 50 रुपये ज़्यादा भी"]),
    (1.8, LATER, "en", "Neha Kulkarni", "Wakefit", "Pillow", 899, "B-7, Sahyadri Society, Kothrud", "Pune", "411038", ["{e} morning please", "yes"]),
    (2.1, NO, "en", "Arjun Reddy", "The Souled Store", "Cotton T-shirt", 699, "Plot 41, Road No. 5, Banjara Hills", "Hyderabad", "500034",
     ["Can I open the box and check it before paying?"]),
    (2.5, NR, "hinglish", "Pooja Mishra", "Bewakoof", "Kurta", 649, "C-22, Aliganj", "Lucknow", "226024",
     ["office me thi, ghar pe koi nahi tha", "{d} shaam ko", "haan"]),
    (2.9, AD, "en", "Kiran Rao", "Lenskart Lite", "Reading glasses", 999, "Whitefield Main Road", "Bengaluru", "560066",
     ["Flat 502, Prestige Palms, opposite Hope Farm bus stop, 560066", "yes", "{d} evening", "yes"]),
    (3.3, NR, None, "Deepak Meena", "Bombay Shaving Co", "Trimmer", 1199, "19, Shanti Path, Tilak Nagar", "Jaipur", "302004",
     ["koi nahi aaya tha, phone bhi nahi aaya", TAKE, desk("Namaste Deepak ji, main Dellivery team se hoon. Visit na hone ke liye maaf kijiye. {d} subah bhej dein?"),
      "haan {d} subah theek hai", book("morning"), proof("asked")]),
    (3.7, COD, "en", "Shreya Menon", "Plum", "Face wash", 575, "6, Kasturba Nagar 3rd Cross, Adyar", "Chennai", "600020",
     ["can I pay online instead", "yes", "{d} afternoon", "yes"]),
    (4.0, NR, "ta", "Karthikeyan S", "boAt", "Wireless earbuds", 1499, "23, Anna Nagar 2nd Avenue", "Chennai", "600040",
     ["யாரும் வரவில்லை", "{d} மாலை", "ஆம்"]),
    (4.4, NO, "hi", "Ramesh Yadav", "Snitch", "Cotton T-shirt", 599, "Makan 45, Kankarbagh", "Patna", "800020", ["अब नहीं चाहिए", "हाँ, वापस कर दो"]),
    (4.9, NR, "en", "Farah Khan", "Sugar Cosmetics", "Lipstick", 799, "Flat 9, Noor Apartments, Bandra East", "Mumbai", "400051", [REMIND]),
    (5.2, LATER, "hinglish", "Vikas Chauhan", "Wakefit", "Pillow", 1099, "A-14, Malviya Nagar", "Jaipur", "302017", ["{d} dopahar me bhej do", "haan"]),
    (5.6, NR, "en", "Meghna Das", "Bewakoof", "Cotton T-shirt", 449, "Hostel Block C, Gachibowli", "Hyderabad", "500032",
     ["Was in class, sorry. {d} evening works", "yes", "actually {e} morning is better", "yes"]),
    (6.0, AD, "hi", "Kamla Verma", "Mamaearth", "Face wash", 299, "Indira Nagar", "Lucknow", "226016",
     ["मकान 18, इंदिरा नगर, हनुमान मंदिर के पास, 226016", "हाँ", "{d} सुबह", "हाँ"]),
    (6.5, COD, "en", "Joseph Mathew", "The Souled Store", "Cotton T-shirt", 999, "11, Race Course Road", "Coimbatore", "641018",
     ["I will keep cash ready. {d} morning", "yes"]),
    (6.9, NR, "hi", "Asha Kumari", "Lenskart Lite", "Reading glasses", 849, "Gali 3, Laxmi Nagar", "Delhi", "110092", ["STOP"]),
    (7.3, NR, None, "Sandeep Patil", "Bombay Shaving Co", "Trimmer", 1399, "Row House 5, Baner", "Pune", "411045",
     ["No one called me and no one came", "{d} evening", "yes", proof("asked"), proof("no_proof")]),
    (7.8, NO, "en", "Tanvi Shah", "Plum", "Face wash", 425, "Flat 1101, Ozone Heights, Hinjawadi", "Pune", "411057",
     ["I ordered it by mistake, don't want it", "yes return it"]),
    (8.3, LATER, "ta", "Lakshmi Narayanan", "Wakefit", "Pillow", 749, "8, Gandhipuram 5th Street", "Coimbatore", "641012", ["{d} காலை", "ஆம்"]),
    (8.8, NR, "hinglish", "Aman Tiwari", "boAt", "Wireless earbuds", 1799, "Flat 6, Gomti Nagar", "Lucknow", "226010",
     ["mujhe kisi insaan se baat karni hai"]),
    (9.2, AD, "en", "Divya Nair", "Sugar Cosmetics", "Lipstick", 649, "Kondapur", "Hyderabad", "500084",
     ["Flat 210, Green Meadows, behind RTO office, 500084", "yes"]),
    (9.7, NR, "en", "Harsh Vora", "Snitch", "Cotton T-shirt", 1099, "602, Sea Breeze, Andheri West", "Mumbai", "400053", ["{d} evening after 6", "yes"]),
    (10.1, COD, "hi", "Geeta Sharma", "Bewakoof", "Kurta", 549, "Makan 7, Mansarovar", "Jaipur", "302020", ["पैसे तैयार हैं, {d} शाम को भेज दो", "हाँ"]),
    (10.6, NR, "en", "Nikhil Joshi", "Mamaearth", "Face wash", 599, "C-404, Viman Nagar", "Pune", "411014", [REMIND]),
    (11.0, NO, "hinglish", "Ritika Arora", "The Souled Store", "Cotton T-shirt", 899, "H-31, Rohini Sector 7", "Delhi", "110085",
     ["maine mana nahi kiya tha, courier jhooth bol raha hai", "{d} subah", "haan", proof("asked"), proof("proof")]),
    (11.4, NR, "ta", "Revathi Kannan", "Plum", "Face wash", 375, "15, T Nagar South Usman Road", "Chennai", "600017", ["{d} மதியம்", "ஆம்"]),
    (11.9, AD, "hinglish", "Manish Gupta", "Bombay Shaving Co", "Trimmer", 949, "Rajendra Nagar", "Patna", "800016",
     ["Makan 27, Rajendra Nagar, SBI ATM ke paas, 800016", "haan", "{d} shaam", "haan"]),
    (12.4, NR, "en", "Priyanka Hegde", "Lenskart Lite", "Reading glasses", 1149, "24, 4th Main, Jayanagar", "Bengaluru", "560041",
     ["I was in a meeting. {d} morning is fine", "yes", "thank you"]),
    (12.9, NO, "ta", "Balaji Raman", "boAt", "Wireless earbuds", 1299, "3, Peelamedu", "Coimbatore", "641004", ["வேண்டாம்", "ஆம், திருப்பி அனுப்புங்கள்"]),
    (13.4, LATER, "en", "Zoya Ansari", "Snitch", "Cotton T-shirt", 749, "Flat 2B, Tolichowki", "Hyderabad", "500008", ["{d} afternoon", "yes"]),
    (13.8, NR, "hi", "Mohan Lal", "Bewakoof", "Kurta", 499, "Makan 60, Vaishali Nagar", "Jaipur", "302021",
     ["कोई नहीं आया", "{d} सुबह", "हाँ"]),
]


def open_time(end, hours):
    """The moment `hours` working hours before `end`, skipping nights and Sundays."""
    at, left = end.astimezone(IST), timedelta(hours=hours)
    while True:
        opens = at.replace(hour=int(OPENS), minute=30, second=0, microsecond=0)
        closes = at.replace(hour=int(CLOSES), minute=30, second=0, microsecond=0)
        at = min(at, closes)
        if at.weekday() != 6 and at > opens:
            if at - opens >= left:
                return at - left
            left -= at - opens
        at = closes - timedelta(days=1)


class SampleTMS(FakeTMS):
    """The in-memory TMS with a moving date, so a visitor can still book on a sample case days later."""
    clock = staticmethod(lambda: datetime.now(IST))
    today = property(lambda self: self.clock().astimezone(IST).date(), lambda self, _: None)


def _clear(db, tenant):
    for table in ("messages", "events", "outbox", "disputes", "calls"):
        db.run(f"DELETE FROM {table} WHERE conv_id IN (SELECT id FROM conversations WHERE tenant=?)", tenant)
    db.run("DELETE FROM conversations WHERE tenant=?", tenant)


def load(svc):
    """Replace the sample cases with fresh ones that end at the present moment."""
    real_now, at = svc.now(), [svc.now()]
    tms = SampleTMS(None)
    tms.clock = lambda: at[0]
    past = Service(svc.db, reader=llm.Reader(services=[]), now=lambda: at[0])  # same database, another clock, no model
    tenant = svc.tenant(KEY)
    client = TMSClient(KEY, "http://sample", tms.transport(), RateLimiter(10**6))
    svc.clients[tenant] = past.clients[tenant] = client
    _clear(svc.db, tenant)
    for n, case in enumerate(reversed(CASES)):
        _play(past, tms, at, real_now, n, *case)
    tms.clock = svc.now


def _play(svc, tms, at, real_now, n, hours, reason, lang, name, brand, item, amount, line1, city, pincode, steps):
    failed = open_time(real_now, hours)
    awb = f"DLV{73810426 + n * 1373}"
    # 90000 00xxx: plainly not a customer's number.
    tms.add(awb, reason, lang, name, brand, REMARK[reason], city, f"9000000{101 + n}")
    address = {"line1": line1, "city": city, "pincode": pincode}
    tms.ships[awb]["address"] = address
    tms.ndrs[awb].update(attempted_at=failed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                         attempt_no=1 + (n % 4 == 0), cod_amount=amount, address=address, items=[{"sku": f"SKU{2000 + n}", "name": item, "qty": 1}])

    def wait(minutes):
        at[0] = min(at[0] + timedelta(minutes=minutes), max(at[0], real_now - timedelta(seconds=20)))

    at[0] = failed
    wait(47 if n in (9, 21) else 3 + n * 7 % 16)  # two are contacted late
    cid, _ = svc.start(awb, KEY, "sample")
    first = max(at[0], real_now).astimezone(IST).date()  # so that no booking is already in the past
    days = [d for d in (first + timedelta(days=i) for i in range(1, 4)) if d.weekday() != 6]
    for i, step in enumerate(steps):
        say = messages._DAYS[svc.conv(cid)["lang"] or ("hinglish" if n % 2 else "en")]
        fill = lambda text: text.format(d=say[days[0].weekday()], e=say[days[1].weekday()])
        wait(2 + (n * 5 + i * 3) % 9 if i else 4 + n * 11 % 38)
        if isinstance(step, str):
            svc.customer_message(cid, fill(step))
        elif step[0] == "take":
            svc.takeover(cid, True)
        elif step[0] == "desk":
            svc.desk_message(cid, fill(step[1]))
        elif step[0] == "book":
            svc.desk_write(cid, "reattempt", {"date": days[0].isoformat(), "slot": step[1]})
        elif step[0] == "dispute":
            svc.dispute(cid, step[1])
        elif step[0] == "remind":
            wait(60)
            svc.remind(cid)
            wait(61)
            svc.db.update_conv(cid, status="needs_human", note="no reply after one reminder")
            svc.event(svc.conv(cid), "flagged", "no reply after one reminder")


def load_safely(svc):
    try:
        load(svc)
        log.info("%d sample cases loaded", len(CASES))
    except Exception as e:  # the demo must never stop the service from starting
        log.warning("sample cases not loaded: %s: %s", type(e).__name__, e)
