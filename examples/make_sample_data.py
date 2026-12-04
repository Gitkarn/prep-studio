"""예제 데이터 생성: python examples/make_sample_data.py [출력 폴더]  (기본: examples/data)

파일 이름과 컬럼명은 예시일 뿐이다. prep-studio 자체는 특정 컬럼 이름을 알지 못한다.
"""
import json
import sys
from pathlib import Path


def make(out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    files = {
        # 헤더에 ',,' 가 섞이고 값에 단위가 붙은 파일 (clean_basic 대상)
        "sample_a": ("sample_a.csv", "ts,,speed,,level\n0,1600KHz,40.0\n1,1700KHz,50.0\n2,1800KHz,60.0\n"),
        "sample_b": ("sample_b.csv", "ts,,speed,,level\n0,900KHz,30.0\n1,1.2MHz,35.0\n"),
        # speed 컬럼이 없는 파일: 같은 파이프라인을 적용하면 이 파일만 실패해야 한다
        "sample_bad": ("sample_bad.csv", "ts,level\n0,30.0\n1,35.0\n"),
        # 1ms 간격 시계열 (resample_100us 대상): amount 합계는 리샘플 후에도 보존된다
        "ts_1ms": ("ts_1ms.csv", "ts_ms,amount\n0,10\n1,20\n2,30\n3,40\n4,50\n"),
    }
    paths = {}
    for key, (name, text) in files.items():
        (out / name).write_text(text, encoding="utf-8")
        paths[key] = out / name
    rows = [{"ts": i, "core": {"id": i % 2, "load": i * 0.5}, "tag": "x"} for i in range(6)]
    (out / "events.ndjson").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    paths["events"] = out / "events.ndjson"
    return paths


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "data"
    for k, p in make(target).items():
        print(f"{k}: {p}")
