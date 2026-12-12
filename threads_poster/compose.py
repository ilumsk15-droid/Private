"""投稿文の組み立てと、規約まわりのチェック。"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field

THREADS_MAX_CHARS = 500
THREADS_MAX_LINKS = 5

AMAZON_HOSTS = ("amazon.co.jp", "amzn.to", "amzn.asia")

# Amazonアソシエイトの規約では、PA-API等から取得していない価格を
# 手書きで載せることは禁止されている。価格らしき表記を検出する。
PRICE_PATTERN = re.compile(
    r"([¥￥]\s*[0-9０-９][0-9０-９,，]*)|([0-9０-９][0-9０-９,，.]*\s*(万|千)?円)")
URL_PATTERN = re.compile(r"https?://\S+")

# 化粧品・美容広告でNGになりやすい表現（薬機法 / 化粧品等の適正広告ガイドライン /
# 景品表示法）。文脈次第なのでエラーにはせず注意として出す。
BEAUTY_RISKY = [
    (re.compile(r"治る|治す|治った|治療|完治"), "病気を治すような表現（薬機法）"),
    (re.compile(r"(シミ|しみ|シワ|しわ|ニキビ|毛穴|くすみ|たるみ|クマ)[^。\n]{0,6}(消え|消す|なくな|無くな|改善|解消|取れ|治)"),
     "肌悩みが消える・改善する表現（薬機法）"),
    (re.compile(r"(アンチ)?エイジング|若返|老化(を)?(防|止)"), "若返り・アンチエイジング表現（薬機法）"),
    (re.compile(r"細胞|再生|肌の奥|真皮"), "細胞・再生・肌の奥まで届くような表現（薬機法）"),
    (re.compile(r"痩せ|やせる|脂肪(が|を)?(燃|落)|小顔にな|育毛|発毛"), "痩身・育毛など効能の表現（薬機法）"),
    (re.compile(r"美白"), "「美白」は医薬部外品で承認された効能に限り可（薬機法）"),
    (re.compile(r"絶対|必ず|100\s*[%％]|永久|副作用(が|は)?(ない|なし|ゼロ)|安全"),
     "効果や安全性を保証する表現（薬機法・景表法）"),
    (re.compile(r"(No|NO|ナンバー)\.?\s*[1１]|一番|最高|最強|日本一|世界一"),
     "最上級表現は根拠の明示が必要（景表法）"),
    (re.compile(r"医師(も|が)?(推奨|おすすめ|愛用)|皮膚科医(も|が)?(推奨|おすすめ)"),
     "医師等の推薦表現（化粧品等の適正広告ガイドライン）"),
]


@dataclass
class Item:
    id: str
    text: str
    url: str = ""
    image_url: str = ""
    not_before: str = ""


@dataclass
class Composed:
    text: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _is_amazon(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in AMAZON_HOSTS)


def beauty_warnings(text: str) -> list[str]:
    out = []
    for pattern, label in BEAUTY_RISKY:
        m = pattern.search(text)
        if m:
            out.append(f"「{m.group(0)}」: {label}")
    return out


def compose(item: Item, disclosure: str = "#PR",
            allow_price: bool = False) -> Composed:
    body = item.text.strip()
    errors: list[str] = []
    warnings: list[str] = []

    if not body:
        errors.append("text が空です")

    url = item.url.strip()
    has_link = bool(url or URL_PATTERN.search(body))
    if url:
        if url not in body:
            body = f"{body}\n{url}"
        if re.search(r"X{5,}|Y{5,}", url):
            errors.append("url がサンプルのままです。自分のアソシエイトリンクに置き換えてください")
        elif not _is_amazon(url):
            warnings.append(f"url がAmazonのリンクではありません: {url}")

    # 広告表記（ステマ規制 / Amazonアソシエイト規約）は、リンク付きの投稿の先頭に付ける。
    # リンクなしの普段の投稿（コツ・質問など）には付けない
    if has_link and disclosure and disclosure not in body:
        body = f"{disclosure}{body}" if disclosure.endswith("】") else f"{disclosure} {body}"

    if not allow_price and PRICE_PATTERN.search(item.text):
        errors.append(
            "価格の手書き表記があります。Amazonアソシエイト規約で禁止されているため、"
            "価格は書かずに『リンク先で価格をチェック』などにしてください")

    warnings.extend(beauty_warnings(item.text))

    links = set(URL_PATTERN.findall(body))
    if len(links) > THREADS_MAX_LINKS:
        errors.append(f"リンクは{THREADS_MAX_LINKS}個までです（{len(links)}個）")

    if len(body) > THREADS_MAX_CHARS:
        errors.append(f"{THREADS_MAX_CHARS}文字を超えています（{len(body)}文字）")

    return Composed(body, errors, warnings)
