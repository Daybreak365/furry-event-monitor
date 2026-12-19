#!/usr/bin/env bash
# Run once in Google Cloud Shell, as a project administrator.
set -euo pipefail

die() { echo "오류 — $*" >&2; exit 1; }
project=${1:-}
[[ $# == 1 && "$project" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] ||
  die "사용법  bash setup-vertex.sh PROJECT_ID"
if ! command -v gcloud >/dev/null || ! command -v jq >/dev/null; then
  die "Google Cloud Shell에서 실행하세요."
fi

# These identifiers belong to Daybreak365/furry-event-monitor. Do not trust forks.
repo_id=1502429080
owner_id=39194432
workflow='Daybreak365/furry-event-monitor/.github/workflows/monitor.yml@refs/heads/main'
pool=furry-monitor
provider=github
role=furryEventPredict
permissions="aiplatform.endpoints.predict,serviceusage.services.use"
issuer=https://token.actions.githubusercontent.com
mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id"
mapping+=",attribute.repository_owner_id=assertion.repository_owner_id,attribute.ref=assertion.ref"
mapping+=",attribute.workflow_ref=assertion.workflow_ref,attribute.event_name=assertion.event_name"
condition="assertion.repository_owner_id == '$owner_id' && assertion.repository_id == '$repo_id'"
condition+=" && assertion.ref == 'refs/heads/main' && assertion.workflow_ref == '$workflow'"
condition+=" && assertion.event_name in ['schedule', 'workflow_dispatch']"

cloud() { gcloud --quiet --project="$project" "$@"; }
pool_cmd() { cloud iam workload-identity-pools "$@" --location=global; }
provider_cmd() { wait_for_iam pool_cmd providers "$@" --workload-identity-pool="$pool"; }
role_cmd() { gcloud --quiet iam roles "$@" --project="$project"; }

# IAM writes can succeed before the next request can see the resource. Keep
# diagnostics on stderr so that a partial response can never become a list.
err=$(mktemp)
trap 'rm -f "$err"' EXIT
not_found() { grep -Eq 'NOT_FOUND|HTTPError 404' "$err"; }
iam_error() { cat "$err" >&2; exit 1; }
wait_for_iam() {
  local delay result
  for delay in 0 5 10 15 30 60 60 60 60; do
    if (( delay )); then
      echo "Google IAM에 설정이 반영되기를 기다립니다. ${delay}초 후 다시 시도합니다." >&2
      sleep "$delay"
    fi
    if result=$("$@" 2>"$err"); then
      cat "$err" >&2
      printf '%s\n' "$result"
      return 0
    fi
    not_found || iam_error
  done
  cat "$err" >&2
  die "IAM 조회가 계속 실패합니다. 프로젝트 $project, 위치 global, 풀 $pool 상태를 확인하세요."
}

number=$(cloud projects describe "$project" --format='value(projectNumber)')
[[ "$number" =~ ^[0-9]+$ ]] || die "프로젝트 번호를 확인할 수 없습니다."
billing=$(cloud billing projects describe "$project" --format='value(billingEnabled)')
[[ "${billing,,}" == true ]] || die "이 프로젝트에는 활성 Cloud Billing 계정이 필요합니다. 결제 연결은 변경하지 않았습니다."

echo "프로젝트 $project 에서 Vertex AI 및 GitHub 인증용 API를 활성화합니다."
cloud services enable aiplatform.googleapis.com iam.googleapis.com sts.googleapis.com \
  iamcredentials.googleapis.com cloudresourcemanager.googleapis.com

pool_path="projects/$number/locations/global/workloadIdentityPools/$pool"
provider_path="$pool_path/providers/$provider"
if ! current_pool=$(pool_cmd describe "$pool" --format=json 2>"$err"); then
  not_found || iam_error
  # A second run may see a stale 404 for a pool that was just created.
  if ! pool_cmd create "$pool" --display-name="Furry event monitor" 2>"$err"; then
    grep -q 'ALREADY_EXISTS' "$err" || iam_error
  fi
  current_pool=$(wait_for_iam pool_cmd describe "$pool" --format=json)
fi
jq -e --arg name "$pool_path" '.name == $name and .state == "ACTIVE" and .disabled != true' \
  <<<"$current_pool" >/dev/null || die "활성 상태인 전용 인증 풀을 확인할 수 없습니다."

# Never extend trust to an unrelated provider sharing the same pool.
existing=$(provider_cmd list --format=json)
jq -e --arg expected "$provider_path" 'type == "array" and all(.[]; .name == $expected)' <<<"$existing" >/dev/null ||
  die "동일한 풀에 다른 인증 공급자가 있어 중단했습니다."
if [[ $(jq length <<<"$existing") == 0 ]]; then
  provider_cmd create-oidc "$provider" --issuer-uri="$issuer" \
    --attribute-mapping="$mapping" --attribute-condition="$condition" >/dev/null
fi
current=$(provider_cmd describe "$provider" --format=json)
jq -e --arg cond "$condition" --arg issuer "$issuer" '
  .oidc.issuerUri == $issuer and .attributeCondition == $cond and
  .attributeMapping["attribute.repository_id"] == "assertion.repository_id" and
  (.disabled != true)' <<<"$current" >/dev/null ||
  die "GitHub 인증 공급자 설정이 다릅니다. 자동으로 덮어쓰지 않았습니다."

if current_role=$(role_cmd describe "$role" --format=json 2>/dev/null); then
  jq -e --arg perms "$permissions" '
    (.includedPermissions | sort) == ($perms | split(",") | sort) and
    (.deleted != true) and .stage != "DISABLED"' <<<"$current_role" >/dev/null ||
    die "같은 이름의 기존 역할에 다른 권한이 있습니다. IAM을 확인하세요."
else
  role_cmd create "$role" --title="Furry event prediction" --permissions="$permissions" --stage=GA
fi

# Newly created custom roles can take a few seconds to become available.
for delay in 0 5 15 30; do
  sleep "$delay"
  if cloud projects add-iam-policy-binding "$project" --condition=None \
      --role="projects/$project/roles/$role" \
      --member="principalSet://iam.googleapis.com/$pool_path/attribute.repository_id/$repo_id" \
      --format=none; then
    echo "완료. 아래 한 줄을 GitHub의 VERTEX_CONFIG 저장소 시크릿 값으로 복사하세요."
    jq -cn --arg project "$project" --arg provider "$provider_path" \
      '{project_id:$project,provider:$provider}'
    exit 0
  fi
done
die "IAM 역할 연결 실패. 권한과 프로젝트 정책을 확인한 뒤 같은 명령을 다시 실행하세요."
