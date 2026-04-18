from __future__ import annotations

import json
import math
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .utils import ensure_directory, write_json


TWITTER_EPOCH_MS = 1288834974657


@dataclass(frozen=True)
class SectorDefinition:
    name: str
    keywords: tuple[str, ...]
    tickers: tuple[str, ...]


SECTOR_DEFINITIONS: tuple[SectorDefinition, ...] = (
    SectorDefinition("元器件", ("元器件", "MLCC", "被动元件", "洁美科技", "顺络电子", "风华高科"), ("002859", "002138", "000636", "洁美科技", "顺络电子", "风华高科", "三环集团", "博迁新材")),
    SectorDefinition("PCB材料", ("PCB", "电子布", "覆铜板", "铜箔", "电子树脂", "玻纤布"), ("300476", "600183", "603256", "002916", "胜宏科技", "生益科技", "宏和科技", "东材科技", "金安国纪", "诺德股份")),
    SectorDefinition("光模块", ("光模块", "CPO", "硅光", "光芯片", "800G", "1.6T"), ("300308", "300502", "300394", "中际旭创", "新易盛", "天孚通信", "光迅科技", "长芯博创")),
    SectorDefinition("存储芯片", ("存储", "HBM", "DRAM", "NAND", "存储芯片"), ("000021", "603986", "688525", "深科技", "兆易创新", "佰维存储", "江波龙")),
    SectorDefinition("算力硬件", ("算力硬件", "AI服务器", "液冷", "英伟达", "服务器电源"), ("603220", "300442", "002837", "中贝通信", "润泽科技", "英维克", "浪潮信息", "工业富联")),
    SectorDefinition("机器人", ("机器人", "人形机器人", "减速器", "灵巧手", "执行器"), ("002050", "002472", "300024", "三花智控", "双环传动", "机器人", "鸣志电器")),
    SectorDefinition("商业航天", ("商业航天", "卫星", "火箭", "低轨", "星链"), ("688552", "300455", "002547", "航天南湖", "航天智装", "春晖智控", "中国卫星")),
    SectorDefinition("军工", ("军工", "军贸", "地面兵装", "航空装备", "导弹", "无人机"), ("601606", "002190", "002651", "600760", "长城军工", "成飞集成", "利君股份", "中航沈飞", "航天南湖")),
    SectorDefinition("固态电池", ("固态电池", "锂电", "复合集流体", "电解质", "电池材料"), ("603906", "002850", "002859", "龙蟠科技", "科达利", "洁美科技", "宁德时代", "大东南")),
    SectorDefinition("可控核聚变", ("可控核聚变", "核聚变", "核电", "超导", "托卡马克"), ("601727", "000875", "002130", "上海电气", "吉电股份", "沃尔核材", "中洲特材")),
    SectorDefinition("低空经济", ("低空经济", "eVTOL", "飞行汽车", "无人机", "通航"), ("000099", "002085", "300719", "中信海直", "万丰奥威", "安达维尔", "莱斯信息")),
    SectorDefinition("有色金属", ("有色", "钨", "铜", "黄金", "稀土", "小金属"), ("000630", "000960", "600489", "铜陵有色", "锡业股份", "山东黄金", "北方稀土", "厦门钨业")),
    SectorDefinition("化工涨价", ("化工", "涨价", "缺货", "染料", "树脂", "制冷剂"), ("300905", "600160", "603379", "宝丽迪", "巨化股份", "三美股份", "宏昌电子")),
)


ROTATION_WORDS = ("轮动", "切换", "承接", "漂移", "补涨", "低位", "扩散", "退潮", "分歧", "回流")

STATE_LABELS = {
    "PRE_HEATING": "刚有苗头",
    "EARLY_HEATING": "正在升温",
    "EARLY_BREAKOUT": "扩散确认",
    "ROTATION_CANDIDATE": "轮动承接",
    "ACTIVE_HOT": "热度已高",
    "OVERHEATED": "过热回避",
    "COOLING_OFF": "降温观察",
}

STATE_HINTS = {
    "PRE_HEATING": "有人开始提，但还没形成一致行动。",
    "EARLY_HEATING": "讨论明显变多，可以等资金确认。",
    "EARLY_BREAKOUT": "讨论和相关个股开始扩散，优先观察承接。",
    "ROTATION_CANDIDATE": "更像资金从旧主线切到新方向的承接线索。",
    "ACTIVE_HOT": "已经不早，追踪价值低于新升温方向。",
    "OVERHEATED": "讨论拥挤，优先回避追高。",
    "COOLING_OFF": "热度回落，暂时放低优先级。",
}


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _ratio_score(current_rate: float, previous_rate: float) -> float:
    ratio = current_rate / max(previous_rate, 0.25)
    if ratio <= 1:
        return _clamp((ratio - 0.6) * 40)
    return _clamp(100 * (1 - math.exp(-(ratio - 1) / 1.6)))


def _tweet_id_to_datetime(tweet_id: str) -> datetime | None:
    try:
        ms = (int(tweet_id) >> 22) + TWITTER_EPOCH_MS
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def _parse_created_at(tweet: dict[str, Any]) -> datetime:
    created_at = tweet.get("createdAt") or tweet.get("created_at")
    if created_at:
        try:
            return datetime.strptime(
                created_at,
                "%a %b %d %H:%M:%S %z %Y",
            ).astimezone(timezone.utc)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                return parsed.astimezone(timezone.utc)
            except ValueError:
                pass
    fallback = _tweet_id_to_datetime(str(tweet.get("id", "")))
    return fallback or datetime.now(timezone.utc)


def _text_of(tweet: dict[str, Any]) -> str:
    return str(tweet.get("text") or "").replace("\r", " ").replace("\n", " ")


def _author_of(tweet: dict[str, Any]) -> dict[str, Any]:
    return tweet.get("author") or {}


def _contains_any(text: str, values: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(value.lower() in lowered for value in values)


def _matched_tickers(text: str, sector: SectorDefinition) -> set[str]:
    lowered = text.lower()
    return {ticker for ticker in sector.tickers if ticker.lower() in lowered}


class TwitterApiIoClient:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.base_url = "https://api.twitterapi.io/twitter/tweet/advanced_search"

    def search(self, query: str, *, pages: int = 1, pause_seconds: float = 1.0) -> list[dict[str, Any]]:
        tweets: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(pages):
            params = {"query": query, "queryType": "Latest"}
            if cursor:
                params["cursor"] = cursor
            url = self.base_url + "?" + urllib.parse.urlencode(params)
            request = urllib.request.Request(
                url,
                headers={
                    "x-api-key": self.api_key,
                    "User-Agent": "Mozilla/5.0",
                },
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
            if payload.get("error"):
                raise RuntimeError(str(payload))
            tweets.extend(payload.get("tweets") or [])
            cursor = payload.get("next_cursor")
            if not payload.get("has_next_page") or not cursor:
                break
            time.sleep(pause_seconds)
        return tweets


class EarlyHeatingDetector:
    def __init__(
        self,
        sectors: tuple[SectorDefinition, ...] = SECTOR_DEFINITIONS,
        *,
        current_days: int = 2,
        previous_days: int = 5,
        long_days: int = 14,
        high_influence_followers: int = 10000,
    ) -> None:
        self.sectors = sectors
        self.current_days = current_days
        self.previous_days = previous_days
        self.long_days = long_days
        self.high_influence_followers = high_influence_followers

    def analyze(self, tweets: list[dict[str, Any]], *, as_of: datetime | None = None) -> dict[str, Any]:
        as_of = (as_of or datetime.now(timezone.utc)).astimezone(timezone.utc)
        sector_rows = [self._score_sector(sector, tweets, as_of) for sector in self.sectors]
        rows = [row for row in sector_rows if row["mentions_14d"] > 0]
        rows.sort(key=lambda item: item["early_heating_score"], reverse=True)
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "as_of": as_of.isoformat(timespec="seconds"),
            "method": {
                "current_days": self.current_days,
                "previous_days": self.previous_days,
                "long_days": self.long_days,
                "note": "X discussion data is an attention and narrative proxy, not direct capital flow.",
            },
            "upcoming_top10": self._top(rows, {"PRE_HEATING", "EARLY_HEATING"}),
            "breakout_top10": self._top(rows, {"EARLY_BREAKOUT"}),
            "rotation_top10": self._top(rows, {"ROTATION_CANDIDATE"}),
            "overheated_top10": sorted(
                [row for row in rows if row["state"] in {"ACTIVE_HOT", "OVERHEATED"}],
                key=lambda item: (item["overheat_penalty"], item["mentions_current"]),
                reverse=True,
            )[:10],
            "all_sectors": rows,
        }

    @staticmethod
    def _top(rows: list[dict[str, Any]], states: set[str]) -> list[dict[str, Any]]:
        return [row for row in rows if row["state"] in states][:10]

    def _score_sector(
        self,
        sector: SectorDefinition,
        tweets: list[dict[str, Any]],
        as_of: datetime,
    ) -> dict[str, Any]:
        matched = [tweet for tweet in tweets if _contains_any(_text_of(tweet), sector.keywords + sector.tickers)]
        current_start = as_of - timedelta(days=self.current_days)
        previous_start = current_start - timedelta(days=self.previous_days)
        long_start = as_of - timedelta(days=self.long_days)

        current = [tweet for tweet in matched if _parse_created_at(tweet) >= current_start]
        previous = [
            tweet for tweet in matched
            if previous_start <= _parse_created_at(tweet) < current_start
        ]
        long_window = [tweet for tweet in matched if _parse_created_at(tweet) >= long_start]

        current_authors = self._authors(current)
        previous_authors = self._authors(previous)
        high_current = self._high_influence_authors(current)
        high_previous = self._high_influence_authors(previous)
        new_high = high_current - high_previous
        current_rate = len(current) / max(self.current_days, 1)
        previous_rate = len(previous) / max(self.previous_days, 1)
        current_author_rate = len(current_authors) / max(self.current_days, 1)
        previous_author_rate = len(previous_authors) / max(self.previous_days, 1)

        ticker_counts = self._ticker_counts(current, sector)
        distinct_tickers = len(ticker_counts)
        top_ticker_share = max(ticker_counts.values()) / max(sum(ticker_counts.values()), 1) if ticker_counts else 1.0
        rotation_hits = sum(1 for tweet in current if any(word in _text_of(tweet) for word in ROTATION_WORDS))
        active_days = len({_parse_created_at(tweet).date() for tweet in long_window})

        velocity = _ratio_score(current_rate, previous_rate)
        breadth = _ratio_score(current_author_rate, previous_author_rate)
        influence = _clamp(
            len(new_high) * 35
            + len(high_current) * 12
            + math.log10(self._max_followers(current) + 1) * 10
        )
        co_movement = _clamp((distinct_tickers / 5) * 100)
        sector_spread = _clamp((1 - top_ticker_share) * 115 + min(distinct_tickers, 4) * 8)
        novelty = _clamp(100 - previous_rate * 20 - max(active_days - 3, 0) * 6)
        rotation = _clamp(
            rotation_hits * 30
            + (velocity * 0.25 + breadth * 0.15 if rotation_hits else 0)
        )
        concentration_penalty = _clamp(max(top_ticker_share - 0.65, 0) * 130)
        overheat_penalty = self._overheat_penalty(
            current_rate=current_rate,
            previous_rate=previous_rate,
            active_days=active_days,
            novelty=novelty,
            current_authors=len(current_authors),
        )
        early_score = _clamp(
            velocity * 0.25
            + breadth * 0.20
            + influence * 0.15
            + co_movement * 0.12
            + sector_spread * 0.10
            + novelty * 0.12
            + rotation * 0.06
            - overheat_penalty * 0.45
            - concentration_penalty * 0.25
        )
        state = self._classify_state(
            early_score=early_score,
            velocity=velocity,
            breadth=breadth,
            influence=influence,
            co_movement=co_movement,
            sector_spread=sector_spread,
            novelty=novelty,
            rotation=rotation,
            overheat_penalty=overheat_penalty,
            current_mentions=len(current),
            previous_mentions=len(previous),
            active_days=active_days,
        )
        return {
            "sector": sector.name,
            "state": state,
            "state_label": STATE_LABELS.get(state, state),
            "state_hint": STATE_HINTS.get(state, "样本不足，先观察。"),
            "early_heating_score": round(early_score, 2),
            "velocity_score": round(velocity, 2),
            "breadth_growth_score": round(breadth, 2),
            "influence_onset_score": round(influence, 2),
            "co_movement_score": round(co_movement, 2),
            "sector_spread_score": round(sector_spread, 2),
            "novelty_score": round(novelty, 2),
            "rotation_score": round(rotation, 2),
            "overheat_penalty": round(overheat_penalty, 2),
            "mentions_current": len(current),
            "mentions_previous": len(previous),
            "mentions_14d": len(long_window),
            "unique_authors_current": len(current_authors),
            "unique_authors_previous": len(previous_authors),
            "author_growth_rate": round(current_author_rate / max(previous_author_rate, 0.25), 2),
            "high_influence_authors": sorted(high_current),
            "new_high_influence_authors": sorted(new_high),
            "ticker_count": distinct_tickers,
            "top_tickers": sorted(ticker_counts, key=ticker_counts.get, reverse=True)[:6],
            "has_sector_spread": sector_spread >= 45 and distinct_tickers >= 2,
            "has_overheat": overheat_penalty >= 55,
            "explanation": self._explain(
                sector.name,
                state,
                velocity,
                breadth,
                influence,
                distinct_tickers,
                sector_spread,
                novelty,
                rotation,
                overheat_penalty,
                len(current),
                len(current_authors),
            ),
        }

    @staticmethod
    def _authors(tweets: list[dict[str, Any]]) -> set[str]:
        return {
            str((_author_of(tweet).get("userName") or _author_of(tweet).get("id") or "")).lower()
            for tweet in tweets
            if _author_of(tweet)
        }

    def _high_influence_authors(self, tweets: list[dict[str, Any]]) -> set[str]:
        authors = set()
        for tweet in tweets:
            author = _author_of(tweet)
            if int(author.get("followers") or 0) >= self.high_influence_followers:
                authors.add(str(author.get("userName") or author.get("id")).lower())
        return authors

    @staticmethod
    def _max_followers(tweets: list[dict[str, Any]]) -> int:
        return max((int(_author_of(tweet).get("followers") or 0) for tweet in tweets), default=0)

    @staticmethod
    def _ticker_counts(tweets: list[dict[str, Any]], sector: SectorDefinition) -> dict[str, int]:
        counts = {ticker: 0 for ticker in sector.tickers}
        for tweet in tweets:
            for ticker in _matched_tickers(_text_of(tweet), sector):
                counts[ticker] += 1
        return {ticker: count for ticker, count in counts.items() if count > 0}

    @staticmethod
    def _overheat_penalty(
        *,
        current_rate: float,
        previous_rate: float,
        active_days: int,
        novelty: float,
        current_authors: int,
    ) -> float:
        sustained_heat = active_days >= 6 and previous_rate >= 3
        broad_hot = current_rate >= 8 and current_authors >= 8
        stale_hot = novelty < 35 and previous_rate >= 2.5
        return _clamp(
            (45 if sustained_heat else 0)
            + (35 if broad_hot else 0)
            + (30 if stale_hot else 0)
            + max(current_rate - 10, 0) * 5
        )

    @staticmethod
    def _classify_state(**metrics: Any) -> str:
        if metrics["current_mentions"] == 0:
            return "COOLING_OFF"
        if metrics["overheat_penalty"] >= 70:
            return "OVERHEATED"
        if metrics["current_mentions"] < metrics["previous_mentions"] * 0.45 and metrics["previous_mentions"] >= 6:
            return "COOLING_OFF"
        if metrics["overheat_penalty"] >= 45:
            return "ACTIVE_HOT"
        if metrics["rotation"] >= 45 and metrics["early_score"] >= 38:
            return "ROTATION_CANDIDATE"
        if (
            metrics["early_score"] >= 58
            and metrics["co_movement"] >= 40
            and metrics["sector_spread"] >= 38
            and metrics["current_mentions"] >= 4
        ):
            return "EARLY_BREAKOUT"
        if metrics["early_score"] >= 42 and metrics["velocity"] >= 30 and metrics["breadth"] >= 25:
            return "EARLY_HEATING"
        if metrics["early_score"] >= 26 and metrics["velocity"] >= 18 and metrics["novelty"] >= 45:
            return "PRE_HEATING"
        if metrics["current_mentions"] >= 5:
            return "ACTIVE_HOT"
        return "COOLING_OFF" if metrics["previous_mentions"] else "PRE_HEATING"

    @staticmethod
    def _explain(
        sector: str,
        state: str,
        velocity: float,
        breadth: float,
        influence: float,
        ticker_count: int,
        spread: float,
        novelty: float,
        rotation: float,
        overheat: float,
        mentions: int,
        authors: int,
    ) -> str:
        reasons = []
        if velocity >= 35:
            reasons.append("提及增速开始抬升")
        if breadth >= 35:
            reasons.append("独立作者数扩散")
        if influence >= 35:
            reasons.append("高影响力账号开始参与")
        if ticker_count >= 2 and spread >= 40:
            reasons.append(f"已从单股扩散到{ticker_count}个相关标的")
        if novelty >= 55:
            reasons.append("此前热度基数不高，仍有新颖度")
        if rotation >= 45:
            reasons.append("文本中出现轮动/承接/补涨等迁移线索")
        if overheat >= 55:
            reasons.append("连续高热或全网拥挤，早期机会下降")
        if not reasons:
            reasons.append("当前样本较少，暂作观察")
        return f"{sector}：{STATE_LABELS.get(state, state)}，近端样本{mentions}条/{authors}位作者；" + "，".join(reasons) + "。"


def build_twitter_queries(as_of: datetime, *, days: int = 14) -> list[tuple[str, str]]:
    since = int((as_of - timedelta(days=days)).timestamp())
    until = int(as_of.timestamp())
    queries = []
    for sector in SECTOR_DEFINITIONS:
        keyword_query = " OR ".join(sector.keywords[:4])
        ticker_query = " OR ".join(sector.tickers[:4])
        queries.append((sector.name, f"({keyword_query}) ({ticker_query}) since_time:{since} until_time:{until}"))
        queries.append((sector.name, f"{keyword_query} since_time:{since} until_time:{until}"))
    return queries


def collect_tweets_from_twitterapi(
    *,
    api_key: str,
    as_of: datetime | None = None,
    days: int = 14,
    pages_per_query: int = 1,
) -> list[dict[str, Any]]:
    as_of = as_of or datetime.now(timezone.utc)
    client = TwitterApiIoClient(api_key)
    seen: dict[str, dict[str, Any]] = {}
    for _, query in build_twitter_queries(as_of, days=days):
        for tweet in client.search(query, pages=pages_per_query):
            tweet_id = str(tweet.get("id") or "")
            if tweet_id:
                seen[tweet_id] = tweet
        time.sleep(0.8)
    return list(seen.values())


def summarize_x_collection(tweets: list[dict[str, Any]], *, query_count: int | None = None) -> dict[str, Any]:
    authors = set()
    high_influence_authors = set()
    verified_authors = set()
    total_views = 0
    total_likes = 0
    total_reposts = 0
    for tweet in tweets:
        author = _author_of(tweet)
        author_key = str(author.get("userName") or author.get("id") or "").lower()
        if author_key:
            authors.add(author_key)
            if int(author.get("followers") or 0) >= 10000:
                high_influence_authors.add(author_key)
            if author.get("isVerified") or author.get("isBlueVerified"):
                verified_authors.add(author_key)
        total_views += int(tweet.get("viewCount") or 0)
        total_likes += int(tweet.get("likeCount") or 0)
        total_reposts += int(tweet.get("retweetCount") or 0) + int(tweet.get("quoteCount") or 0)
    authors.discard("")
    high_influence_authors.discard("")
    verified_authors.discard("")
    return {
        "query_count": query_count if query_count is not None else len(SECTOR_DEFINITIONS) * 2,
        "post_count": len(tweets),
        "article_count": sum(1 for tweet in tweets if tweet.get("article")),
        "unique_author_count": len(authors),
        "high_influence_author_count": len(high_influence_authors),
        "verified_author_count": len(verified_authors),
        "total_view_count": total_views,
        "total_like_count": total_likes,
        "total_repost_count": total_reposts,
    }


def run_early_heating_detection(
    *,
    output_dir: Path,
    api_key: str | None = None,
    tweets_path: Path | None = None,
    days: int = 14,
    pages_per_query: int = 1,
) -> dict[str, Any]:
    ensure_directory(output_dir)
    as_of = datetime.now(timezone.utc)
    tweets: list[dict[str, Any]]
    if tweets_path and tweets_path.exists():
        loaded = json.loads(tweets_path.read_text(encoding="utf-8"))
        tweets = loaded.get("tweets", loaded) if isinstance(loaded, dict) else loaded
        query_count = loaded.get("summary", {}).get("query_count") if isinstance(loaded, dict) else None
    else:
        token = api_key or os.getenv("TWITTERAPI_KEY") or os.getenv("TWITTERAPI_IO_KEY")
        if not token:
            raise RuntimeError("TWITTERAPI_KEY is required to refresh X early-heating data.")
        query_count = len(build_twitter_queries(as_of, days=days))
        tweets = collect_tweets_from_twitterapi(
            api_key=token,
            as_of=as_of,
            days=days,
            pages_per_query=pages_per_query,
        )
        write_json(
            {
                "summary": summarize_x_collection(tweets, query_count=query_count),
                "tweets": tweets,
            },
            output_dir / "early_heating_raw.json",
        )

    payload = EarlyHeatingDetector().analyze(tweets, as_of=as_of)
    payload["x_collection_summary"] = summarize_x_collection(tweets, query_count=query_count)
    write_json(payload, output_dir / "early_heating.json")
    return payload
