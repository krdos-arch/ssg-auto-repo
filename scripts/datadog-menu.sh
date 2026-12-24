#!/usr/bin/env bash
# Datadog 메뉴 (모니터 조회 / 내려받기 / 수정)
# 흐름: 저장된 키 확인(없으면 사이트 선택 + 키 입력) → 조직 확인 → 메뉴
# 사용법: bash scripts/datadog-menu.sh [logout]
# 주의: 키는 화면에 표시하지 않고 하위 프로세스 환경변수로만 전달한다. 파일에는 쓰지 않는다.
set -u
cd "${0%/*}/.." || exit 1
export PYTHONUTF8=1 PYTHONUNBUFFERED=1

if ! command -v python >/dev/null 2>&1; then
  echo "python 이 필요합니다. 설치 후 다시 실행하세요."
  exit 1
fi

case "${1:-}" in
  "") ;;
  logout) exec python scripts/datadog.py logout ;;
  *) echo "알 수 없는 명령: datadog $1  (ssg help 참고)"; exit 1 ;;
esac

# 키를 입력받아 KEY 에 넣는다. 값은 출력하지 않고 글자 수만 알려준다.
# 사용법: ask_key <이름> <보통 글자 수>
ask_key() {
  local yn
  while :; do
    read -r -s -p "$1 (화면에 표시되지 않음): " KEY || exit 1
    echo
    # 붙여넣기할 때 섞이는 제어 문자와 공백 제거
    KEY="${KEY//$'\e[200~'/}"
    KEY="${KEY//$'\e[201~'/}"
    KEY="${KEY//[[:cntrl:][:space:]]/}"
    if [ -z "$KEY" ]; then
      echo "  → 입력된 값이 없습니다. cmd 창에서는 마우스 오른쪽 버튼으로 붙여넣어 보세요."
    elif [[ "$KEY" =~ ^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$ ]]; then
      echo "  → Key ID 입니다. Key ID 가 아니라 키 값을 입력하세요."
    elif [[ "$KEY" == *[!A-Za-z0-9_-]* ]]; then
      echo "  → 키에 쓰이지 않는 문자가 있습니다. 가려진 값(••••)을 복사하지 않았는지 확인하세요."
    elif [ ${#KEY} -ne "$2" ]; then
      read -r -p "  → ${#KEY}자가 입력됐습니다 (보통 $2자). 그대로 사용할까요? (y/N): " yn || exit 1
      case "$yn" in y|Y) return ;; esac
    else
      echo "  → ${#KEY}자 입력됨"
      return
    fi
  done
}

if python scripts/datadog.py stored; then
  exec python scripts/datadog.py menu
else
  echo "=== Datadog 사이트 선택 (로그인 후 브라우저 주소로 확인) ==="
  echo "  1) US1  app.datadoghq.com"
  echo "  2) AP1  ap1.datadoghq.com (도쿄)"
  echo "  3) AP2  ap2.datadoghq.com (시드니)"
  echo "  4) US3  us3.datadoghq.com"
  echo "  5) US5  us5.datadoghq.com"
  echo "  6) EU   app.datadoghq.eu"
  echo "  q) 종료"
  read -r -p "선택: " choice
  case "$choice" in
    1) DD_SITE="datadoghq.com" ;;
    2) DD_SITE="ap1.datadoghq.com" ;;
    3) DD_SITE="ap2.datadoghq.com" ;;
    4) DD_SITE="us3.datadoghq.com" ;;
    5) DD_SITE="us5.datadoghq.com" ;;
    6) DD_SITE="datadoghq.eu" ;;
    q|Q) exit 0 ;;
    *) echo "잘못된 선택: $choice"; exit 1 ;;
  esac
  echo
  echo "키 발급: Datadog > Organization Settings > API Keys / Application Keys"
  export DD_SITE DD_API_KEY DD_APP_KEY
  while :; do
    ask_key "API 키" 32;         DD_API_KEY="$KEY"
    ask_key "Application 키" 40; DD_APP_KEY="$KEY"
    python scripts/datadog.py menu
    rc=$?
    [ $rc -eq 3 ] || exit $rc
    echo
    echo "키를 다시 입력하세요. (중단: Ctrl+C)"
  done
fi
