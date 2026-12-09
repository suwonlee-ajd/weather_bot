"""철마다 주간 게시에 붙이는 소식(테마) — 영역 3~6 의 덩어리(Block) 조립. 순서는 pipeline.SECTIONS.

모델에 맡기지 않음 — 지어낸 개화일·단풍일·태풍 이름은 그럴듯해서 알아채기 어려움. 수집이 실패하면 예외를 그대로
올려 pipeline 이 그 영역만 빼고 게시함. 기간은 우리가 정하지 않음 — 다룰 때인지는 자료가 정함:

  벚꽃  기상청 관측 중이거나, 관측 전 올해 첫 개화 예상일까지   예상 웨더아이 + 지도 (기상청은 기간만)
  장마  예보관 서술에 장마·정체전선이 있을 때                     그 주 예보 (따로 받지 않음)
  폭염  기준(낮 최고 33℃·아침 최저 25℃)에 닿는 날이나 예보관 언급이 있을 때  그 주 예보 (따로 받지 않음) + 도시 지도
  태풍  예보관이 태풍을 말하고 기상청 목록에 진행 중일 때     현재·예상 기상청 태풍정보 · 예보관 서술 + 예상 경로 지도
  단풍  기상청 관측 중이거나, 관측 전 올해 첫 예상일까지        관측 기상청 · 예상 웨더아이 + 지도
  눈    지난 7일 안에 첫눈이 관측됐거나, 아직인 곳에 그 주 눈 예보나 예보관 서술의 눈(날짜 무관)이 있을 때  관측 기상청 계절관측 · 평년 + 지도(눈 예보가 있을 때만)
"""
from __future__ import annotations

import logging
from collections.abc import Callable

from src.advice.rules import RAIN_LIKELY
from src.common.text import bold
from src.season import narrative
from src.season.basemap import MapInfo
from src.season.blossom import data as blossom
from src.season.blossom import map as blossom_map
from src.season.blossom import text as blossom_text
from src.season.foliage import data as foliage
from src.season.foliage import map as foliage_map
from src.season.foliage import text as foliage_text
from src.season.heat import data as heat
from src.season.heat import map as heat_map
from src.season.heat import text as heat_text
from src.season.monsoon import data as monsoon
from src.season.monsoon import text as monsoon_text
from src.season.snow import data as snow
from src.season.snow import map as snow_map
from src.season.snow import text as snow_text
from src.season.typhoon import data as typhoon
from src.season.typhoon import map as typhoon_map
from src.season.typhoon import text as typhoon_text
from src.weekly.forecast import WeekForecast
from src.weekly.paragraph import Block, Paragraph
from src.weekly.sections import Context

log = logging.getLogger(__name__)


def _with_map(ctx: Context, paragraph: Paragraph, info: MapInfo, render: Callable[[], bytes] | None,
              sources: str) -> Block:
    """지도를 못 그려도(render 가 None — 그릴 것이 없어도) 글은 남김 — 출처의 «X 지도» 도 실린 것에 맞춰 «X» 로.

    글이 비면(인용할 줄이 모두 본문에 있음) 지도도 그리지 않음 — 문단 없이 지도만 실리지 않게.
    """
    att = ctx.image(info.slug, info.title, info.alt, render) if render and not paragraph.empty else None
    return Block(paragraph, f"{info.title if att else info.name} · {sources}", att)


def foliage_block(ctx: Context) -> Block | None:
    """절정 뒤 지난 날수는 ctx.as_of(첫눈과 같은 기준일)로, 예상 변화는 그 주 월~일로 셈."""
    snap = foliage.fetch_snapshot(ctx.today)
    if not snap.showing(ctx.week_start):
        return None
    paragraph = (Paragraph("이번 주 단풍", emoji=":maple_leaf:")
                 .add("관측", foliage_text.observed_line(snap, bold, day=ctx.as_of))
                 .add("이번 주", foliage_text.week_line(snap, ctx.week_start, ctx.week_end, bold,
                                                         muted=lambda s: s, day=ctx.as_of)))
    # 출처는 실린 것에 맞춤 — 예상을 못 읽었으면 예상 출처도 뺌
    return _with_map(ctx, paragraph, foliage_map.INFO,
                     lambda: foliage_map.render_png(snap, ctx.week_start, day=ctx.as_of, scale=ctx.scale),
                     foliage_text.sources(snap))


def blossom_block(ctx: Context) -> Block | None:
    """싣는 것은 웨더아이 도시 예상뿐 — 기상청 목록은 다룰 때인지만 가름. 예상 수집 실패는 예외로 올림."""
    try:
        in_service = blossom.fetch_status()
    except blossom.BlossomError as exc:
        log.warning("기상청 벚꽃 관측 기간을 받지 못해 웨더아이 예상만으로 가릅니다 — %s", exc)
        in_service = False
    # 지난해 표의 평년은 기상청이 관측 중일 때만 실음 — 그 밖엔 받지 않음(철 밖에도 매주 돌기 때문)
    outlook = blossom.fetch_outlook(ctx.week_start.year, borrow_normal=in_service)
    if not (outlook.expected or outlook.normal) or not blossom.showing(in_service, outlook, ctx.week_start):
        return None
    paragraph = (Paragraph("이번 주 벚꽃", emoji=":cherry_blossom:")
                 .add("이번 주", blossom_text.week_line(outlook, ctx.week_start, ctx.week_end))
                 .add("올해" if outlook.expected else "평년", blossom_text.year_line(outlook)))
    return _with_map(ctx, paragraph, blossom_map.INFO,
                     lambda: blossom_map.render_png(outlook, ctx.week_start, scale=ctx.scale),
                     blossom_text.sources(outlook))


def typhoon_block(ctx: Context) -> Block | None:
    """예보관이 태풍을 말하고 기상청 목록에 진행 중인 태풍이 있을 때만. 예상 경로 지도는 태풍이 여럿이어도 한 장.

    멀리 있는 태풍(괌 근처 등)은 예보관이 말하지 않으면 싣지 않음(사용자 결정). 태풍정보를 받지 못했어도
    예보관 서술에 태풍이 있으면 그 줄만 글로 실음 — 위험 신호를 영역 실패로 묻지 않게. 그때는 그릴 경로가 없음.
    """
    mentioned = narrative.mentioning_in(narrative.nearest_first(ctx.forecast().narratives), ("태풍",))
    if not mentioned:
        return None                       # 예보관이 태풍을 말하지 않음 — 태풍정보도 받지 않음
    try:
        storms = typhoon.fetch_active()
    except typhoon.TyphoonError as exc:
        log.warning("기상청 태풍정보를 받지 못해 예보관 서술만 싣습니다 — %s", exc)
        storms = None
    if storms == []:
        return None                       # 목록이 비었음 — 서술의 «태풍» 은 발생 가능성만 말하는 줄일 수 있음
    body = ctx.body()
    quotes = narrative.unquoted(mentioned, body, text=lambda q: q[0])
    storms = storms or []

    paragraph = Paragraph("이번 주 태풍", emoji=":cyclone:")
    for storm in storms:
        paragraph.add("현재", typhoon_text.now_line(storm))
        paragraph.add("예상", typhoon_text.ahead_line(storm, ctx.week_end, named=len(storms) > 1))
    paragraph.add("이번 주", " / ".join(narrative.quote(text) for text, _ in quotes))
    render = (lambda: typhoon_map.render_png(storms, ctx.week_start, scale=ctx.scale)) if storms else None
    sources = typhoon_text.sources(storms, (n.title for _, n in quotes))
    return _with_map(ctx, paragraph, typhoon_map.INFO, render, sources)


def snow_block(ctx: Context) -> Block | None:
    """다룰지와 «이번 주» 줄은 1번 날씨 예보의 하늘상태와 예보관 서술의 눈으로 셈.

    서술은 날짜로 거르지 않고(다음 주 «14일(월) 강원영동 비 또는 눈» 도 셈) 원문을 인용하지 않음. 지도는 눈 예보가
    있을 때만 — 최근 첫눈 관측만으로 뜬 주는 글만. 모두 사용자 결정.
    """
    status = snow.fetch_status(ctx.today, timeout=snow.WEEKLY_TIMEOUT_SEC, retries=1)
    week = ctx.forecast()
    said = bool(narrative.mentioning(_lines(week), snow.WORDS))
    snowy = bool(snow_text.snow_days(week.days)) or said
    if not snow.showing(status, ctx.as_of, snowy=snowy):
        return None
    paragraph = (Paragraph("이번 주 눈", emoji=":snowflake:")
                 .add("첫눈 관측", snow_text.observed_line(status, bold))
                 .add("이번 주", snow_text.week_line(status, week.days, muted=lambda s: s, said=said)))
    render = (lambda: snow_map.render_png(status, ctx.week_start, week.days, said=said, scale=ctx.scale)) \
        if snowy else None
    return _with_map(ctx, paragraph, snow_map.INFO, render, snow_text.SOURCES)


def _lines(week: WeekForecast) -> list[str]:
    return [line for n in narrative.nearest_first(week.narratives) for line in n.lines]


def _quote_rows(paragraph: Paragraph, mentioned: list[str], ctx: Context) -> Paragraph:
    for text in narrative.unquoted(mentioned, ctx.body()):
        paragraph.add("예보관", narrative.quote(text))
    return paragraph


def monsoon_block(ctx: Context) -> Block | None:
    """예보관이 장마·정체전선을 말할 때만. 비 오는 날은 본문 조언과 같은 문턱(RAIN_LIKELY)."""
    week = ctx.forecast()
    found = monsoon.read(week.days, _lines(week), pop_at=RAIN_LIKELY)
    if not found.showing:
        return None
    paragraph = _quote_rows(Paragraph(monsoon_text.title(found), emoji=":rain_cloud:"), found.mentioned, ctx)
    paragraph.add("비 예보", monsoon_text.rain_line(found))
    return Block(paragraph, f"장마 · {monsoon_text.SOURCES}")


def heat_block(ctx: Context) -> Block | None:
    """기상청 폭염일·열대야 기준에 닿는 날이나 예보관 언급이 있을 때만. 조언은 본문 2문단에 맡기고 사실만."""
    week = ctx.forecast()
    found = heat.read(week.days, _lines(week))
    if not found.showing:
        return None
    paragraph = _quote_rows(Paragraph("이번 주 더위", emoji=":hot_face:")
                            .add(heat_text.HOT_LABEL, heat_text.hot_line(found))
                            .add(heat_text.NIGHT_LABEL, heat_text.night_line(found)), found.mentioned, ctx)
    # 도시별 값(중기예보)이 없는 주는 그릴 것이 없어 글만
    render = (lambda: heat_map.render_png(found, ctx.week_start, scale=ctx.scale)) if found.cities else None
    return _with_map(ctx, paragraph, heat_map.INFO, render, heat_text.SOURCES)
