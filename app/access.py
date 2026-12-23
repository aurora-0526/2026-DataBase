# -*- coding: utf-8 -*-
"""统一访问策略：论文、批次、材料版本的查看与下载使用同一套判断。

规则要点：
- 论文负责人、授权维护成员始终可访问；
- 本所管理员能看本所全部论文，但只负责审核：材料版本只能查看、下载冻结进批次的，
  看不到尚未冻结的工作材料；
- 批次作者只能访问其所属批次的冻结材料；
- 材料版本的生效公开级别：已归档版本取最近一次收录它的获批批次快照级别，
  未归档版本取论文当前的 public_level；
- PUBLIC 对所有登录用户开放，INSTITUTE 仅对本所在职内部成员开放，
  PROJECT 对当前论文作者开放，CUSTOM 仅对按版本批准且未过期的授权开放；
- 按版本授权只针对具体 version_id，不扩展到论文详情、其他材料或新增版本；
- 能申请的版本：本人所属研究所论文里未公开、且本人按其他规则看不到的版本，
  已有有效授权或已有待审批申请的不再列出；页面清单与提交校验用同一条规则。
"""
from flask import g

from .db import query
from .security import has_role, is_maintainer


def _user():
    return getattr(g, "user", None)


def _cache():
    cache = getattr(g, "_access_cache", None)
    if cache is None:
        cache = {"scope": {}, "view": {}}
        g._access_cache = cache
    return cache


def version_scope(version_id):
    """取版本及其所属论文的基本信息，并计算该版本的生效公开级别。"""
    cache = _cache()["scope"]
    if version_id in cache:
        return cache[version_id]
    row = query(
        """
        SELECT mv.version_id, mv.version_no, mv.file_name, mv.storage_key, mv.sha256,
               m.material_id, m.material_type, p.paper_id, p.title,
               COALESCE((SELECT b.snap_public_level FROM batch_material bm
                         JOIN batch b USING(batch_id) JOIN archive a USING(batch_id)
                         WHERE bm.version_id=mv.version_id AND b.paper_id=p.paper_id
                         ORDER BY b.round_no DESC LIMIT 1), p.public_level) AS public_level,
               p.owner_person_id, p.institute_id
        FROM material_version mv
        JOIN material m ON m.material_id = mv.material_id
        JOIN paper p ON p.paper_id = m.paper_id
        WHERE mv.version_id = %s
        """,
        (version_id,),
        one=True,
    )
    cache[version_id] = row
    return row


def grant_info(version_id, person_id=None):
    """返回当前用户对指定版本有效的按版本授权明细；没有则返回 None。"""
    user = _user()
    me = person_id or (user["person_id"] if user else None)
    if not me:
        return None
    return query(
        """
        SELECT ari.request_id, ari.valid_until, ar.reviewed_at
        FROM access_request_item ari
        JOIN access_request ar ON ar.request_id = ari.request_id
        WHERE ari.version_id = %s AND ari.granted = 1 AND ar.status = 'APPROVED'
          AND ar.applicant_person_id = %s
          AND (ari.valid_until IS NULL OR ari.valid_until >= CURDATE())
        LIMIT 1
        """,
        (version_id, me),
        one=True,
    )


def _is_current_author(paper_id, person_id):
    return query(
        "SELECT 1 FROM paper_author WHERE paper_id = %s AND person_id = %s",
        (paper_id, person_id),
        one=True,
    ) is not None


def _is_batch_author_for_version(version_id, paper_id, person_id):
    return query(
        """
        SELECT 1
        FROM batch_author ba
        JOIN batch_material bm USING(batch_id)
        JOIN batch b USING(batch_id)
        WHERE ba.person_id = %s AND bm.version_id = %s AND b.paper_id = %s
        LIMIT 1
        """,
        (person_id, version_id, paper_id),
        one=True,
    ) is not None


def _version_frozen_in_batch(version_id, paper_id):
    """该版本是否被本论文的某个批次冻结收录，已结束的历史批次也算。"""
    return query(
        """
        SELECT 1
        FROM batch_material bm
        JOIN batch b USING(batch_id)
        WHERE bm.version_id = %s AND b.paper_id = %s
        LIMIT 1
        """,
        (version_id, paper_id),
        one=True,
    ) is not None


def _internal_active_same_institute(institute_id):
    user = _user()
    return (
        bool(user)
        and institute_id == user["institute_id"]
        and user["person_type"] == "INTERNAL"
        and user["person_status"] == "ACTIVE"
    )


def is_admin():
    """当前登录账号是否具有研究所管理员角色。"""
    user = _user()
    return bool(user and has_role("ADMIN"))


def same_institute(paper):
    """对象所属研究所是否与当前登录账号一致。"""
    user = _user()
    return bool(paper and user and paper["institute_id"] == user["institute_id"])


def is_owner(paper_id):
    """当前登录账号是否为指定论文的负责人。"""
    user = _user()
    if not user:
        return False
    return query(
        "SELECT 1 FROM paper WHERE paper_id = %s AND owner_person_id = %s",
        (paper_id, user["person_id"]),
        one=True,
    ) is not None


def can_edit_material(paper):
    """材料维护权限：本所 + 负责人 / 授权维护成员。管理员只负责审核、人员与账号、审批共享，不维护材料。"""
    user = _user()
    if not paper or not user or not same_institute(paper):
        return False
    return (
        paper["owner_person_id"] == user["person_id"]
        or is_maintainer(paper["paper_id"])
    )


def can_view_paper(paper):
    """论文详情/作者名单等页面级访问入口。"""
    user = _user()
    if not paper or not user:
        return False
    me = user["person_id"]
    same = paper["institute_id"] == user["institute_id"]
    if (same and has_role("ADMIN")) or paper["owner_person_id"] == me \
            or is_maintainer(paper["paper_id"]) \
            or _is_current_author(paper["paper_id"], me):
        return True
    level = paper["public_level"]
    if level == "PUBLIC":
        return True
    if level == "INSTITUTE":
        return _internal_active_same_institute(paper["institute_id"])
    if level == "PROJECT":
        return _is_current_author(paper["paper_id"], me)
    return False


def _access_by_rules(version_id, scope):
    """按身份、批次关系与公开级别判断能否查看该版本；不含“指定人员”的按版本授权。"""
    user = _user()
    if not scope or not user:
        return False
    me = user["person_id"]
    same = scope["institute_id"] == user["institute_id"]
    if scope["owner_person_id"] == me or is_maintainer(scope["paper_id"]):
        return True
    if _is_batch_author_for_version(version_id, scope["paper_id"], me):
        return True
    if same and has_role("ADMIN"):
        # 管理员只审核已冻结的内容：看得到冻结进批次的版本，看不到尚未冻结的工作材料
        return _version_frozen_in_batch(version_id, scope["paper_id"])
    level = scope["public_level"]
    if level == "PUBLIC":
        return True
    if level == "INSTITUTE":
        return _internal_active_same_institute(scope["institute_id"])
    if level == "PROJECT":
        return _is_current_author(scope["paper_id"], me)
    return False


def can_view_version(version_id, scope=None):
    """单个材料版本是否可查看，同时用于下载鉴权与页面过滤。"""
    cache = _cache()["view"]
    if version_id in cache:
        return cache[version_id]
    if scope is None:
        scope = version_scope(version_id)
    user = _user()
    allowed = bool(user) and (
        _access_by_rules(version_id, scope)
        or grant_info(version_id, user["person_id"]) is not None
    )
    cache[version_id] = allowed
    return allowed


def request_blocker(version_id, scope):
    """当前账号此刻不能对该版本发起共享申请的原因；可以申请时返回 None。

    可以申请的是任务书第 188 行所说的版本：未公开，且申请人按其他规则看不到。
    此外它必须属于申请人所属研究所的论文，申请人没有它的有效授权，也没有待审批的申请。
    """
    user = _user()
    if not scope or not user:
        return "不存在"
    if scope["institute_id"] != user["institute_id"]:
        return "不属于本研究所的论文"
    if scope["public_level"] == "PUBLIC" or _access_by_rules(version_id, scope):
        return "已公开或你已有访问权限，无需申请"
    if grant_info(version_id, user["person_id"]) is not None:
        return "你已有有效授权，无需再次申请"
    pending = query(
        """
        SELECT 1
        FROM access_request_item ari
        JOIN access_request ar USING(request_id)
        WHERE ari.version_id = %s AND ar.applicant_person_id = %s AND ar.status = 'PENDING'
        LIMIT 1
        """,
        (version_id, user["person_id"]),
        one=True,
    )
    if pending is not None:
        return "已有待审批的申请，请等待审批结果"
    return None


def can_request_version(version_id, scope=None):
    """共享申请清单用它决定列不列出某个版本；与提交申请时的校验是同一条规则。"""
    if scope is None:
        scope = version_scope(version_id)
    return request_blocker(version_id, scope) is None


def can_download_version(version_id, scope=None):
    """下载与查看使用同一套版本可见性判断。"""
    return can_view_version(version_id, scope)


def can_view_batch(batch, paper=None):
    """批次详情：本所管理员、论文负责人、本批次作者可查看。"""
    user = _user()
    if not batch or not user:
        return False
    me = user["person_id"]
    if paper is None:
        paper = query(
            "SELECT paper_id, institute_id, owner_person_id FROM paper WHERE paper_id = %s",
            (batch["paper_id"],), one=True,
        )
    if not paper:
        return False
    if (has_role("ADMIN") and paper["institute_id"] == user["institute_id"]) \
            or paper["owner_person_id"] == me:
        return True
    return query(
        "SELECT 1 FROM batch_author WHERE batch_id = %s AND person_id = %s",
        (batch["batch_id"], me), one=True,
    ) is not None


def filter_material_rows(rows):
    """材料清单只保留当前用户有权查看的版本；无版本的逻辑材料保留。"""
    return [r for r in rows if not r.get("version_id") or can_view_version(r["version_id"])]


def filter_experiments(experiments):
    """只展示其引用版本全部可读的实验运行；结果还须结果版本可读。"""
    filtered = []
    for experiment in experiments or []:
        runs = []
        for run in experiment.get("runs") or []:
            used = [run.get(f) for f in (
                "code_version_id", "data_version_id", "config_version_id", "log_version_id")]
            if any(vid and not can_view_version(vid) for vid in used):
                continue
            run = dict(run)
            result_rows = []
            for result in run.get("results") or []:
                if not can_view_version(result["result_version_id"]):
                    continue
                result = dict(result)
                if "refs" in result:
                    result["refs"] = [
                        ref for ref in result["refs"]
                        if can_view_version(ref["paper_version_id"])
                    ]
                result_rows.append(result)
            run["results"] = result_rows
            if run.get("versions"):
                run["versions"] = [
                    v for v in run["versions"] if can_view_version(v["version_id"])
                ]
            runs.append(run)
        if runs:
            filtered.append({"task": experiment["task"], "runs": runs})
    return filtered


def filter_citation_options(options):
    """按版本可见性过滤稿件引用页的稿件、运行、结果和附加材料。"""
    if not options:
        return None
    manuscript = options.get("manuscript")
    if manuscript and not can_view_version(manuscript):
        return None
    papers = [v for v in options.get("papers") or []
              if can_view_version(v["version_id"])]
    versions = {k: v for k, v in (options.get("versions") or {}).items()
                if can_view_version(k)}
    extras = [v for v in options.get("extras") or []
              if can_view_version(v["version_id"])]
    runs = []
    for run in options.get("runs") or []:
        used = [run.get(f) for f in (
            "code_version_id", "data_version_id", "config_version_id", "log_version_id")]
        if any(vid and not can_view_version(vid) for vid in used):
            continue
        run = dict(run)
        if run.get("versions"):
            run["versions"] = [
                v for v in run["versions"] if can_view_version(v["version_id"])
            ]
        run["results"] = [
            r for r in run.get("results") or []
            if can_view_version(r["result_version_id"])
        ]
        runs.append(run)
    result = dict(options)
    result.update(papers=papers, versions=versions, extras=extras, runs=runs)
    return result
