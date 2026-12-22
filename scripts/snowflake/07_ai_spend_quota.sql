-- Per-user spending limit for AI features. Safe to run again.
-- Run as ACCOUNTADMIN, before AI features are enabled on the account.
-- Limits are in credits per user. Warehouse spend is not covered (see the resource monitor).
USE ROLE ACCOUNTADMIN;
CREATE DATABASE IF NOT EXISTS avenoirel_cost;
CREATE SCHEMA IF NOT EXISTS avenoirel_cost.quotas;
USE SCHEMA avenoirel_cost.quotas;

CREATE SNOWFLAKE.CORE.QUOTA IF NOT EXISTS ai_guardrail();

CALL ai_guardrail!ADD_SHARED_RESOURCE('AI FUNCTION');
CALL ai_guardrail!ADD_SHARED_RESOURCE('CORTEX AGENT');
CALL ai_guardrail!ADD_SHARED_RESOURCE('SNOWFLAKE COWORK');
CALL ai_guardrail!ADD_SHARED_RESOURCE('SNOWFLAKE COCO');
CALL ai_guardrail!ADD_SHARED_RESOURCE('AI GATEWAY');
CALL ai_guardrail!SET_QUOTA_USER_SCOPE(PARSE_JSON('{"applies_to": {"type": "ALL_USERS"}}'));
CALL ai_guardrail!SET_PER_USER_LIMIT(5);
CALL ai_guardrail!SET_PER_USER_LIMIT(3, 'DAILY');
CALL ai_guardrail!SET_BLOCK_ENFORCEMENT_ENABLED(TRUE, TRUE);
CALL ai_guardrail!GET_CONFIG();
