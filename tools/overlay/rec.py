"""줄 하나 읽기 엔진: PaddleOCR 의 한국어 글자 인식 모델(PP-OCR, ONNX)을 onnxruntime 으로 돌린다.

Windows OCR 과 달리 '이미 잘라 둔 한 줄'만 읽는다(글자 자리 찾기는 하지 않는다).
모델은 RapidOCR 이 올려 둔 ONNX 변환본이다(Apache-2.0, models/ 폴더). 글자표는 모델 안 metadata 'character' 에 있다.
전처리는 RapidOCR(ch_ppocr_rec)과 같게 맞췄다: 높이 48, 너비는 비율대로(최소 320, 남는 칸은 0), 값은 -1~1, BGR 순서.
"""
import math
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
try:
    import apppaths
    MODELS = apppaths.RES / "models" if apppaths.FROZEN else HERE / "models"
except ImportError:
    MODELS = HERE / "models"
V5 = "korean_PP-OCRv5_rec_mobile.onnx"  # 한글 11,172자 전부
V4 = "korean_PP-OCRv4_rec_mobile.onnx"  # 한글 1,758자 (섀·숏·죔 없음) — 게임 글꼴은 이쪽이 더 잘 읽었다
DEFAULT = V5
ENABLED = os.environ.get("D2R_REC", "1") != "0"  # 0 이면 끈다 (비교 테스트용)
_engines = None
_engines_lock = threading.Lock()


def engines():
    """{'v4': Rec, 'v5': Rec} — 처음 부를 때 한 번 불러 둔다. 꺼져 있거나 onnxruntime·모델이 없으면 {}
    (그때는 Windows OCR 만 쓰고, 줄 다시 읽기도 예전 7벌로 돈다 — tooltip.line_reads)."""
    global _engines
    with _engines_lock:
        if _engines is None:
            if not ENABLED:
                _engines = {}
                return _engines
            t0 = time.perf_counter()
            try:
                _engines = {"v4": Rec(MODELS / V4), "v5": Rec(MODELS / V5)}
                _log(f"PP-OCR 줄 읽기 켬 (한국어 모델 v4·v5, 불러오기 {time.perf_counter() - t0:.1f}초)")
            except Exception as ex:  # noqa: BLE001 — 없거나 깨졌으면 새 엔진 없이 돈다
                _engines = {}
                _log(f"PP-OCR 모델을 불러오지 못해 Windows OCR 만 씁니다: {type(ex).__name__}: {ex}")
        return _engines


def _log(msg):
    try:
        apppaths.log(msg)
    except NameError:  # apppaths 없이 따로 쓸 때
        pass


class Rec:
    # 스레드: 2→4 로 줄 하나 v4 59→40ms, v5 22→15ms (12코어 PC, 2026-12-10). 여러 줄을 한 번에 묶어 돌리면
    # 짧은 줄에 빈칸이 덧붙어 판독 결과가 달라지고(120줄 중 v4 48줄) 오히려 느려서 한 줄씩 돌린다
    def __init__(self, path=None, threads=None):
        threads = threads or max(1, min(4, (os.cpu_count() or 2) // 2))
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.log_severity_level = 3
        # 메모리 풀(arena)은 켜 둔다 (2차 리뷰 실행 #17 측정, 2026-12-18): 너비가 제각각인 줄 1,500개를 읽혀도
        # 처음 100줄에서 +54MB 까지 늘고 그 뒤로는 +2MB 뿐이었다(새는 것 아님). 끄면 +6MB 지만 줄 하나 21ms → 33ms 로 느려진다
        self.sess = ort.InferenceSession(str(path or MODELS / DEFAULT), so, providers=["CPUExecutionProvider"])
        chars = self.sess.get_modelmeta().custom_metadata_map["character"].splitlines()
        self.chars = ["", *chars, " "]  # 0 = CTC 빈칸, 맨 끝 = 띄어쓰기 (PaddleOCR use_space_char)
        self.inp = self.sess.get_inputs()[0].name
        self.lock = threading.Lock()

    @staticmethod
    def _prep(img, width):
        h, w = img.shape[:2]
        rw = min(width, math.ceil(48 * w / h))
        r = cv2.resize(img, (rw, 48)).astype(np.float32).transpose(2, 0, 1) / 127.5 - 1
        out = np.zeros((3, 48, width), np.float32)
        out[:, :, :rw] = r
        return out

    def probs(self, imgs):
        """imgs: BGR uint8 (h, w, 3) 목록 → 글자 칸별 확률 (T, C) 목록. 같은 너비로 맞춰 한 번에 돌린다."""
        if not imgs:
            return []
        ratio = max(320 / 48, *(i.shape[1] / i.shape[0] for i in imgs))
        batch = np.stack([self._prep(i, int(48 * ratio)) for i in imgs])
        with self.lock:
            return list(self.sess.run(None, {self.inp: batch})[0])

    def decode(self, p):
        """가장 그럴듯한 글자를 칸마다 고르고 같은 글자 반복·빈칸을 지운다 (CTC greedy). (글, 평균 확신도)"""
        idx = p.argmax(1)
        keep = (idx != 0) & np.r_[True, idx[1:] != idx[:-1]]
        text = "".join(self.chars[i] for i in idx[keep])
        return text, float(p.max(1)[keep].mean()) if keep.any() else 0.0

    def read(self, imgs):
        return [self.decode(p) for p in self.probs(imgs)]


def to_bgr(pil_or_array):
    a = np.asarray(pil_or_array)
    if a.ndim == 2:
        return cv2.cvtColor(a, cv2.COLOR_GRAY2BGR)
    return np.ascontiguousarray(a[:, :, 2::-1])
