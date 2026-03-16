"""
Lookup tables cho An Quẻ (Lục Hào Nạp Giáp system).
Tat ca la constants, khong co business logic.
"""

from __future__ import annotations

# bits: line3..line1 (trigram tu duoi len), 1=yang 0=yin
TRIGRAM_BITS: dict[str, int] = {
    "kien": 0b111,
    "doai": 0b011,
    "ly": 0b101,
    "chan": 0b001,
    "ton": 0b110,
    "kham": 0b010,
    "can": 0b100,
    "khon": 0b000,
}
BITS_TO_TRIGRAM: dict[int, str] = {v: k for k, v in TRIGRAM_BITS.items()}

TRIGRAM_NGU_HANH: dict[str, str] = {
    "kien": "kim",
    "doai": "kim",
    "ly": "hoa",
    "chan": "moc",
    "ton": "moc",
    "kham": "thuy",
    "can": "tho",
    "khon": "tho",
}

# lower trigram -> hao 1..3, upper trigram -> hao 4..6
NAP_CHI: dict[str, list[str]] = {
    "kien": ["ty", "dan", "thin", "ngo", "than", "tuat"],
    "chan": ["ty", "dan", "thin", "ngo", "than", "tuat"],
    "kham": ["dan", "thin", "ngo", "than", "tuat", "ty"],
    "can": ["thin", "ngo", "than", "tuat", "ty", "dan"],
    "ton": ["suu", "hoi", "dau", "mui", "ti", "mao"],
    "ly": ["mao", "suu", "hoi", "dau", "mui", "ti"],
    "khon": ["mui", "ti", "mao", "suu", "hoi", "dau"],
    "doai": ["ti", "mao", "suu", "hoi", "dau", "mui"],
}

THIEN_CAN: dict[str, tuple[str, str]] = {
    "kien": ("giap", "nham"),
    "chan": ("canh", "canh"),
    "kham": ("mau", "mau"),
    "can": ("binh", "binh"),
    "ton": ("tan", "tan"),
    "ly": ("ky", "ky"),
    "khon": ("at", "quy"),
    "doai": ("dinh", "dinh"),
}

# palace_pos -> (the_hao, ung_hao)
THE_UNG: dict[int, tuple[int, int]] = {
    0: (6, 3),
    1: (1, 4),
    2: (2, 5),
    3: (3, 6),
    4: (4, 1),
    5: (5, 2),
    6: (4, 1),
    7: (3, 6),
}

LUC_THAN_CYCLE: list[str] = [
    "Thanh Long",
    "Chu Tước",
    "Câu Trần",
    "Đằng Xà",
    "Bạch Hổ",
    "Huyền Vũ",
]

LUC_THAN_OFFSET: dict[str, int] = {
    "giap": 0,
    "at": 0,
    "binh": 1,
    "dinh": 1,
    "mau": 2,
    "ky": 3,
    "canh": 4,
    "tan": 4,
    "nham": 5,
    "quy": 5,
}

CHI_NGU_HANH: dict[str, str] = {
    "ty": "thuy",
    "suu": "tho",
    "dan": "moc",
    "mao": "moc",
    "thin": "tho",
    "ti": "hoa",
    "ngo": "hoa",
    "mui": "tho",
    "than": "kim",
    "dau": "kim",
    "tuat": "tho",
    "hoi": "thuy",
}

CAN_NGU_HANH: dict[str, str] = {
    "giap": "moc",
    "at": "moc",
    "binh": "hoa",
    "dinh": "hoa",
    "mau": "tho",
    "ky": "tho",
    "canh": "kim",
    "tan": "kim",
    "nham": "thuy",
    "quy": "thuy",
}

CHI_DISPLAY: dict[str, str] = {
    "ty": "Tý",
    "suu": "Sửu",
    "dan": "Dần",
    "mao": "Mão",
    "thin": "Thìn",
    "ti": "Tị",
    "ngo": "Ngọ",
    "mui": "Mùi",
    "than": "Thân",
    "dau": "Dậu",
    "tuat": "Tuất",
    "hoi": "Hợi",
}

CAN_DISPLAY: dict[str, str] = {
    "giap": "Giáp",
    "at": "Ất",
    "binh": "Bính",
    "dinh": "Đinh",
    "mau": "Mậu",
    "ky": "Kỷ",
    "canh": "Canh",
    "tan": "Tân",
    "nham": "Nhâm",
    "quy": "Quý",
}

NGU_HANH_DISPLAY: dict[str, str] = {
    "thuy": "Thủy",
    "hoa": "Hỏa",
    "moc": "Mộc",
    "kim": "Kim",
    "tho": "Thổ",
}

SINH: dict[str, str] = {
    "thuy": "moc",
    "moc": "hoa",
    "hoa": "tho",
    "tho": "kim",
    "kim": "thuy",
}

KHAC: dict[str, str] = {
    "thuy": "hoa",
    "hoa": "kim",
    "kim": "moc",
    "moc": "tho",
    "tho": "thuy",
}

CHI_ORDER: list[str] = [
    "ty",
    "suu",
    "dan",
    "mao",
    "thin",
    "ti",
    "ngo",
    "mui",
    "than",
    "dau",
    "tuat",
    "hoi",
]

CAN_ORDER: list[str] = [
    "giap",
    "at",
    "binh",
    "dinh",
    "mau",
    "ky",
    "canh",
    "tan",
    "nham",
    "quy",
]

LUC_XUNG: dict[str, str] = {
    "ty": "ngo",
    "ngo": "ty",
    "suu": "mui",
    "mui": "suu",
    "dan": "than",
    "than": "dan",
    "mao": "dau",
    "dau": "mao",
    "thin": "tuat",
    "tuat": "thin",
    "ti": "hoi",
    "hoi": "ti",
}

# Phản Ngâm trigram pairs (Hậu Thiên Bát Quái directional opposites)
# 乾↔巽, 坤↔艮, 坎↔離, 兌↔震
PHAN_NGAM_TRIGRAMS: dict[str, str] = {
    "kien": "ton",  "ton": "kien",
    "khon": "can",  "can": "khon",
    "kham": "ly",   "ly":  "kham",
    "doai": "chan", "chan": "doai",
}

# Phục Ngâm trigram pair: kien↔chan share identical NAP_CHI
PHUC_NGAM_TRIGRAMS: dict[str, str] = {
    "kien": "chan",
    "chan": "kien",
}

LUC_HOP: dict[str, str] = {
    "ty": "suu",
    "suu": "ty",
    "dan": "hoi",
    "hoi": "dan",
    "mao": "tuat",
    "tuat": "mao",
    "thin": "dau",
    "dau": "thin",
    "ti": "than",
    "than": "ti",
    "ngo": "mui",
    "mui": "ngo",
}
