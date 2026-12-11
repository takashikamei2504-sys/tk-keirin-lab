"""District and home-prefecture matching using rider registration and venue."""

DISTRICTS = {
    "北日本": "北海道 青森 岩手 宮城 秋田 山形 福島",
    "関東": "茨城 栃木 群馬 埼玉 東京 新潟 長野 山梨",
    "南関東": "千葉 神奈川 静岡",
    "中部": "愛知 岐阜 三重 富山 石川",
    "近畿": "福井 滋賀 京都 奈良 大阪 兵庫 和歌山",
    "中国": "鳥取 島根 岡山 広島 山口",
    "四国": "香川 徳島 愛媛 高知",
    "九州": "福岡 佐賀 長崎 熊本 大分 宮崎 鹿児島 沖縄",
}
REGION = {p: k for k, ps in DISTRICTS.items() for p in ps.split()}
HOME = dict(
    zip(
        "11 12 13 21 22 23 24 25 26 27 28 31 32 34 35 36 37 38 42 43 44 45 46 47 48 51 53 54 55 56 61 62 63 71 73 74 75 81 83 84 85 86 87".split(),
        "北海道 青森 福島 新潟 群馬 茨城 栃木 埼玉 埼玉 東京 東京 千葉 千葉 神奈川 神奈川 神奈川 静岡 静岡 愛知 岐阜 岐阜 愛知 富山 三重 三重 福井 奈良 京都 和歌山 大阪 岡山 広島 山口 香川 徳島 高知 愛媛 福岡 福岡 佐賀 長崎 熊本 大分".split(),
        strict=True,
    )
)


def geography(rider, code, pref):
    if pref in REGION:
        rider["地区"] = REGION[pref]
        if code in HOME:
            rider["地元"] = "地元" if HOME[code] == pref else "遠征"
