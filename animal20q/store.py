"""저장소: 학습 표(learn.json)와 세션 기록(sessions.jsonl).

개인정보 규칙: 영상·사진·키 cm·추정 나이는 절대 저장하지 않는다.
세션 기록에는 시각, 모드, 시작 수준이 어디서 왔는지와 구간(1·2·3), 질문 ID·답·응답 시간·재질문·무효 여부, 결과만 남긴다.
"""
from __future__ import annotations

import json
import os
import time

ALLOWED = {'time', 'mode', 'level_source', 'start_band', 'answers', 'won', 'questions', 'guesses', 'truth',
           'stage2', 'lost_reveal', 'reasks', 'train'}


class Store:
    def __init__(self, folder: str):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.learn_path = os.path.join(folder, 'learn.json')
        self.session_path = os.path.join(folder, 'sessions.jsonl')
        self.calib_path = os.path.join(folder, 'calib.json')
        self.learned_path = os.path.join(folder, 'learned.json')     # python -m animal20q.train 이 만든 값

    def load_learned(self) -> dict:
        try:
            return json.load(open(self.learned_path, encoding='utf-8'))
        except Exception:
            return {}

    def count_train(self) -> int:
        try:
            return sum(1 for ln in open(self.session_path, encoding='utf-8') if '"train": true' in ln and '"truth": null' not in ln)
        except Exception:
            return 0

    def load_learn(self) -> dict:
        try:
            return json.load(open(self.learn_path, encoding='utf-8'))
        except Exception:
            return {}

    def save_learn(self, table: dict):
        tmp = self.learn_path + '.tmp'
        json.dump(table, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False)
        os.replace(tmp, self.learn_path)

    def clear_learn(self):
        self.save_learn({})

    def log_session(self, rec: dict):
        rec = {k: v for k, v in rec.items() if k in ALLOWED}      # 허용된 항목만
        rec.setdefault('time', time.strftime('%Y-%m-%dT%H:%M:%S'))
        with open(self.session_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
