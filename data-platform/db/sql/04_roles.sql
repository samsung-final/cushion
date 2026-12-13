-- 로그인 계정. 화면 쪽은 뷰만 읽는다(비밀번호는 로컬 개발용, 공유 서버에서는 바꾼다)
CREATE ROLE grafana LOGIN PASSWORD 'grafana_dev' IN ROLE cushion_admin_ro;
