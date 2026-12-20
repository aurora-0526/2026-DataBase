# -*- coding: utf-8 -*-
"""并发测试：送审 vs 撤回确认、重复提交、重复确认。

任务书要求：送审先成功则撤回被拒；撤回先完成则送审被拒；不得出现
“条件不满足仍送审成功”。并发轮次用两个独立 HTTP 会话同时发起请求；
线程调度不可控，因此另用两条确定性顺序固定覆盖两种合法结果，并核对
两个 HTTP 响应与最终数据库状态，而不是只看最终状态。
"""
import threading

from common import Checker, login, one, reset_database

BATCH = 2
ITERATIONS = 3
ZHANGMIN = 2
ZHAOYIMING = 4


def _prepare_ready_batch():
    """重置数据库并让批次 2 全员确认，返回 (owner, zhangmin) 两个已登录会话。"""
    reset_database()
    for name in ("lisiyuan", "zhangmin", "chenhao", "zhaoyiming"):
        login(name).post("/batches/%d/confirm" % BATCH)
    return login("lisiyuan"), login("zhangmin")


def _state():
    batch = one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))
    # 张敏是人员 2（1 李思远 / 2 张敏 / 3 陈浩 / 4 赵一鸣）
    conf = one("SELECT status FROM confirmation WHERE batch_id=%s AND person_id=%s",
               (BATCH, ZHANGMIN))
    reviews = one("SELECT COUNT(*) AS n FROM review WHERE batch_id=%s", (BATCH,))["n"]
    return batch["status"], conf["status"] if conf else None, reviews


def _run_concurrently(calls):
    """同时发出多个 POST，返回与 calls 顺序一致的 (status, body) 列表。"""
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def worker(idx, client, path):
        barrier.wait()
        try:
            results[idx] = client.post(path)
        except Exception as exc:  # noqa: BLE001
            results[idx] = ("EXC", repr(exc))

    threads = [threading.Thread(target=worker, args=(i, client, path))
               for i, (client, path) in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def _clean(result):
    """HTTP 200，且页面不是 500、死锁、锁等待超时或未预期业务错误。"""
    status, body = result or (None, "")
    return (
        status == 200
        and "Traceback" not in body
        and "操作失败" not in body
        and "Deadlock" not in body
        and "Lock wait timeout" not in body
    )


def _contains(result, needle):
    return _clean(result) and needle in result[1]


def _describe(result):
    status, body = result or (None, "")
    hints = [x for x in ("等待管理员受理", "当前状态不可提交", "已确认本批次冻结内容",
                         "已撤回确认", "不可撤回确认", "操作失败") if x in body]
    return "http=%s[%s]" % (status, ",".join(hints) or "无匹配提示")


def _outcome_ok(results, status, conf, reviews):
    submit, withdraw = results
    if not (_clean(submit) and _clean(withdraw)):
        return False
    if status == "PENDING_REVIEW":
        return (conf == "CONFIRMED" and reviews == 1
                and "等待管理员受理" in submit[1]
                and "不可撤回确认" in withdraw[1])
    if status == "PENDING_AUTHORS":
        return (conf == "WITHDRAWN" and reviews == 0
                and "当前状态不可提交" in submit[1]
                and "已撤回确认" in withdraw[1])
    return False


def _submit_first():
    """确定性顺序：送审先完成，随后撤回确认被拒。"""
    owner, author = _prepare_ready_batch()
    submit = owner.post("/batches/%d/submit" % BATCH)
    withdraw = author.post("/batches/%d/withdraw-confirm" % BATCH)
    status, conf, reviews = _state()
    ok = (status == "PENDING_REVIEW" and conf == "CONFIRMED" and reviews == 1
          and _contains(submit, "等待管理员受理")
          and _contains(withdraw, "不可撤回确认"))
    return ok, "status=%s, 张敏=%s, review=%s, submit=%s, withdraw=%s" % (
        status, conf, reviews, _describe(submit), _describe(withdraw))


def _withdraw_first():
    """确定性顺序：撤回确认先完成，随后送审被拒。"""
    owner, author = _prepare_ready_batch()
    withdraw = author.post("/batches/%d/withdraw-confirm" % BATCH)
    submit = owner.post("/batches/%d/submit" % BATCH)
    status, conf, reviews = _state()
    ok = (status == "PENDING_AUTHORS" and conf == "WITHDRAWN" and reviews == 0
          and _contains(withdraw, "已撤回确认")
          and _contains(submit, "当前状态不可提交"))
    return ok, "status=%s, 张敏=%s, review=%s, submit=%s, withdraw=%s" % (
        status, conf, reviews, _describe(submit), _describe(withdraw))


def run():
    c = Checker("并发")
    outcomes = {"送审先成功": 0, "撤回先完成": 0, "非法": 0}

    # 两种合法顺序的确定性覆盖（算在下面的并发 A 汇总项里）。
    submit_first_ok, submit_first_detail = _submit_first()
    withdraw_first_ok, withdraw_first_detail = _withdraw_first()

    # ---------------------------------------------------------------- A
    all_rounds_ok = True
    for i in range(1, ITERATIONS + 1):
        owner, author = _prepare_ready_batch()
        results = _run_concurrently([
            (owner, "/batches/%d/submit" % BATCH),
            (author, "/batches/%d/withdraw-confirm" % BATCH),
        ])
        status, conf, reviews = _state()
        if status == "PENDING_REVIEW":
            outcomes["送审先成功"] += 1
            expected = "批次待管理员审核，张敏确认仍为 CONFIRMED，review=1，撤回被拒"
        elif status == "PENDING_AUTHORS":
            outcomes["撤回先完成"] += 1
            expected = "批次回到待确认，张敏已撤回，review=0，送审被拒"
        else:
            outcomes["非法"] += 1
            expected = "批次应为 PENDING_REVIEW 或 PENDING_AUTHORS"

        outcome_ok = _outcome_ok(results, status, conf, reviews)
        all_rounds_ok = all_rounds_ok and outcome_ok
        c.add("并发A-%d 送审与撤回确认互斥且响应与最终状态一致" % i,
              outcome_ok, expected,
              "status=%s, 张敏=%s, review=%s, submit=%s, withdraw=%s" % (
                  status, conf, reviews,
                  _describe(results[0]), _describe(results[1])))

    c.add("并发A 两种合法顺序确定性覆盖，%d 轮竞态响应均无 500/操作失败" % ITERATIONS,
          submit_first_ok and withdraw_first_ok and all_rounds_ok
          and outcomes["非法"] == 0
          and outcomes["送审先成功"] + outcomes["撤回先完成"] == ITERATIONS,
          "送审先成功、撤回先完成均被稳定验证；并发轮次只出现两种合法结果，"
          "两个响应均与最终状态一致",
          "确定性[送审先成功]=%s %s；[撤回先完成]=%s %s；并发=%s" % (
              submit_first_ok, submit_first_detail,
              withdraw_first_ok, withdraw_first_detail, outcomes))

    # ---------------------------------------------------------------- B
    for i in range(1, ITERATIONS + 1):
        owner1, _ = _prepare_ready_batch()
        owner2 = login("lisiyuan")
        results_b = _run_concurrently([
            (owner1, "/batches/%d/submit" % BATCH),
            (owner2, "/batches/%d/submit" % BATCH),
        ])
        status, _, reviews = _state()
        # 批次详情页在“待管理员审核”状态下会固定显示“等待管理员受理”，
        # 因此只认本次请求产生的提示元素，而不是页面上的任意文字。
        rejected = sum(1 for r in results_b if '<div class="flash error">当前状态不可提交' in r[1])
        succeeded = sum(1 for r in results_b if '<div class="flash success">已提交审核' in r[1])
        ok = (reviews == 1 and rejected == 1 and succeeded == 1
              and status == "PENDING_REVIEW"
              and all(_clean(r) for r in results_b))
        c.add("并发B-%d 重复提交只成功一次且只产生一条审核记录" % i,
              ok,
              "review=1，一次成功一次被拒，批次 PENDING_REVIEW，两个响应均正常",
              "review=%s, 成功=%s, 被拒=%s, status=%s, 响应=%s" % (
                  reviews, succeeded, rejected, status,
                  " / ".join(_describe(r) for r in results_b)))

    # ---------------------------------------------------------------- C
    reset_database()
    before = one("""SELECT COUNT(*) AS n FROM confirmation
                    WHERE batch_id=%s AND person_id=%s""",
                 (BATCH, ZHAOYIMING))["n"]
    a1 = login("zhaoyiming")
    a2 = login("zhaoyiming")
    results_c = _run_concurrently([
        (a1, "/batches/%d/confirm" % BATCH),
        (a2, "/batches/%d/confirm" % BATCH),
    ])
    count = one("""SELECT COUNT(*) AS n FROM confirmation
                   WHERE batch_id=%s AND person_id=%s""",
                (BATCH, ZHAOYIMING))["n"]
    conf = one("""SELECT status FROM confirmation
                  WHERE batch_id=%s AND person_id=%s""",
               (BATCH, ZHAOYIMING))
    batch = one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))
    log_count = one("""SELECT COUNT(*) AS n FROM confirmation_log
                       WHERE batch_id=%s AND person_id=%s AND action='CONFIRM'""",
                    (BATCH, ZHAOYIMING))["n"]
    ok = (before == 0 and count == 1 and conf and conf["status"] == "CONFIRMED"
          and batch["status"] == "READY_TO_SUBMIT" and log_count == 2
          and all(_contains(r, "已确认本批次冻结内容") for r in results_c))
    c.add("并发C 未确认作者的两次并发确认均正常返回且只保留一条有效记录",
          ok,
          "前置未确认；两次响应均提示确认成功；confirmation=1；批次 READY_TO_SUBMIT；"
          "confirmation_log 两条",
          "前置=%s, confirmation=%s, 状态=%s, batch=%s, 日志=%s, 响应=%s" % (
              before, count, conf["status"] if conf else None,
              batch["status"], log_count,
              " / ".join(_describe(r) for r in results_c)))

    # ---------------------------------------------------------------- D
    batch = one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))
    confirmed = one("""SELECT COUNT(*) AS n FROM confirmation
                       WHERE batch_id=%s AND status='CONFIRMED'""", (BATCH,))["n"]
    c.add("并发D 并发确认后批次为 READY_TO_SUBMIT 且四人已确认",
          batch["status"] == "READY_TO_SUBMIT" and confirmed == 4,
          "批次 READY_TO_SUBMIT，已确认 4/4",
          "status=%s, confirmed=%d" % (batch["status"], confirmed))

    return c.rows
