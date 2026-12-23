"""Free TV channel lists on request (#105). Pylon still bundles no channels: this only adds the address of
one of the community iptv-org lists (github.com/iptv-org/iptv, publicly available channels) to Streams, by
country, category or language, when you ask for it. The list is fetched when you open it, like any other
online .m3u, and it is up to the channels' owners what plays."""
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QRadioButton,
                               QVBoxLayout)

BASE = "https://iptv-org.github.io/iptv"
ALL_URL = f"{BASE}/index.m3u"
PROJECT_URL = "https://github.com/iptv-org/iptv"
# iptv-org's categories (it stopped listing adult channels in 2024, and that category isn't offered here)
CATEGORIES = ("animation", "auto", "business", "classic", "comedy", "cooking", "culture", "documentary",
              "education", "entertainment", "family", "general", "interactive", "kids", "legislative", "lifestyle",
              "movies", "music", "news", "outdoor", "public", "relax", "religious", "science", "series", "shop",
              "sports", "travel", "weather")
# iptv-org's own country codes and names (its playlists page, December 2026): mostly ISO codes, but the
# United Kingdom is "uk" and "int" is international channels
COUNTRIES = (
    ("af", "Afghanistan"), ("ax", "Aland"), ("al", "Albania"), ("dz", "Algeria"), ("ad", "Andorra"),
    ("ao", "Angola"), ("ag", "Antigua and Barbuda"), ("ar", "Argentina"), ("am", "Armenia"), ("aw", "Aruba"),
    ("au", "Australia"), ("at", "Austria"), ("az", "Azerbaijan"), ("bs", "Bahamas"), ("bh", "Bahrain"),
    ("bd", "Bangladesh"), ("bb", "Barbados"), ("by", "Belarus"), ("be", "Belgium"), ("bz", "Belize"),
    ("bj", "Benin"), ("bo", "Bolivia"), ("bq", "Bonaire"), ("ba", "Bosnia and Herzegovina"), ("br", "Brazil"),
    ("vg", "British Virgin Islands"), ("bn", "Brunei"), ("bg", "Bulgaria"), ("bf", "Burkina Faso"),
    ("bi", "Burundi"), ("kh", "Cambodia"), ("cm", "Cameroon"), ("ca", "Canada"), ("cv", "Cape Verde"),
    ("td", "Chad"), ("cl", "Chile"), ("cn", "China"), ("co", "Colombia"), ("km", "Comoros"), ("cr", "Costa Rica"),
    ("hr", "Croatia"), ("cu", "Cuba"), ("cw", "Curacao"), ("cy", "Cyprus"), ("cz", "Czech Republic"),
    ("cd", "Democratic Republic of the Congo"), ("dk", "Denmark"), ("do", "Dominican Republic"), ("ec", "Ecuador"),
    ("eg", "Egypt"), ("sv", "El Salvador"), ("gq", "Equatorial Guinea"), ("er", "Eritrea"), ("ee", "Estonia"),
    ("et", "Ethiopia"), ("fo", "Faroe Islands"), ("fj", "Fiji"), ("fi", "Finland"), ("fr", "France"),
    ("gf", "French Guiana"), ("pf", "French Polynesia"), ("gm", "Gambia"), ("ge", "Georgia"), ("de", "Germany"),
    ("gh", "Ghana"), ("gr", "Greece"), ("gl", "Greenland"), ("gp", "Guadeloupe"), ("gu", "Guam"),
    ("gt", "Guatemala"), ("gg", "Guernsey"), ("gn", "Guinea"), ("gy", "Guyana"), ("ht", "Haiti"), ("hn", "Honduras"),
    ("hk", "Hong Kong"), ("hu", "Hungary"), ("is", "Iceland"), ("in", "India"), ("id", "Indonesia"), ("ir", "Iran"),
    ("iq", "Iraq"), ("ie", "Ireland"), ("il", "Israel"), ("it", "Italy"), ("ci", "Ivory Coast"), ("jm", "Jamaica"),
    ("jp", "Japan"), ("jo", "Jordan"), ("kz", "Kazakhstan"), ("ke", "Kenya"), ("xk", "Kosovo"), ("kw", "Kuwait"),
    ("kg", "Kyrgyzstan"), ("la", "Laos"), ("lv", "Latvia"), ("lb", "Lebanon"), ("ly", "Libya"),
    ("li", "Liechtenstein"), ("lt", "Lithuania"), ("lu", "Luxembourg"), ("mo", "Macao"), ("mg", "Madagascar"),
    ("mw", "Malawi"), ("my", "Malaysia"), ("mv", "Maldives"), ("ml", "Mali"), ("mt", "Malta"), ("mq", "Martinique"),
    ("mr", "Mauritania"), ("mu", "Mauritius"), ("mx", "Mexico"), ("md", "Moldova"), ("mc", "Monaco"),
    ("mn", "Mongolia"), ("me", "Montenegro"), ("ma", "Morocco"), ("mz", "Mozambique"), ("mm", "Myanmar"),
    ("na", "Namibia"), ("np", "Nepal"), ("nl", "Netherlands"), ("nc", "New Caledonia"), ("nz", "New Zealand"),
    ("ni", "Nicaragua"), ("ne", "Niger"), ("ng", "Nigeria"), ("kp", "North Korea"), ("mk", "North Macedonia"),
    ("no", "Norway"), ("om", "Oman"), ("pk", "Pakistan"), ("ps", "Palestine"), ("pa", "Panama"),
    ("pg", "Papua New Guinea"), ("py", "Paraguay"), ("pe", "Peru"), ("ph", "Philippines"), ("pl", "Poland"),
    ("pt", "Portugal"), ("pr", "Puerto Rico"), ("qa", "Qatar"), ("cg", "Republic of the Congo"), ("re", "Reunion"),
    ("ro", "Romania"), ("ru", "Russia"), ("rw", "Rwanda"), ("kn", "Saint Kitts and Nevis"), ("lc", "Saint Lucia"),
    ("vc", "Saint Vincent and the Grenadines"), ("ws", "Samoa"), ("sm", "San Marino"), ("sa", "Saudi Arabia"),
    ("sn", "Senegal"), ("rs", "Serbia"), ("sl", "Sierra Leone"), ("sg", "Singapore"), ("sx", "Sint Maarten"),
    ("sk", "Slovakia"), ("si", "Slovenia"), ("so", "Somalia"), ("za", "South Africa"), ("kr", "South Korea"),
    ("ss", "South Sudan"), ("es", "Spain"), ("lk", "Sri Lanka"), ("sd", "Sudan"), ("sr", "Suriname"),
    ("se", "Sweden"), ("ch", "Switzerland"), ("sy", "Syria"), ("tw", "Taiwan"), ("tj", "Tajikistan"),
    ("tz", "Tanzania"), ("th", "Thailand"), ("tg", "Togo"), ("tt", "Trinidad and Tobago"), ("tn", "Tunisia"),
    ("tr", "Turkiye"), ("tm", "Turkmenistan"), ("ug", "Uganda"), ("ua", "Ukraine"), ("ae", "United Arab Emirates"),
    ("uk", "United Kingdom"), ("us", "United States"), ("uy", "Uruguay"), ("uz", "Uzbekistan"),
    ("va", "Vatican City"), ("ve", "Venezuela"), ("vn", "Vietnam"), ("eh", "Western Sahara"), ("ye", "Yemen"),
    ("zw", "Zimbabwe"), ("int", "International"),
)
# languages with at least 15 channels, as iptv-org names its files (ISO 639-3)
LANGUAGES = (
    ("sqi", "Albanian"), ("ara", "Arabic"), ("asm", "Assamese"), ("bel", "Belarusian"), ("ben", "Bengali"),
    ("bul", "Bulgarian"), ("mya", "Burmese"), ("cat", "Catalan"), ("zho", "Chinese"), ("hrv", "Croatian"),
    ("ces", "Czech"), ("dan", "Danish"), ("nld", "Dutch"), ("eng", "English"), ("fin", "Finnish"), ("fra", "French"),
    ("deu", "German"), ("ell", "Greek"), ("guj", "Gujarati"), ("heb", "Hebrew"), ("hin", "Hindi"),
    ("hun", "Hungarian"), ("ind", "Indonesian"), ("ita", "Italian"), ("jpn", "Japanese"), ("kan", "Kannada"),
    ("kaz", "Kazakh"), ("khm", "Khmer"), ("kor", "Korean"), ("kur", "Kurdish"), ("lit", "Lithuanian"),
    ("mkd", "Macedonian"), ("mal", "Malayalam"), ("mar", "Marathi"), ("mon", "Mongolian"), ("nep", "Nepali"),
    ("nor", "Norwegian"), ("pan", "Panjabi"), ("pap", "Papiamento"), ("pus", "Pashto"), ("fas", "Persian"),
    ("pol", "Polish"), ("por", "Portuguese"), ("ron", "Romanian"), ("rus", "Russian"), ("srp", "Serbian"),
    ("slk", "Slovak"), ("slv", "Slovenian"), ("spa", "Spanish"), ("swa", "Swahili"), ("swe", "Swedish"),
    ("tgk", "Tajik"), ("tam", "Tamil"), ("tel", "Telugu"), ("tha", "Thai"), ("tur", "Turkish"), ("ukr", "Ukrainian"),
    ("urd", "Urdu"), ("vie", "Vietnamese"),
)


def system_country() -> str:
    """The computer's country as iptv-org writes it ("uk" for the United Kingdom)."""
    code = QLocale.territoryToCode(QLocale.system().territory()).lower()
    return {"gb": "uk"}.get(code, code)


def list_url(kind: str, key: str = "") -> str:
    """The iptv-org list for a country (two-letter code), a category or a language; kind "all" for all."""
    if kind == "all" or not key:
        return ALL_URL
    folder = {"country": "countries", "category": "categories", "language": "languages"}[kind]
    return f"{BASE}/{folder}/{key.lower()}.m3u"


def list_name(kind: str, label: str = "") -> str:
    return "Free TV: all channels" if kind == "all" or not label else f"Free TV: {label}"


class FreeChannelsDialog(QDialog):
    """Pick an iptv-org list to add to Streams."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add free TV channels")
        lay = QVBoxLayout(self)
        about = QLabel("Adds a list of free, publicly available TV channels collected by the "
                       f"<a href='{PROJECT_URL}'>iptv-org</a> community to Streams. Pylon doesn't include "
                       "these channels; the list is fetched when you open it, and some channels may be "
                       "offline or only work in their own country.")
        about.setWordWrap(True)
        about.setOpenExternalLinks(True)
        lay.addWidget(about)
        form = QFormLayout()
        self.by = {}
        self.country = QComboBox()
        self.country.setObjectName("iptv_country")
        here = system_country()
        for code, name in sorted(COUNTRIES, key=lambda x: x[1].casefold()):
            self.country.addItem(name, code)
        self.country.setCurrentIndex(max(0, self.country.findData(here)))
        self.category = QComboBox()
        self.category.setObjectName("iptv_category")
        for c in CATEGORIES:
            self.category.addItem(c.capitalize(), c)
        self.category.setCurrentIndex(max(0, self.category.findData("news")))
        self.language = QComboBox()
        self.language.setObjectName("iptv_language")
        for code, name in LANGUAGES:
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData("eng")))
        for kind, label, box in (("country", "Channels from", self.country), ("category", "Channels about", self.category),
                                 ("language", "Channels in", self.language), ("all", "All channels", None)):
            rb = QRadioButton(label)
            rb.setObjectName(f"iptv_{kind}_choice")
            self.by[kind] = rb
            if box is not None:
                box.activated.connect(lambda _i, r=rb: r.setChecked(True))
            form.addRow(rb, box if box is not None else QLabel("over 10,000; many may be offline"))
        self.by["country"].setChecked(True)
        lay.addLayout(form)
        bb = QDialogButtonBox()
        add = bb.addButton("Add to Streams", QDialogButtonBox.AcceptRole)
        add.setObjectName("Primary")
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def choice(self) -> tuple[str, str]:
        """(list address, name for Streams)."""
        kind = next((k for k, rb in self.by.items() if rb.isChecked()), "all")
        box = {"country": self.country, "category": self.category, "language": self.language}.get(kind)
        if box is None:
            return list_url("all"), list_name("all")
        return list_url(kind, box.currentData()), list_name(kind, box.currentText())
