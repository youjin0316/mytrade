"""최소한의 Notion REST 클라이언트 (읽기 전용 보호 장치 포함)."""
from __future__ import annotations

import time

import requests

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"


def norm(id_: str) -> str:
    return id_.replace("-", "").lower()


class ReadOnlyViolation(RuntimeError):
    pass


class Notion:
    def __init__(self, token: str):
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Notion-Version": VERSION,
            "Content-Type": "application/json",
        })
        # 쓰기 금지 대상: 매매일기·매매일지 DB와 그 행(page)들
        self.protected: set[str] = set()

    # ---------- 보호 ----------
    def protect(self, *ids: str) -> None:
        self.protected.update(norm(i) for i in ids if i)

    def _guard(self, id_: str) -> None:
        if norm(id_) in self.protected:
            raise ReadOnlyViolation(f"읽기 전용 대상에 쓰기 시도: {id_}")

    # ---------- HTTP ----------
    def _req(self, method: str, path: str, **kw):
        for attempt in range(6):
            r = self.s.request(method, API + path, timeout=30, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(float(r.headers.get("Retry-After", 1 + attempt * 2)))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Notion {method} {path} → {r.status_code}: {r.text}")
            return r.json()
        r.raise_for_status()

    # ---------- 읽기 ----------
    def children(self, block_id: str) -> list[dict]:
        out, cursor = [], None
        while True:
            q = {"page_size": 100}
            if cursor:
                q["start_cursor"] = cursor
            res = self._req("GET", f"/blocks/{block_id}/children", params=q)
            out += res["results"]
            if not res.get("has_more"):
                return out
            cursor = res["next_cursor"]

    def query_db(self, db_id: str) -> list[dict]:
        out, cursor = [], None
        while True:
            body = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            res = self._req("POST", f"/databases/{db_id}/query", json=body)
            out += res["results"]
            if not res.get("has_more"):
                return out
            cursor = res["next_cursor"]

    def get_db(self, db_id: str) -> dict:
        return self._req("GET", f"/databases/{db_id}")

    # ---------- 쓰기 (보호 대상 차단) ----------
    def append(self, parent_id: str, blocks: list[dict], after: str | None = None) -> list[dict]:
        self._guard(parent_id)
        body: dict = {"children": blocks}
        if after:
            body["after"] = after
        return self._req("PATCH", f"/blocks/{parent_id}/children", json=body)["results"]

    def update_block(self, block_id: str, payload: dict) -> dict:
        self._guard(block_id)
        return self._req("PATCH", f"/blocks/{block_id}", json=payload)

    def delete_block(self, block_id: str) -> dict:
        self._guard(block_id)
        return self._req("DELETE", f"/blocks/{block_id}")

    def create_db(self, parent_page: str, title: str, properties: dict) -> dict:
        self._guard(parent_page)
        return self._req("POST", "/databases", json={
            "parent": {"type": "page_id", "page_id": parent_page},
            "is_inline": True,
            "title": [{"type": "text", "text": {"content": title}}],
            "properties": properties,
        })

    def update_db(self, db_id: str, properties: dict) -> dict:
        self._guard(db_id)
        return self._req("PATCH", f"/databases/{db_id}", json={"properties": properties})

    def create_page(self, db_id: str, properties: dict) -> dict:
        self._guard(db_id)
        return self._req("POST", "/pages", json={
            "parent": {"database_id": db_id}, "properties": properties})

    def update_page(self, page_id: str, properties: dict) -> dict:
        self._guard(page_id)
        return self._req("PATCH", f"/pages/{page_id}", json={"properties": properties})

    def archive_page(self, page_id: str) -> dict:
        self._guard(page_id)
        return self._req("PATCH", f"/pages/{page_id}", json={"archived": True})


# ---------- 프로퍼티/리치텍스트 헬퍼 ----------
def plain(rich: list[dict]) -> str:
    return "".join(r.get("plain_text", "") for r in rich or [])


def prop_text(p: dict | None) -> str:
    if not p:
        return ""
    t = p.get("type")
    if t in ("title", "rich_text"):
        return plain(p[t]).strip()
    if t == "select":
        return (p["select"] or {}).get("name", "")
    if t == "number":
        return "" if p["number"] is None else str(p["number"])
    if t == "date":
        return ((p["date"] or {}).get("start") or "")[:10]
    return ""


def prop_num(p: dict | None) -> float:
    return float(p["number"]) if p and p.get("type") == "number" and p["number"] is not None else 0.0


def rt(text: str, link: str | None = None, bold: bool = False) -> dict:
    d: dict = {"type": "text", "text": {"content": text}}
    if link:
        d["text"]["link"] = {"url": link}
    if bold:
        d["annotations"] = {"bold": True}
    return d


def copy_rich(rich: list[dict]) -> list[dict]:
    """읽어온 rich_text를 쓰기용 형식으로 변환 (서식 유지)."""
    out = []
    for r in rich or []:
        d = {"type": "text", "text": {"content": r.get("plain_text", "")},
             "annotations": r.get("annotations", {})}
        if r.get("href"):
            d["text"]["link"] = {"url": r["href"]}
        out.append(d)
    return out
