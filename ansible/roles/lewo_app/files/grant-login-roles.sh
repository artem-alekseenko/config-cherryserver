#!/bin/sh
set -eu

: "${LEWO_IDENTITY_ACCESS_PASSWORD:?required}"
: "${LEWO_ACCOUNT_POLICY_PASSWORD:?required}"
: "${LEWO_LANGUAGE_PROFILE_PASSWORD:?required}"
: "${LEWO_ONBOARDING_PASSWORD:?required}"
: "${LEWO_CATALOGUE_PUBLISH_PASSWORD:?required}"
: "${LEWO_KNOWLEDGE_PASSWORD:?required}"
: "${LEWO_KNOWLEDGE_IMPORT_PASSWORD:?required}"
: "${LEWO_LEARNING_PASSWORD:?required}"

psql -v ON_ERROR_STOP=1 \
  -v account_policy_pw="${LEWO_ACCOUNT_POLICY_PASSWORD}" \
  -v identity_pw="${LEWO_IDENTITY_ACCESS_PASSWORD}" \
  -v profile_pw="${LEWO_LANGUAGE_PROFILE_PASSWORD}" \
  -v onboarding_pw="${LEWO_ONBOARDING_PASSWORD}" \
  -v publisher_pw="${LEWO_CATALOGUE_PUBLISH_PASSWORD}" \
  -v knowledge_pw="${LEWO_KNOWLEDGE_PASSWORD}" \
  -v knowledge_import_pw="${LEWO_KNOWLEDGE_IMPORT_PASSWORD}" \
  -v learning_pw="${LEWO_LEARNING_PASSWORD}" <<'SQL'
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_account_policy_login')
  THEN format('ALTER ROLE lewo_account_policy_login PASSWORD %L', :'account_policy_pw')
  ELSE format('CREATE ROLE lewo_account_policy_login LOGIN PASSWORD %L IN ROLE lewo_account_policy_runtime', :'account_policy_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_identity_access_login')
  THEN format('ALTER ROLE lewo_identity_access_login PASSWORD %L', :'identity_pw')
  ELSE format('CREATE ROLE lewo_identity_access_login LOGIN PASSWORD %L IN ROLE lewo_identity_access', :'identity_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_language_profile_login')
  THEN format('ALTER ROLE lewo_language_profile_login PASSWORD %L', :'profile_pw')
  ELSE format('CREATE ROLE lewo_language_profile_login LOGIN PASSWORD %L IN ROLE lewo_language_profile', :'profile_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_onboarding_login')
  THEN format('ALTER ROLE lewo_onboarding_login PASSWORD %L', :'onboarding_pw')
  ELSE format('CREATE ROLE lewo_onboarding_login LOGIN PASSWORD %L IN ROLE lewo_onboarding', :'onboarding_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_catalogue_publisher_login')
  THEN format('ALTER ROLE lewo_catalogue_publisher_login PASSWORD %L', :'publisher_pw')
  ELSE format('CREATE ROLE lewo_catalogue_publisher_login LOGIN PASSWORD %L IN ROLE lewo_catalogue_publisher', :'publisher_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_knowledge_login')
  THEN format('ALTER ROLE lewo_knowledge_login PASSWORD %L', :'knowledge_pw')
  ELSE format('CREATE ROLE lewo_knowledge_login LOGIN PASSWORD %L IN ROLE lewo_knowledge', :'knowledge_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_knowledge_import_login')
  THEN format('ALTER ROLE lewo_knowledge_import_login PASSWORD %L', :'knowledge_import_pw')
  ELSE format('CREATE ROLE lewo_knowledge_import_login LOGIN PASSWORD %L IN ROLE lewo_knowledge_import', :'knowledge_import_pw') END \gexec
SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lewo_learning_login')
  THEN format('ALTER ROLE lewo_learning_login PASSWORD %L', :'learning_pw')
  ELSE format('CREATE ROLE lewo_learning_login LOGIN PASSWORD %L IN ROLE lewo_learning', :'learning_pw') END \gexec
GRANT lewo_account_policy_runtime TO lewo_account_policy_login;
GRANT lewo_identity_access TO lewo_identity_access_login;
GRANT lewo_language_profile TO lewo_language_profile_login;
GRANT lewo_onboarding TO lewo_onboarding_login;
GRANT lewo_catalogue_publisher TO lewo_catalogue_publisher_login;
GRANT lewo_knowledge TO lewo_knowledge_login;
GRANT lewo_knowledge_import TO lewo_knowledge_import_login;
GRANT lewo_learning TO lewo_learning_login;
SELECT format('GRANT CONNECT ON DATABASE %I TO lewo_account_policy_login, lewo_identity_access_login, lewo_language_profile_login, lewo_onboarding_login, lewo_catalogue_publisher_login, lewo_knowledge_login, lewo_knowledge_import_login, lewo_learning_login', current_database()) \gexec
SQL
