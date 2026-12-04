import argparse
from pathlib import Path

import uvicorn

from .app import create_app

HOST = "127.0.0.1"  # 로컬 파일을 읽는 앱이므로 외부 노출 옵션을 두지 않는다


def build_config(home: Path | None, port: int) -> uvicorn.Config:
    return uvicorn.Config(create_app(home), host=HOST, port=port, log_level="info")


def main() -> None:
    ap = argparse.ArgumentParser(prog="prep_studio", description="prep-studio: 스킬을 쌓아 만드는 로컬 전처리 웹 앱")
    ap.add_argument("--home", type=Path, default=None, help="작업 디렉터리 (기본: ./workspace 또는 PREP_STUDIO_HOME)")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    print(f"http://{HOST}:{a.port} 에서 열립니다")
    uvicorn.Server(build_config(a.home, a.port)).run()


if __name__ == "__main__":
    main()
