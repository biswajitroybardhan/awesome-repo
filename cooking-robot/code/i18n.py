# ============================================
# DIY COOKING ROBOT - i18n (multi-language)
# Human-facing messages for the robot's UI,
# translated into India's major regional
# languages. English is the fallback.
#
# HOW TO ADD A LANGUAGE:
#   add "xx": {...} below with the same keys.
#   LANG_NAMES["xx"] = "Native name" for the
#   dropdown. Missing keys fall back to English.
#
# NOTE: serial protocol to the Arduino stays in
# English (TEMP/ACK/STEP...) - that is a machine
# contract. Only what humans SEE is translated.
# ============================================

FALLBACK = "en"
DEFAULT_LANG = "bn"   # Bengali household first

LANG_NAMES = {
    "en": "English",
    "hi": "हिन्दी",
    "bn": "বাংলা",
    "ta": "தமிழ்",
    "te": "తెలుగు",
    "kn": "ಕನ್ನಡ",
    "ml": "മലയാളം",
    "mr": "मराठी",
    "gu": "ગુજરાતી",
    "pa": "ਪੰਜਾਬੀ",
    "or": "ଓଡ଼ିଆ",
    "as": "অসমীয়া",
    "ur": "اردو",
}

LANGS = {
    "en": {
        "APP_TITLE": "DIY Cooking Robot",
        "STATUS_IDLE": "Idle",
        "STATUS_COOKING": "Cooking",
        "STATUS_DONE": "Done",
        "STATUS_STOPPED": "Stopped",
        "LBL_TEMPERATURE": "Temperature",
        "LBL_STEP": "Current Step",
        "LBL_RECIPE": "Recipe",
        "LBL_SELECT": "Select Recipe",
        "LBL_CHOOSE_LANG": "Language",
        "DISH_DAL": "Dal Fry",
        "DISH_RICE": "Plain Rice",
        "DISH_PANEER": "Paneer Butter Masala",
        "BTN_STOP": "STOP",
        "MSG_STARTED": "Cooking started",
        "MSG_NOT_FOUND": "Recipe not found",
    },
    "hi": {
        "APP_TITLE": "DIY कुकिंग रोबोट",
        "STATUS_IDLE": "निष्क्रिय",
        "STATUS_COOKING": "पक रहा है",
        "STATUS_DONE": "तैयार",
        "STATUS_STOPPED": "रोका गया",
        "LBL_TEMPERATURE": "तापमान",
        "LBL_STEP": "वर्तमान चरण",
        "LBL_RECIPE": "पकवान",
        "LBL_SELECT": "पकवान चुनें",
        "LBL_CHOOSE_LANG": "भाषा",
        "DISH_DAL": "दाल फ्राई",
        "DISH_RICE": "सादा चावल",
        "DISH_PANEER": "पनीर बटर मसाला",
        "BTN_STOP": "रोकें",
        "MSG_STARTED": "खाना पकना शुरू हुआ",
        "MSG_NOT_FOUND": "पकवान नहीं मिला",
    },
    "bn": {
        "APP_TITLE": "DIY রান্নার রোবট",
        "STATUS_IDLE": "অলস",
        "STATUS_COOKING": "রান্না হচ্ছে",
        "STATUS_DONE": "তৈরি",
        "STATUS_STOPPED": "থামানো হয়েছে",
        "LBL_TEMPERATURE": "তাপমাত্রা",
        "LBL_STEP": "বর্তমান ধাপ",
        "LBL_RECIPE": "রান্না",
        "LBL_SELECT": "রান্না বেছে নিন",
        "LBL_CHOOSE_LANG": "ভাষা",
        "DISH_DAL": "ডাল ফ্রাই",
        "DISH_RICE": "সাদা ভাত",
        "DISH_PANEER": "পনির বাটার মসলা",
        "BTN_STOP": "থামান",
        "MSG_STARTED": "রান্না শুরু হয়েছে",
        "MSG_NOT_FOUND": "রান্না পাওয়া যায়নি",
    },
    "ta": {
        "APP_TITLE": "DIY சமையல் ரோபோ",
        "STATUS_IDLE": "செயலற்று",
        "STATUS_COOKING": "சமைக்கிறது",
        "STATUS_DONE": "தயார்",
        "STATUS_STOPPED": "நிறுத்தப்பட்டது",
        "LBL_TEMPERATURE": "வெப்பநிலை",
        "LBL_STEP": "தற்போதைய படி",
        "LBL_RECIPE": "சமையல்",
        "LBL_SELECT": "சமையல் தேர்வு",
        "LBL_CHOOSE_LANG": "மொழி",
        "DISH_DAL": "பருப்பு ஃபிரை",
        "DISH_RICE": "வெள்ளை சோறு",
        "DISH_PANEER": "பனீர் பட்டர் மசாலா",
        "BTN_STOP": "நிறுத்து",
        "MSG_STARTED": "சமையல் தொடங்கியது",
        "MSG_NOT_FOUND": "சமையல் கிடைக்கவில்லை",
    },
    "te": {
        "APP_TITLE": "DIY కుకింగ్ రోబో",
        "STATUS_IDLE": "నిష్క్రియం",
        "STATUS_COOKING": "వంట అవుతోంది",
        "STATUS_DONE": "సిద్ధం",
        "STATUS_STOPPED": "ఆపబడింది",
        "LBL_TEMPERATURE": "ఉష్ణోగ్రత",
        "LBL_STEP": "ప్రస్తుత దశ",
        "LBL_RECIPE": "వంటకం",
        "LBL_SELECT": "వంటకం ఎంచుకోండి",
        "LBL_CHOOSE_LANG": "భాష",
        "DISH_DAL": "పప్పు ఫ్రై",
        "DISH_RICE": "సాదా అన్నం",
        "DISH_PANEER": "పనీర్ బటర్ మసాలా",
        "BTN_STOP": "ఆపు",
        "MSG_STARTED": "వంట ప్రారంభమైంది",
        "MSG_NOT_FOUND": "వంటకం కనబడలేదు",
    },
    "kn": {
        "APP_TITLE": "DIY ಅಡುಗೆ ರೋಬೋಟ್",
        "STATUS_IDLE": "ನಿಷ್ಕ್ರಿಯ",
        "STATUS_COOKING": "ಅಡುಗೆಯಾಗುತ್ತಿದೆ",
        "STATUS_DONE": "ಸಿದ್ಧ",
        "STATUS_STOPPED": "ನಿಲ್ಲಿಸಲಾಗಿದೆ",
        "LBL_TEMPERATURE": "ತಾಪಮಾನ",
        "LBL_STEP": "ಪ್ರಸ್ತುತ ಹಂತ",
        "LBL_RECIPE": "ಅಡುಗೆ",
        "LBL_SELECT": "ಅಡುಗೆ ಆಯ್ಕೆಮಾಡಿ",
        "LBL_CHOOSE_LANG": "ಭಾಷೆ",
        "DISH_DAL": "ಪಪ್ಪು ಫ್ರೈ",
        "DISH_RICE": "ಸಾದಾ ಅನ್ನ",
        "DISH_PANEER": "ಪನೀರ್ ಬಟರ್ ಮಸಾಲಾ",
        "BTN_STOP": "ನಿಲ್ಲಿಸು",
        "MSG_STARTED": "ಅಡುಗೆ ಪ್ರಾರಂಭವಾಗಿದೆ",
        "MSG_NOT_FOUND": "ಅಡುಗೆ ಸಿಗಲಿಲ್ಲ",
    },
    "ml": {
        "APP_TITLE": "DIY പാചക റോബോട്ട്",
        "STATUS_IDLE": "നിഷ്ക്രിയം",
        "STATUS_COOKING": "പാചകം ചെയ്യുന്നു",
        "STATUS_DONE": "തയ്യാറായി",
        "STATUS_STOPPED": "നിർത്തി",
        "LBL_TEMPERATURE": "താപനില",
        "LBL_STEP": "നിലവിലെ ഘട്ടം",
        "LBL_RECIPE": "വിഭവം",
        "LBL_SELECT": "വിഭവം തിരഞ്ഞെടുക്കുക",
        "LBL_CHOOSE_LANG": "ഭാഷ",
        "DISH_DAL": "പരിപ്പ് ഫ്രൈ",
        "DISH_RICE": "വെള്ള ചോറ്",
        "DISH_PANEER": "പനീർ ബട്ടർ മസാല",
        "BTN_STOP": "നിർത്തുക",
        "MSG_STARTED": "പാചകം തുടങ്ങി",
        "MSG_NOT_FOUND": "വിഭവം കണ്ടെത്തിയില്ല",
    },
    "mr": {
        "APP_TITLE": "DIY स्वयंपाक रोबोट",
        "STATUS_IDLE": "निष्क्रिय",
        "STATUS_COOKING": "स्वयंपाक करत आहे",
        "STATUS_DONE": "तयार",
        "STATUS_STOPPED": "थांबवले",
        "LBL_TEMPERATURE": "तापमान",
        "LBL_STEP": "सध्याची पायरी",
        "LBL_RECIPE": "पदार्थ",
        "LBL_SELECT": "पदार्थ निवडा",
        "LBL_CHOOSE_LANG": "भाषा",
        "DISH_DAL": "डाळ फ्राय",
        "DISH_RICE": "साधा भात",
        "DISH_PANEER": "पनीर बटर मसाला",
        "BTN_STOP": "थांबा",
        "MSG_STARTED": "स्वयंपाक सुरू झाला",
        "MSG_NOT_FOUND": "पदार्थ सापडला नाही",
    },
    "gu": {
        "APP_TITLE": "DIY રસોઈ રોબોટ",
        "STATUS_IDLE": "નિષ્ક્રિય",
        "STATUS_COOKING": "રાંધી રહ્યું છે",
        "STATUS_DONE": "તૈયાર",
        "STATUS_STOPPED": "અટકાવવામાં આવ્યું",
        "LBL_TEMPERATURE": "તાપમાન",
        "LBL_STEP": "હાલનું પગલું",
        "LBL_RECIPE": "વાનગી",
        "LBL_SELECT": "વાનગી પસંદ કરો",
        "LBL_CHOOSE_LANG": "ભાષા",
        "DISH_DAL": "દાળ ફ્રાય",
        "DISH_RICE": "સાદો ભાત",
        "DISH_PANEER": "પનીર બટર મસાલા",
        "BTN_STOP": "બંધ કરો",
        "MSG_STARTED": "રસોઈ શરૂ થઈ",
        "MSG_NOT_FOUND": "વાનગી મળી નથી",
    },
    "pa": {
        "APP_TITLE": "DIY ਖਾਣਾ ਪਕਾਉਣ ਵਾਲਾ ਰੋਬੋਟ",
        "STATUS_IDLE": "ਨਿਸ਼ਕਿਰਿਆ",
        "STATUS_COOKING": "ਪਕ ਰਿਹਾ ਹੈ",
        "STATUS_DONE": "ਤਿਆਰ",
        "STATUS_STOPPED": "ਰੋਕਿਆ ਗਿਆ",
        "LBL_TEMPERATURE": "ਤਾਪਮਾਨ",
        "LBL_STEP": "ਮੌਜੂਦਾ ਕਦਮ",
        "LBL_RECIPE": "ਪਕਵਾਨ",
        "LBL_SELECT": "ਪਕਵਾਨ ਚੁਣੋ",
        "LBL_CHOOSE_LANG": "ਭਾਸ਼ਾ",
        "DISH_DAL": "ਦਾਲ ਫਰਾਈ",
        "DISH_RICE": "ਸਾਦੇ ਚੌਲ",
        "DISH_PANEER": "ਪਨੀਰ ਬਟਰ ਮਸਾਲਾ",
        "BTN_STOP": "ਰੋਕੋ",
        "MSG_STARTED": "ਪਕਾਉਣਾ ਸ਼ੁਰੂ ਹੋਇਆ",
        "MSG_NOT_FOUND": "ਪਕਵਾਨ ਨਹੀਂ ਮਿਲਿਆ",
    },
    "or": {
        "APP_TITLE": "DIY ରାନ୍ଧଣା ରୋବଟ",
        "STATUS_IDLE": "ନିଷ୍କ୍ରିୟ",
        "STATUS_COOKING": "ରନ୍ଧା ହେଉଛି",
        "STATUS_DONE": "ପ୍ରସ୍ତୁତ",
        "STATUS_STOPPED": "ଅଟକାଯାଇଛି",
        "LBL_TEMPERATURE": "ତାପମାତ୍ରା",
        "LBL_STEP": "ବର୍ତ୍ତମାନ ପଦକ୍ଷେପ",
        "LBL_RECIPE": "ବ୍ୟଞ୍ଜନ",
        "LBL_SELECT": "ବ୍ୟଞ୍ଜନ ଚୟନ କରନ୍ତୁ",
        "LBL_CHOOSE_LANG": "ଭାଷା",
        "DISH_DAL": "ଡାଲି ଫ୍ରାଏ",
        "DISH_RICE": "ସାଧା ଭାତ",
        "DISH_PANEER": "ପନିର ବଟର ମସଲା",
        "BTN_STOP": "ଅଟକାନ୍ତୁ",
        "MSG_STARTED": "ରାନ୍ଧଣା ଆରମ୍ଭ ହେଲା",
        "MSG_NOT_FOUND": "ବ୍ୟଞ୍ଜନ ମିଳିଲା ନାହିଁ",
    },
    "as": {
        "APP_TITLE": "DIY ৰন্ধন ৰবট",
        "STATUS_IDLE": "নিষ্ক্রিয়",
        "STATUS_COOKING": "ৰান্ধি আছে",
        "STATUS_DONE": "তৈয়াৰ",
        "STATUS_STOPPED": "বন্ধ কৰা হৈছে",
        "LBL_TEMPERATURE": "তাপমাত্ৰা",
        "LBL_STEP": "বৰ্তমান পদক্ষেপ",
        "LBL_RECIPE": "ব্যঞ্জন",
        "LBL_SELECT": "ব্যঞ্জন বাছনি কৰক",
        "LBL_CHOOSE_LANG": "ভাষা",
        "DISH_DAL": "ডাল ফ্ৰাই",
        "DISH_RICE": "সঁপা ভাত",
        "DISH_PANEER": "পনিৰ বটাৰ মছলা",
        "BTN_STOP": "বন্ধ কৰক",
        "MSG_STARTED": "ৰান্ধনি আৰম্ভ হ’ল",
        "MSG_NOT_FOUND": "ব্যঞ্জন পোৱা নগ’ল",
    },
    "ur": {
        "APP_TITLE": "DIY کھانا پکانے والا روبوٹ",
        "STATUS_IDLE": "غیر فعال",
        "STATUS_COOKING": "پک رہا ہے",
        "STATUS_DONE": "تیار",
        "STATUS_STOPPED": "روک دیا گیا",
        "LBL_TEMPERATURE": "درجہ حرارت",
        "LBL_STEP": "موجودہ مرحلہ",
        "LBL_RECIPE": "پکوان",
        "LBL_SELECT": "پکوان منتخب کریں",
        "LBL_CHOOSE_LANG": "زبان",
        "DISH_DAL": "دال فرائی",
        "DISH_RICE": "سادہ چاول",
        "DISH_PANEER": "پنیر بٹر مسالہ",
        "BTN_STOP": "روکیں",
        "MSG_STARTED": "کھانا پکانا شروع ہو گیا",
        "MSG_NOT_FOUND": "پکوان نہیں ملا",
    },
}


STATUS_LABELS = {
    "en": "Status", "hi": "स्थिति", "bn": "অবস্থা", "ta": "நிலை",
    "te": "పరిస్థితి", "kn": "ಸ್ಥಿತಿ", "ml": "നില", "mr": "स्थिती",
    "gu": "સ્થિતિ", "pa": "ਸਥਿਤੀ", "or": "ଅବସ୍ଥା", "as": "অৱস্থা",
    "ur": "حالت",
}


def status_word(lang):
    return STATUS_LABELS.get(lang, STATUS_LABELS[FALLBACK])


def tr(lang, key, **fmt):
    """Translate key into the requested language (English fallback)."""
    get = LANGS.get
    text = (get(lang) or {}).get(key) or get(FALLBACK).get(key) or key
    if fmt:
        for k, v in fmt.items():
            text = text.replace("{" + k + "}", str(v))
    return text


def labels(lang):
    """All labels for one language, for the web UI to render on load."""
    base = dict(LANGS[FALLBACK])
    base.update(LANGS.get(lang) or {})
    return base