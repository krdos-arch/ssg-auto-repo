#!/usr/bin/env bash
# 계정 그룹 메뉴 (읽기 전용)
# 흐름: 그룹 선택 → base 로그인 세션 확인(없거나 만료면 aws login) → 대상 계정 ID 검증 → 인벤토리 수집
# 사용법: bash scripts/menu.sh
# 주의: 역할 전환 프로필은 mfa_serial 설정 때문에 assume 시 MFA 코드를 물어볼 수 있다 (터미널에서 직접 입력)
set -u
cd "${0%/*}/.." || exit 1
REGION="ap-northeast-2"

ON_PROFILES="ON-ssgd-dev ON-ssgd-devops ON-ssgd-dwdev ON-ssgd-dwprd ON-ssgd-dwstg ON-dept_aws ON-ssgd-log ON-ssgd-net ON-ssgd-prd ON-ssgd-sec ON-ssgd-shr ON-ssgd-stg ON-lims-dev ON-lims-prd ON-ssgd-axdev ON-ssgd-axprd"
DS_PROFILES="DS-ssg-dept-dev DS-ssg-dept-stg DS-ssg-dept-prd DS-ssg-dept-com"

echo "=== AWS 계정 그룹 선택 ==="
echo "  1) 신세계ON"
echo "  2) 디지털스토어"
echo "  3) 시코르 개발"
echo "  4) 시코르 운영 [운영] (읽기 전용으로만 조회)"
echo "  q) 종료"
read -r -p "선택: " choice

case "$choice" in
  1) LABEL="신세계ON";           BASE="ssgd-iam";          PROFILES="$ON_PROFILES" ;;
  2) LABEL="디지털스토어";       BASE="ssg-dept-security"; PROFILES="$DS_PROFILES" ;;
  3) LABEL="시코르 개발";        BASE="chicor-dev-login";  PROFILES="chicor-dev-login" ;;
  4) LABEL="시코르 운영 [운영]"; BASE="chicor-prd-login";  PROFILES="chicor-prd-login" ;;
  q|Q) exit 0 ;;
  *) echo "잘못된 선택: $choice"; exit 1 ;;
esac

echo
echo "=== [$LABEL] 시작 (base 프로필: $BASE) ==="

# 1) base 로그인 세션 확인. 없거나 만료면 aws login 으로 IAM 사용자 + 비밀번호 + MFA 로그인
if ! aws sts get-caller-identity --profile "$BASE" --region "$REGION" --output text >/dev/null 2>&1; then
  echo "[인증] $BASE 세션 없음/만료 → aws login 을 실행합니다 (브라우저에서 비밀번호 + MFA 입력)"
  if ! aws login --profile "$BASE"; then
    echo "[인증] 로그인 실패. 중단합니다."
    exit 1
  fi
  if ! aws sts get-caller-identity --profile "$BASE" --region "$REGION" --output text >/dev/null 2>&1; then
    echo "[인증] 로그인 후에도 세션 확인에 실패했습니다. 중단합니다."
    exit 1
  fi
fi
echo "[인증] $BASE 세션 유효"

# 2) 대상 프로필별 계정 ID 검증 (role_arn 또는 login_session ARN의 계정 ID와 실제 호출 결과 비교)
read -r -a ALL <<< "$PROFILES"
OK=()
for p in "${ALL[@]}"; do
  expected=$(aws configure get role_arn --profile "$p" 2>/dev/null | cut -d: -f5)
  if [ -z "$expected" ]; then
    expected=$(aws configure get login_session --profile "$p" 2>/dev/null | cut -d: -f5)
  fi
  actual=$(aws sts get-caller-identity --profile "$p" --region "$REGION" --query Account --output text 2>/dev/null)
  if [ -z "$actual" ]; then
    echo "[검증] $p: 호출 실패 (역할 전환 MFA 입력 취소 또는 권한 문제) → 제외"
  elif [ -n "$expected" ] && [ "$expected" != "$actual" ]; then
    echo "[검증] $p: 계정 ID 불일치 (기대 $expected / 실제 $actual) → 제외"
  else
    echo "[검증] $p: $actual OK"
    OK+=("$p")
  fi
done

if [ ${#OK[@]} -eq 0 ]; then
  echo "조회 가능한 계정이 없습니다."
  exit 1
fi

# 3) 인벤토리 수집 (읽기 전용). 결과는 out/inventory/ (gitignore 대상)
echo
echo "=== 인벤토리 수집: ${#OK[@]}개 계정 ==="
bash scripts/aws-inventory.sh "${OK[@]}"

echo
echo "=== 완료. 결과 파일 ==="
ls -1 out/inventory/ 2>/dev/null | grep -E "$(printf '%s|' "${OK[@]}" | sed 's/|$//')" || true
