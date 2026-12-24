#!/usr/bin/env python3
"""Datadog 모니터 조회 / 내려받기 / 수정 (표준 라이브러리만 사용)

사용법: scripts/datadog-menu.sh 에서 호출한다. 직접 실행할 때는
  python scripts/datadog.py stored   키가 준비돼 있으면 종료 코드 0
  python scripts/datadog.py menu     메뉴 실행
  python scripts/datadog.py logout   Windows 자격 증명 관리자에 저장한 키 삭제

키는 환경변수(DD_SITE, DD_API_KEY, DD_APP_KEY) 또는 Windows 자격 증명 관리자에서만 읽는다.
화면에 출력하거나 파일에 쓰지 않는다.
"""
import copy
import csv
import ctypes
import datetime
import difflib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out" / "datadog"  # gitignore 대상
# 다른 조직의 키로 잘못 수정하는 일을 막기 위한 확인용 이름
EXPECTED_ORG = os.environ.get("DD_EXPECTED_ORG", "SHINSEGAE")
PAGE_SIZE = 200
EXIT_BAD_KEY = 3  # datadog-menu.sh 가 키를 다시 입력받는다


class DatadogError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# ---------- Windows 자격 증명 관리자 ----------

CRED_TARGET = "ssg-auto-repo/datadog"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _advapi():
    dll = ctypes.WinDLL("advapi32", use_last_error=True)
    dll.CredReadW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(CREDENTIALW)),
    ]
    dll.CredReadW.restype = wintypes.BOOL
    dll.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    dll.CredWriteW.restype = wintypes.BOOL
    dll.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    dll.CredDeleteW.restype = wintypes.BOOL
    dll.CredFree.argtypes = [ctypes.c_void_p]
    dll.CredFree.restype = None
    return dll


def cred_read():
    dll = _advapi()
    ptr = ctypes.POINTER(CREDENTIALW)()
    if not dll.CredReadW(CRED_TARGET, CRED_TYPE_GENERIC, 0, ctypes.byref(ptr)):
        err = ctypes.get_last_error()
        if err == ERROR_NOT_FOUND:
            return None
        raise ctypes.WinError(err)
    try:
        cred = ptr.contents
        return json.loads(ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize))
    finally:
        dll.CredFree(ptr)


def cred_write(creds):
    blob = json.dumps(creds).encode("utf-8")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    cred = CREDENTIALW()
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = CRED_TARGET
    cred.UserName = creds["site"]
    cred.CredentialBlobSize = len(blob)
    cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    if not _advapi().CredWriteW(ctypes.byref(cred), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def cred_delete():
    if _advapi().CredDeleteW(CRED_TARGET, CRED_TYPE_GENERIC, 0):
        return True
    err = ctypes.get_last_error()
    if err == ERROR_NOT_FOUND:
        return False
    raise ctypes.WinError(err)


def load_creds():
    """(키 정보, 저장된 키인지 여부). 없으면 (None, False)."""
    env = {
        "site": os.environ.get("DD_SITE", "").strip(),
        "api_key": os.environ.get("DD_API_KEY", "").strip(),
        "app_key": os.environ.get("DD_APP_KEY", "").strip(),
    }
    if all(env.values()):
        return env, False
    saved = cred_read()
    return (saved, True) if saved else (None, False)


# ---------- API ----------

class Client:
    def __init__(self, creds):
        self.site = creds["site"]
        self.base = f"https://api.{self.site}"
        self._headers = {
            "DD-API-KEY": creds["api_key"],
            "DD-APPLICATION-KEY": creds["app_key"],
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def call(self, method, path, body=None, app_key=True):
        headers = {k: v for k, v in self._headers.items() if app_key or k != "DD-APPLICATION-KEY"}
        data = None if body is None else json.dumps(body).encode("utf-8")
        for attempt in range(3):
            req = urllib.request.Request(
                self.base + path, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 2:
                    try:
                        wait = int(float(e.headers.get("X-RateLimit-Reset") or 5))
                    except ValueError:
                        wait = 5
                    wait = min(max(wait, 1), 60)
                    print(f"[API] 호출 한도 초과. {wait}초 뒤 다시 시도합니다.")
                    time.sleep(wait)
                    continue
                raise DatadogError(e.code, self._error_text(e)) from None
            except (urllib.error.URLError, TimeoutError) as e:
                raise DatadogError(0, f"연결 실패: {getattr(e, 'reason', e)}") from None

    @staticmethod
    def _error_text(e):
        text = e.read().decode("utf-8", "replace")
        try:
            errors = json.loads(text).get("errors", text)
            if isinstance(errors, list):
                errors = "; ".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
                                   for x in errors)
            text = str(errors)
        except (ValueError, AttributeError):
            pass
        return f"HTTP {e.code}: {text[:1000]}"

    def monitors(self):
        result, page = [], 0
        while True:
            batch = self.call("GET", f"/api/v1/monitor?page={page}&page_size={PAGE_SIZE}")
            result.extend(batch)
            if len(batch) < PAGE_SIZE:
                return result
            page += 1

    def monitor(self, monitor_id):
        return self.call("GET", f"/api/v1/monitor/{monitor_id}")

    def url(self, monitor_id):
        host = self.site if self.site.count(".") > 1 else f"app.{self.site}"
        return f"https://{host}/monitors/{monitor_id}"


def authenticate(client):
    """API 키 → 앱 키 → 조직 이름 순서로 확인하고 (조직, 사용자)를 돌려준다."""
    try:
        client.call("GET", "/api/v1/validate", app_key=False)  # API 키만 따로 검사
    except DatadogError as e:
        if e.status in (401, 403):
            raise DatadogError(e.status, f"API 키가 올바르지 않거나 사이트({client.site})가 다릅니다. ({e})")
        raise
    try:
        me = client.call("GET", "/api/v2/current_user")
    except DatadogError as e:
        if e.status in (401, 403):
            raise DatadogError(e.status, f"Application 키가 올바르지 않거나 권한(scope)이 부족합니다. ({e})")
        raise
    attrs = me.get("data", {}).get("attributes", {})
    user = attrs.get("handle") or attrs.get("email") or attrs.get("name") or "?"
    org = next((i.get("attributes", {}).get("name") for i in me.get("included", [])
                if i.get("type") == "orgs"), None)
    if (org or "").strip().casefold() != EXPECTED_ORG.casefold():
        raise DatadogError(0, f"조직 이름이 다릅니다 (기대 {EXPECTED_ORG} / 실제 {org or '확인 불가'}). "
                              "이 조직이 맞다면 환경변수 DD_EXPECTED_ORG 로 이름을 지정하세요.")
    return org, user


# ---------- 표시 / 저장 ----------

def is_muted(m):
    return bool((m.get("options") or {}).get("silenced"))


def looks_prod(m):
    text = " ".join([m.get("name") or "", m.get("query") or "", *(m.get("tags") or [])])
    return bool(re.search(r"(?<![a-z])(prd|prod|production)(?![a-z])|운영", text, re.I))


def print_list(monitors):
    print(f"{'ID':<14}{'상태':<10}{'유형':<24}이름")  # 한글은 화면에서 두 칸을 차지한다
    for m in sorted(monitors, key=lambda x: (x.get("name") or "").casefold()):
        mark = " (음소거)" if is_muted(m) else ""
        print(f"{m['id']:<14}{m.get('overall_state') or '-':<12}{m.get('type') or '-':<26}"
              f"{m.get('name')}{mark}")
    counts = {}
    for m in monitors:
        state = m.get("overall_state") or "-"
        counts[state] = counts.get(state, 0) + 1
    summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    print(f"\n총 {len(monitors)}개" + (f" ({summary})" if summary else ""))


def search(monitors, word):
    word = word.casefold()
    return [m for m in monitors
            if word in " ".join([str(m["id"]), m.get("name") or "", m.get("query") or "",
                                 *(m.get("tags") or [])]).casefold()]


def csv_safe(value):
    """Excel 이 '@slack-...' 같은 값을 수식으로 해석하지 않게 한다. 원본 값은 JSON 파일에 있다."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def export(client, monitors):
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = OUT / f"monitors-{stamp}.json"
    csv_path = OUT / f"monitors-{stamp}.csv"
    json_path.write_text(json.dumps(monitors, ensure_ascii=False, indent=2), encoding="utf-8")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ID", "이름", "유형", "상태", "음소거", "우선순위", "Critical", "Warning",
                    "쿼리", "알림 메시지", "알림 대상", "태그", "생성자", "생성일", "수정일", "URL"])
        for m in monitors:
            th = (m.get("options") or {}).get("thresholds") or {}
            message = m.get("message") or ""
            targets = " ".join(dict.fromkeys(re.findall(r"(?<!\S)@[^\s,}]+", message)))
            w.writerow([csv_safe(v) for v in [
                m["id"], m.get("name"), m.get("type"), m.get("overall_state"),
                "Y" if is_muted(m) else "", m.get("priority"), th.get("critical"), th.get("warning"),
                m.get("query"), message, targets, ", ".join(m.get("tags") or []),
                (m.get("creator") or {}).get("handle"), m.get("created"), m.get("modified"),
                client.url(m["id"])]])
    print(f"{len(monitors)}개를 저장했습니다.")
    print(f"  Excel용: {csv_path}")
    print(f"  원본:    {json_path}")


# ---------- 수정 ----------

# 쿼리 맨 끝의 비교 조건 (예: "... > 90")
QUERY_TAIL = re.compile(r"(>=|<=|==|!=|>|<)(\s*)(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*$")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?$")


def to_number(text):
    value = float(text)
    return int(value) if value.is_integer() else value


def edit_text(monitor_id, text):
    """여러 줄 메시지는 메모장에서 고친다."""
    folder = OUT / "edit"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{monitor_id}.message.txt"
    path.write_text(text, encoding="utf-8")
    print(f"메모장에서 메시지를 고친 뒤 저장하세요: {path}")
    subprocess.Popen(["notepad.exe", str(path)])
    input("저장했으면 Enter: ")
    result = path.read_text(encoding="utf-8-sig")
    path.unlink()
    return result


def edit_thresholds(m):
    options = m.setdefault("options", {})
    th = dict(options.get("thresholds") or {})
    query = m.get("query") or ""
    keys = ["critical", "warning"] + [k for k in th if k not in ("critical", "warning")]
    print("숫자를 입력하세요. Enter = 유지, - = 삭제")
    for key in keys:
        value = input(f"  {key} [{th.get(key, '없음')}]: ").strip()
        if not value:
            continue
        if value == "-":
            if key == "critical":
                print("  critical 은 삭제할 수 없습니다.")
            else:
                th.pop(key, None)
            continue
        if not NUMBER.match(value):
            print(f"  숫자가 아니어서 유지합니다: {value}")
            continue
        th[key] = to_number(value)
        if key == "critical":
            # critical 값은 쿼리 끝의 숫자와 같아야 한다
            query = QUERY_TAIL.sub(lambda t: t[1] + t[2] + value, query)
    options["thresholds"] = th
    m["query"] = query


def edit_query(m):
    print(f"현재 쿼리:\n  {m.get('query')}")
    value = input("새 쿼리 (Enter = 유지): ").strip()
    if not value:
        return
    m["query"] = value
    tail = QUERY_TAIL.search(value)
    th = (m.get("options") or {}).get("thresholds") or {}
    if tail and "critical" in th and th["critical"] != to_number(tail[3]):
        th["critical"] = to_number(tail[3])
        print(f"쿼리에 맞춰 critical 임계치를 {tail[3]} 로 바꿨습니다.")


def edit_priority(m):
    value = input(f"우선순위 1~5 [{m.get('priority') or '없음'}] (Enter = 유지, - = 삭제): ").strip()
    if value == "-":
        m["priority"] = None
    elif value in ("1", "2", "3", "4", "5"):
        m["priority"] = int(value)
    elif value:
        print("1~5 만 입력할 수 있습니다.")


def edit_tags(m):
    print(f"현재 태그: {', '.join(m.get('tags') or []) or '없음'}")
    value = input("새 태그 전체를 쉼표로 구분해 입력 (Enter = 유지, - = 모두 삭제): ").strip()
    if value == "-":
        m["tags"] = []
    elif value:
        m["tags"] = [t.strip() for t in value.split(",") if t.strip()]


def changed_fields(before, after):
    return {k: after.get(k) for k in ("name", "message", "query", "options", "priority", "tags")
            if before.get(k) != after.get(k)}


def print_diff(before, changes):
    for key, new in changes.items():
        old = before.get(key)
        if key == "options":
            key, old, new = "thresholds", (old or {}).get("thresholds"), new.get("thresholds")
        if key == "message":
            print("  [message]")
            for line in difflib.unified_diff((old or "").splitlines(), (new or "").splitlines(),
                                             lineterm="", n=1):
                if not line.startswith(("---", "+++")):
                    print(f"    {line}")
        else:
            print(f"  [{key}]")
            print(f"    - {json.dumps(old, ensure_ascii=False)}")
            print(f"    + {json.dumps(new, ensure_ascii=False)}")


def apply_changes(client, org, before, after):
    """확인 → 승인 → 백업 → 수정 → 재조회. 적용했으면 True."""
    monitor_id = before["id"]
    changes = changed_fields(before, after)
    if not changes:
        print("바뀐 내용이 없습니다.")
        return False

    # Datadog 에 저장하지 않고 문법만 검사한다
    check = {k: after.get(k) for k in ("name", "type", "query", "message", "tags", "options", "priority")}
    client.call("POST", f"/api/v1/monitor/{monitor_id}/validate", check)

    print("\n=== 변경 내용 확인 ===")
    print(f"  조직:   {org} ({client.site})")
    print(f"  모니터: {monitor_id} {before.get('name')}"
          + ("  [운영]" if looks_prod(before) else ""))
    print(f"  URL:    {client.url(monitor_id)}")
    print(f"  실행:   PUT {client.base}/api/v1/monitor/{monitor_id}  (필드: {', '.join(changes)})")
    print_diff(before, changes)
    if input("\n진행하시겠습니까? (yes 입력 시 적용): ").strip().lower() != "yes":
        print("적용하지 않았습니다.")
        return False

    current = client.monitor(monitor_id)
    if current.get("modified") != before.get("modified"):
        print("편집하는 동안 다른 사람이 이 모니터를 수정했습니다. 적용하지 않았으니 다시 조회해 주세요.")
        return False

    folder = OUT / "backup"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = folder / f"{monitor_id}-{stamp}.json"
    backup.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"변경 전 백업: {backup}")

    client.call("PUT", f"/api/v1/monitor/{monitor_id}", changes)

    saved = client.monitor(monitor_id)
    different = []
    for key, want in changes.items():
        got = saved.get(key)
        if key == "options":
            got, want = (got or {}).get("thresholds"), want.get("thresholds")
        if key == "tags":
            got, want = sorted(got or []), sorted(want)
        if got != want:
            different.append(key)
    if different:
        print(f"수정 요청은 성공했지만 저장된 값이 입력과 다릅니다: {', '.join(different)}. URL에서 확인해 주세요.")
    else:
        print("수정했습니다. 다시 조회해 반영된 것을 확인했습니다.")
    return True


def edit_monitor(client, org):
    monitor_id = input("수정할 모니터 ID: ").strip()
    if not re.fullmatch(r"[0-9]+", monitor_id):
        print("모니터 ID는 숫자입니다. 목록 조회나 검색에서 확인하세요.")
        return False
    before = client.monitor(monitor_id)
    after = copy.deepcopy(before)
    while True:
        th = (after.get("options") or {}).get("thresholds") or {}
        print(f"\n=== 모니터 {monitor_id}" + (" [운영]" if looks_prod(before) else "") + " ===")
        print(f"  1) 이름:            {after.get('name')}")
        print(f"  2) 알림 메시지:     {len((after.get('message') or '').splitlines())}줄")
        print(f"  3) 임계치:          {', '.join(f'{k}={v}' for k, v in th.items()) or '없음'}")
        print(f"  4) 쿼리(지표/조건): {after.get('query')}")
        print(f"  5) 우선순위:        {after.get('priority') or '없음'}")
        print(f"  6) 태그:            {', '.join(after.get('tags') or []) or '없음'}")
        print("  a) 변경 내용 확인 후 적용")
        print("  q) 취소")
        choice = input("선택: ").strip().lower()
        if choice == "1":
            after["name"] = input("새 이름 (Enter = 유지): ").strip() or after.get("name")
        elif choice == "2":
            after["message"] = edit_text(monitor_id, after.get("message") or "")
        elif choice == "3":
            edit_thresholds(after)
        elif choice == "4":
            edit_query(after)
        elif choice == "5":
            edit_priority(after)
        elif choice == "6":
            edit_tags(after)
        elif choice == "a":
            try:
                return apply_changes(client, org, before, after)
            except DatadogError as e:
                print(f"[오류] {e}")  # 입력값 오류면 고쳐서 다시 시도할 수 있게 편집 화면을 유지한다
        elif choice == "q":
            print("수정하지 않고 돌아갑니다.")
            return False
        else:
            print(f"잘못된 선택: {choice}")


# ---------- 메뉴 ----------

def menu():
    creds, from_store = load_creds()
    if not creds:
        print("Datadog 키가 없습니다. ssg datadog 으로 실행하세요.")
        return 1
    client = Client(creds)
    try:
        org, user = authenticate(client)
    except DatadogError as e:
        print(f"[인증] 실패: {e}")
        if from_store and e.status in (401, 403):
            print("[인증] 저장된 키를 지우고 다시 입력하려면: ssg datadog logout")
        return EXIT_BAD_KEY if e.status in (401, 403) else 1
    print(f"[인증] {org} 조직, 사용자 {user}, 사이트 {client.site}")

    if not from_store:
        print("키를 Windows 자격 증명 관리자에 저장하면 다음부터 입력하지 않아도 됩니다.")
        if input("저장할까요? (y/N): ").strip().lower() == "y":
            try:
                cred_write(creds)
                print("저장했습니다. 삭제: ssg datadog logout")
            except OSError as e:
                print(f"저장하지 못했습니다. 이번 실행에서만 사용합니다: {e}")

    monitors = None
    while True:
        print("\n=== Datadog 모니터 ===")
        print("  1) 전체 목록 조회")
        print("  2) 검색 (이름, 태그, 쿼리, ID)")
        print("  3) 전체 목록 파일로 내려받기 (CSV, JSON)")
        print("  4) 모니터 수정 (지표, 임계치, 알림)")
        print("  q) 종료")
        choice = input("선택: ").strip().lower()
        try:
            if choice == "1":
                monitors = client.monitors()
                print_list(monitors)
            elif choice == "2":
                word = input("검색어: ").strip()
                if monitors is None:
                    monitors = client.monitors()
                print_list(search(monitors, word))
            elif choice == "3":
                monitors = client.monitors()
                export(client, monitors)
            elif choice == "4":
                if edit_monitor(client, org):
                    monitors = None
            elif choice == "q":
                return 0
            else:
                print(f"잘못된 선택: {choice}")
        except DatadogError as e:
            print(f"[오류] {e}")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "menu"
    if command == "stored":
        return 0 if load_creds()[0] else 1
    if command == "logout":
        print("저장된 Datadog 키를 삭제했습니다." if cred_delete() else "저장된 Datadog 키가 없습니다.")
        return 0
    if command == "menu":
        return menu()
    print(f"알 수 없는 명령: {command}")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n종료합니다.")
        sys.exit(130)
