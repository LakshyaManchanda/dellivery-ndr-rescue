"""Questions and remarks get an answer that fits them, before, while and after a visit is booked."""
from datetime import datetime

import pytest

from app import nlu, questions
from app.messages import T
from .helpers import IST, World

SUN = datetime(2026, 12, 27, 11, 0, tzinfo=IST)
STEPS = {"first": (), "confirming": ("tomorrow evening",), "booked": ("tomorrow evening", "yes")}

SAID = {
    "status": ["no update on my order yet", "any update?", "koi update nahi mila", "order ka kya hua", "still not delivered", "I haven't received it",
               "i havent recieved my parcel", "you never send updates", "nobody told me anything", "order abhi tak nahi aaya", "is my order lost",
               "कोई अपडेट नहीं मिला", "अभी तक नहीं आया", "இன்னும் வரவில்லை", "எந்த தகவலும் இல்லை", "innum varala"],
    "late": ["why so late", "I am waiting", "I'm waiting since morning", "mai kal se wait kar raha hu", "der kyu ho rahi hai", "देर क्यों हो रही है", "ஏன் லேட்"],
    "when": ["when will you come", "how many days will it take", "kab tak aayega", "kitne din lagenge", "कब आएगा", "எப்போ வரும்"],
    "hour": ["exact time?", "exact time kya hoga"],
    "days": ["which day", "what slots do you have", "what days are available"],
    "home": ["what if I am not home", "what if I'm not home tomorrow", "can my neighbour take it", "meri wife le legi", "do I need to be home", "कोई और ले सकता है क्या"],
    "noreply": ["what happens if I don't reply", "பதில் அனுப்பலன்னா என்ன ஆகும்"],
    "cost": ["how much do I have to pay", "will I be charged extra", "is there any penalty", "paise kitne dene hain", "कितने पैसे देने हैं", "எவ்வளவு கட்டணும்"],
    "coins": ["do you have change for 500", "change nahi hai"],
    "cash": ["is it cash only", "what if I don't have cash", "card chalega"],
    "address": ["what is my address on file", "which address do you have"],
    "why": ["why should I tell you my address"],
    "ack": ["nothing else", "hmm", "accha"],
    "who": ["who will deliver", "kaun aayega"],
    "awb": ["what is the tracking number"],
    "help": ["help", "what should I do", "??", "samajh nahi aaya", "kya karna hoga", "what do you want", "समझ नहीं आया", "புரியல"],
    "told": ["I already told you"],
    "later": ["let me check and tell you", "wait", "not sure"],
    "urgent": ["as soon as possible", "need it urgently", "jaldi bhejo", "जल्दी चाहिए", "சீக்கிரம் வேணும்"],
    "missed": ["I missed the call", "my phone was off", "I was at work", "sorry", "bhool gaya", "मैं सो रहा था"],
    "unwell": ["I am sick"],
    "hello": ["hello", "good morning", "नमस्ते", "வணக்கம்"],
}
ALL = [(topic, text) for topic, texts in SAID.items() for text in texts]


def booked(w):
    return w.svc.db.all("SELECT 1 FROM outbox WHERE kind='reattempt'")


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("topic,text", ALL)
def test_the_reply_fits_the_message(topic, text, step):
    w = World(SUN)
    w.chat(*STEPS[step], text)
    reply = " ".join(w.replies[-1])
    assert nlu.understand(text, SUN.date()).ask == topic
    for words in T.values():
        assert words["redirect"].format(brand="Plum").strip() not in reply
        assert words["ask_change"] not in reply
    assert w.conv["status"] == ("resolved" if step == "booked" else "active")
    if step != "first":
        assert "28" in reply  # the visit they chose is still there
    assert len(booked(w)) == (step == "booked")


def test_every_answer_exists_in_every_language():
    keys = {k for k in T["en"] if k.startswith("a_")}
    assert {"a_" + name for name, _ in questions._TOPICS} - {"a_days"} <= keys
    for lang in T:
        assert {k for k in T[lang] if k.startswith("a_")} == keys


@pytest.mark.parametrize("text", ["yes please come soon", "ok who will deliver", "haan jaldi bhejo"])
def test_a_yes_with_a_remark_still_books(text):
    w = World(SUN)
    w.chat("tomorrow evening", text)
    assert len(booked(w)) == 1


@pytest.mark.parametrize("text", ["yes how much do I pay", "ok what days are available", "what do you mean", "wait"])
def test_a_question_does_not_book(text):
    w = World(SUN)
    w.chat("tomorrow evening", text)
    assert not booked(w)


@pytest.mark.parametrize("text", ["STOP", "stop sending me updates", "no more messages please"])
def test_opting_out_still_wins(text):
    w = World(SUN)
    w.chat(text)
    assert w.conv["status"] == "opted_out"


def test_a_day_given_with_a_question_is_kept():
    w = World(SUN)
    w.chat("tomorrow evening, how much do I have to pay?")
    assert "₹" in w.replies[-1][0] and "Monday 28 Dec, evening" in w.replies[-1][0]


def test_no_cash_is_asked_for_once_online_payment_is_chosen():
    w = World(SUN)
    w.chat("I will pay online, tomorrow evening", "yes", "can my neighbour take it")
    assert "cash" not in w.replies[-1][0]


def test_a_courier_who_wants_more_money_goes_to_a_person():
    w = World(SUN)
    w.chat("he asked me to pay more")
    assert w.conv["status"] == "needs_human"


def test_a_refund_question_after_booking_is_not_answered_with_an_introduction():
    w = World(SUN)
    w.chat("tomorrow evening", "yes", "when will I get my refund")
    assert "assistant" not in w.replies[-1][0] and "refund" in w.replies[-1][0]
