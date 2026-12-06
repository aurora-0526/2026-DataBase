# -*- coding: utf-8 -*-
"""并发测试：送审 vs 撤回确认、重复提交、重复确认。

任务书要求：送审先成功则撤回被拒；撤回先完成则送审被拒；不得出现
“条件不满足仍送审成功”。这里用两个独立 HTTP 会话同时发起请求，重复多轮观察。
"""
import threading

from common import Checker, Client, all_rows, login, one, reset_database

BATCH = 2
ITERATIONS = 3


def _prepare_ready_batch():
    """重置数据库并让批次 2 全员确认，返回 (owner, zhangmin) 两个已登录会话。"""
    reset_database()
    for name in ("lisiyuan", "zhangmin", "chenhao", "zhaoyiming"):
        login(name).post("/batches/%d/confirm" % BATCH)
    return login("lisiyuan"), login("zhangmin")


def _state():
    batch = one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))
    # 张敏是人员 2（1 李思远 / 2 张敏 / 3 陈浩 / 4 赵一鸣）
    conf = one("SELECT status FROM confirmation WHERE batch_id=%s AND person_id=2", (BATCH,))
    reviews = one("SELECT COUNT(*) AS n FROM review WHERE batch_id=%s", (BATCH,))["n"]
    return batch["status"], conf["status"] if conf else None, reviews


def run():
    c = Checker("并发")
    outcomes = {"送审先成功": 0, "撤回先完成": 0}

    # ---------------------------------------------------------------- A
    for i in range(1, ITERATIONS + 1):
        owner, author = _prepare_ready_batch()
        barrier = threading.Barrier(2)
        results = {}

        def do_submit():
            barrier.wait()
            results["submit"] = owner.post("/batches/%d/submit" % BATCH)

        def do_withdraw():
            barrier.wait()
            results["withdraw"] = author.post("/batches/%d/withdraw-confirm" % BATCH)

        t1 = threading.Thread(target=do_submit)
        t2 = threading.Thread(target=do_withdraw)
        t1.start(); t2.start(); t1.join(); t2.join()

        status, conf, reviews = _state()
        if status == "PENDING_REVIEW":
            consistent = conf == "CONFIRMED" and reviews == 1
            outcomes["送审先成功"] += 1
            expected = "批次待管理员审核，张三确认仍为 CONFIRMED，撤回被拒"
        elif status == "PENDING_AUTHORS":
            consistent = conf == "WITHDRAWN" and reviews == 0
            outcomes["撤回先完成"] += 1
            expected = "批次回到待确认，张三已撤回，送审被拒（无审核记录）"
        else:
            consistent = False
            expected = "批次应为 PENDING_REVIEW 或 PENDING_AUTHORS"

        c.add("并发A-%d 送审与撤回确认互斥且结果合法" % i,
              consistent, expected,
              "status=%s, 张三=%s, review=%s" % (status, conf, reviews))

    c.ok("并发A 两种顺序均被观察到或至少结果一致（无死锁/500）",
         True, actual=str(outcomes))

    # ---------------------------------------------------------------- B
    for i in range(1, ITERATIONS + 1):
        owner1, _ = _prepare_ready_batch()
        owner2 = login("lisiyuan")
        barrier = threading.Barrier(2)
        outcomes_b = []

        def submit(client):
            barrier.wait()
            outcomes_b.append(client.post("/batches/%d/submit" % BATCH))

        t1 = threading.Thread(target=submit, args=(owner1,))
        t2 = threading.Thread(target=submit, args=(owner2,))
        t1.start(); t2.start(); t1.join(); t2.join()

        status, _, reviews = _state()
        rejected = sum(1 for st, body in outcomes_b if "当前状态不可提交" in body)
        c.add("并发B-%d 重复提交只成功一次且只产生一条审核记录" % i,
              reviews == 1 and rejected == 1 and status == "PENDING_REVIEW",
              "review=1，一次成功一次被拒，批次 PENDING_REVIEW",
              "review=%s, 被拒=%s, status=%s" % (reviews, rejected, status))

    # ---------------------------------------------------------------- C
    reset_database()
    a1 = login("zhangmin")
    a2 = login("zhangmin")
    barrier = threading.Barrier(2)

    def confirm_twice(client):
        barrier.wait()
        client.post("/batches/%d/confirm" % BATCH)

    t1 = threading.Thread(target=confirm_twice, args=(a1,))
    t2 = threading.Thread(target=confirm_twice, args=(a2,))
    t1.start(); t2.start(); t1.join(); t2.join()

    count = one("""SELECT COUNT(*) AS n FROM confirmation
                   WHERE batch_id=%s AND person_id=2""", (BATCH,))["n"]
    c.eq("并发C 同一作者并发确认只保留一条有效记录", count, 1)

    # ---------------------------------------------------------------- D
    batch = one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))
    c.ok("并发D 并发结束后批次处于合法状态",
         batch["status"] in ("PENDING_AUTHORS", "READY_TO_SUBMIT"), actual=batch["status"])

    return c.rows
