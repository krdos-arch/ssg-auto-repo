# AWS 운영 규칙 (Claude Code용)

## 기본 원칙
- 모든 AWS CLI 호출은 **반드시 `--profile <프로필>`** 을 명시한다. 환경변수 `AWS_PROFILE`에 의존하지 않는다.
- 리전은 `ap-northeast-2` 고정.
- 명령 형식은 `aws <서비스> <동작> --profile <프로필> ...` 순서를 지킨다 (권한 규칙 매칭용).
- 액세스 키, 세션 토큰, MFA 코드를 출력하거나 파일에 쓰지 않는다.

## 읽기 작업 (describe / list / get / select 등)
- 바로 실행한다. 확인 질문 없음.
- 전체 인벤토리: `bash scripts/aws-inventory.sh [프로필...]` (인자 없으면 `scripts/profiles.txt` 전체)
- 결과는 `out/` (gitignore 대상)에 저장된다.

## 쓰기 작업 (create / update / put / delete / terminate / modify / tag 등)
1. 실행 전에 아래 내용을 요약해서 보여준다.
   - 대상 프로필과 계정 ID
   - **[운영]** 표시 (운영 계정인 경우)
   - 정확한 실행 명령
   - 영향 범위 (삭제 대상이면 리소스 ID 목록)
2. 마지막에 **"진행하시겠습니까?"** 라고 묻고, 사용자의 명시적 승인 후에만 실행한다.
3. 여러 계정에 걸친 작업은 계정별로 나눠서 각각 확인받는다.
4. 실행 후 결과를 그대로 보고한다. 실패 시 원인과 함께 알린다.

## 세션 만료 시
- `ExpiredToken`, `AccessDenied`, `Unable to locate credentials` 류 오류가 나면 사용자에게 로그인을 요청한다.
- 역할 전환 프로필(ON-*, DS-*)은 base 로그인 프로필(`ssgd-iam`, `ssg-dept-security`)의 MFA 세션이 필요하다.
- 시코르(`chicor-*-login`)는 로그인 프로필을 직접 사용한다.

## 계정 목록

### 신세계ON (base: `ssgd-iam`, MFA: `ssgon-mfa`, 역할: `dept-iam-msp-sa-role`)
| 프로필 | 계정 ID | 운영 |
|---|---|---|
| ON-ssgd-dev | 200089571166 | |
| ON-ssgd-devops | 896545331000 | |
| ON-ssgd-dwdev | 914683995584 | |
| ON-ssgd-dwprd | 350258849617 | [운영] |
| ON-ssgd-dwstg | 007361635649 | |
| ON-dept_aws | 565263548835 | |
| ON-ssgd-log | 579366472796 | |
| ON-ssgd-net | 171965924690 | |
| ON-ssgd-prd | 973383757293 | [운영] |
| ON-ssgd-sec | 831028409776 | |
| ON-ssgd-shr | 471453853833 | |
| ON-ssgd-stg | 760436451887 | |
| ON-lims-dev | 099941924615 | |
| ON-lims-prd | 661178489500 | [운영] |
| ON-ssgd-axdev | 937509584812 | |
| ON-ssgd-axprd | 432410731427 | [운영] |

### 디지털스토어 (base: `ssg-dept-security`, MFA: `dgs-mfa`, 역할: `dept-iam-msp-admin-role`)
| 프로필 | 계정 ID | 운영 |
|---|---|---|
| DS-ssg-dept-dev | 064699816182 | |
| DS-ssg-dept-stg | 855469239994 | |
| DS-ssg-dept-prd | 514738259429 | [운영] |
| DS-ssg-dept-com | 314667246064 | |

### 시코르 (역할 전환 없음, IAM 사용자 직접 사용)
| 프로필 | 계정 ID | 운영 |
|---|---|---|
| chicor-dev-login | 392812150308 | |
| chicor-prd-login | 922794670290 | [운영] |
