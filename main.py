# -*- coding: utf-8 -*-
"""
행정사 사무소 안내 챗봇 – Kakao i OpenBuilder Skill 서버 (FastAPI)
새 완전판 v2.0 (국적/언어 기능 제거, 안정성 강화, Kakao v2 포맷 엄수)

구성 요약
- 인삿말: 세션 최초 1회 자동 노출 (웰컴 블록 미노출 시도 커버)
- 메뉴(퀵리플라이 고정): 인기 업무 / 전체 업무 / 연락 남기기 / 기타 업무 남기기 / 도움말
- 연락 남기기(정석): 이름 → 연락처 → 업무분류 → 내용 → 접수 저장
- 기타 업무 남기기(간편): 바로 내용만 받아 접수(이름/연락처 미기재 저장)
- 라우팅: 키워드 힌트(비자/체류/출입국 등), 기본 안내
- 포맷: simpleText, listCard만 사용(가이드 위반 방지)
- 운영자 점검: /, /health, /admin/submissions
- 문자열 줄바꿈은 모두 "
" 사용 → f-string SyntaxError 방지
"""

import os
import re
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# ==============================
# 기본 설정
# ==============================
SERVICE_NAME = os.getenv("SERVICE_NAME", "행정사 사무소")
KST = timezone(timedelta(hours=9))

app = FastAPI(title=f"{SERVICE_NAME} Kakao Skill Server")

# ==============================
# 메모리 스토어(데모)
# ==============================
sessions: Dict[str, Dict[str, Any]] = {}
# sessions[user_key] = {
#   "greeted": bool,
#   "stage": None | "contact:name" | "contact:phone" | "contact:category" | "contact:details",
#   "contact": {"name": str, "phone": str, "category": str, "details": str}
# }
submissions: List[Dict[str, Any]] = []  # 운영 환경에선 DB/시트 사용 권장

# ==============================
# Kakao 응답 빌더
# ==============================

def q(label: str, message_text: Optional[str] = None) -> Dict[str, Any]:
    return {"label": label, "action": "message", "messageText": message_text or label}


def simple_text(text: str) -> Dict[str, Any]:
    return {"simpleText": {"text": text}}


def list_card(header_title: str, items: List[Tuple[str, str]]) -> Dict[str, Any]:
    return {
        "listCard": {
            "header": {"title": header_title},
            "items": [{"title": t[:50], "description": d[:100]} for t, d in items],
        }
    }


def make_response(outputs: List[Dict[str, Any]], quick_replies: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {"version": "2.0", "template": {"outputs": outputs, "quickReplies": quick_replies or []}}

# ==============================
# 카탈로그
# ==============================
POPULAR = [
    "출입국·비자", "일반음식점 영업신고", "행정심판/이의신청/진정", "내용증명·사실확인서", "정보공개청구"
]

SERVICE_CATALOG: Dict[str, Dict[str, Any]] = {
    # 인기업무 – 상세 안내
    "출입국·비자": {
        "desc": "체류연장, 자격변경, 초청장, 사증발급인정서 등 절차·서류 안내. 사안별 보완 포인트를 상담으로 설계합니다.",
        "examples": ["E-7 체류기간 연장", "F-2/F-5 자격변경", "C-3 초청장/사증발급인정서", "외국인등록·체류지 변경"],
        "need": ["여권/ARC 사본", "재직·소득증빙", "주소지 증빙", "초청/고용 서류"],
    },
    "일반음식점 영업신고": {
        "desc": "보건소 신고 전 시설기준 점검, 위생교육 확인, 임대차·건축물대장 등 기초서류 정리와 현장 보완 포인트 안내.",
        "examples": ["시설기준 체크리스트", "위생교육 이수 경로", "간판·배수·환기 보완"],
        "need": ["신분증", "임대차계약서/소유증빙", "건축물대장", "소방·구청 확인서류(필요시)"],
    },
    "행정심판/이의신청/진정": {
        "desc": "처분취소·무효확인, 이의신청, 진정 제기 전략 수립 및 입증자료 구조화.",
        "examples": ["학교폭력 처분 불복", "영업정지·과태료 이의", "부작위 위법확인"],
        "need": ["처분서/통지서", "사실관계 메모", "증빙(사진/영상/녹취/공문)", "관련 법령·내부지침"],
    },
    "내용증명·사실확인서": {
        "desc": "분쟁 예방/대응을 위한 통지 문서 및 사실구조화. 감정 배제, 쟁점 중심 구성.",
        "examples": ["채권·임대차 통지", "하자보수 요청", "사실확인서·진술서"],
        "need": ["당사자 인적사항", "타임라인", "증빙(계약·송금·대화기록)", "요청사항 요지"],
    },
    "정보공개청구": {
        "desc": "공개청구·이의신청 구조, 범위 설계, 비공개사유 대응 포인트.",
        "examples": ["감사결과/처분서", "용역계약·입찰자료", "회의록·결재문서"],
        "need": ["목적·활용계획", "소관기관 특정", "기간·키워드", "비공개 예상사유 검토"],
    },
    # 요약 업무(라벨만)
    "법인/사업자": {"desc": "법인설립·정관·등기 이후 인허가 연계"},
    "공장설립/개발행위": {"desc": "입지검토, 인허가 협의, 개발행위·공장등록"},
    "건설업/폐기물/에너지": {"desc": "면허·변경·양도양수, 폐기물처리업, 태양광 인허가"},
    "운전면허/벌점": {"desc": "행정처분 이의, 교육·특례 검토"},
    "학교폭력": {"desc": "분쟁조정·행정심판·서면 대응 구조화"},
    "외국인등록/체류": {"desc": "외국인등록, 체류지 변경, 가족초청"},
    "민원/진정": {"desc": "공사소음, 환경, 도로·안전 민원 서면 구성"},
}

ALL_SERVICE_NAMES = list(SERVICE_CATALOG.keys())

# ==============================
# 세션 & 인삿말
# ==============================

def ensure_session(user_key: str) -> Dict[str, Any]:
    if user_key not in sessions:
        sessions[user_key] = {"greeted": False, "stage": None, "contact": {}}
    return sessions[user_key]


def reset_contact_flow(state: Dict[str, Any]) -> None:
    state["stage"] = None
    state["contact"] = {}


def greeting_text() -> str:
    return (
        f"안녕하세요, {SERVICE_NAME}입니다.
"
        "업무를 직접 처리하진 않지만, 정확히 파악해 빠르게 연결해 드립니다.

"
        "• 인기 업무 / 전체 업무
"
        "• 연락 남기기 (이름·연락처·요청내용)
"
        "• 기타 업무 남기기 (자유기술)

"
        "필요하신 메뉴를 선택해 주세요."
    )

# ==============================
# 연락 남기기 – 슬롯 채우기
# ==============================

def start_contact_flow() -> List[Dict[str, Any]]:
    return [simple_text("연락 남기기 절차를 시작합니다.
이름을 입력해 주세요.")]


def handle_contact_stage(user_key: str, utterance: str):
    state = ensure_session(user_key)
    contact = state["contact"]

    if state["stage"] is None:
        state["stage"] = "contact:name"
        return start_contact_flow(), False

    if state["stage"] == "contact:name":
        contact["name"] = utterance.strip()
        state["stage"] = "contact:phone"
        return [simple_text("연락처(전화번호)를 입력해 주세요.")], False

    if state["stage"] == "contact:phone":
        phone = re.sub(r"[^0-9+\-]", "", utterance)
        contact["phone"] = phone
        state["stage"] = "contact:category"
        return [
            simple_text("어떤 업무에 관한 문의인지 선택하거나 입력해 주세요."),
            list_card("업무 분류 예시", [(n, SERVICE_CATALOG[n]["desc"]) for n in POPULAR]),
        ], False

    if state["stage"] == "contact:category":
        contact["category"] = utterance.strip()
        state["stage"] = "contact:details"
        return [simple_text("간단한 내용(사실관계·희망사항)을 적어 주세요.")], False

    if state["stage"] == "contact:details":
        contact["details"] = utterance.strip()
        submissions.append({"ts": datetime.now(KST).isoformat(), "user_key": user_key, **contact})
        reset_contact_flow(state)
        return [simple_text("접수가 완료되었습니다. 상담사가 확인 후 연락드리겠습니다.")], True

    reset_contact_flow(state)
    return [simple_text("연락 남기기 흐름이 초기화되었습니다. '연락 남기기'로 다시 시작해 주세요.")], True

# ==============================
# 라우팅
# ==============================
MAIN_QUICK = [q("인기 업무"), q("전체 업무"), q("연락 남기기"), q("기타 업무 남기기"), q("도움말")]


def handle_intent(user_key: str, utterance: str) -> Dict[str, Any]:
    u = (utterance or "").strip()
    state = ensure_session(user_key)

    # 1) 진행 중 접수 흐름 우선 처리
    if state["stage"] and state["stage"].startswith("contact:"):
        outputs, _done = handle_contact_stage(user_key, u)
        return make_response(outputs, MAIN_QUICK)

    # 2) 공통 메뉴
    if u in ("도움말", "help", "사용법"):
        return make_response([simple_text(
            "이용 방법:
"
            "• '인기 업무' 또는 '전체 업무'로 안내 확인
"
            "• '연락 남기기'로 이름·연락처·업무와 내용을 남기면 상담사가 연락
"
            "• '기타 업무 남기기'는 분류가 애매할 때 자유기술로 남기면 됩니다.
"
            "• 챗봇은 절차를 대신 진행하지 않으며, 정확한 연결과 준비를 돕습니다."
        )], MAIN_QUICK)

    # 3) 연락 남기기(정석)
    if u in ("연락 남기기", "상담 연결", "상담 신청"):
        ensure_session(user_key)["stage"] = None
        outputs, _ = handle_contact_stage(user_key, u)
        return make_response(outputs, [q("취소"), *MAIN_QUICK])

    # 4) 기타 업무 남기기(간편) → 바로 내용 입력
    if u in ("기타 업무 남기기", "기타업무", "기타"):
        st = ensure_session(user_key)
        st["stage"] = "contact:details"
        st["contact"] = {
            "name": st["contact"].get("name", "") or "(미기재)",
            "phone": st["contact"].get("phone", "") or "(미기재)",
            "category": "기타",
        }
        return make_response([simple_text("기타 업무로 접수합니다.
자유롭게 내용을 적어 주세요. (이후 상담사가 연락드립니다)")], [q("취소"), *MAIN_QUICK])

    # 5) 취소
    if u in ("취소", "그만"):
        reset_contact_flow(ensure_session(user_key))
        return make_response([simple_text("진행을 취소했습니다.")], MAIN_QUICK)

    # 6) 인기/전체 카탈로그
    if u in ("인기 업무", "인기"):
        items = [(name, SERVICE_CATALOG[name]["desc"]) for name in POPULAR]
        return make_response([list_card("인기 업무", items), simple_text("궁금한 항목명을 입력하면 자세히 안내합니다. 예) 출입국·비자")], MAIN_QUICK)

    if u in ("전체 업무", "전체", "목록"):
        outputs = [simple_text("전체 업무 목록입니다.")]
        chunk, lines = [], []
        for name in ALL_SERVICE_NAMES:
            lines.append(f"• {name} – {SERVICE_CATALOG[name]['desc']}")
            if len(lines) == 6:
                chunk.append("
".join(lines)); lines = []
        if lines:
            chunk.append("
".join(lines))
        outputs += [simple_text(c) for c in chunk]
        outputs.append(simple_text("필요한 항목명을 입력하면 상세를 보여드립니다."))
        return make_response(outputs, MAIN_QUICK)

    # 7) 상세 항목 안내(simpleText)
    if u in SERVICE_CATALOG:
        svc = SERVICE_CATALOG[u]
        body = svc.get("desc", "")
        ex = svc.get("examples", [])
        need = svc.get("need", [])
        if ex:
            body += "

[예시]
- " + "
- ".join(ex)
        if need:
            body += "

[준비서류]
- " + "
- ".join(need)
        return make_response([simple_text(f"[{u}]
{body}")], [q("연락 남기기"), *MAIN_QUICK])

    # 8) 키워드 힌트 라우팅
    if any(k in u for k in ["비자", "체류", "출입국", "외국인"]):
        return handle_intent(user_key, "출입국·비자")
    if any(k in u for k in ["음식", "보건소", "영업신고"]):
        return handle_intent(user_key, "일반음식점 영업신고")
    if any(k in u for k in ["심판", "이의", "진정", "불복"]):
        return handle_intent(user_key, "행정심판/이의신청/진정")
    if any(k in u for k in ["내용증명", "사실확인", "진술"]):
        return handle_intent(user_key, "내용증명·사실확인서")
    if any(k in u for k in ["정보공개", "청구", "비공개"]):
        return handle_intent(user_key, "정보공개청구")

    # 9) 기타업무 유도
    return make_response([
        simple_text(
            "요청하신 사안을 표준 분류로 찾지 못했습니다.
'기타 업무 남기기'로 내용을 남겨 주시면 확인 후 연락드리겠습니다."
        )
    ], [q("기타 업무 남기기"), *MAIN_QUICK])

# ==============================
# 인입 라우트
# ==============================

@app.post("/message")
async def kakao_message(req: Request):
    try:
        data = await req.json()
        user_key = data.get("userRequest", {}).get("user", {}).get("id") or \
                   data.get("userRequest", {}).get("user", {}).get("properties", {}).get("botUserKey") or \
                   "anonymous"
        utterance = (data.get("userRequest", {}).get("utterance") or "").strip()

        state = ensure_session(user_key)
        outputs: List[Dict[str, Any]] = []

        # 세션 최초 1회 인사
        if not state.get("greeted"):
            outputs.append(simple_text(greeting_text()))
            state["greeted"] = True

        # 본문 라우팅
        intent_resp = handle_intent(user_key, utterance if utterance else "메뉴")

        # 결합
        combined_outputs = outputs + intent_resp["template"]["outputs"]
        quick_replies = intent_resp["template"].get("quickReplies", MAIN_QUICK)
        return JSONResponse(make_response(combined_outputs, quick_replies))

    except Exception as e:
        # Kakao 포맷 유지하여 오류 노출
        return JSONResponse(make_response([simple_text(f"오류가 발생했습니다: {str(e)}")], MAIN_QUICK))

# ==============================
# 운영자 점검 API
# ==============================

@app.get("/")
async def root():
    return {"ok": True, "service": SERVICE_NAME, "time": datetime.now(KST).isoformat()}


@app.get("/health")
async def health():
    return {"status": "UP"}


@app.get("/admin/submissions")
async def admin_submissions():
    return {"count": len(submissions), "items": submissions[-50:]}
