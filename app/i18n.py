"""What the agent says in English, Hindi and Kannada (greeting, and the simulated model's replies)."""
import datetime as dt

NAMES = {"en": "English", "hi": "Hindi", "kn": "Kannada"}

STRINGS = {
    "en": {
        "welcome": "Hello! This is Maya from Sunrise Clinic. How can I help you today?",
        "which_day": "Sure. Which day would you like?",
        "intro": "I'm Maya from Sunrise Clinic. I can move your appointment. Which day works for you?",
        "check": "Just to check, do you mean tomorrow when you say {phrase}?",
        "shall": "That is {date} at 4 PM. Shall I book it?",
        "done": "Done. You are booked for {date} at 4 PM.",
    },
    "hi": {
        "welcome": "नमस्ते! मैं सनराइज़ क्लिनिक से माया बोल रही हूँ। मैं आपकी क्या मदद कर सकती हूँ?",
        "which_day": "ज़रूर। आप किस दिन आना चाहेंगे?",
        "intro": "मैं सनराइज़ क्लिनिक से माया हूँ। मैं आपकी अपॉइंटमेंट का दिन बदल सकती हूँ। आपको कौन सा दिन ठीक रहेगा?",
        "check": "बस पक्का कर लूँ, {phrase} से आपका मतलब आने वाले कल से है?",
        "shall": "वह {date} को शाम 4 बजे है। क्या मैं बुक कर दूँ?",
        "done": "हो गया। आपकी अपॉइंटमेंट {date} को शाम 4 बजे बुक हो गई है।",
    },
    "kn": {
        "welcome": "ನಮಸ್ಕಾರ! ನಾನು ಸನ್‌ರೈಸ್ ಕ್ಲಿನಿಕ್‌ನ ಮಾಯಾ. ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?",
        "which_day": "ಖಂಡಿತ. ನಿಮಗೆ ಯಾವ ದಿನ ಬೇಕು?",
        "intro": "ನಾನು ಸನ್‌ರೈಸ್ ಕ್ಲಿನಿಕ್‌ನ ಮಾಯಾ. ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದಿನವನ್ನು ಬದಲಾಯಿಸಲು ನಾನು ಸಹಾಯ ಮಾಡಬಲ್ಲೆ. ನಿಮಗೆ ಯಾವ ದಿನ ಸರಿ?",
        "check": "ಖಚಿತಪಡಿಸಿಕೊಳ್ಳಲು, {phrase} ಎಂದರೆ ನಾಳೆ ಎಂದೇ?",
        "shall": "ಅದು {date} ಸಂಜೆ 4 ಗಂಟೆಗೆ. ಬುಕ್ ಮಾಡಲೇ?",
        "done": "ಆಯಿತು. ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ {date} ಸಂಜೆ 4 ಗಂಟೆಗೆ ಬುಕ್ ಆಗಿದೆ.",
    },
}

# Auto mode does not know the caller's language yet, so the greeting says it in both. One line per language.
AUTO_WELCOME = STRINGS["en"]["welcome"] + "\n" + "नमस्ते! मैं आपकी क्या मदद कर सकती हूँ?"

AUTO_WELCOME_3 = AUTO_WELCOME + "\n" + "ನಮಸ್ಕಾರ! ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?"

WEEKDAY = {
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "kn": ["ಸೋಮವಾರ", "ಮಂಗಳವಾರ", "ಬುಧವಾರ", "ಗುರುವಾರ", "ಶುಕ್ರವಾರ", "ಶನಿವಾರ", "ಭಾನುವಾರ"],
}
MONTH = {
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "kn": ["ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್", "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್"],
}


def code(lang):
    """'hi-IN' -> 'hi'. Anything unknown is English."""
    c = (lang or "en").lower()[:2]
    return c if c in STRINGS else "en"


def say(lang, key, **kw):
    return STRINGS[code(lang)][key].format(**kw)


def pretty_date(d: dt.date, lang):
    c = code(lang)
    if c == "en":
        return d.strftime("%A, %d %B").replace(" 0", " ")
    return f"{WEEKDAY[c][d.weekday()]}, {d.day} {MONTH[c][d.month - 1]}"
