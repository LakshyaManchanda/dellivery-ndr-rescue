"""What a customer asks or remarks without giving us a day, an address or a decision.

`topic(text)` names the subject, and the agent answers it with the template "a_<topic>" before it carries on.
The order matters: the first pattern that fits wins, so the narrow ones stand first.
"""
import re

_PERSON = r"(?:some ?one|some ?body|any ?one|any ?body|neighbou?r|guard|watchman|security|family|wife|husband|mother|father|mom|dad|brother|sister|son|daughter|friend|roommate|flat ?mate|maid|colleague|parents?|other person)"
_THING = r"(?:order|parcel|package|product|item|delivery|shipment|courier|it|saa?maa?n)"

_TOPICS = [
    ("coins", r"\b(?:exact|loose|small) (?:change|cash|amount)\b|\bchange (?:for|of) (?:rs\.? ?|₹ ?)?\d+|\b(?:have|got|carry|bring|keep|no|khulla|chhutta|chutta) (?:any |the |some )?change\b(?! (?:the|my|in|of))|\b(?:khull[ae]|chh?utt[ae])\b|\bchange (?:nahi|nahin|nhi) (?:hai|he)\b|खुल्ल[ेा]|छुट्ट[ेा]|சில்லறை"),
    ("cash", r"\b(?:can|could|may|shall) (?:i|we) pay (?:in |by |with )?cash\b|\b(?:do you|can you|will (?:he|they|you)) (?:accept|take)\b[^.\n]{0,14}\b(?:cards?|cash|cod)\b|\b(?:card|cash) (?:chalega|chalta|lete|loge|accept\w*)\b|\bif (?:i|we) (?:do not|don'?t|dont) have (?:the |any |enough )?(?:cash|money)\b"
             r"|\b(?:cash only|only cash|sirf cash|cash hi)\b|\bis (?:it|this) (?:only )?(?:cash|cod)\b|\b(?:do|must|should) i (?:have to )?pay (?:in |by )?(?:cash|online)\b|\bpayment (?:options?|methods?|modes?)\b|\bhow (?:can|do|should|to)(?: i| we)? pay\b"
             r"|\b(?:kaise pay|pay kaise|payment kaise)\b|(?:भुगतान|पेमेंट|पैसे) कैसे|सिर्फ (?:कैश|नकद)|எப்படி (?:பணம்|பே|கட்ட)|\bepdi pay\b"),
    ("cost", r"\bpay\b[^.\n]{0,14}\b(?:delivery |redelivery |extra )?(?:charges?|fees?|penalty|fine)\b|\b(?:any|is there(?: a)?|koi) (?:penalty|fine)\b(?! (?:day|time|date))|\bhow much\b(?! (?:time|long|longer|more time))|\bwhat(?:'?s| is| was)? (?:the |my )?(?:total |cod |final )?(?:amount|price|total|bill)\b|\b(?:will|do|would|should) (?:i|we) (?:have to |need to |be |get )?(?:charged?|pay) (?:extra|more|again|anything)\b"
             r"|\bpais[ae] kitn\w*|\bkitn[aei] (?:pais\w*|rupa\w*|amount|dena|dene|pay|ka hai)\b|\b(?:extra|zyada) (?:pais\w*|charge) (?:dena|dene|lagega|lagenge)\b|कितन[ाेी] (?:पैस|रुप|देन)|पैसे कितने|எவ்வளவு|\b(?:evlo|evalavu|evvalavu|yevlo)\b"),
    ("call", r"\b(?:can|could|will) (?:you|he|they|(?:the )?(?:courier|driver|rider)) (?:please )?(?:call|phone|ring)(?: me| us)? (?:when|before|once|on arriv\w*|while)\b|\bwill (?:you|he|they|someone|(?:the )?(?:courier|driver|rider|delivery \w+))(?: guy| boy)? (?:please )?(?:call|phone|ring)\b|\b(?:call|phone) (?:karoge|karenge|aayega|aaega|karega)\b|(?:कॉल|फोन|फ़ोन) (?:करेंगे|करोगे|आएगा|करेगा)|(?:கால்|போன்) (?:பண்ணுவ|செய்வ|வரும)\S*"),
    ("home", rf"\b(?:do|should|must|will|does)\b[^.\n]{{0,20}}\b(?:need|have) to be (?:at )?(?:home|there|present|available)\b|\bghar (?:pe |par |pr )?(?:hona|rehna) (?:zaroori|zaruri|padega|hoga)\b|\b(?:my |the )?{_PERSON} (?:can|will) (?:take|receive|collect|accept|get)\b"
             rf"|\b(?:ghar ?wale|padosi|guard|wife|mummy|papa|bhai|didi|husband) (?:le|receive kar) (?:leg[ai]|lenge|leng[ei]|lega)\b|\bwhat if (?:i|we) miss\b|घर (?:पर )?(?:होना|रहना) (?:ज़रूरी|जरूरी)|\bwhat if (?:i|we|no ?one|nobody)\b[^.\n]{{0,30}}\b(?:home|there|available|around|away|out)\b|\bif (?:i am|i'm) not (?:at )?(?:home|there|available)\b[^.\n]*\?|\b(?:can|could|may|is it ok if|will)\b (?:my |the |a |our )?{_PERSON}(?: else)?(?: \w+){{0,2}} (?:take|takes|receive|collect|accept|get|pay)\b"
             rf"|\b(?:can|could) (?:you|he|they|the courier) (?:please )?(?:leave|give|hand|drop|keep) (?:it )?(?:over )?(?:at|with|to|near|outside|by|in)\b|\b(?:agar|jab) (?:main|mai|hum|koi)\b[^.\n]{{0,20}}\bghar (?:pe |par )?(?:nahi|nahin|nhi|na)\b|\bkoi (?:aur|dusra) (?:le|receive)\w*|\b(?:ghar ?wale|padosi|guard|wife|mummy|bhai) (?:ko )?(?:le|de|receive kar) (?:sakt\w*|sakti)"
             r"|कोई और ले|अगर (?:मैं|हम) घर|(?:வேற|வேறு) (?:யாராவது|ஒருவர்)|\bvera ya+r\w*|வீட்டில் (?:இல்லை?ன்னா|இல்லாவிட்டால்)"),
    ("noreply", r"\bif (?:i|we) (?:do not|don'?t|dont|didn'?t|never|forget to|can'?t) (?:reply|respond|answer|message)\b|\bif (?:there is |i give )?no (?:reply|response|answer)\b|\b(?:reply|jawab) (?:nahi|nahin|nhi|na) (?:kiya|diya|karu\w*|du\w*|karun|dun)\b|जवाब न(?:हीं|ा)? (?:दिया|दूँ|दूं|दे)|பதில் (?:அனுப்பல|சொல்லல|தரல|அனுப்பாவிட்டால்)"),
    ("why", r"\bwhy (?:should|do|must|would)\b[^.\n]{0,24}\baddress\b|\baddress (?:kyu\w*|kyo\w*)\b|पता क्यों|(?:முகவரி|அட்ரஸ்) (?:ஏன்|எதுக்கு)"),
    ("address", r"\b(?:what|which)(?:'s| is| are)? (?:the |my |your )?(?:delivery )?address\b|\baddress (?:on file|do you have|kya hai|kaun ?sa|konsa)\b|\b(?:kaun ?sa|konsa|kis) address\b|\bwhere (?:will|are) you (?:deliver|com)\w*|कौन सा पता|किस पते|எந்த (?:முகவரி|அட்ரஸ்)|\benda address\b"),
    ("who", r"\bwho(?:'s| is| will|'ll) (?:be )?(?:deliver\w*|bring\w*|com(?:e|ing))\b|\bkaun (?:aayega|aaega|layega|laega|deliver)\w*|कौन (?:आएगा|लाएगा|लेकर)|யார் (?:வரு|கொண்டு)\S*"),
    ("hour", r"\b(?:exact|specific|particular|precise) (?:time|timing|hour|slot)\b|\b(?:what|which) (?:time|hour) in the\b|\b(?:morning|afternoon|evening) means\b|\b(?:kitne|kitni) baje\b|\bwhat(?:'s| is) the (?:time|timing)\b|कितने बजे|எத்தனை மணி\S*|\beth?t?h?ana mani\w*"),
    ("awb", r"\b(?:tracking|awb|order|docket|consignment) ?(?:id|number|no\.?|num|code)\b(?! (?:galat|wrong|nahi))|\bawb\b|(?:ट्रैकिंग|ऑर्डर) (?:नंबर|आईडी)|(?:டிராக்கிங்|ஆர்டர்) (?:எண்|நம்பர்)"),
    ("when", r"\bwhen (?:can|should|do|will) (?:i|we) (?:expect|get|receive)\b|\b(?:when|what time|which time|by when)\b[^.\n]{0,30}\b(?:com(?:e|es|ing)|deliver\w*|arriv\w*|reach\w*|get (?:it|my)|receive|here)\b|\bhow (?:many (?:more )?days|long|soon|much (?:more )?time|much longer)\b|\bkab (?:tak )?(?:aa\w*|mil\w*|pahu\w*|deliver\w*|del)|\bkitn[ei] (?:din|time|samay|der)\b"
             r"|कब (?:तक )?(?:आ|मिल|पहु|डिल)\S*|कितने (?:दिन|समय)|कितना (?:समय|टाइम)|எப்போ(?:து)? (?:வரு|கிடை|டெலி)\S*|எப்ப (?:வரு|கிடை)\S*|எத்தனை நாள்\S*|\b(?:eppo|eppa|eppothu) (?:varu|kidai|deliver)\w*|\beth?t?h?ana naal\w*"),
    ("days", r"^\W*(?:which|what) (?:days?|dates?|times?)\W*$|\b(?:which|what)(?: are the| other)? (?:days?|dates?|slots?|times?|timings?|time slots?|options)\b[^.\n]{0,20}\b(?:available|free|have|possible|open|offer|there|can i (?:choose|pick|select))\b|\b(?:available|free) (?:days?|dates?|slots?|timings?)\b"
             r"|\b(?:kaun ?sa|kaun ?se|konsa|konse|kis) din\b|कौन(?: |-)?(?:सा|से) दिन|எந்த (?:நாட்கள்|நாள்|நாளில்)(?! வே)|\benda naal\w*"),
    ("later", r"\b(?:busy|in a meeting|driving|at work)(?: \w+)? (?:right now|now|at the moment|abhi)\b|\babhi (?:\w+ )?(?:busy|meeting)\b|\b(?:i will|i'?ll|will|let me|lemme) (?:\w+ ){0,3}(?:tell|let you know|inform|confirm|check|think|update you|reply|get back)\b|\b(?:baad (?:me|mein)|thodi der (?:me|mein)) (?:bata|bol)\w*|\b(?:soch|dekh) ?(?:ke|kar) (?:bata|bol)\w*|^\W*(?:please |pls |ok )*(?:one|1|a|ek|just a|give me a|2|two|5|five)? ?(?:min(?:ute)?s?|sec(?:ond)?s?|moment|wait|hold on|ruko|rukiye|later|maybe|may be|not sure|don'?t know|dont know|i don'?t know|pata nahi|shayad)(?: please| yet| ruko)*\W*$"
              r"|बाद में (?:बता|बोल)\S*|सोच ?कर (?:बता|बोल)\S*|^\W*(?:रुको|रुकिए|शायद|पता नहीं)\W*$|(?:பிறகு|அப்புறம்) (?:சொ|கூறு)\S*|யோசிச்சு"),
    ("told", r"\b(?:already|just) (?:told|said|gave|sent|shared|mentioned|replied|answered)\b|\b(?:i|we) (?:have )?told you\b|\bbata ?(?:ya|di|diya|chuk\w*) (?:to |toh |hai|tha|na)\b|\b(?:pehle|pahle) (?:hi |bhi )?bata\w*|(?:पहले|बता) (?:ही |भी )?(?:दिया|चुका|चुकी|बताया)|(?:ஏற்கனவே|முன்னாடியே) சொ\S*|சொல்லிட்டேன்|\bsollit?ten\b"),
    ("late", rf"\b(?:is there|any|koi) (?:any |a )?(?:delay|deri)\b|\b(?:itna|kitna|bahut) (?:time|samay|waqt) (?:kyu\w*|kyo\w*|lag|ho)\b|\b(?:so|very|too|why|how|much|really|bahut|itn[ai]|kyu\w*|kyo\w*|always|again|{_THING}(?: is| was)?)(?: is| so| it| very| this| the| my| too| being| getting| {_THING}){{0,3}} (?:late|delay\w*)\b|\b(?:late|delay) (?:kyu\w*|kyo\w*|ho|kyo|en|yen|ku|again)\b|\b(?:so|too|very) (?:long|slow)\b|\b(?:der|deri) (?:se|kyu\w*|kyo\w*|ho|kar|lag)\b|\b(?:itni|kitni|bahut) (?:der|deri)\b"
             r"|\b(?:reason|sorry) for (?:the )?delay\b|\bdelay ku\b|^\W*(?:late|delay(?:ed)?)\W*$|\b(?:been|am|was|i'?m|are|were|kept|keep|still|have) (?:\w+ )?(?:wait(?:ing|ed))\b|\bwait (?:kar rah\w*|kiya|kar ke|karke)\b|\bin?te?za+r\b|देर|देरी|लेट (?:क्यों|हो)|इंतज़?ार|इंतजार|தாமத|லேட்|காத்திரு|காத்துட்டு|\bka+thuttu\b"),
    ("status", rf"\bany (?:news|info\w*|progress|idea)\b|\b(?:what'?s|whats|what is|wats) going on\b|\bkya chal raha\b|\b(?:is|has) (?:my |the |it )?{_THING}?(?: been| got)? ?lost\b|\bkho ga?y[ai]\b|\bis (?:it|my \w+) (?:even |still )?coming(?: or not)?\W*$|\bwill i (?:ever |even )?(?:get|receive)\b|\b(?:aayega|aaega|milega) (?:ya nahi|ki nahi|bhi)\b|खो गया|தொலைஞ்சு\S*|\b(?:any|some|no|not|n'?t|why|what'?s|what is|give|send|get|got|koi|need|want|latest|keep sending|never send|send any)(?: \w+){{0,3}} updates?\b|^\W*updates?\W*$|\bupdate (?:do|dijiye|batao|hai kya|please|pls|chahiye)\b|\bnobody (?:told|informed|updated)\b|\bno ?one (?:told|informed|updated)\b|\bno (?:information|info|news|communication)\b|\b(?:status|track(?:ing)?|kahan|kidhar)\b"
               rf"|\bwhere(?:'s| is| has)\b[^.\n]{{0,16}}\b{_THING}\b|\bwhat(?:'s| has| is)? happen\w*(?! if)|\b{_THING} (?:ka |ko )?kya hua\b|\b(?:still|yet to|not|n'?t|never|hasn'?t|haven'?t)\b(?: yet| been| even| still| got| {_THING}){{0,3}} (?:come|came|arriv\w*|rec(?:ei|ie)v\w*|deliver\w*|reach\w*)\b(?! (?:by|on|in|at|to|before|after|any calls?|a call|otp|link|cash|payment)\b)|\bnot yet\b"
               rf"|\b{_THING} (?:abhi (?:tak )?|ab tak )?(?:nahi|nahin|nhi|nai) (?:aaya|aya|aayi|mila|mili|pahuncha|pahucha)\b|\b(?:abhi|ab) tak (?:nahi|nahin|nhi|nai)\b|अपडेट|कहा[ँं]|क्या हुआ|(?:अभी|अब) तक (?:नहीं|नही)|ऑर्डर नहीं (?:मिला|आया|पहु)\S*|எங்கே|எங்க (?:இருக்கு|என்)|(?:இன்னும்|ஆர்டர்|பார்சல்) (?:வரல\S*|வரவில்லை|கிடைக்கல\S*)|தகவல|அப்டேட்|என்ன ஆச்சு|\b(?:innum|order|parcel) (?:varala|vandhu ?serala|kidaikala|varavillai)\b|\benna a+chu\b|\b(?:order|parcel) enga\b"),
    ("urgent", r"\b(?:abhi|now) (?:main |mai |i am |i'm )?(?:ghar|(?:at )?home)\b|\b(?:i am|i'm) (?:at )?home (?:right )?now\b|\b(?:urgent\w*|asap|as soon as|immediately|right now|right away|soon|quick(?:ly)?|fast|earliest|jaldi|turant|fatafat|seekiram|sikiram|avasaram)\b|\b(?:come|deliver|send|bring|aao|bhejo|need it) (?:it )?now\b|\b(?:abhi|now) (?:bhejo|bhej do|aao|aa jao|chahiye)\b|\bneed it (?:before|by) (?:the |my )?(?!mon|tue|wed|thu|fri|sat|sun)[a-z]+|जल्दी|जल्द|तुरंत|अर्जेंट|சீக்கிர|உடனே|அவசர"),
    ("unwell", r"\b(?:i'?m|i am|am|was|we are) (?:\w+ )?(?:sick|unwell|ill|in (?:the )?hospital|hospitali[sz]ed|not (?:feeling )?well)\b|\bnot feeling well\b|\bfever\b|\bhospital (?:me|mein|m) (?:hu|hoon|hun|hain|tha|thi)\b|\b(?:bimar|beemar|tabiyat|tabiyet)\b|बीमार|तबीयत|अस्पताल में|உடம்பு சரியில்ல\S*|காய்ச்சல்"),
    ("missed", r"^\W*(?:(?:i'?m |i am |so |very |really )*sorry(?: for (?:the |your |that|this|all)?\s?(?:trouble|inconvenience|that)?)?|my (?:bad|mistake|fault)|(?:sorry )?(?:i )?(?:totally )?forgot(?: about it)?|bhool ga?y[aei]|galti (?:ho gayi|meri)|maaf (?:karo|karna|kijiye|kar do)|माफ़? ?(?:करना|कीजिए|करो)|भूल ग\S+|மன்னிக்கவும்|மறந்து\S*)\W*$|\bnetwork\b[^.\n]{0,12}\b(?:issue|problem|nahi|nahin|nhi)\b|\bno network\b|\b(?:i|we) (?:have )?(?:missed|could ?n'?t|could not|was unable to|was not able to) (?:it|the|your|his|that|take|receive|collect|accept|get|pick|attend|answer)\b|^\W*(?:sorry[ ,]*)?(?:i )?missed\b|\bphone (?:was|were) (?:off|switched|silent|on silent|dead|not with)\b|\b(?:i|we) (?:was|were) (?:sleeping|asleep|busy|away|out|at (?:work|office)|in (?:a |the )?(?:meeting|office|class|bath\w*|shower)|driving|travell?ing|not (?:at )?(?:home|there|available|around))\b"
               r"|\bphone (?:band|off|silent|switch off)(?: pe| par)? tha\b|\b(?:so raha|so rahi|busy|bahar|office mein|office me|kaam pe) th[ai]\b|\bghar (?:pe |par |pr )?(?:nahi|nahin|nhi) th[aie]\b|फ़?ोन (?:बंद|साइलेंट)(?: पर)? था|(?:सो रहा|सो रही|बाहर|ऑफिस में|व्यस्त) (?:था|थी)|घर (?:पर )?नहीं (?:था|थी|थे)|(?:தூங்கி|வெளியே|ஆபீஸ்ல)\S* இருந்தேன்|வீட்டில் இல்லாம|போன் ஆஃப்"),
    ("ack", r"^\W*(?:nothing(?: else| more)?|no (?:problem|worries|issues?)|(?:aur )?kuch (?:nahi|nahin|nhi)|कुछ नहीं|ஒன்றும் இல்லை|h+m+|a+c+h+a+|accha+|oh+|aah?|i see|haan? kya|अच्छा|ओह|ம்+|ஓ)\W*$"),
    ("help", r"\bdo i (?:need|have) to do (?:anything|something)\b|\banything i (?:need|have|should|can) (?:to )?do\b|\bwhat do you (?:want|need)(?: from me)?\W*$|\bkya chahiye (?:aapko|tumko|tumhe)\b|\b(?:aapko|tumko|tumhe) kya chahiye\b|\bkuch karna (?:hai|hoga|padega)\b|आपको क्या चाहिए|உங்களுக்கு என்ன வேண்டும்|^\W*(?:please |pls |i need |need |some )*(?:help|madad|option|options|menu)(?: me| please| pls| chahiye| karo| kijiye)*\W*$|\bwhat (?:are|r) my options\b|\bwhat (?:should|can|do|must|shall) (?:i|we|you) (?:do|have to do|need to do)\b(?! (?:tomorrow|today))|\bwhat now\b|\bkya kar(?:na|u|un|oon|e|ein|en)\b|\b(?:do not|don'?t|dont|did ?n'?t|not) (?:understand|understood|get (?:you|what|this))\b|\b(?:samajh|samjh)\w* (?:nahi|nahin|nhi|mein nahi|me nahi)\b"
             r"|\bwhat do you mean\b|\bwhat does (?:this|that|it) mean\b|\b(?:i'?m |i am )confused\b|\bconfusing\b|^\W*(?:what|kya|huh|matlab|pardon|enna|क्या|मतलब|என்ன)\W*$|^\s*\?+\s*$|\bkya matlab\b|\bmatlab kya\b|समझ (?:में )?नहीं|क्या मतलब|क्या करना|क्या करूँ|क्या करूं|मदद|புரியல|புரியவில்லை|என்ன (?:செய்ய|பண்ண)|உதவி|\bpuri?ya(?:la|villai)\b|\benna (?:panna|seiy)\w*"),
    ("hello", r"^\W*(?:(?:hi+|hello+|hey+|hii+|hlo|helo|namaste|namaskar|vanakkam|good (?:morning|afternoon|evening|day)|gm|sir|madam|ji|bhai|there|नमस्ते|नमस्कार|हेलो|हैलो|வணக்கம்|ஹலோ|जी|भाई|सर)\W*)+$"),
]
_TOPICS = [(name, re.compile(pattern, re.I)) for name, pattern in _TOPICS]
# Talk about money, codes or the address is not a question about where the parcel is.
_OTHER_SUBJECT = re.compile(r"\b(?:link|otp|payment|refund|money|paid|address)\b|लिंक|पता|भुगतान|லிங்க்|முகவரி", re.I)
_ONLY_POLITE = re.compile(r"^\W*(?:sir|madam|ji|bhai|there|जी|भाई|सर|\W)+$", re.I)
# "What if I am not home tomorrow?" does not say that they will be out.
WHAT_IF = re.compile(r"\bwhat if\b|\b(?:agar|jab)\b.*\bto+h?\b|अगर.*तो|இல்லை?ன்னா|இல்லாவிட்டால்", re.I)
# These are answered even when the message also gives a day or an address.
ALWAYS = {"cash", "coins", "cost", "home", "hour", "noreply"}
# A clear "yes" that comes with one of these still confirms: "yes, please come soon".
STILL_YES = {"urgent", "hello", "missed", "told", "late", "status", "call", "who"}
# "Waiting since yesterday" names a day in the past, not one for the visit.
SINCE = re.compile(r"\b(?:since|from)\b|\bse\b|से|முதல்|இருந்து", re.I)


def topic(text):
    for name, pattern in _TOPICS:
        if pattern.search(text) and not (name in ("status", "when") and _OTHER_SUBJECT.search(text)) and not (name == "hello" and _ONLY_POLITE.search(text)):
            return name
    return ""


ANSWERS = {
"en": {
  "a_why": "The courier needs the full address to find you. ",
  "a_coins": "Please keep ₹{amount} ready in exact cash if you can, as the courier may not have change. ",
  "a_hour": "We can book a part of the day, but not an exact hour. ",
  "a_awb": "The tracking number is {awb}. ",
  "a_later": "Take your time, and write here when you know. ",
  "a_unwell": "Sorry to hear that. Please take care. ",
  "a_ack": "",
  "a_cash": "You can pay ₹{amount} in cash at the door, or switch to online payment before we come. ",
  "a_cost": "The amount for this order is ₹{amount}. Please do not pay the courier more than this. ",
  "a_paid": "You have chosen online payment for this order, ₹{amount}. Once it is paid, there is nothing to pay at the door. ",
  "a_call": "Yes, we will ask the courier to call you before coming. ",
  "a_home": "Someone else can take it for you, such as family, a neighbour or the guard. They need to be there, with ₹{amount} ready in cash. ",
  "a_home_paid": "Someone else can take it for you, such as family, a neighbour or the guard. They need to be there when the courier comes. ",
  "a_noreply": "If we do not hear from you, we remind you once, and then a person from our team takes over. ",
  "a_address": "To protect your privacy, we do not show the saved address here. If it may be wrong, please send the correct one. ",
  "a_who": "A Dellivery courier will bring it. ",
  "a_when": "We come on the day you choose, within the next 3 days. ",
  "a_told": "Sorry to ask again. ",
  "a_late": "Sorry for the delay, and for the wait. Your {brand} order has not reached you yet: {reason}. ",
  "a_status": "Your {brand} order has not reached you yet: {reason}. ",
  "a_urgent": "We understand you need it soon. The earliest day we can come is {first}. ",
  "a_missed": "No problem, that happens. ",
  "a_help": "Your {brand} order could not be delivered yet: {reason}. Here you can choose a new day, correct the address, change how you pay, or return the order. ",
  "a_hello": "Hello! ",
  "a_days_booked": "You can also choose another day: {days}."},
"hinglish": {
  "a_why": "Courier ko aap tak pahunchne ke liye poora address chahiye. ",
  "a_coins": "Ho sake to poore ₹{amount} cash ready rakhein, courier ke paas khulle paise na bhi hon. ",
  "a_hour": "Hum din ka hissa book kar sakte hain, ek fixed time nahi. ",
  "a_awb": "Tracking number {awb} hai. ",
  "a_later": "Aaram se dekh lijiye, jab pata ho tab yahan likh dijiye. ",
  "a_unwell": "Yeh sunkar bura laga. Apna khayal rakhiye. ",
  "a_ack": "",
  "a_cash": "Aap delivery ke waqt ₹{amount} cash de sakte hain, ya hamare aane se pehle online payment par badal sakte hain. ",
  "a_cost": "Is order ka amount ₹{amount} hai. Courier ko isse zyada na dein. ",
  "a_paid": "Aapne is order ke liye online payment chuna hai, ₹{amount}. Payment ho jaane ke baad delivery par kuch nahi dena hai. ",
  "a_call": "Haan, hum courier se kahenge ki aane se pehle aapko call kare. ",
  "a_home": "Aapki jagah koi aur bhi le sakta hai, jaise ghar wale, padosi ya guard. Unka wahan hona zaroori hai, aur ₹{amount} cash ready hona chahiye. ",
  "a_home_paid": "Aapki jagah koi aur bhi le sakta hai, jaise ghar wale, padosi ya guard. Courier ke aane par unka wahan hona zaroori hai. ",
  "a_noreply": "Aapka jawab na aaye to hum ek baar yaad dilate hain, phir hamari team se koi ise dekhta hai. ",
  "a_address": "Aapki privacy ke liye hum save kiya hua address yahan nahi dikhate. Agar woh galat ho sakta hai, to sahi address bhej dijiye. ",
  "a_who": "Dellivery ka courier ise lekar aayega. ",
  "a_when": "Hum aapke chune hue din aate hain, agle 3 din ke andar. ",
  "a_told": "Dobara poochne ke liye maafi. ",
  "a_late": "Deri aur intezaar ke liye maafi. Aapka {brand} order ab tak aap tak nahi pahuncha: {reason}. ",
  "a_status": "Aapka {brand} order ab tak aap tak nahi pahuncha: {reason}. ",
  "a_urgent": "Hum samajhte hain ki aapko jaldi chahiye. Hum sabse pehle {first} ko aa sakte hain. ",
  "a_missed": "Koi baat nahi, aisa ho jaata hai. ",
  "a_help": "Aapka {brand} order ab tak deliver nahi ho paya: {reason}. Yahan aap naya din chun sakte hain, address theek kar sakte hain, payment ka tareeka badal sakte hain, ya order wapas kar sakte hain. ",
  "a_hello": "Namaste! ",
  "a_days_booked": "Aap koi aur din bhi chun sakte hain: {days}."},
"hi": {
  "a_why": "कूरियर को आप तक पहुँचने के लिए पूरा पता चाहिए। ",
  "a_coins": "हो सके तो पूरे ₹{amount} नकद तैयार रखें, कूरियर के पास छुट्टे पैसे न भी हों। ",
  "a_hour": "हम दिन का हिस्सा बुक कर सकते हैं, एक तय समय नहीं। ",
  "a_awb": "ट्रैकिंग नंबर {awb} है। ",
  "a_later": "आराम से देख लीजिए, जब पता हो तब यहाँ लिख दीजिए। ",
  "a_unwell": "यह सुनकर दुख हुआ। अपना ख़याल रखिए। ",
  "a_ack": "",
  "a_cash": "आप डिलीवरी के समय ₹{amount} नकद दे सकते हैं, या हमारे आने से पहले ऑनलाइन भुगतान पर बदल सकते हैं। ",
  "a_cost": "इस ऑर्डर की रकम ₹{amount} है। कूरियर को इससे ज़्यादा न दें। ",
  "a_paid": "आपने इस ऑर्डर के लिए ऑनलाइन भुगतान चुना है, ₹{amount}। भुगतान हो जाने के बाद डिलीवरी पर कुछ नहीं देना है। ",
  "a_call": "हाँ, हम कूरियर से कहेंगे कि आने से पहले आपको कॉल करे। ",
  "a_home": "आपकी जगह कोई और भी ले सकता है, जैसे घर वाले, पड़ोसी या गार्ड। उनका वहाँ होना ज़रूरी है, और ₹{amount} नकद तैयार होने चाहिए। ",
  "a_home_paid": "आपकी जगह कोई और भी ले सकता है, जैसे घर वाले, पड़ोसी या गार्ड। कूरियर के आने पर उनका वहाँ होना ज़रूरी है। ",
  "a_noreply": "आपका जवाब न आए तो हम एक बार याद दिलाते हैं, फिर हमारी टीम से कोई इसे देखता है। ",
  "a_address": "आपकी निजता के लिए हम सेव किया हुआ पता यहाँ नहीं दिखाते। अगर वह गलत हो सकता है, तो सही पता भेज दीजिए। ",
  "a_who": "Dellivery का कूरियर इसे लेकर आएगा। ",
  "a_when": "हम आपके चुने हुए दिन आते हैं, अगले 3 दिनों के अंदर। ",
  "a_told": "दोबारा पूछने के लिए माफ़ी। ",
  "a_late": "देरी और इंतज़ार के लिए माफ़ी। आपका {brand} ऑर्डर अब तक आप तक नहीं पहुँचा: {reason}। ",
  "a_status": "आपका {brand} ऑर्डर अब तक आप तक नहीं पहुँचा: {reason}। ",
  "a_urgent": "हम समझते हैं कि आपको जल्दी चाहिए। हम सबसे पहले {first} को आ सकते हैं। ",
  "a_missed": "कोई बात नहीं, ऐसा हो जाता है। ",
  "a_help": "आपका {brand} ऑर्डर अब तक डिलीवर नहीं हो पाया: {reason}। यहाँ आप नया दिन चुन सकते हैं, पता ठीक कर सकते हैं, भुगतान का तरीका बदल सकते हैं, या ऑर्डर वापस कर सकते हैं। ",
  "a_hello": "नमस्ते! ",
  "a_days_booked": "आप कोई और दिन भी चुन सकते हैं: {days}।"},
"ta": {
  "a_why": "கூரியர் உங்களை வந்தடைய முழு முகவரி தேவை. ",
  "a_coins": "முடிந்தால் சரியாக ₹{amount} ரொக்கமாக வைத்திருங்கள், கூரியரிடம் சில்லறை இல்லாமல் இருக்கலாம். ",
  "a_hour": "நாளின் ஒரு பகுதியை மட்டுமே பதிவு செய்ய முடியும், சரியான நேரத்தை அல்ல. ",
  "a_awb": "டிராக்கிங் எண் {awb}. ",
  "a_later": "பொறுமையாகப் பாருங்கள், தெரிந்ததும் இங்கே எழுதுங்கள். ",
  "a_unwell": "இதைக் கேட்டு வருந்துகிறோம். உடம்பைப் பார்த்துக்கொள்ளுங்கள். ",
  "a_ack": "",
  "a_cash": "டெலிவரியின் போது ₹{amount} ரொக்கமாகத் தரலாம், அல்லது நாங்கள் வருவதற்கு முன் ஆன்லைன் கட்டணத்துக்கு மாற்றலாம். ",
  "a_cost": "இந்த ஆர்டரின் தொகை ₹{amount}. கூரியருக்கு இதற்கு மேல் தர வேண்டாம். ",
  "a_paid": "இந்த ஆர்டருக்கு ஆன்லைன் கட்டணத்தைத் தேர்ந்தெடுத்துள்ளீர்கள், ₹{amount}. செலுத்திய பிறகு டெலிவரியின் போது எதுவும் தர வேண்டியதில்லை. ",
  "a_call": "ஆம், வருவதற்கு முன் உங்களை அழைக்கும்படி கூரியரிடம் சொல்கிறோம். ",
  "a_home": "உங்களுக்குப் பதிலாக வேறு ஒருவர் வாங்கிக்கொள்ளலாம், உதாரணமாக வீட்டார், பக்கத்து வீட்டார் அல்லது காவலாளி. அவர் அங்கே இருக்க வேண்டும், ₹{amount} ரொக்கம் தயாராக இருக்க வேண்டும். ",
  "a_home_paid": "உங்களுக்குப் பதிலாக வேறு ஒருவர் வாங்கிக்கொள்ளலாம், உதாரணமாக வீட்டார், பக்கத்து வீட்டார் அல்லது காவலாளி. கூரியர் வரும்போது அவர் அங்கே இருக்க வேண்டும். ",
  "a_noreply": "உங்கள் பதில் வராவிட்டால் ஒரு முறை நினைவூட்டுவோம், பிறகு எங்கள் குழுவிலிருந்து ஒருவர் பார்ப்பார். ",
  "a_address": "உங்கள் தனியுரிமைக்காக, சேமித்த முகவரியை இங்கே காட்டுவதில்லை. அது தவறாக இருக்கலாம் என்றால், சரியான முகவரியை அனுப்புங்கள். ",
  "a_who": "Dellivery கூரியர் கொண்டு வருவார். ",
  "a_when": "அடுத்த 3 நாட்களுக்குள் நீங்கள் தேர்ந்தெடுக்கும் நாளில் வருகிறோம். ",
  "a_told": "மீண்டும் கேட்பதற்கு மன்னிக்கவும். ",
  "a_late": "தாமதத்துக்கும் காத்திருக்க வைத்ததற்கும் மன்னிக்கவும். உங்கள் {brand} ஆர்டர் இன்னும் உங்களிடம் வந்து சேரவில்லை: {reason}. ",
  "a_status": "உங்கள் {brand} ஆர்டர் இன்னும் உங்களிடம் வந்து சேரவில்லை: {reason}. ",
  "a_urgent": "உங்களுக்குச் சீக்கிரம் வேண்டும் என்று புரிகிறது. நாங்கள் முதலில் வரக்கூடிய நாள் {first}. ",
  "a_missed": "பரவாயில்லை, இப்படி நடப்பது உண்டு. ",
  "a_help": "உங்கள் {brand} ஆர்டரை இன்னும் டெலிவரி செய்ய முடியவில்லை: {reason}. இங்கே புதிய நாளைத் தேர்ந்தெடுக்கலாம், முகவரியைத் திருத்தலாம், பணம் செலுத்தும் முறையை மாற்றலாம், அல்லது ஆர்டரைத் திருப்பி அனுப்பலாம். ",
  "a_hello": "வணக்கம்! ",
  "a_days_booked": "வேறு நாளையும் தேர்ந்தெடுக்கலாம்: {days}."},
}
