-- 기준 정보: 실제로 쓰는 값 (가짜 데이터 아님)

BEGIN;

INSERT INTO model_versions (version_id, component, released_at) VALUES
  ('judge3-v1',     'judge',     '2026-12-03T00:00:00Z'),   -- 한국어 3단계 감정 판별기
  ('conv-ko-team2', 'converter', '2026-12-08T00:00:00Z'),   -- train_ko_spk.py, ETRI 남성 9명 + 조원 2명
  ('knnvc-hifigan', 'vocoder',   '2026-12-08T00:00:00Z'),   -- kNN-VC 공개 보코더 (목표 목소리 방식)
  ('kws-v2',        'kws',       '2026-12-09T00:00:00Z'),   -- V5w + CTC run3
  ('kws-v12',       'kws',       '2026-12-11T00:00:00Z'),   -- V12 + CTC run3, 실제 통화 시간당 10회 문턱
  ('kws-v12.1',     'kws',       '2026-12-15T00:00:00Z');   -- v12 + 협박 알림, "씨불" 뺌, 문턱 600통화로 다시 맞춤

-- 욕설은 묵음, 협박은 알림 (12/11 결정). 존나·졸라는 강조어라 넣지 않는다.
INSERT INTO kws_keywords (keyword_id, word, kind, action) VALUES
  (1,  '씨발',     'profanity', 'mute'),
  (2,  '새끼',     'profanity', 'mute'),
  (3,  '지랄',     'profanity', 'mute'),
  (4,  '병신',     'profanity', 'mute'),
  (5,  '미친놈',   'profanity', 'mute'),
  (6,  '좆',       'profanity', 'mute'),
  (7,  '또라이',   'profanity', 'mute'),
  (8,  '개소리',   'profanity', 'mute'),
  (9,  '닥쳐',     'profanity', 'mute'),
  (10, '빡대가리', 'profanity', 'mute'),
  (21, '죽여버려', 'threat',    'alert'),
  (22, '죽인다',   'threat',    'alert'),
  (23, '죽을래',   'threat',    'alert'),
  (24, '뒤질래',   'threat',    'alert'),
  (25, '뒤져라',   'threat',    'alert');

COMMIT;
