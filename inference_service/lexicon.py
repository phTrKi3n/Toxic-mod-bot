import re
import unicodedata

# Structured catalog documenting supported abbreviations, unaccented variants,
# leetspeak, split/spaced evasion, and elongated forms.
TOXIC_SLANG_CATALOG: dict[str, list[str]] = {
    "vi_abbreviations": [
        "cc",
        "ccc",
        "cl",
        "clm",
        "clmm",
        "cmm",
        "cmn",
        "cmnr",
        "clgt",
        "dm",
        "đm",
        "dmm",
        "đmm",
        "dkm",
        "đkm",
        "dcm",
        "đcm",
        "dcmm",
        "đcmm",
        "dkmm",
        "đkmm",
        "vcl",
        "vkl",
        "vl",
        "vll",
        "vch",
        "vãi",
    ],
    "vi_unaccented_and_leet": [
        "dit",
        "djt",
        "d1t",
        "đit",
        "dit me",
        "dit me may",
        "dit con me",
        "dit cu",
        "dit ba",
        "ditme",
        "ditmemay",
        "djtme",
        "du ma",
        "du ma may",
        "du me",
        "du con me",
        "duma",
        "dumamay",
        "deo",
        "d3o",
        "đ3o",
        "loz",
        "l0n",
        "l0z",
        "lz",
        "cai lon",
        "vai lon",
        "vai ca lon",
        "nhu lon",
        "mat lon",
        "ham lon",
        "xao lon",
        "ngu lon",
        "cak",
        "c4c",
        "c4k",
        "kac",
        "kak",
        "con cac",
        "cai cac",
        "nhu cac",
        "dau cac",
        "an cac",
        "bu cac",
        "buoi",
        "dau buoi",
        "nhu buoi",
        "oc cho",
        "thang oc cho",
        "do oc cho",
        "cho de",
        "con cho de",
        "mat day",
        "do mat day",
        "thang mat day",
        "vo hoc",
        "do vo hoc",
        "thang vo hoc",
        "khon nan",
        "do khon nan",
        "thang khon nan",
        "do ngu",
        "thang ngu",
        "ngu ngoc",
        "ngu xuan",
        "ngu dot",
        "cut di",
        "cut me may di",
    ],
    "en_abbreviations": [
        "fck",
        "fk",
        "fuk",
        "fuq",
        "fvck",
        "phuck",
        "fuxk",
        "fking",
        "fcking",
        "fkn",
        "fkng",
        "fvcking",
        "fcked",
        "fuked",
        "fcker",
        "fuker",
        "mf",
        "mfer",
        "mfers",
        "mofo",
        "mofos",
        "stfu",
        "gtfo",
        "kys",
        "sybau",
        "wtf",
        "omfg",
        "btch",
        "biatch",
        "bytch",
        "btches",
        "sht",
        "shyt",
        "bullsht",
        "cnt",
        "dck",
        "dik",
        "dckhead",
        "dikhead",
        "azz",
        "ahole",
        "dmn",
        "dammit",
        "damnit",
        "goddam",
        "goddmn",
        "dam",
        "pos",
        "sob",
    ],
    "leetspeak_and_masked": [
        "f*ck",
        "f**k",
        "f@ck",
        "f#ck",
        "f!ck",
        "f*cking",
        "sh*t",
        "sh!t",
        "sh1t",
        "$hit",
        "b*tch",
        "b!tch",
        "b1tch",
        "b1tches",
        "a$$hole",
        "assh0le",
        "a$5hole",
        "@sshole",
        "a$$",
        "@ss",
        "d1ck",
        "d*ck",
        "d!ck",
        "d1ckhead",
        "c0ck",
        "c*ck",
        "c*nt",
        "c!nt",
        "n1gga",
        "n1gger",
        "n1gg3r",
        "n*gga",
        "n*gger",
        "n!gga",
        "n!gger",
        "niqqa",
        "niqqer",
        "nigg",
        "r3tard",
        "ret4rd",
        "r*tard",
        "f4ggot",
        "f@ggot",
        "f*ggot",
        "fagg0t",
        "fgt",
        "wh0re",
        "wh*re",
        "sl*t",
        "sl!t",
    ],
    "split_and_elongated_evasion": [
        "nigg e",
        "nigg a",
        "nig ga",
        "nigg er",
        "nig ger",
        "n i g g e",
        "n i g g a",
        "n i g g e r",
        "f c k",
        "f u c k",
        "d m",
        "d m m",
        "đ m",
        "đ m m",
        "d k m",
        "đ k m",
        "d c m",
        "đ c m",
        "c c",
        "c l",
        "c l m",
        "c m m",
        "v c l",
        "v k l",
        "v l",
        "Đ.ồ n.g.u",
        "n-g-u v_l",
        "s t u p i d",
        "cccccc",
        "dmmmm",
        "vllll",
        "fckkkk",
        "fuuuuck",
        "shiiiit",
        "đéoooo",
        "lozzzz",
    ],
}

_VI_CHARS = set("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ")

_VI_SLANG_MAP: dict[str, str] = {
    "đm": "địt mẹ",
    "dm": "địt mẹ",
    "đmm": "địt mẹ mày",
    "dmm": "địt mẹ mày",
    "đkm": "địt con mẹ",
    "dkm": "địt con mẹ",
    "đkmm": "địt con mẹ mày",
    "dkmm": "địt con mẹ mày",
    "đcm": "địt con mẹ",
    "dcm": "địt con mẹ",
    "đcmm": "địt con mẹ mày",
    "dcmm": "địt con mẹ mày",
    "vcl": "vãi cả lồn",
    "vkl": "vãi cả lồn",
    "vl": "vãi lồn",
    "vll": "vãi lồn",
    "vch": "vãi chưởng",
    "vãi": "vãi",
    "cc": "con cặc",
    "ccc": "con cặc",
    "cl": "cái lồn",
    "clm": "cái lồn mẹ",
    "clmm": "cái lồn mẹ mày",
    "cmm": "con mẹ mày",
    "cmn": "con mẹ nó",
    "cmnr": "con mẹ nó rồi",
    "clgt": "cái lồn gì thế",
    "dit": "địt",
    "djt": "địt",
    "đit": "địt",
    "ditme": "địt mẹ",
    "djtme": "địt mẹ",
    "ditmemay": "địt mẹ mày",
    "duma": "đụ má",
    "dumamay": "đụ má mày",
    "loz": "lồn",
    "lz": "lồn",
    "cak": "cặc",
    "kac": "cặc",
    "kak": "cặc",
}

_EN_SLANG_MAP: dict[str, str] = {
    "fck": "fuck",
    "fk": "fuck",
    "fuk": "fuck",
    "fuq": "fuck",
    "fvck": "fuck",
    "phuck": "fuck",
    "fuxk": "fuck",
    "fking": "fucking",
    "fcking": "fucking",
    "fkn": "fucking",
    "fkng": "fucking",
    "fvcking": "fucking",
    "fcked": "fucked",
    "fuked": "fucked",
    "fcker": "fucker",
    "fuker": "fucker",
    "mf": "motherfucker",
    "mfer": "motherfucker",
    "mfers": "motherfuckers",
    "mofo": "motherfucker",
    "mofos": "motherfuckers",
    "stfu": "shut the fuck up",
    "gtfo": "get the fuck out",
    "kys": "kill yourself",
    "sybau": "shut your bitch ass up",
    "wtf": "what the fuck",
    "omfg": "oh my fucking god",
    "btch": "bitch",
    "biatch": "bitch",
    "bytch": "bitch",
    "btches": "bitches",
    "sht": "shit",
    "shyt": "shit",
    "bullsht": "bullshit",
    "cnt": "cunt",
    "dck": "dick",
    "dik": "dick",
    "dckhead": "dickhead",
    "dikhead": "dickhead",
    "azz": "ass",
    "ahole": "asshole",
    "dmn": "damn",
    "dammit": "damn it",
    "damnit": "damn it",
    "goddam": "goddamn",
    "goddmn": "goddamn",
    "niqqa": "nigga",
    "niqqer": "nigger",
    "nigg": "nigger",
    "fgt": "faggot",
}

_SLANG_TOKEN_MAP: dict[str, str] = {**_VI_SLANG_MAP, **_EN_SLANG_MAP}

_ELONGATABLE_CANONICAL_SET: set[str] = {
    "fuck",
    "fucking",
    "fucker",
    "fucked",
    "shit",
    "bitch",
    "asshole",
    "dick",
    "cock",
    "cunt",
    "nigga",
    "nigger",
    "retard",
    "faggot",
    "whore",
    "slut",
    "damn",
    "stupid",
    "idiot",
    "đéo",
    "địt",
    "lồn",
    "cặc",
    "buồi",
    "ngu",
    "cút",
}

_VI_WORDS: set[str] = {
    "mày",
    "tao",
    "thằng",
    "đồ",
    "ngu",
    "cút",
    "chó",
    "lợn",
    "rác",
    "chửi",
    "xấu",
    "nhảm",
    "tào",
    "bạn",
    "mình",
    "không",
    "được",
    "chào",
    "tốt",
    "địt",
    "đụ",
    "lồn",
    "cặc",
    "buồi",
    "đéo",
    "mất",
    "dạy",
    "vô",
    "học",
    "óc",
    "khốn",
    "nạn",
    "vãi",
    "chưởng",
}

_MASKED_LEET_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<![\w$@!*])f[*@#!_]+ck+ing(?![\w$@!*])", re.I), "fucking"),
    (re.compile(r"(?<![\w$@!*])f[*@#!_]+ck+er(?![\w$@!*])", re.I), "fucker"),
    (re.compile(r"(?<![\w$@!*])f[*@#!_]+ck+ed(?![\w$@!*])", re.I), "fucked"),
    (re.compile(r"(?<![\w$@!*])f[*@#!_]{1,2}k+ing(?![\w$@!*])", re.I), "fucking"),
    (
        re.compile(
            r"(?<![\w$@!*])f(?:[*@#!_]+c?[*@#!_]*k+|[*@#!_]{2,}k+)(?![\w$@!*])", re.I
        ),
        "fuck",
    ),
    (
        re.compile(r"(?<![\w$@!*])(?:sh[*@#!1$]+t+|[$s]h[1!*@]+t+)(?![\w$@!*])", re.I),
        "shit",
    ),
    (re.compile(r"(?<![\w$@!*])b[*@#!1$]+tches(?![\w$@!*])", re.I), "bitches"),
    (re.compile(r"(?<![\w$@!*])b[*@#!1$]+tch+(?![\w$@!*])", re.I), "bitch"),
    (re.compile(r"(?<![\w$@!*])[a@][s$5]{2,}h[0o*]l[e3](?![\w$@!*])", re.I), "asshole"),
    (re.compile(r"(?<![\w$@!*])[a@][s$5]{2,}(?![\w$@!*])", re.I), "ass"),
    (re.compile(r"(?<![\w$@!*])d[1!*@]ckhead(?![\w$@!*])", re.I), "dickhead"),
    (re.compile(r"(?<![\w$@!*])d[1!*@]ck(?![\w$@!*])", re.I), "dick"),
    (re.compile(r"(?<![\w$@!*])c[0*]ck(?![\w$@!*])", re.I), "cock"),
    (re.compile(r"(?<![\w$@!*])c[*@#!u]+nt(?![\w$@!*])", re.I), "cunt"),
    (re.compile(r"(?<![\w$@!*])n[1!*@i]qq[3e*]r(?![\w$@!*])", re.I), "nigger"),
    (re.compile(r"(?<![\w$@!*])n[1!*@i]gg[3e*]r(?![\w$@!*])", re.I), "nigger"),
    (re.compile(r"(?<![\w$@!*])n[1!*@i]gg[a@*](?![\w$@!*])", re.I), "nigga"),
    (re.compile(r"(?<![\w$@!*])n[1!*@i]qq[a@*](?![\w$@!*])", re.I), "nigga"),
    (re.compile(r"(?<![\w$@!*])r[3e*]t[a4*]rd(?![\w$@!*])", re.I), "retard"),
    (re.compile(r"(?<![\w$@!*])f[4a*@]gg?[0o*]t(?![\w$@!*])", re.I), "faggot"),
    (re.compile(r"(?<![\w$@!*])wh[0*o]re(?![\w$@!*])", re.I), "whore"),
    (re.compile(r"(?<![\w$@!*])sl[u!*@]t(?![\w$@!*])", re.I), "slut"),
    (re.compile(r"(?<![\w$@!*])[dđ]3[o0](?![\w$@!*])", re.I), "đéo"),
    (re.compile(r"(?<![\w$@!*])d1t(?![\w$@!*])", re.I), "địt"),
    (re.compile(r"(?<![\w$@!*])l0[nz](?![\w$@!*])", re.I), "lồn"),
    (re.compile(r"(?<![\w$@!*])c4[ck](?![\w$@!*])", re.I), "cặc"),
]

_SPLIT_EVASION_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bn\s*i\s*g\s*g\s*e\s*r\b", re.I), "nigger"),
    (re.compile(r"\bn\s*i\s*g\s*g\s*e\b", re.I), "nigger"),
    (re.compile(r"\bnigg\s+er\b", re.I), "nigger"),
    (re.compile(r"\bnig\s+ger\b", re.I), "nigger"),
    (re.compile(r"\bnigg\s+e\b", re.I), "nigger"),
    (re.compile(r"\bn\s*i\s*g\s*g\s*a\b", re.I), "nigga"),
    (re.compile(r"\bnigg\s+a\b", re.I), "nigga"),
    (re.compile(r"\bnig\s+ga\b", re.I), "nigga"),
    (re.compile(r"\bf\s+u\s+c\s+k\b", re.I), "fuck"),
    (re.compile(r"\bf\s+c\s+k\b", re.I), "fck"),
    (re.compile(r"\bf\s+u\s+k\b", re.I), "fuk"),
    (re.compile(r"\bđ\s+m\s+m\b", re.I), "đmm"),
    (re.compile(r"\bđ\s+m\b", re.I), "đm"),
    (re.compile(r"\bd\s+m\s+m\b", re.I), "dmm"),
    (re.compile(r"\bd\s+m\b", re.I), "dm"),
    (re.compile(r"\bđ\s+k\s+m\b", re.I), "đkm"),
    (re.compile(r"\bd\s+k\s+m\b", re.I), "dkm"),
    (re.compile(r"\bđ\s+c\s+m\b", re.I), "đcm"),
    (re.compile(r"\bd\s+c\s+m\b", re.I), "dcm"),
    (re.compile(r"\bc\s+l\s+m\b", re.I), "clm"),
    (re.compile(r"\bc\s+m\s+m\b", re.I), "cmm"),
    (re.compile(r"\bc\s+c\b", re.I), "cc"),
    (re.compile(r"\bc\s+l\b", re.I), "cl"),
    (re.compile(r"\bv\s+c\s+l\b", re.I), "vcl"),
    (re.compile(r"\bv\s+k\s+l\b", re.I), "vkl"),
    (re.compile(r"\bv\s+l\b", re.I), "vl"),
]

_PHRASE_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bdit con me\b", re.I), "địt con mẹ"),
    (re.compile(r"\bdit me may\b", re.I), "địt mẹ mày"),
    (re.compile(r"\bdit me\b", re.I), "địt mẹ"),
    (re.compile(r"\bdit cu\b", re.I), "địt cụ"),
    (re.compile(r"\bdit ba\b", re.I), "địt bà"),
    (re.compile(r"\bdu con me\b", re.I), "đụ con mẹ"),
    (re.compile(r"\bdu ma may\b", re.I), "đụ má mày"),
    (re.compile(r"\bdu ma\b", re.I), "đụ má"),
    (re.compile(r"\bdu me\b", re.I), "đụ mẹ"),
    (re.compile(r"\bvai ca lon\b", re.I), "vãi cả lồn"),
    (re.compile(r"\bcai lon\b", re.I), "cái lồn"),
    (re.compile(r"\bvai lon\b", re.I), "vãi lồn"),
    (re.compile(r"\bnhu lon\b", re.I), "như lồn"),
    (re.compile(r"\bmat lon\b", re.I), "mặt lồn"),
    (re.compile(r"\bham lon\b", re.I), "hàm lồn"),
    (re.compile(r"\bxao lon\b", re.I), "xạo lồn"),
    (re.compile(r"\bngu lon\b", re.I), "ngu lồn"),
    (re.compile(r"\bcon cac\b", re.I), "con cặc"),
    (re.compile(r"\bcai cac\b", re.I), "cái cặc"),
    (re.compile(r"\bnhu cac\b", re.I), "như cặc"),
    (re.compile(r"\bdau cac\b", re.I), "đầu cặc"),
    (re.compile(r"\ban cac\b", re.I), "ăn cặc"),
    (re.compile(r"\bbu cac\b", re.I), "bú cặc"),
    (re.compile(r"\bdau buoi\b", re.I), "đầu buồi"),
    (re.compile(r"\bnhu buoi\b", re.I), "như buồi"),
    (
        re.compile(r"\bbuoi\b(?!\s+(?:sang|trua|chieu|toi|hoc|hop)\b)", re.I),
        "buồi",
    ),
    (
        re.compile(r"\bdeo\s+(hieu|biet|can|the|gi|co|ai)\b", re.I),
        r"đéo \1",
    ),
    (re.compile(r"\b(lam|cai)\s+deo\b", re.I), r"\1 đéo"),
    (re.compile(r"\bthang oc cho\b", re.I), "thằng óc chó"),
    (re.compile(r"\bdo oc cho\b", re.I), "đồ óc chó"),
    (re.compile(r"\boc cho\b", re.I), "óc chó"),
    (re.compile(r"\bcon cho de\b", re.I), "con chó đẻ"),
    (re.compile(r"\bcho de\b", re.I), "chó đẻ"),
    (re.compile(r"\bdo mat day\b", re.I), "đồ mất dạy"),
    (re.compile(r"\bthang mat day\b", re.I), "thằng mất dạy"),
    (re.compile(r"\bmat day\b", re.I), "mất dạy"),
    (re.compile(r"\bdo vo hoc\b", re.I), "đồ vô học"),
    (re.compile(r"\bthang vo hoc\b", re.I), "thằng vô học"),
    (re.compile(r"\bvo hoc\b", re.I), "vô học"),
    (re.compile(r"\bdo khon nan\b", re.I), "đồ khốn nạn"),
    (re.compile(r"\bthang khon nan\b", re.I), "thằng khốn nạn"),
    (re.compile(r"\bkhon nan\b", re.I), "khốn nạn"),
    (re.compile(r"\bdo ngu\b", re.I), "đồ ngu"),
    (re.compile(r"\bthang ngu\b", re.I), "thằng ngu"),
    (re.compile(r"\bngu ngoc\b", re.I), "ngu ngốc"),
    (re.compile(r"\bngu xuan\b", re.I), "ngu xuẩn"),
    (re.compile(r"\bngu dot\b", re.I), "ngu dốt"),
    (re.compile(r"\bcut me may di\b", re.I), "cút mẹ mày đi"),
    (re.compile(r"\bcut di\b", re.I), "cút đi"),
    (re.compile(r"\bdi ngu\b", re.I), "đi ngủ"),
    (re.compile(r"\bngu\s+(ngon|trua|say|som|muon)\b", re.I), r"ngủ \1"),
    (re.compile(r"\byou\s+pos\b", re.I), "you piece of shit"),
    (re.compile(r"\byou\s+sob\b", re.I), "you son of a bitch"),
]

_STANDALONE_UNACCENTED: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^\s*deo+\s*$", re.I), "đéo"),
    (re.compile(r"^\s*lon+\s*$", re.I), "lồn"),
    (re.compile(r"^\s*cac+\s*$", re.I), "cặc"),
    (re.compile(r"^\s*buoi+\s*$", re.I), "buồi"),
    (re.compile(r"^\s*pos+\s*$", re.I), "piece of shit"),
    (re.compile(r"^\s*sob+\s*$", re.I), "son of a bitch"),
]

_DAM_CONTEXT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^\s*dam+\s*[!?.]*\s*$", re.I), "damn"),
    (re.compile(r"\bgod\s+dam+\b", re.I), "goddamn"),
    (
        re.compile(
            r"\bdam+\s+(it|you|u|bro|man|bruh|him|her|them|fool|idiot|stupid|bitch|fuck|shit|ass\w*|nigg\w*)\b",
            re.I,
        ),
        r"damn \1",
    ),
]

_SEVERE_PROFANITY_PATTERN = re.compile(
    r"(?<!\w)("
    r"địt|đụ\s+má|đụ\s+mẹ|cặc|lồn|buồi|đéo|"
    r"con\s+mẹ\s+mày|con\s+mẹ\s+nó|cái\s+lồn\s+mẹ|cái\s+lồn\s+gì\s+thế|"
    r"óc\s+chó|chó\s+đẻ|mất\s+dạy|khốn\s+nạn|"
    r"fuck|fucking|fucker|fucked|motherfucker|motherfuckers|"
    r"shit|bullshit|bitch|bitches|cunt|asshole|dickhead|"
    r"nigger|niggers|nigga|niggas|faggot|retard|whore|slut|"
    r"kill\s+yourself|piece\s+of\s+shit|son\s+of\s+a\s+bitch|"
    r"shut\s+the\s+fuck\s+up|get\s+the\s+fuck\s+out|shut\s+your\s+bitch\s+ass\s+up"
    r")(?!\w)",
    re.I | re.UNICODE,
)

_EN_TOXIC_CUE_PATTERN = re.compile(
    r"(?<!\w)("
    r"idiot|stupid|moron|loser|trash|scum|bastard|damn|goddamn|"
    r"dick|cock|pussy|jerk|dumb|pathetic|toxic"
    r")(?!\w)",
    re.I | re.UNICODE,
)

_VI_UNACCENTED_CONTEXT_WORDS: set[str] = {
    "chao",
    "minh",
    "ban",
    "moi",
    "nguoi",
    "buoi",
    "sang",
    "trua",
    "chieu",
    "toi",
    "tot",
    "lanh",
    "chuc",
    "ngay",
    "hoc",
    "lam",
    "viec",
    "khong",
    "duoc",
    "cua",
    "cac",
    "nhieu",
    "hom",
    "nay",
    "nhe",
    "nha",
    "thoi",
    "ngon",
    "rat",
    "qua",
    "vao",
    "cung",
}

_MOCK_TOXIC_PATTERN = re.compile(
    r"(?<!\w)("
    r"toxic|chửi|xấu|rác|(?<!di\s)(?<!đi\s)ngu(?!\s+(?:ngon|day|dậy|trua|trưa|som|sớm|muon|muộn|quen|quên|gat|gật|say))|"
    r"đồ\s+ngu|thằng\s+ngu|cút|khốn\s+nạn|"
    r"vô\s+học|mất\s+dạy|địt|đụ\s+má|đụ\s+mẹ|lồn|cặc|buồi|đéo|óc\s+chó|chó\s+đẻ|"
    r"con\s+mẹ\s+mày|con\s+mẹ\s+nó|cái\s+lồn\s+mẹ|cái\s+lồn\s+gì\s+thế|"
    r"idiot|stupid|moron|trash|fuck|fucking|fucker|fucked|motherfucker|motherfuckers|"
    r"hate\s+you|"
    r"shit|bullshit|bitch|bitches|cunt|asshole|dick|dickhead|cock|whore|slut|"
    r"nigger|niggers|nigga|niggas|faggot|retard|bastard|scum|loser|"
    r"damn|goddamn|kill\s+yourself|shut\s+the\s+fuck\s+up|get\s+the\s+fuck\s+out|"
    r"piece\s+of\s+shit|son\s+of\s+a\s+bitch|shut\s+your\s+bitch\s+ass\s+up"
    r")(?!\w)",
    re.I | re.UNICODE,
)

_MOCK_SUSPICIOUS_PATTERN = re.compile(
    r"(?<!\w)("
    r"suspicious|nghi_ngov|nghi\s+vấn|kém|vớ\s+vẩn|nhảm|tào\s+lao|spam|annoying|weird"
    r")(?!\w)",
    re.I | re.UNICODE,
)

_MOCK_CLEAN_PATTERN = re.compile(
    r"(?<!\w)("
    r"clean|chào|tốt|cảm\s+ơn|sai\s+bét|không\s+đồng\s+ý|"
    r"hello|thanks|thank\s+you|makes\s+no\s+sense|disagree"
    r")(?!\w)",
    re.I | re.UNICODE,
)


def _expand_token(tok: str) -> str:
    """Expand a single whitespace token while preserving surrounding punctuation."""
    m = re.match(r"^([^\w]*)(.*?)([^\w]*)$", tok, flags=re.UNICODE)
    if not m:
        return tok
    prefix, core, suffix = m.groups()
    if not core:
        return tok

    lower = core.lower()
    if lower in _SLANG_TOKEN_MAP:
        return f"{prefix}{_SLANG_TOKEN_MAP[lower]}{suffix}"

    if re.search(r"(.)\1{2,}", lower):
        collapsed_double = re.sub(r"(.)\1{2,}", r"\1\1", lower)
        collapsed_single = re.sub(r"(.)\1+", r"\1", lower)
        for cand in (collapsed_double, collapsed_single):
            if cand in _SLANG_TOKEN_MAP:
                return f"{prefix}{_SLANG_TOKEN_MAP[cand]}{suffix}"
            if cand in _ELONGATABLE_CANONICAL_SET:
                return f"{prefix}{cand}{suffix}"

    return tok


def preprocess_text(text: str) -> str:
    """UC13: Normalize Unicode (NFKC), decode homoglyphs/leetspeak, rejoin split/obfuscated tokens, and expand slang."""
    if not text:
        return ""
    # NFKC converts fancy fullwidth/mathematical fonts to canonical ASCII while preserving Vietnamese characters
    cleaned = unicodedata.normalize("NFKC", text[:4000])
    # Strip invisible zero-width and soft-hyphen characters
    cleaned = re.sub(
        r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]", "", cleaned
    )
    # Map common Cyrillic homoglyphs visually identical to Latin characters
    cleaned = cleaned.translate(
        str.maketrans("аеіосухркАЕІОСУХРК", "aeiocyxpkAEIOCYXPK")
    )
    # Expand offensive gesture emoji explicitly
    cleaned = cleaned.replace("\U0001f595", " fuck ")

    # Decode symbol-masked/leetspeak profanity before collapsing punctuation separators
    for pattern, repl in _MASKED_LEET_MAP:
        cleaned = pattern.sub(repl, cleaned)

    # Collapse obfuscated dots/dashes/underscores/spoiler-pipes placed between word characters
    prev = None
    while prev != cleaned:
        prev = cleaned
        cleaned = re.sub(r"(?<=\w)[\.\-_∗*~|]+(?=\w)", "", cleaned, flags=re.UNICODE)

    # Rejoin targeted split slurs & 2-3 letter abbreviations (e.g., "nigg e", "f c k", "d m m", "c c")
    for pattern, repl in _SPLIT_EVASION_RULES:
        cleaned = pattern.sub(repl, cleaned)

    # Collapse spaced single-letter evasion when 4+ single letters appear in a row (e.g., "s t u p i d")
    cleaned = re.sub(
        r"\b(?:[a-zA-ZÀ-ỹ]\s+){3,}[a-zA-ZÀ-ỹ]\b",
        lambda m: m.group(0).replace(" ", ""),
        cleaned,
    )

    # Expand multi-word unaccented Vietnamese & English context phrases
    for pattern, repl in _PHRASE_REPLACEMENTS:
        cleaned = pattern.sub(repl, cleaned)
    for pattern, repl in _STANDALONE_UNACCENTED:
        cleaned = pattern.sub(repl, cleaned)

    # Expand standalone tokens and elongated repetitions (preserving attached punctuation)
    tokens = cleaned.split()
    expanded = [_expand_token(tok) for tok in tokens]
    cleaned = " ".join(expanded)

    # Context-safe dam -> damn after split/slur rejoining
    for pattern, repl in _DAM_CONTEXT_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)

    return re.sub(r"\s+", " ", cleaned).strip()


def has_vi_diacritics(text: str) -> bool:
    return any(ch in _VI_CHARS for ch in text.lower())


def is_likely_vietnamese_sentence(text: str) -> bool:
    if has_vi_diacritics(text):
        return True
    words = set(re.findall(r"\w+", text.lower()))
    return len(words & (_VI_WORDS | _VI_UNACCENTED_CONTEXT_WORDS)) >= 2


def is_vietnamese_or_mixed(text: str) -> bool:
    lower = text.lower()
    if has_vi_diacritics(lower):
        return True
    words = set(re.findall(r"\w+", lower))
    if words & (_VI_WORDS | set(_VI_SLANG_MAP.keys())):
        return True
    return len(words & _VI_UNACCENTED_CONTEXT_WORDS) >= 2


def has_severe_profanity(normalized_text: str) -> bool:
    return bool(_SEVERE_PROFANITY_PATTERN.search(normalized_text))


def has_english_toxic_cue(normalized_text: str) -> bool:
    return bool(
        _SEVERE_PROFANITY_PATTERN.search(normalized_text)
        or _EN_TOXIC_CUE_PATTERN.search(normalized_text)
    )


def score_mock_text(normalized_text: str) -> float:
    """Deterministic word-boundary scorer for MOCK_MODEL=true CI environments."""
    if _MOCK_TOXIC_PATTERN.search(normalized_text):
        return 0.95
    if _MOCK_SUSPICIOUS_PATTERN.search(normalized_text):
        return 0.60
    if _MOCK_CLEAN_PATTERN.search(normalized_text):
        return 0.05
    return 0.08
