"""다른 PC(그래픽카드 PC)의 엔진이 이 PC의 Kafka에 닿게 하는 TCP 중계.

WSL mirrored 모드에서는 Docker가 연 포트가 다른 PC에서 닿지 않아(12/15 확인), 보통 프로그램으로
HOST:9094를 열고 127.0.0.1:9094(Docker의 REMOTE 리스너)로 이어 준다.

    CUSHION_REMOTE_HOST=100.x.y.z docker compose up -d kafka
    python data-platform/kafka/remote_forward.py 100.x.y.z

HOST는 Tailscale 주소만 쓴다(Kafka에 비밀번호가 없어 인터넷·같은 와이파이에 열면 안 됨).
"""
import asyncio
import sys

PORT = 9094


async def pipe(r, w):
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    finally:
        w.close()


async def handle(cr, cw):
    try:
        ur, uw = await asyncio.open_connection("127.0.0.1", PORT)
    except OSError:
        cw.close()
        return
    await asyncio.gather(pipe(cr, uw), pipe(ur, cw), return_exceptions=True)


async def main(host):
    srv = await asyncio.start_server(handle, host, PORT)
    print(f"중계 켜짐: {host}:{PORT} -> 127.0.0.1:{PORT}", flush=True)
    await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
