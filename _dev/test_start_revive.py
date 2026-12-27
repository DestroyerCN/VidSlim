"""重启后点开始能不能恢复（2026-12-12 用户报的 bug）。

现象：界面正常（48 文件 · 17 可压缩），点开始毫无反应。
日志：start rejected  reason=no_pending  jobs=0

根因：self.jobs 只在内存里（无 folders.json），重启后必然为空；
队列任务却在 queue.json，界面读的是 q.file_count，所以看着一切正常。
start() 扫 self.jobs 找待处理文件 → 空 → 判"没东西可压" → 静默拒绝。

修法：start() 发现 batch 里的路径引擎里没有，就补建 FolderJob 并
异步重扫（走 cache.lookup，缓存命中时几十毫秒 —— 实测 48 个文件
"scan start" 与 "scan done" 在同一秒），扫完自动再启动。

⚠️ 这个测试**不启动真实 Engine**（那会读写用户的 queue.json / state.json）。
只装配一个带必要属性的假 self，直接调未绑定的方法。
"""
import io
import os
import queue as _queue
import shutil
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    from vidslim import engine as eng_mod
    from vidslim import presets

    eng_src = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                      encoding="utf-8").read()

    print("[1] 修复点存在")
    check("有 _revive_jobs_for", "def _revive_jobs_for" in eng_src)
    check("start 里调用了它", "_revive_jobs_for(batch)" in eng_src)
    check("扫完会回调重试 start", "_resume_after_scan" in eng_src)
    rev = eng_src[eng_src.find("def _revive_jobs_for"):
                  eng_src.find("def start(self")]
    check("补建时带上 rule", "job.rule = self.rule" in rev)
    check("补建时带上 encoder", "job.encoder = self.encoder" in rev)
    check("目录不存在就不补建", "os.path.isdir(path)" in rev)
    # 2026-12-14 起（同路径任务共存）改为 _find_job 按 scope 精确匹配
    check("已有同名 job 不重复建", "_find_job(self.jobs, path, scope)" in rev)
    check("回调里复查队列", "next_pending_task()" in rev)
    check("队首换了就不启动", "task.path != _job.path" in rev)

    print("\n[2] _revive_jobs_for 行为")
    tmp = tempfile.mkdtemp(prefix="vidslim_revive_")
    try:
        folder = os.path.join(tmp, "videos")
        os.makedirs(folder)
        for i in range(3):
            with open(os.path.join(folder, "clip%d.mp4" % i), "wb") as f:
                f.write(b"\x00" * 1024)

        class FakeEngine:
            def __init__(self):
                self.jobs = []
                self.job_store = None
                self._lock = threading.RLock()
                self._scan_lock = threading.Lock()
                self._scan_done_hooks = {}
                self._scan_queue = _queue.Queue()
                self._rule_obj = presets.Rule(id="t", name="测试规则")
                self.encoder = "av1_nvenc"
                self.run = type("R", (), {"encode_concurrency": 4})()
                self.scanned = []
                self.notified = 0

            @property
            def rule(self):
                return self._rule_obj

            def _probe_subdirs(self, job):
                pass

            def _notify(self):
                self.notified += 1

            def enqueue_scan(self, jobs, on_done=None):
                self.scanned.extend(jobs)

        fake = FakeEngine()
        revive = eng_mod.Engine._revive_jobs_for.__get__(fake, FakeEngine)

        got = revive({folder})
        check("返回 True", got is True, got)
        check("补建了 1 条", len(fake.jobs) == 1, len(fake.jobs))
        check("路径正确", fake.jobs[0].path == os.path.abspath(folder))
        check("带上了规则", fake.jobs[0].rule is not None)
        check("带上了编码器", fake.jobs[0].encoder == "av1_nvenc")
        check("提交了扫描", len(fake.scanned) == 1, len(fake.scanned))
        check("通知了界面", fake.notified >= 1)

        fake.jobs = [eng_mod.FolderJob(path=os.path.abspath(folder))]
        got2 = revive({os.path.abspath(folder)})
        check("已存在时不重复建", got2 is False and len(fake.jobs) == 1)

        fake.jobs = []
        got3 = revive({os.path.join(tmp, "不存在")})
        check("目录不存在时不建", got3 is False and not fake.jobs)

        fake.scanned = []
        got4 = revive(set())
        check("空集合直接 False", got4 is False and not fake.scanned)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[3] 不碰用户真实数据")
    check("_revive_jobs_for 不写队列", "job_store.add_task" not in rev)
    check("回调只读队列、不改状态", "job_store.save" not in rev)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
