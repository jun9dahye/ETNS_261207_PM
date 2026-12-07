"""통합 테스트: 데모 seed → 전체 화면 렌더링, 권한, 업로드, 시뮬레이션, 문서 생성."""
import io

from openpyxl import Workbook

from app.extensions import db
from app.models import (Client, LawChange, ImpactAssessment, ActionItem, Simulation, GeneratedDocument, User,
                        DocTemplate, PayrollSnapshot)
from conftest import login


def test_seed_results(app):
    assert Client.query.count() == 3
    lcs = LawChange.query.all()
    assert len(lcs) == 3
    mw = next(l for l in lcs if "최저임금" in l.law_name)
    a = mw.latest_analysis
    assert "WAGE_MIN" in a.categories
    assert any(p["code"] == "MIN_WAGE_HOURLY" and p["new"] == "10700" for p in a.parameters)
    nps = next(l for l in lcs if "국민연금" in l.law_name).latest_analysis
    assert any(p["code"] == "NPS_RATE" and p["new"] == "10" for p in nps.parameters)
    leave = next(l for l in lcs if "남녀" in l.law_name).latest_analysis
    assert leave.conditions.get("min_employee_count") == 5
    assert ImpactAssessment.query.count() == 6
    assert ActionItem.query.count() > 0
    sim = Simulation.query.first()
    assert sim.status == "DONE" and float(sim.summary["diff_cost"]) > 0


def test_impact_min_wage_count_matches_manual(app):
    """인수기준 4: 영향 인원 = 수작업 계산."""
    from decimal import Decimal as D
    c = Client.query.filter_by(biz_reg_no="000-00-00001").first()
    ia = [i for i in ImpactAssessment.query.filter_by(client_id=c.id) if "최저임금" in i.analysis.law_change.law_name][0]
    incl = {w.code for w in c.wage_items if w.in_min_wage}
    manual = 0
    for r in c.latest_snapshot.records:
        s = sum(D(v) for k, v in r.items.items() if k in incl)
        hours = D("209") if r.weekly_hours == 40 else (D(str(r.weekly_hours)) * D("1.2") * 365 / 7 / 12).quantize(D("0.01"))
        if s / hours < D("10700"):
            manual += 1
    assert ia.affected_count == manual


def test_all_pages_render(client, app):
    login(client)
    c = Client.query.first()
    lc = LawChange.query.first()
    ia = ImpactAssessment.query.first()
    sim = Simulation.query.first()
    act = ActionItem.query.first()
    urls = ["/", "/laws/", f"/laws/{lc.id}", "/laws/new", "/laws/sources", "/clients/", "/clients/new",
            f"/clients/{c.id}/edit", f"/clients/{c.id}/upload", "/impacts/", f"/impacts/{ia.id}",
            "/simulations/", "/simulations/new", f"/simulations/new?client_id={c.id}", f"/simulations/{sim.id}",
            f"/simulations/compare?ids={sim.id}", "/documents/", "/documents/new", f"/documents/new?client_id={c.id}",
            "/actions/", "/actions/?view=kanban", "/actions/new", f"/actions/{act.id}", "/admin/users",
            "/admin/params", "/admin/templates", "/admin/templates?edit=1", "/admin/logs", "/notifications",
            "/me/password", "/api/laws", "/api/dashboard/summary", "/api/impacts/matrix", "/api/actions",
            f"/clients/{c.id}/snapshots/{c.latest_snapshot.id}"]
    for tab in ["overview", "rule", "wage", "erp", "data", "impact", "sim", "docs", "actions"]:
        urls.append(f"/clients/{c.id}?tab={tab}")
    for u in urls:
        r = client.get(u)
        assert r.status_code == 200, (u, r.status_code, r.data[:500])
    r = client.get(f"/simulations/{sim.id}/export")
    assert r.status_code == 200 and r.data[:2] == b"PK"


def test_permissions(client, app):
    login(client, "viewer@paylaw.local", "Viewer1234!")
    assert client.get("/admin/users").status_code == 403
    assert client.get("/clients/new").status_code == 403
    c = Client.query.first()
    assert client.post(f"/clients/{c.id}/rule", data={}).status_code == 403
    client.get("/logout")
    # 컨설턴트는 배정되지 않은 고객사에 접근 불가
    login(client, "consultant@paylaw.local", "Consult1234!")
    me = User.query.filter_by(email="consultant@paylaw.local").first()
    other = [x for x in Client.query.all() if me not in x.consultants][0]
    mine = [x for x in Client.query.all() if me in x.consultants][0]
    assert client.get(f"/clients/{other.id}").status_code == 403
    assert client.get(f"/clients/{mine.id}").status_code == 200


def test_upload_flow(client, app):
    login(client)
    c = Client.query.filter_by(biz_reg_no="000-00-00003").first()
    wb = Workbook()
    ws = wb.active
    ws.append(["사번", "부서", "기본급", "식대", "연장시간"])
    ws.append(["A1", "개발", 3000000, 200000, 5])
    ws.append(["A2", "개발", "abc", 200000, 0])     # 오류 행
    ws.append(["A1", "개발", 3100000, 200000, 0])   # 중복 사번
    ws.append(["A3", "지원", 2500000, 200000, 0])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    r = client.post(f"/clients/{c.id}/upload", data={"file": (buf, "pay.xlsx")}, content_type="multipart/form-data")
    assert r.status_code == 200 and "컬럼 매핑".encode() in r.data
    import re
    token = re.search(rb'name="token" value="([^"]+)"', r.data).group(1).decode()
    form = {"token": token, "filename": "pay.xlsx", "base_month": "2026-12", "fixed_emp_key": "사번",
            "fixed_department": "부서", "fixed_ot_hours": "연장시간", "item_BASE": "기본급", "item_MEAL": "식대",
            "save_mapping": "1"}
    r = client.post(f"/clients/{c.id}/upload/import", data=form)
    assert "오류".encode() in r.data      # 검증 결과 화면
    form["confirm"] = "1"
    r = client.post(f"/clients/{c.id}/upload/import", data=form, follow_redirects=True)
    snap = PayrollSnapshot.query.filter_by(client_id=c.id, base_month="2026-12").first()
    assert snap and snap.row_count == 2


def test_upload_blocks_rrn(client, app):
    login(client)
    c = Client.query.first()
    data = "사번,주민등록번호,기본급\nA1,900101-1234567,3000000\n".encode("utf-8")
    r = client.post(f"/clients/{c.id}/upload", data={"file": (io.BytesIO(data), "p.csv")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "거부".encode() in r.data


def test_simulation_and_documents(client, app):
    login(client)
    c = Client.query.filter_by(biz_reg_no="000-00-00002").first()
    snap = c.latest_snapshot
    r = client.post("/simulations/new", data={"client_id": c.id, "snapshot_id": snap.id, "name": "t",
                                              "whatif_pcts": "3,5", "strategy": "raise_base"})
    assert r.status_code == 302 and "compare" in r.headers["Location"]
    sims = Simulation.query.filter_by(client_id=c.id).all()
    assert len(sims) == 2 and all(s.status == "DONE" for s in sims)
    assert float(sims[1].summary["diff_cost"]) >= float(sims[0].summary["diff_cost"])
    # 문서 6종 생성
    ia = ImpactAssessment.query.filter_by(client_id=c.id).first()
    for t in DocTemplate.query.all():
        r = client.post("/documents/new", data={"client_id": c.id, "template_id": t.id,
                                                "analysis_id": ia.law_analysis_id, "simulation_id": sims[0].id})
        assert r.status_code == 302, t.code
    docs = GeneratedDocument.query.filter_by(client_id=c.id).all()
    assert len(docs) == 6
    for d in docs:
        assert c.name in d.content and "참고용" in d.content
        assert client.get(f"/documents/{d.id}").status_code == 200
        assert client.get(f"/documents/{d.id}/download/docx").status_code == 200
    d = docs[0]
    client.post(f"/documents/{d.id}/edit", data={"content": d.content + "\n추가 문단"})
    client.post(f"/documents/{d.id}/status", data={"to": "IN_REVIEW"})
    client.post(f"/documents/{d.id}/status", data={"to": "APPROVED"})
    db.session.refresh(d)
    assert d.version == 2 and d.status == "APPROVED" and len(d.history) == 1
    # 일괄 생성
    tpl = DocTemplate.query.filter_by(code="DOC_NOTICE").first()
    before = GeneratedDocument.query.count()
    client.post("/documents/new", data={"template_id": tpl.id, "analysis_id": ia.law_analysis_id, "batch": "1"})
    assert GeneratedDocument.query.count() > before


def test_review_and_action_flow(client, app):
    login(client, "reviewer@paylaw.local", "Review1234!")
    lc = LawChange.query.filter_by(status="ANALYZED").first()
    a = lc.latest_analysis
    import json
    r = client.post(f"/laws/analysis/{a.id}/review", data={
        "decision": "approve", "summary": a.summary, "categories": a.categories, "impact_level": "MEDIUM",
        "effective_date": "2027-02-23", "parameters": "[]", "conditions": json.dumps(a.conditions)})
    assert r.status_code == 302
    db.session.refresh(lc)
    assert lc.status == "REVIEWED"
    small = Client.query.filter_by(biz_reg_no="000-00-00003").first()
    ia = ImpactAssessment.query.filter_by(client_id=small.id, law_analysis_id=a.id).first()
    assert ia.applicability == "NOT_APPLICABLE"     # 상시 4명 < 5명
    client.get("/logout")
    login(client)
    act = ActionItem.query.first()
    r = client.patch(f"/api/actions/{act.id}", json={"status": "DONE"})
    assert r.status_code == 200 and r.json["data"]["status"] == "DONE"
    assert act.comments


def test_manual_law_and_notifications(client, app):
    login(client)
    r = client.post("/laws/new", data={"law_name": "소득세법 시행령", "title": "식대 비과세 한도 변경 테스트",
                                       "raw_text": "식대 비과세 한도를 월 25만원으로 한다. 2027년 3월 1일부터 시행한다."},
                    follow_redirects=True)
    assert r.status_code == 200
    lc = LawChange.query.filter_by(law_name="소득세법 시행령").first()
    a = lc.latest_analysis
    assert "TAX" in a.categories
    assert any(p["code"] == "MEAL_NONTAX_LIMIT" and p["new"] == "250000" for p in a.parameters)
    from app.services.notify import generate_notifications
    from datetime import date, timedelta
    act = ActionItem.query.filter(ActionItem.assignee_id.isnot(None)).first()
    act.due_date = date.today() - timedelta(days=1)
    db.session.commit()
    msgs = generate_notifications()
    assert any("기한 초과" in m for m in msgs)
