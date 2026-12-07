"""M1 법령 개정사항 자동 수집.

- LAW_API : 국가법령정보센터 Open API (lawSearch.do / lawService.do). OC 인증키 필요.
- RSS     : 보도자료·입법예고 등 RSS 피드. query(쉼표 구분 키워드)로 필터.
- MANUAL  : 사용자가 직접 등록.
"""
import hashlib
import logging
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from flask import current_app

from ..extensions import db
from ..models import LawSource, CollectionRun, LawChange, User, Notification
from ..utils import parse_date

log = logging.getLogger(__name__)
UA = {"User-Agent": "PayLawRadar/1.0 (law-change-monitor)"}
TIMEOUT = 20


def content_hash(*parts):
    raw = "|".join(str(p or "") for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _text(el, tag):
    found = el.find(tag)
    return (found.text or "").strip() if found is not None and found.text else ""


def collect_law_api(source):
    oc = current_app.config.get("LAW_GO_KR_OC")
    if not oc:
        raise RuntimeError("LAW_GO_KR_OC(국가법령정보센터 인증키)가 설정되지 않았습니다.")
    base = source.endpoint or "https://www.law.go.kr/DRF/lawSearch.do"
    r = requests.get(base, params={"OC": oc, "target": "law", "type": "XML", "query": source.search_query,
                                   "display": 20, "sort": "efdes"}, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    items = []
    for law in root.iter("law"):
        name = _text(law, "법령명한글")
        if source.search_query and source.search_query.replace(" ", "") not in name.replace(" ", ""):
            continue
        mst = _text(law, "법령일련번호")
        item = dict(
            law_name=name,
            change_type=_text(law, "제개정구분명"),
            promulgation_no=_text(law, "공포번호"),
            promulgation_date=parse_date(_text(law, "공포일자")),
            effective_date=parse_date(_text(law, "시행일자")),
            title=f"{name} {_text(law, '제개정구분명')} (공포 제{_text(law, '공포번호')}호)",
            source_url="https://www.law.go.kr" + _text(law, "법령상세링크") if _text(law, "법령상세링크") else None,
            mst=mst,
        )
        items.append(item)
    for it in items:
        it["raw_text"], it["diff_text"] = _fetch_law_detail(oc, it.pop("mst"))
    return items


def _fetch_law_detail(oc, mst):
    """개정문·제개정이유를 가져온다. 실패해도 목록 수집은 계속."""
    if not mst:
        return "", ""
    try:
        r = requests.get("https://www.law.go.kr/DRF/lawService.do",
                         params={"OC": oc, "target": "law", "MST": mst, "type": "XML"},
                         headers=UA, timeout=TIMEOUT)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        reason = "\n".join((e.text or "").strip() for e in root.iter("제개정이유내용") if e.text)
        rev = "\n".join((e.text or "").strip() for e in root.iter("개정문내용") if e.text)
        return (reason or rev)[:50000], rev[:50000]
    except Exception as e:  # noqa: BLE001
        log.warning("law detail fetch failed: %s", e)
        return "", ""


def collect_rss(source):
    r = requests.get(source.endpoint, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    keywords = [k.strip() for k in (source.search_query or "").split(",") if k.strip()]
    items = []
    for it in root.iter("item"):
        title = _text(it, "title")
        desc = BeautifulSoup(_text(it, "description"), "html.parser").get_text(" ", strip=True)
        if keywords and not any(k in title or k in desc for k in keywords):
            continue
        pub = _text(it, "pubDate")
        pdate = None
        for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                pdate = datetime.strptime(pub, fmt).date()
                break
            except ValueError:
                continue
        items.append(dict(law_name=source.name, change_type="보도자료/고시", title=title,
                          promulgation_date=pdate, raw_text=desc, source_url=_text(it, "link")))
    return items


COLLECTORS = {"LAW_API": collect_law_api, "RSS": collect_rss}


def save_items(source, items):
    new = []
    for it in items:
        h = content_hash(it.get("law_name"), it.get("promulgation_no"), it.get("effective_date"),
                         it.get("title"), it.get("source_url"))
        if LawChange.query.filter_by(content_hash=h).first():
            continue
        lc = LawChange(source_id=source.id if source else None, content_hash=h, status="NEW",
                       **{k: v for k, v in it.items() if hasattr(LawChange, k)})
        db.session.add(lc)
        new.append(lc)
    db.session.flush()
    return new


def run_source(source):
    run = CollectionRun(source_id=source.id, started_at=datetime.now())
    db.session.add(run)
    new = []
    try:
        fn = COLLECTORS.get(source.source_type)
        if not fn:
            raise RuntimeError(f"지원하지 않는 수집 유형: {source.source_type}")
        new = save_items(source, fn(source))
        run.status, run.new_count = "SUCCESS", len(new)
        source.fail_streak = 0
    except Exception as e:  # noqa: BLE001
        run.status, run.error_message = "FAILED", str(e)[:2000]
        source.fail_streak = (source.fail_streak or 0) + 1
        if source.fail_streak >= 3:
            for admin in User.query.filter_by(role="ADMIN", active=True):
                db.session.add(Notification(
                    user_id=admin.id, type="COLLECT_FAIL",
                    message=f"[수집 실패] '{source.name}' {source.fail_streak}회 연속 실패: {str(e)[:150]}",
                    link="/laws/sources"))
    run.finished_at = source.last_run_at = datetime.now()
    db.session.commit()
    return run, new


def run_all(analyze=True):
    """모든 활성 수집원 실행 후 신규 건을 AI 분석 대기열(즉시 분석)에 넣는다."""
    all_new, runs = [], []
    for s in LawSource.query.filter_by(is_active=True).filter(LawSource.source_type != "MANUAL"):
        run, new = run_source(s)
        runs.append(run)
        all_new.extend(new)
    if analyze and all_new:
        from .ai import analyze_law_change
        for lc in all_new:
            analyze_law_change(lc)
    return runs, all_new
