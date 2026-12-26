#!/bin/sh
set -eu

case "${LEWO_EXPECTED_CATALOGUE_VERSION}:${LEWO_EXPECTED_CATALOGUE_VARIANT_COUNT}" in
  *[!0-9:]*|:*|*:) echo 'release-state: invalid numeric catalogue contract' >&2; exit 1 ;;
esac

account_policy_schema="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT to_regnamespace('account_policy') IS NOT NULL")"
account_policy_roles="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM pg_roles WHERE rolname IN ('lewo_account_policy_runtime', 'lewo_account_policy_admin')")"
if [ "${account_policy_schema}" != "t" ] || [ "${account_policy_roles}" != "2" ]; then
  echo 'release-state: account_policy migrations or separated roles are unavailable' >&2
  exit 1
fi

account_policy_runtime_role="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT has_schema_privilege('lewo_account_policy_runtime', 'account_policy', 'USAGE') AND NOT has_schema_privilege('lewo_account_policy_runtime', 'account_policy', 'CREATE') AND NOT pg_has_role('lewo_account_policy_runtime', 'lewo_account_policy_admin', 'MEMBER') AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls FROM pg_roles WHERE rolname='lewo_account_policy_runtime'")"
account_policy_login="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT pg_has_role('lewo_account_policy_login', 'lewo_account_policy_runtime', 'MEMBER') AND NOT pg_has_role('lewo_account_policy_login', 'lewo_account_policy_admin', 'MEMBER')")"
if [ "${account_policy_runtime_role}" != "t" ] || [ "${account_policy_login}" != "t" ]; then
  echo 'release-state: account_policy application connection is not least privilege' >&2
  exit 1
fi

catalogue="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT count(*) || ':' || coalesce(min(catalogue_version)::text,'') || ':' || coalesce(min(encode(content_digest,'hex')),'') FROM language_profile.language_catalogue_versions WHERE status='active'")"
expected="1:${LEWO_EXPECTED_CATALOGUE_VERSION}:${LEWO_EXPECTED_CATALOGUE_DIGEST}"
if [ "${catalogue}" != "${expected}" ]; then
  echo 'release-state: active catalogue does not match reviewed version/digest' >&2
  exit 1
fi

variants="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT count(*) || ':' || count(*) FILTER (WHERE bcp47_tag='ru') || ':' || count(*) FILTER (WHERE bcp47_tag='sr-Latn') FROM language_profile.language_option_revisions WHERE catalogue_version=${LEWO_EXPECTED_CATALOGUE_VERSION}")"
if [ "${variants}" != "${LEWO_EXPECTED_CATALOGUE_VARIANT_COUNT}:1:1" ]; then
  echo 'release-state: catalogue must contain the reviewed number of variants including ru and sr-Latn' >&2
  exit 1
fi

experiment="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT count(*) || ':' || coalesce(min(status),'') FROM onboarding.experiment_configurations WHERE experiment_id='language-profile-onboarding-layout'")"
if [ "${experiment}" != "1:${LEWO_EXPECTED_EXPERIMENT_STATUS}" ]; then
  echo 'release-state: experiment must exist exactly once and remain draft' >&2
  exit 1
fi

active_experiments="$(psql -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM onboarding.experiment_configurations WHERE status='active'")"
if [ "${active_experiments}" != "0" ]; then
  echo 'release-state: A/B activation is forbidden for guided-only release' >&2
  exit 1
fi

echo 'release-state: account_policy technical contract ready; catalogue approved; experiment draft; guided-only'
