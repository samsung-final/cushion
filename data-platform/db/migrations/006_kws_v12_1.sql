-- 006: 욕설 필터 kws-v12.1(엔진 이벤트 models.kws). 기존 DB에 한 번 실행(여러 번 실행해도 됨)
-- docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 < data-platform/db/migrations/006_kws_v12_1.sql
INSERT INTO model_versions (version_id, component, released_at) VALUES
  ('kws-v12.1', 'kws', '2026-12-15T00:00:00Z')
ON CONFLICT (version_id) DO NOTHING;
