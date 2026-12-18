#!/usr/bin/env bash
# 계정별 리소스 인벤토리 수집 (읽기 전용)
# 사용법: bash scripts/aws-inventory.sh [프로필...]   (인자 없으면 scripts/profiles.txt 전체)
# 결과: out/inventory/<프로필>.config.json (AWS Config) 또는 <프로필>.tags.json (Tagging API 대체)
# 주의: Config 고급 쿼리는 첫 페이지만 가져옴. 대량 계정은 NextToken 처리 추가 필요.
set -u
cd "${0%/*}/.." || exit 1
REGION="ap-northeast-2"
OUT="out/inventory"
mkdir -p "$OUT"

if [ $# -gt 0 ]; then
  PROFILES=("$@")
else
  PROFILES=()
  while IFS= read -r line; do
    line="${line%%#*}"
    line="$(echo "$line" | xargs)"
    [ -n "$line" ] && PROFILES+=("$line")
  done < scripts/profiles.txt
fi

for p in "${PROFILES[@]}"; do
  echo "== $p"
  if aws configservice select-resource-config --profile "$p" --region "$REGION" \
       --expression "SELECT resourceType, resourceId, resourceName, awsRegion WHERE resourceType LIKE 'AWS::%'" \
       --output json > "$OUT/$p.config.json" 2> "$OUT/$p.err"; then
    echo "   Config 조회 완료 -> $OUT/$p.config.json"
  else
    echo "   Config 실패, Tagging API로 대체 (상세: $OUT/$p.err)"
    if aws resourcegroupstaggingapi get-resources --profile "$p" --region "$REGION" \
         --output json > "$OUT/$p.tags.json" 2>> "$OUT/$p.err"; then
      echo "   Tagging 조회 완료 -> $OUT/$p.tags.json"
    else
      echo "   실패: 세션 만료 또는 권한 부족 가능. 해당 로그인 프로필로 재로그인 후 다시 실행"
    fi
  fi
done
